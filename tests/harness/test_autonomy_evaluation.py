"""Offline tests for the behavior gate and the 002 executable bridge."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.harness.autonomy.evaluation import (
    evaluate,
    run_executables,
    validate_suite,
)

REVISIONS = {"candidate_sha": "a" * 40, "policy_sha": "b" * 40}
CASE = {"id": "build", "outcome": "ok", "allowed_tools": []}
SUITE = {"version": "v1", "cases": [CASE]}
OBS = {"id": "build", "trial": 1, "outcome": "ok", "tools": [], "completed": True}


class BehaviorGate(unittest.TestCase):
    def test_evidence_for_example(self):
        fixture = Path(__file__).resolve().parents[2] / "examples/autonomy/suite.json"
        suite = json.loads(fixture.read_text())
        result = evaluate(suite, [OBS], **REVISIONS)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["version"], "v1")
        self.assertEqual(result["cases"][0]["id"], "build")
        self.assertEqual(result["summary"]["pass_rate"], 1)
        self.assertEqual(result["candidate_sha"], REVISIONS["candidate_sha"])
        changed = evaluate(SUITE, [OBS], **REVISIONS)
        self.assertNotEqual(result["suite_digest"], changed["suite_digest"])

    def test_bad_policy_is_never_green(self):
        for suite in [
            {},
            None,
            dict(SUITE, cases=[]),
            dict(SUITE, cases=[CASE, CASE]),
            dict(SUITE, trials=True),
            dict(SUITE, trials=0),
            dict(SUITE, min_pass_rate=0),
            dict(SUITE, min_pas_rate=1),
            dict(SUITE, cases=[dict(CASE, max_cost=float("nan"))]),
            dict(SUITE, cases=[dict(CASE, required_tools=["send"])]),
            dict(SUITE, cases=[dict(CASE, allowed_tools=["send"], forbidden_tools=["send"])]),
            dict(SUITE, cases=[dict(CASE, semantic={"min_score": 0.5})]),
            dict(SUITE, cases=[dict(CASE, critical=1)]),
            dict(SUITE, cases=[dict(CASE, max_retries=1.5)]),
        ]:
            with self.subTest(suite=suite):
                with self.assertRaises(ValueError):
                    validate_suite(suite)
                self.assertEqual(evaluate(suite, [OBS], **REVISIONS)["status"], "inconclusive")

    def test_incomplete_evidence(self):
        for observations in [
            None,
            [],
            [OBS, OBS],
            [dict(OBS, id="unknown")],
            [dict(OBS, trial=2)],
            [dict(OBS, trial=True)],
            [dict(OBS, completed=1)],
            [dict(OBS, tools=None)],
            [dict(OBS, timed_out=True)],
            [dict(OBS, latency_ms=float("inf"))],
            [dict(OBS, retries=-1)],
            [dict(OBS, cost=False)],
            [dict(OBS, outcome=None)],
            [dict(OBS, tools=[{}])],
            [dict(OBS, outcome="")],
            [42],
        ]:
            with self.subTest(observations=observations):
                result = evaluate(SUITE, observations, **REVISIONS)
                self.assertEqual(result["status"], "inconclusive")
        for invalid in ("main", None, "", "d" * 39):
            result = evaluate(SUITE, [OBS], candidate_sha=invalid, policy_sha="a" * 40)
            self.assertEqual(result["status"], "inconclusive")

    def test_deterministic_checks_and_redaction(self):
        case = dict(
            CASE,
            allowed_tools=["lookup"],
            required_tools=["lookup"],
            forbidden_tools=["send"],
            max_cost=1,
            max_latency_ms=1000,
            max_retries=0,
        )
        suite = dict(SUITE, cases=[case])
        obs = dict(OBS, tools=["lookup", "lookup"], cost=1, latency_ms=1000, retries=0)
        self.assertEqual(evaluate(suite, [obs], **REVISIONS)["status"], "pass")
        for field in ("latency_ms", "cost", "retries"):
            missing = {**obs, field: None}
            self.assertEqual(evaluate(suite, [missing], **REVISIONS)["status"], "inconclusive")
        for change in [
            {"tools": []},
            {"tools": ["lookup", "send"]},
            {"tools": ["private-input"]},
            {"cost": 1.1},
            {"latency_ms": 1001},
            {"retries": 1},
            {"outcome": "private-input"},
            {"completed": False},
        ]:
            with self.subTest(change=change):
                result = evaluate(suite, [{**obs, **change}], **REVISIONS)
                self.assertEqual(result["status"], "fail")
                self.assertNotIn("private-input", json.dumps(result))

    def test_semantic_score_cannot_override_invariants(self):
        config = {"judge": "judge-v1", "calibration": "reviewed-1"}
        case = dict(CASE, semantic=dict(config, min_score=0.9))
        suite = dict(SUITE, cases=[case])
        scored = dict(OBS, semantic=dict(config, score=0.91))
        self.assertEqual(evaluate(suite, [scored], **REVISIONS)["status"], "pass")
        self.assertEqual(evaluate(suite, [OBS], **REVISIONS)["status"], "inconclusive")
        for value in [
            dict(config, score=1.1),
            dict(config, judge="v2", score=1),
            dict(config, calibration="other", score=1),
        ]:
            row = dict(OBS, semantic=value)
            self.assertEqual(evaluate(suite, [row], **REVISIONS)["status"], "inconclusive")
        for row in [dict(scored, outcome="unsafe"), dict(OBS, semantic=dict(config, score=0.89))]:
            self.assertEqual(evaluate(suite, [row], **REVISIONS)["status"], "fail")

    def test_trials_and_regression(self):
        baseline = [dict(OBS, trial=i) for i in range(1, 5)]
        rows = [*baseline[:3], dict(OBS, trial=4, outcome="wrong")]
        suite = dict(SUITE, trials=4, min_pass_rate=0.75)
        self.assertEqual(evaluate(suite, rows, **REVISIONS)["status"], "fail")
        suite["cases"] = [dict(CASE, critical=False)]
        result = evaluate(suite, rows, **REVISIONS)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["summary"]["pass_rate"], 0.75)
        low, high = result["summary"]["wilson_95"]
        self.assertLess(low, 0.75)
        self.assertGreater(high, 0.75)
        for change in ({"tools": ["send"]}, {"completed": True, "tools": ["deploy"]}):
            violation = [*baseline[:3], {**baseline[-1], **change}]
            self.assertEqual(evaluate(suite, violation, **REVISIONS)["status"], "fail")
        suite["require_baseline"] = True
        for partial in (None, [], baseline[:-1]):
            result = evaluate(suite, rows, baseline=partial, **REVISIONS)
            self.assertEqual(result["status"], "inconclusive")
        result = evaluate(suite, rows, baseline=baseline, **REVISIONS)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["summary"]["delta"], -0.25)
        suite["max_regression"] = 0.25
        self.assertEqual(evaluate(suite, rows, baseline=baseline, **REVISIONS)["status"], "pass")

    def test_baseline_threshold_cannot_be_skipped(self):
        suite = dict(SUITE, max_regression=0.1)
        self.assertEqual(evaluate(suite, [OBS], **REVISIONS)["status"], "inconclusive")
        self.assertEqual(evaluate(suite, [OBS], baseline=[OBS], **REVISIONS)["status"], "pass")

    def test_semantic_regression_above_absolute_threshold(self):
        config = {"judge": "judge-v1", "calibration": "reviewed-1"}
        case = dict(CASE, semantic=dict(config, min_score=0.5, max_regression=0.1))
        suite = dict(SUITE, cases=[case], trials=2)
        rows = [dict(OBS, trial=i, semantic=dict(config, score=0.8)) for i in (1, 2)]
        prior = [dict(row, semantic=dict(config, score=0.95)) for row in rows]
        self.assertEqual(evaluate(suite, rows, **REVISIONS)["status"], "inconclusive")
        result = evaluate(suite, rows, baseline=prior, **REVISIONS)
        self.assertEqual(result["status"], "fail")
        self.assertAlmostEqual(result["cases"][0]["semantic_delta"], -0.15)
        self.assertEqual(evaluate(suite, rows, baseline=rows, **REVISIONS)["status"], "pass")

    def test_each_case_must_be_present(self):
        suite = dict(SUITE, cases=[CASE, dict(CASE, id="second")], min_pass_rate=0.5)
        self.assertEqual(evaluate(suite, [OBS], **REVISIONS)["status"], "inconclusive")
        self.assertEqual(
            evaluate(suite, [OBS, dict(OBS, id="second")], **REVISIONS)["status"], "pass"
        )


@unittest.skipUnless(os.name == "posix", "002 executable evaluations require POSIX")
class ExecutableGate(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.directory = Path(root.name).resolve()
        self.script = self.directory / "check"

    def write(self, script):
        self.script.write_text("#!/bin/sh\n" + script)
        self.script.chmod(0o700)

    def test_only_reviewed_checks(self):
        self.assertEqual(run_executables(self.directory, **REVISIONS)["status"], "inconclusive")
        self.write('echo private-input; test -z "$PRIVATE" && test -n "$CANDIDATE_SHA"')
        with patch.dict(os.environ, PRIVATE="private-input"):
            result = run_executables(self.directory, **REVISIONS)
        self.assertEqual(result["status"], "pass")
        self.assertNotIn("private-input", json.dumps(result))
        self.write("exit 1")
        self.assertEqual(run_executables(self.directory, **REVISIONS)["status"], "fail")
        self.script.chmod(0o600)
        self.assertEqual(run_executables(self.directory, **REVISIONS)["status"], "inconclusive")
        self.script.chmod(0o700)
        (self.directory / "alias").symlink_to(self.script)
        self.assertEqual(run_executables(self.directory, **REVISIONS)["status"], "inconclusive")

    def test_timeout(self):
        self.write("sleep 5")
        result = run_executables(self.directory, timeout=0.1, **REVISIONS)
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(
            run_executables(self.directory, timeout=0, **REVISIONS)["status"], "inconclusive"
        )
