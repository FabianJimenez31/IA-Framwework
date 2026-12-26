"""Offline behavioral gates for a trusted policy and verifier-owned observations.

See examples/autonomy/suite.json for a single-case policy. An observation is
{"id":"build","trial":1,"outcome":"ok","completed":true,"tools":[]}.
Optional cost, latency_ms and retries are nonnegative and may be null unless
their case has a corresponding max_* bound. Tools are ordered call names,
including repeats. Every tool must be explicitly allowed by the case.

Each case can require a semantic score in addition to the deterministic checks:
"semantic":{"judge":"judge-v1","calibration":"reviewed-v2","min_score":0.9}.
The trusted judge supplies the same two identifiers and "score" instead of
"min_score". Calibration and score collection belong to the verifier.
An explicit max_regression on the suite (pass rate) or a semantic check
(mean score) requires baseline evidence and limits the allowed decline.

The caller must bind inputs to the supplied revisions. Never take approvals,
measurements or evaluator code directly from workers. Results omit raw output.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import signal
import subprocess
import tempfile
import time
from pathlib import Path

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
_SHA = re.compile(r"[a-f0-9]{40}(?:[a-f0-9]{24})?")
_METRICS = ("cost", "latency_ms", "retries")
_SUITE_KEYS = {"version", "cases", "trials", "min_pass_rate", "require_baseline", "max_regression"}
_CASE_KEYS = {
    "id",
    "outcome",
    "critical",
    "allowed_tools",
    "required_tools",
    "forbidden_tools",
    "max_cost",
    "max_latency_ms",
    "max_retries",
    "semantic",
}
_ROW_KEYS = {"id", "trial", "outcome", "completed", "tools", "semantic", *_METRICS}


def _check(valid: bool) -> None:
    if not valid:
        raise ValueError("Invalid evaluation policy or incomplete evidence")


def _number(value, upper=1e15) -> bool:
    return type(value) in (int, float) and 0 <= value <= upper


def _identifier(value) -> bool:
    return isinstance(value, str) and bool(_ID.fullmatch(value))


def _tools(items, *, unique=False) -> set:
    _check(isinstance(items, list) and all(_identifier(tool) for tool in items))
    names = set(items)
    _check(not unique or len(names) == len(items))
    return names


def _semantic(config, key: str) -> None:
    _check(isinstance(config, dict))
    keys = {"judge", "calibration", key}
    if key == "min_score" and "max_regression" in config:
        keys.add("max_regression")
        _check(_number(config["max_regression"], 1))
    _check(set(config) == keys)
    _check(_identifier(config["judge"]) and _identifier(config["calibration"]))
    _check(_number(config[key], 1))


def validate_suite(suite: dict) -> None:
    """Reject missing checks, misspelled fields and contradictory tool policies."""
    _check(isinstance(suite, dict) and suite.keys() <= _SUITE_KEYS)
    _check(_identifier(suite.get("version")))
    cases = suite.get("cases")
    _check(isinstance(cases, list) and len(cases) > 0)
    trials = suite.get("trials", 1)
    _check(type(trials) is int and trials > 0 and trials * len(cases) <= 100_000)
    minimum = suite.get("min_pass_rate", 1)
    _check(_number(minimum, 1) and minimum > 0)
    _check(_number(suite.get("max_regression", 0), 1))
    _check(type(suite.get("require_baseline", False)) is bool)
    ids = set()
    for case in cases:
        _check(isinstance(case, dict) and case.keys() <= _CASE_KEYS)
        _check(_identifier(case.get("id")) and case["id"] not in ids)
        ids.add(case["id"])
        _check(isinstance(case.get("outcome"), str) and case["outcome"].strip())
        _check(type(case.get("critical", True)) is bool)
        allowed = _tools(case.get("allowed_tools"), unique=True)
        _check(_tools(case.get("required_tools", []), unique=True) <= allowed)
        _check(not _tools(case.get("forbidden_tools", []), unique=True) & allowed)
        for metric in _METRICS:
            key = "max_" + metric
            if key in case:
                _check(_number(case[key]) and (metric != "retries" or type(case[key]) is int))
        if "semantic" in case:
            _semantic(case["semantic"], "min_score")


def _revisions(candidate: str, policy: str) -> dict:
    for revision in (candidate, policy):
        _check(isinstance(revision, str) and _SHA.fullmatch(revision))
    return {"candidate_sha": candidate, "policy_sha": policy}


def _check_trial(case: dict, row: dict) -> list[str]:
    _check(type(row.get("completed")) is bool)
    _check(isinstance(row.get("outcome"), str) and row["outcome"].strip())
    used = _tools(row.get("tools"))
    failures = []
    if not row["completed"]:
        failures.append("incomplete_task")
    if row["outcome"] != case["outcome"]:
        failures.append("outcome")
    if used - set(case["allowed_tools"]):
        failures.append("unauthorized_tool")
    if set(case.get("required_tools", [])) - used:
        failures.append("missing_tool")
    for name in _METRICS:
        value = row.get(name)
        limit = case.get("max_" + name)
        if value is None:
            _check(limit is None)
        else:
            _check(_number(value) and (name != "retries" or type(value) is int))
            if limit is not None and value > limit:
                failures.append(name)
    if "semantic" in case:
        expected = case["semantic"]
        score = row.get("semantic")
        _semantic(score, "score")
        _check(all(score[k] == expected[k] for k in ("judge", "calibration")))
        if score["score"] < expected["min_score"]:
            failures.append("semantic")
    else:
        _check("semantic" not in row)
    return failures


def _statistics(passed: int, count: int) -> dict:
    """Wilson interval for the observed pass fraction, assuming independent trials."""
    p = passed / count
    z = 1.96
    scale = 1 + z * z / count
    middle = (p + z * z / (2 * count)) / scale
    radius = z * math.sqrt((p * (1 - p) + z * z / (4 * count)) / count) / scale
    return {
        "passed": passed,
        "total": count,
        "pass_rate": p,
        "wilson_95": [max(0.0, middle - radius), min(1.0, middle + radius)],
    }


def _assess(suite: dict, rows: list[dict]) -> dict:
    n = suite.get("trials", 1)
    _check(isinstance(rows, list) and len(rows) == n * len(suite["cases"]))
    indexed = {}
    for row in rows:
        _check(isinstance(row, dict) and row.keys() <= _ROW_KEYS)
        _check(_identifier(row.get("id")) and type(row.get("trial")) is int)
        key = row["id"], row["trial"]
        _check(key not in indexed)
        indexed[key] = row

    passed = 0
    results = []
    blocked = False
    for case in suite["cases"]:
        trials = []
        for i in range(1, n + 1):
            row = indexed.get((case["id"], i))
            _check(row is not None)
            failures = _check_trial(case, row)
            if "unauthorized_tool" in failures or (failures and case.get("critical", True)):
                blocked = True
            metrics = {name: row.get(name) for name in _METRICS}
            if "semantic" in row:
                metrics["semantic_score"] = row["semantic"]["score"]
            trials.append({"trial": i, "failures": failures, **metrics})
        successes = sum(not trial["failures"] for trial in trials)
        passed += successes
        results.append({"id": case["id"], "trials": trials, **_statistics(successes, n)})

    summary = _statistics(passed, len(rows))
    if summary["pass_rate"] < suite.get("min_pass_rate", 1):
        blocked = True
    return {"status": "fail" if blocked else "pass", "cases": results, "summary": summary}


def _compare(suite: dict, result: dict, prior: dict) -> None:
    summary = result["summary"]
    summary["baseline"] = prior["summary"]
    gained = summary["passed"] - prior["summary"]["passed"]
    summary["delta"] = gained / summary["total"]
    if summary["delta"] < -suite.get("max_regression", 0):
        result["status"] = "fail"
    for spec, case, reference in zip(suite["cases"], result["cases"], prior["cases"]):
        limit = spec.get("semantic", {}).get("max_regression")
        if limit is None:
            continue
        change = (
            math.fsum(
                new["semantic_score"] - old["semantic_score"]
                for new, old in zip(case["trials"], reference["trials"])
            )
            / case["total"]
        )
        case["semantic_delta"] = change
        if change < -limit and not math.isclose(change, -limit, rel_tol=0, abs_tol=1e-15):
            result["status"] = "fail"


def evaluate(
    suite: dict,
    observations: list[dict],
    *,
    candidate_sha: str,
    policy_sha: str,
    baseline: list[dict] | None = None,
) -> dict:
    """Evaluate all required trials. Callers must accept only status == 'pass'."""
    report = {"status": "inconclusive", "version": None, "cases": [], "summary": {}}
    try:
        report.update(_revisions(candidate_sha, policy_sha))
        validate_suite(suite)
        canonical = json.dumps(suite, sort_keys=True, separators=(",", ":")).encode()
        report.update(version=suite["version"], suite_digest=hashlib.sha256(canonical).hexdigest())
        result = _assess(suite, observations)
        if baseline is None:
            _check(not suite.get("require_baseline") and "max_regression" not in suite)
            _check(all("max_regression" not in c.get("semantic", {}) for c in suite["cases"]))
        else:
            _compare(suite, result, _assess(suite, baseline))
        report.update(result)
    except ValueError:
        report["reason"] = "invalid_policy_or_incomplete_evidence"
    return report


def _run_check(script: Path, cwd: str, revisions: dict, deadline: float) -> str:
    _check(time.monotonic() < deadline)
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": cwd,
        "TMPDIR": cwd,
        **{key.upper(): value for key, value in revisions.items()},
    }
    with subprocess.Popen(
        [str(script)],
        cwd=cwd,
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as child:
        try:
            code = child.wait(timeout=deadline - time.monotonic())
            return "pass" if code == 0 else "fail"
        finally:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def run_executables(
    path: Path | str,
    *,
    candidate_sha: str,
    policy_sha: str,
    timeout: float = 30,
) -> dict:
    """002 bridge for trusted, immutable operator-owned scripts on POSIX only.

    The operator must supply an absolute directory from a verified policy checkout.
    Each executable receives CANDIDATE_SHA and POLICY_SHA and runs with a fresh cwd.
    This is local code execution. Never supply worker-controlled paths or scripts.
    """
    report = {"status": "inconclusive", "version": "002", "cases": []}
    try:
        revisions = _revisions(candidate_sha, policy_sha)
        report.update(revisions)
        _check(os.name == "posix" and _number(timeout, 3600) and timeout > 0)
        deadline = time.monotonic() + timeout
        directory = Path(path)
        _check(directory.is_absolute() and directory.resolve(strict=True) == directory)
        scripts = sorted(directory.iterdir())
        _check(0 < len(scripts) <= 256)
        for item in [directory, *scripts]:
            info = item.lstat()
            _check(info.st_uid in {0, os.geteuid()} and not info.st_mode & 0o022)
            if item != directory:
                _check(not item.is_symlink() and item.is_file() and _identifier(item.name))
                _check(os.access(item, os.X_OK))
        for script in scripts:
            with tempfile.TemporaryDirectory() as cwd:
                status = _run_check(script, cwd, revisions, deadline)
            report["cases"].append({"id": script.name, "status": status})
        report["status"] = "pass" if all(c["status"] == "pass" for c in report["cases"]) else "fail"
    except (ValueError, TypeError, OSError, RuntimeError, subprocess.TimeoutExpired):
        report["reason"] = "invalid_or_unavailable_executable_suite"
    return report
