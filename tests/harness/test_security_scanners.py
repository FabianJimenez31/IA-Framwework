"""Safe scanner contracts: fabricated status codes, reports and inert inputs only."""

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.harness import security_audit as audit
from scripts.harness import security_scanners as s
from scripts.harness.security_plan import Incomplete, Plan

pytestmark = pytest.mark.unit


@pytest.fixture
def plan():
    return Plan("a" * 40, "b" * 40, ("backend",), 1)


def reply(code=0, out=b"", err=b""):
    return SimpleNamespace(returncode=code, stdout=out, stderr=err)


def av_reply(count=1):
    return reply(0, b"sample: OK\n" * count + b"Scanned files: %d\nInfected files: 0\n" % count)


def test_av_de_duplicates_only_clean_results_and_invalidates(monkeypatch, tmp_path):
    version = [b"fresh-engine"]
    monkeypatch.setattr(s, "_engine", lambda _: version[0])
    scanned = []

    def fake(cmd, _, **kwargs):
        batch = Path(cmd[-1])
        scanned.append(sorted(path.read_bytes() for path in batch.iterdir()))
        return av_reply(len(scanned[-1]))

    monkeypatch.setattr(s, "run", fake)
    cache = tmp_path / "cache"
    data = {"first": b"same", "second": b"same"}

    def scan(root):
        return audit._scan_one(lambda tmp: s.antivirus(data, tmp, root))

    assert scan(cache) == scan(cache) == s.PASSED
    assert scanned == [[b"same"]]
    data["second"] = b"other"
    assert scan(cache) == s.PASSED and scanned[-1] == [b"other"]
    version[0] = b"new-engine-or-signatures"
    assert scan(cache) == s.PASSED
    assert scanned[-1] == [b"other", b"same"]
    assert len(scanned) == 3
    assert scan(None) == s.PASSED and len(scanned) == 4  # CI ignores the local cache.
    for marker in cache.iterdir():
        assert marker.stat().st_mode & 0o077 == 0
        os.utime(marker, (0, 0))
    assert scan(cache) == s.PASSED and len(scanned) == 5


@pytest.mark.parametrize(
    "response,expected",
    [
        (reply(1, b"private: sample FOUND\n"), s.BLOCKED),
        (reply(1, b"private: Heuristics.Encrypted.Zip FOUND\n"), s.PENDING),
        (reply(1, b"private: Heuristics.Limits.Exceeded FOUND\n"), s.PENDING),
        (reply(2, b"raw-error"), s.PENDING),
        (reply(0, b"WARNING"), s.PENDING),
        (reply(0, b"private: OK\n"), s.PENDING),
        (reply(0, av_reply().stdout, b"unexpected"), s.PENDING),
        (av_reply(2), s.PENDING),
    ],
)
def test_av_no_cache_on_detection_or_partial_scan(response, expected, monkeypatch, tmp_path):
    cache = tmp_path / "untrusted"
    monkeypatch.setattr(s, "_engine", lambda _: b"engine")
    monkeypatch.setattr(s, "run", lambda *args, **kw: response)
    assert s.antivirus({"one": b"sample"}, tmp_path, cache) == expected
    assert not cache.exists()


def test_signatures_must_be_fresh_even_for_cached_bytes(monkeypatch, tmp_path):
    assert s.antivirus({}, tmp_path) == s.NA
    monkeypatch.setattr(s.time, "time", lambda: 1_700_000_000)
    version = b"ClamAV 1.5.0/8900/Tue Nov 14 22:13:20 2023\n"
    monkeypatch.setattr(s, "run", lambda *a, **kw: reply(0, version))
    assert s._engine(tmp_path) == version.strip()
    monkeypatch.setattr(s.time, "time", lambda: 1_700_000_000 + 4 * 86400)
    with pytest.raises(Incomplete, match="STALE"):
        s._engine(tmp_path)
    monkeypatch.setattr(s, "run", lambda *a, **kw: reply(0, b"ClamAV 1.5.0"))
    with pytest.raises(Incomplete, match="MISSING"):
        s._engine(tmp_path)


def test_external_download_checked_even_with_text_suffix(monkeypatch, tmp_path, capsys):
    doc = tmp_path / "personal name.txt"
    doc.write_bytes(b"private-marker")
    monkeypatch.setenv("FILE", str(doc))
    monkeypatch.setattr(s, "_engine", lambda _: b"engine")
    monkeypatch.setattr(s, "run", lambda *a, **kw: reply(1, b"private-marker FOUND"))
    monkeypatch.setattr(audit, "_cache", lambda: tmp_path / "tmp-av")
    assert audit.main(["file"]) == 1
    link = tmp_path / "link"
    link.symlink_to(doc)
    monkeypatch.setenv("FILE", str(link))
    assert audit.main(["file"]) == 2
    assert audit.inspect_file(tmp_path) == s.PENDING
    captured = capsys.readouterr()
    assert "private-marker" not in captured.out and "personal name" not in captured.out
    assert captured.err == ""


def test_limited_subprocess_environment_and_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("PRIVATE_SAMPLE", "not-for-scanners")
    saved = {}

    def fake(cmd, **kwargs):
        saved.update(kwargs)
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(subprocess, "run", fake)
    with pytest.raises(Incomplete, match="TOOL_UNAVAILABLE"):
        s.run(["inert"], tmp_path)
    assert "PRIVATE_SAMPLE" not in saved["env"]
    assert saved["env"]["HOME"] == str(tmp_path)
    assert not saved.get("shell")


