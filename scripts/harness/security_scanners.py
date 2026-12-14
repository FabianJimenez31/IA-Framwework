"""Bounded scanners. Never forward scanner stdout, file names or matches to CI."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from scripts.harness.security_plan import Incomplete, Plan
from scripts.harness.security_priority import enrich

PASSED = "PASSED"
BLOCKED = "BLOCKED"
PENDING = "INCOMPLETE"
NA = "NOT_APPLICABLE"
SIGNATURE_DAYS = 3
OSV_MAX_AGE = 48 * 3600
AV_FLAGS = (
    "--stdout",
    "--recursive",
    "--scan-archive=yes",
    "--alert-encrypted=yes",
    "--alert-exceeds-max=yes",
    f"--fail-if-cvd-older-than={SIGNATURE_DAYS}",
)


def run(cmd: list[str], cwd: Path, extra: dict | None = None, timeout: int = 120):
    # No repository-provided scanner config, environment overrides or secret inheritance.
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(cwd),
        "TZ": "UTC",
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        **(extra or {}),
    }
    try:
        return subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            timeout=timeout,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise Incomplete("TOOL_UNAVAILABLE") from exc


def _report(raw: bytes) -> dict:
    try:
        doc = json.loads(raw)
    except (UnicodeError, ValueError) as exc:
        raise Incomplete("BAD_REPORT") from exc
    if not isinstance(doc, dict):
        raise Incomplete("BAD_REPORT")
    return doc


def secrets(plan: Plan, tmp: Path) -> str:
    # Scan the full range, including intermediate commits and subsequently removed files.
    config = tmp / "defaults.toml"
    config.write_text("[extend]\nuseDefault = true\n")
    ignore = tmp / "empty.ignore"
    ignore.touch()
    report = tmp / "redacted.json"
    res = run(
        [
            "gitleaks",
            "git",
            "--redact=100",
            "--no-banner",
            "--no-color",
            "--exit-code=10",
            "--ignore-gitleaks-allow",
            "--gitleaks-ignore-path",
            str(ignore),
            "--config",
            str(config),
            "--report-format=json",
            "--report-path",
            str(report),
            f"--log-opts={plan.base}..{plan.head}",
            str(Path.cwd()),
        ],
        tmp,
    )
    if res.returncode == 10:
        return BLOCKED
    if res.returncode or not report.is_file() or json.loads(report.read_bytes()) != []:
        return PENDING
    return PASSED


def _engine(tmp: Path) -> bytes:
    result = run(["clamscan", "--version"], tmp, timeout=15)
    version = result.stdout.strip()
    match = re.fullmatch(rb"ClamAV [\d.]+/\d+/(.+)", version)
    if result.returncode != 0 or not match:
        raise Incomplete("AV_SIGNATURES_MISSING")
    date = datetime.strptime(match[1].decode("ascii"), "%a %b %d %H:%M:%S %Y")
    age = time.time() - date.replace(tzinfo=timezone.utc).timestamp()
    if not -300 <= age <= SIGNATURE_DAYS * 86400:
        raise Incomplete("AV_SIGNATURES_STALE")
    return version


def _cache_prefix(version: bytes) -> bytes:
    # Fingerprint the engine, signatures and policy once per batch.
    digest = hashlib.sha256(version)
    for name in ("security_scanners.py", "security_plan.py", "lanes.json", "security.rego"):
        digest.update(hashlib.sha256(Path(__file__).with_name(name).read_bytes()).digest())
    return digest.digest()


def _clean_hit(cache: Path | None, key: str) -> bool:
    if cache is None:
        return False
    marker = cache / key
    try:
        return (
            not marker.is_symlink()
            and marker.is_file()
            and marker.stat().st_size == 64
            and 0 <= time.time() - marker.stat().st_mtime < 86400
            and marker.read_text("ascii") == key
        )
    except (OSError, UnicodeError):
        return False


def antivirus(inputs: dict[str, bytes], tmp: Path, cache: Path | None = None) -> str:
    """One process for all novel hashes. A CI runner never imports local cache entries."""
    if not inputs:
        return NA
    prefix = _cache_prefix(_engine(tmp))
    blobs = {
        hashlib.sha256(prefix + hashlib.sha256(content).digest()).hexdigest(): content
        for content in inputs.values()
    }
    new = [k for k in blobs if not _clean_hit(cache, k)]
    if not new:
        return PASSED
    batch = tmp / "objects"
    batch.mkdir(mode=0o700)
    for index, key in enumerate(new):
        (batch / str(index)).write_bytes(blobs[key])
    res = run(["clamscan", *AV_FLAGS, str(batch)], tmp, timeout=180)
    if res.returncode == 1:
        # Encrypted files and scanner limits mean the contents are unverified.
        hits = [s for s in res.stdout.splitlines() if s.endswith(b" FOUND")]
        if hits and all(b"Heuristics.Encrypted" in s or b"Heuristics.Limits" in s for s in hits):
            return PENDING
        return BLOCKED
    if (
        res.returncode
        or res.stderr
        or b"WARNING" in res.stdout
        or b"ERROR" in res.stdout
        or len(re.findall(rb": OK$", res.stdout, re.MULTILINE)) != len(new)
        or not re.search(rb"^Infected files: 0$", res.stdout, re.MULTILINE)
        or not re.search(rb"^Scanned files: %d$" % len(new), res.stdout, re.MULTILINE)
    ):
        return PENDING
    if cache is not None:
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        for key in new:
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as marker:
                marker.write(key.encode("ascii"))
            os.replace(marker.name, cache / key)
    return PASSED


def _fresh_db(root: Path, ecosystem: str) -> bool:
    if not re.fullmatch(r"[\w.+-]+", ecosystem):
        return False
    db = root / "osv-scalibr" / ecosystem / "all.zip"
    return (
        db.is_file()
        and db.stat().st_size > 0
        and 0 <= time.time() - db.stat().st_mtime < OSV_MAX_AGE
    )


def dependencies(plan: Plan, tmp: Path, *, ci: bool, priority: dict | None = None) -> str:
    """OSV reads known advisory + OpenSSF MAL records. Never query by private package."""
    if not plan.deps:
        return NA
    cmd = [
        "osv-scanner",
        "scan",
        "source",
        "--format=json",
        "--all-packages",
        "--all-vulns",
        "--offline",
        "--no-ignore",
    ]
    root = (
        tmp / "db"
        if ci
        else Path(
            os.getenv(
                "OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY", str(Path.home() / ".cache/ia-framework/osv")
            )
        )
    )
    if ci:
        # Fetch public per-ecosystem bundles into a fresh, private directory.
        cmd.append("--download-offline-databases")
    expected = set()
    for i, (name, data) in enumerate(plan.deps.items()):
        filename = PurePosixPath(name).name
        if filename.startswith("requirements"):
            filename = "requirements.txt"
        dest = tmp / str(i) / filename
        dest.parent.mkdir()
        dest.write_bytes(data)
        expected.add(dest.resolve())
        cmd.extend(["-L", str(dest)])
    result = run(cmd, tmp, {"OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY": str(root)}, timeout=240)
    if result.returncode not in (0, 1):
        return PENDING
    found = set()
    advisories = []
    for item in _report(result.stdout)["results"]:
        path = Path(item["source"]["path"]).resolve()
        if path not in expected or not item["packages"]:
            return PENDING
        found.add(path)
        for entry in item["packages"]:
            pkg = entry["package"]
            if not (pkg.get("name") and pkg.get("version") and _fresh_db(root, pkg["ecosystem"])):
                return PENDING
            advisories.extend(entry.get("vulnerabilities", []))
    if advisories:
        if priority is not None:
            feeds = tmp if ci else Path.home() / ".cache/ia-framework/feeds"
            priority.update(enrich(advisories, feeds, ci=ci))
        return BLOCKED
    if result.returncode or found != expected:
        return PENDING
    return PASSED


def infrastructure(plan: Plan, tmp: Path) -> str:
    """Scan only the IaC projection. Never build or run the image or load repo ignores."""
    if not plan.iac:
        return NA
    root = tmp / "inputs"
    expected = set()
    for i, (path, data) in enumerate(plan.iac.items()):
        name = PurePosixPath(path).name
        terraform = name.lower().endswith((".tf", ".tf.json", ".tfvars", ".tfvars.json"))
        folder = str(i)
        filename = name if terraform else "Dockerfile"
        dest = root / folder / filename
        dest.parent.mkdir(parents=True)
        dest.write_bytes(data)
        expected.add(folder if terraform else folder + "/Dockerfile")
    result = run(
        [
            "trivy",
            "config",
            "--format=json",
            "--quiet",
            "--skip-version-check",
            "--disable-telemetry",
            "--ignorefile=",
            "--skip-check-update",
            "--tf-exclude-downloaded-modules",
            str(root),
        ],
        tmp,
    )
    if result.returncode:
        return PENDING
    inspected = set()
    for item in _report(result.stdout)["Results"]:
        if item["Class"] != "config":
            return PENDING
        counts = item["MisconfSummary"]
        findings = item.get("Misconfigurations", [])
        if any(f.get("Severity") in ("CRITICAL", "HIGH") for f in findings):
            return BLOCKED
        if counts["Failures"] != len(findings) or counts["Failures"] + counts["Successes"] <= 0:
            return PENDING
        inspected.add(item["Target"])
    return PASSED if inspected == expected else PENDING
