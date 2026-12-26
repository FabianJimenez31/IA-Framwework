"""Validate the complete, operator-approved contract before any work starts."""

from __future__ import annotations

import hashlib
import json
import re
from graphlib import TopologicalSorter
from pathlib import Path

from scripts.harness.ci_lanes import load_config

from .cli_profiles import HEADLESS, validate_model
from .evaluation import evaluate, validate_suite

NAME = re.compile(r"[a-z][a-z0-9_-]{0,62}")
SHA = re.compile(r"[0-9a-f]{40}")
MAX_TEXT = 128 * 1024
PROFILES = ("fake", "codex", "bridge", *HEADLESS)


def unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate JSON key")
    return obj


def read_json(path: Path):
    if path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("oversize JSON")
    return json.loads(
        path.read_bytes(),
        object_pairs_hook=unique,
        parse_constant=lambda _: reject("non-finite number"),
    )


def reject(message):
    raise ValueError(message)


def digest(data) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def policy_digest(manifest):
    """Bind approval to the trusted code and policy used to evaluate changes."""
    harness = Path(__file__).resolve().parents[1]
    files = sorted(
        [
            *harness.glob("*.py"),
            *harness.glob("autonomy/*.py"),
            harness / "lanes.json",
            harness / "security.rego",
        ]
    )
    pins = {str(p.relative_to(harness)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    return digest({"manifest": manifest, "harness": pins})


def identifier(name):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        reject("invalid id")
    return name


def integer(n, maximum=10**12):
    if type(n) is not int or not 1 <= n <= maximum:
        reject("invalid positive integer limit")


def keys(item, required, optional=()):
    if not isinstance(item, dict) or not set(required) <= item.keys() <= set(required) | set(
        optional
    ):
        reject("invalid manifest fields")


def paths(values, write=False):
    if (
        not isinstance(values, list)
        or not all(isinstance(p, str) for p in values)
        or len(values) > 64
        or len(set(values)) != len(values)
    ):
        reject("invalid file list")
    config = load_config()
    for value in values:
        if (
            not isinstance(value, str)
            or len(value) > 240
            or not re.fullmatch(
                r"[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*", value
            )
        ):
            reject("unsafe relative path")
        lower = value.lower()
        if lower.endswith((".pem", ".key", ".env", ".p12")):
            reject("sensitive file")
        if write and (
            lower.startswith(("scripts/", "specs/", "agents/", "tests/", "infra/", "evals/"))
            or lower in config.pipeline_paths
            or lower.split("/")[-1] in config.security["review_files"]
        ):
            reject("protected path")


def runtime(manifest, task, reviewing=False):
    """Resolve the reviewed worker or reviewer profile and model, without fallback."""
    profile = task.get("profile", manifest["profile"])
    model = task.get("model", manifest.get("model") if profile == manifest["profile"] else None)
    if reviewing:
        reviewer = task.get("reviewer_profile", profile)
        model = task.get("reviewer_model", model if reviewer == profile else None)
        profile = reviewer
    if profile not in PROFILES or (profile == "fake") != (manifest["profile"] == "fake"):
        reject("unsupported profile or mixed fixture and real execution")
    validate_model(profile, model)
    return profile, model


def validate(m: dict) -> tuple[str, ...]:
    keys(
        m,
        (
            "version",
            "id",
            "source_revision",
            "spec",
            "deadline",
            "max_parallel",
            "cost_limit",
            "profile",
            "tasks",
        ),
        ("model",),
    )
    identifier(m["id"])
    if not isinstance(m["spec"], str) or not re.fullmatch(r"[0-9]{3}-[a-z0-9-]+", m["spec"]):
        reject("invalid spec slug")
    if type(m["version"]) is not int or m["version"] != 1 or m["profile"] not in PROFILES:
        reject("unsupported version or adapter")
    validate_model(m["profile"], m.get("model"))
    if not isinstance(m["source_revision"], str) or not SHA.fullmatch(m["source_revision"]):
        reject("pin a full Git commit")
    integer(m["deadline"], 2**34)
    integer(m["cost_limit"])
    integer(m["max_parallel"], 16)
    if not isinstance(m["tasks"], list) or not 1 <= len(m["tasks"]) <= 128:
        reject("expected 1 to 128 tasks")
    graph = {}
    owners = {}
    for t in m["tasks"]:
        keys(
            t,
            (
                "id",
                "goal",
                "depends_on",
                "claims",
                "timeout",
                "max_attempts",
                "cost_limit",
                "idempotent",
                "checks",
            ),
            (
                "inputs",
                "behavior",
                "profile",
                "model",
                "reviewer_profile",
                "reviewer_model",
            ),
        )
        runtime(m, t)
        runtime(m, t, reviewing=True)
        name = identifier(t["id"])
        if name in graph or type(t["idempotent"]) is not bool:
            reject("invalid task or duplicate id")
        if not isinstance(t["goal"], str) or not 0 < len(t["goal"].strip()) <= 8192:
            reject("invalid goal")
        integer(t["max_attempts"], 5)
        integer(t["timeout"], 86400)
        integer(t["cost_limit"], m["cost_limit"])
        if m["profile"] != "fake" and t["cost_limit"] < 2:
            reject("worker and reviewer require a positive reservation")
        if "behavior" in t:
            policy = t["behavior"]
            keys(policy, ("suite",), ("baseline",))
            suite = policy["suite"]
            validate_suite(suite)
            baseline = policy.get("baseline")
            if baseline is not None:
                result = evaluate(
                    suite,
                    baseline,
                    candidate_sha=m["source_revision"],
                    policy_sha=digest(policy),
                    baseline=baseline,
                )
                if result["status"] == "inconclusive":
                    reject("invalid reference trials")
            elif (
                suite.get("require_baseline")
                or "max_regression" in suite
                or any("max_regression" in c.get("semantic", {}) for c in suite["cases"])
            ):
                reject("missing reference trials")
        deps = t["depends_on"]
        if (
            not isinstance(deps, list)
            or not all(isinstance(d, str) for d in deps)
            or len(set(deps)) != len(deps)
        ):
            reject("invalid dependencies")
        graph[name] = tuple(identifier(d) for d in deps)
        paths(t["claims"], write=True)
        paths(t.get("inputs", []))
        if not t["claims"] or not isinstance(t["checks"], list) or not 1 <= len(t["checks"]) <= 128:
            reject("missing claims or checks")
        for path in t["claims"]:
            owners.setdefault(path, []).append(name)
        for check in t["checks"]:
            keys(check, ("path", "kind"), ("value",))
            if check["path"] not in t["claims"] or check["kind"] not in (
                "equals",
                "contains",
                "json",
                "python",
            ):
                reject("invalid acceptance check")
            if check["kind"] in ("equals", "contains"):
                v = check.get("value")
                if not isinstance(v, str) or not 0 < len(v) <= MAX_TEXT:
                    reject("expected nonempty check value")
            elif "value" in check:
                reject("unexpected check value")
        if set(t["claims"]) != {c["path"] for c in t["checks"]}:
            reject("every output needs acceptance checks")
    order = tuple(TopologicalSorter(graph).static_order())
    if set(order) != graph.keys():
        reject("missing dependency")
    ancestors = {}
    for name in order:
        ancestors[name] = set(graph[name]).union(*(ancestors[d] for d in graph[name]))
    for path in owners:
        parts = path.split("/")
        if any("/".join(parts[:n]) in owners for n in range(1, len(parts))):
            reject("a file cannot also be a directory")
    for names in owners.values():
        if any(
            a != b and a not in ancestors[b] and b not in ancestors[a] for a in names for b in names
        ):
            reject("shared output needs explicit dependency order")
    return order