@pytest.mark.parametrize(
    "code,body,state",
    [
        (0, "[]", s.PASSED),
        (0, "[{}]", s.PENDING),
        (10, "", s.BLOCKED),
        (1, "", s.PENDING),
        (0, "bad-json", s.PENDING),
        (0, "", s.PENDING),
    ],
)
def test_secret_range_and_redaction(plan, monkeypatch, code, body, state):
    def fake(cmd, cwd):
        assert "--redact=100" in cmd
        assert f"--log-opts={plan.base}..{plan.head}" in cmd
        if body:
            Path(cmd[cmd.index("--report-path") + 1]).write_text(body)
        return reply(code, b"not-for-logs")

    monkeypatch.setattr(s, "run", fake)
    assert audit.scan(plan, ci=True)["secrets"] == state


@pytest.mark.parametrize(
    "scenario,expected",
    [
        ("clean", s.PASSED),
        ("malicious", s.BLOCKED),
        ("stale", s.PENDING),
        ("empty", s.PENDING),
        ("error", s.PENDING),
        ("wrong_path", s.PENDING),
        ("missing_version", s.PENDING),
        ("malformed", s.PENDING),
        ("partial", s.PENDING),
    ],
)
def test_osv_requires_coverage_and_fresh_offline_db(plan, monkeypatch, scenario, expected):
    plan.deps = {"project/pkg/requirements.txt": b"placeholder==1.0.0"}
    if scenario == "partial":
        plan.deps["other/requirements.txt"] = b"placeholder==2.0.0"

    def fake(cmd, tmp, env, **kw):
        assert "--offline" in cmd and "--download-offline-databases" in cmd
        db = Path(env["OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY"]) / "osv-scalibr/PyPI/all.zip"
        db.parent.mkdir(parents=True)
        db.write_bytes(b"local sample")
        if scenario == "stale":
            os.utime(db, (0, 0))
        item = {"package": {"ecosystem": "PyPI", "name": "fixture", "version": "1.0.0"}}
        if scenario == "missing_version":
            del item["package"]["version"]
        if scenario == "malicious":
            item["vulnerabilities"] = [{"id": "MAL-SAMPLE"}]
        if scenario == "error":
            return reply(127)
        if scenario == "malformed":
            return reply(0, b"{")
        entry = {
            "source": {"path": "missing" if scenario == "wrong_path" else cmd[-1]},
            "packages": [] if scenario == "empty" else [item],
        }
        return reply(int(scenario == "malicious"), json.dumps({"results": [entry]}).encode())

    monkeypatch.setattr(s, "run", fake)
    priority = {}
    assert (
        audit._scan_one(lambda tmp: s.dependencies(plan, tmp, ci=True, priority=priority))
        == expected
    )
    if scenario == "malicious":
        assert priority["malicious"] == 1
    else:
        assert not priority


@pytest.mark.parametrize(
    "scenario,expected",
    [
        ("clean", s.PASSED),
        ("high", s.BLOCKED),
        ("partial", s.PENDING),
        ("zero", s.PENDING),
        ("error", s.PENDING),
        ("malformed", s.PENDING),
    ],
)
def test_trivy_reviews_only_configuration(plan, monkeypatch, scenario, expected):
    plan.iac = {"infra/Dockerfile": b"FROM scratch", "iac/main.tf": b"terraform {}"}

    def fake(cmd, cwd):
        assert cmd[:2] == ["trivy", "config"]
        assert "--disable-telemetry" in cmd
        assert {f.name for f in Path(cmd[-1]).rglob("*") if f.is_file()} == {
            "Dockerfile",
            "main.tf",
        }
        config = {"Class": "config", "MisconfSummary": {"Failures": 0, "Successes": 2}}
        if scenario == "high":
            config["Misconfigurations"] = [{"Severity": "HIGH"}]
            config["MisconfSummary"]["Failures"] = 1
        if scenario == "zero":
            config["MisconfSummary"]["Successes"] = 0
        if scenario == "malformed":
            return reply(0, b"[]")
        items = [dict(config, Target="0/Dockerfile"), dict(config, Target="1")]
        if scenario == "partial":
            items.pop()
        return reply(2 if scenario == "error" else 0, json.dumps({"Results": items}).encode())

    monkeypatch.setattr(s, "run", fake)
    assert audit._scan_one(lambda tmp: s.infrastructure(plan, tmp)) == expected


def test_missing_tool_or_bad_report_does_not_mask_a_block(plan, monkeypatch):
    plan.av["input"] = b"inert"
    plan.iac["main.tf"] = b"inert"
    monkeypatch.setattr(s, "secrets", lambda *_: s.BLOCKED)
    monkeypatch.setattr(s, "run", lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError()))
    values = audit.scan(plan, ci=True)
    assert values["av"] == s.PENDING and values["iac"] == s.PENDING
    assert audit.status(values) == s.BLOCKED
    assert audit.status({"secrets": s.PENDING}) == s.PENDING
    assert audit.status({}) == s.PENDING
