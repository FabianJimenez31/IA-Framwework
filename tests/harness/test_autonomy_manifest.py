"""Public command surface, operator approval, invalid graphs and file boundaries."""

import io
import json
import os
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts.harness.autonomy import __main__ as cli
from scripts.harness.autonomy.candidates import Candidates, Rejected, accepts, collect
from scripts.harness.autonomy.manifest import read_json, validate


def step(name, *dependencies):
    path = name + ".txt"
    return {
        "id": name,
        "goal": name,
        "depends_on": list(dependencies),
        "claims": [path],
        "timeout": 10,
        "max_attempts": 1,
        "cost_limit": 10,
        "idempotent": True,
        "checks": [{"kind": "contains", "path": path, "value": name}],
    }


def plan(*tasks):
    return {
        "version": 1,
        "id": "pilot",
        "profile": "fake",
        "source_revision": "a" * 40,
        "spec": "001-sample",
        "deadline": int(time.time()) + 100,
        "max_parallel": 2,
        "cost_limit": 100,
        "tasks": list(tasks) or [step("job")],
    }


class TestPolicy(unittest.TestCase):
    def test_invalid_graphs(self):
        for graph in (
            plan(step("a", "a")),
            plan(step("a", "b")),
            plan(step("a"), step("a")),
            plan(step("a", "b"), step("b", "a")),
            plan(step("a"), dict(step("a"), id="b")),
        ):
            with self.assertRaises(ValueError):
                validate(graph)
        self.assertEqual(validate(plan(step("a", "b"), step("b"))), ("b", "a"))

    def test_invalid_input(self):
        for key, value in [
            ("deadline", True),
            ("profile", "shell"),
            ("tasks", []),
            ("version", 2),
            ("spec", "../outside"),
            ("id", ".."),
            ("max_parallel", 0),
            ("cost_limit", 1),
            ("source_revision", "main"),
            ("shell", "cmd"),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate({**plan(), key: value})
        for key, value in [
            ("idempotent", 1),
            ("goal", " "),
            ("depends_on", [3]),
            ("checks", []),
            ("inputs", [".env"]),
            ("claims", ["src/../dest"]),
            ("inputs", ["a.pem"]),
            ("claims", ["scripts/harness/ci_lanes.py"]),
            ("inputs", [None]),
            ("checks", [{"kind": "json", "path": "job.txt", "value": "unchecked"}]),
            ("checks", [{"kind": "equals", "path": "job.txt", "value": ""}]),
            ("checks", [{"kind": "custom", "path": "job.txt"}]),
            ("claims", ["job.txt", "other"]),
            ("behavior", {"suite": {}}),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate(plan({**step("job"), key: value}))
        with self.assertRaises(ValueError):
            validate(
                plan(
                    step("x"),
                    dict(
                        step("y"),
                        claims=["x.txt/sub"],
                        checks=[{"kind": "python", "path": "x.txt/sub"}],
                    ),
                )
            )

    def test_runtime_matrix_is_reviewed_and_fixtures_never_mix(self):
        from scripts.harness.autonomy.manifest import runtime

        m = dict(plan(), profile="claude", model="sonnet")
        t = m["tasks"][0]
        t.update(reviewer_profile="opencode", reviewer_model="openrouter/example")
        self.assertEqual(validate(m), ("job",))
        self.assertEqual(runtime(m, t), ("claude", "sonnet"))
        self.assertEqual(runtime(m, t, True), ("opencode", "openrouter/example"))
        for bad in (
            dict(m, model=None),
            dict(m, profile="fake", model=None),
            dict(m, tasks=[dict(t, reviewer_model="unknown/example")]),
            dict(m, tasks=[dict(t, reviewer_profile="fake", reviewer_model=None)]),
            dict(m, tasks=[dict(t, profile="codex", model="sonnet")]),
            dict(m, tasks=[dict(t, profile="opencode", model=None)]),
        ):
            with self.assertRaises(ValueError):
                validate(bad)
        t.update(
            profile="opencode",
            model="openai/example",
            reviewer_profile="claude",
            reviewer_model="opus",
        )
        self.assertEqual(validate(m), ("job",))
        self.assertEqual(runtime(m, t), ("opencode", "openai/example"))
        self.assertEqual(runtime(m, t, True), ("claude", "opus"))

    def test_json_and_syntax(self):
        self.assertTrue(accepts({"kind": "json"}, '{"id":"a"}'))
        self.assertFalse(accepts({"kind": "json"}, '{"id":1,"id":2}'))
        self.assertFalse(accepts({"kind": "json"}, "NaN"))
        self.assertTrue(accepts({"kind": "python"}, "raise SystemExit(42)"))
        self.assertFalse(accepts({"kind": "python"}, "return 1"))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / "a"
            data.write_text('{"x":1,"x":2}')
            with self.assertRaises(ValueError):
                read_json(data)
            for value in ("a\0b", "a\n" * 1001):
                data.write_text(value)
                with self.assertRaises(Rejected):
                    collect(root, {}, ["a"])
            with self.assertRaises(Rejected):
                collect(root, {"a": "expected"}, [])
            (root / "b").symlink_to(data)
            with self.assertRaises(Rejected):
                collect(root, {}, ["a", "b"])


class TestCommands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        parent = Path(tmp.name).resolve()
        self.root = parent / "repo"
        self.manifest = parent / "plan.json"
        spec = self.root / "specs/001-sample"
        spec.mkdir(parents=True)
        for name in ("spec", "plan", "tasks"):
            (spec / (name + ".md")).write_text(
                "Write a text file matching the task name in this synthetic example."
            )
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.root, check=True)
        git = Candidates(self.root).git
        git("add", "specs")
        git("commit", "-qm", "fixture")
        self.data = dict(plan(), source_revision=git("rev-parse", "HEAD"))
        self.manifest.write_text(json.dumps(self.data))
        for mock in [
            patch.object(cli.Path, "cwd", return_value=self.root),
            patch.dict(os.environ, {"IA_STATE_HOME": str(parent / "runs")}),
            patch.object(Candidates, "audit", return_value={"status": "PASSED"}),
        ]:
            mock.start()
            self.addCleanup(mock.stop)

    def invoke(self, *args, code=0):
        stream = io.StringIO()
        with redirect_stdout(stream):
            result = cli.main(list(map(str, args)))
        self.assertEqual(result, code, stream.getvalue())
        return json.loads(stream.getvalue())

    def test_submission_and_scheduled_dispatch(self):
        pin = self.invoke("plan", self.manifest)["approval"]
        self.invoke("submit", self.manifest, "--approve", pin)
        self.invoke("pause", "pilot")
        self.assertEqual(self.invoke("dispatch", "pilot", code=1)["status"], "PAUSED")
        self.assertEqual(self.invoke("resume", "pilot")["status"], "SUCCEEDED")
        self.assertTrue(self.invoke("events", "pilot")["events"])
        result = self.invoke("assemble", "pilot")
        self.assertEqual(result["branch"], "refs/heads/codex/pilot")
        self.assertIn("pending", result["promotion"])
        with patch("scripts.harness.autonomy.runner.policy_digest", return_value="x"):
            self.assertEqual(self.invoke("dispatch", "pilot", code=2)["error"], "policy_changed")

    def test_changed_goal_and_cancellation(self):
        pin = self.invoke("plan", self.manifest)["approval"]
        self.data["tasks"][0]["goal"] = "changed"
        self.manifest.write_text(json.dumps(self.data))
        self.invoke("run", self.manifest, "--approve", pin, code=2)
        self.invoke("status", "pilot", code=2)
        pin = self.invoke("plan", self.manifest)["approval"]
        self.invoke("submit", self.manifest, "--approve", pin)
        self.invoke("cancel", "pilot")
        self.assertEqual(self.invoke("status", "pilot")["status"], "CANCELLED")
        with patch.dict(os.environ, {"IA_STATE_HOME": str(self.root / "inside")}):
            self.invoke("status", "pilot", code=2)

    def test_verified_behavior(self):
        row = {
            "id": "response",
            "outcome": "ok",
            "tools": [],
            "completed": True,
            "trial": 1,
        }
        policy = {
            "suite": {
                "version": "v1",
                "require_baseline": True,
                "cases": [{"id": "response", "outcome": "ok", "allowed_tools": []}],
            }
        }
        self.data["tasks"][0]["behavior"] = policy
        with self.assertRaises(ValueError):
            validate(self.data)
        policy["baseline"] = [row]
        for name, outcome, expected in [
            ("ok", "ok", "SUCCEEDED"),
            ("bad", "error", "FAILED"),
        ]:
            self.data["id"] = name
            self.manifest.write_text(json.dumps(self.data))
            pin = self.invoke("plan", self.manifest)["approval"]

            def observed(inbox, request, active, deadline):
                return {
                    "candidate_sha": request["candidate_sha"],
                    "policy_sha": pin,
                    "observations": [dict(row, outcome=outcome)],
                }

            with patch("scripts.harness.autonomy.runner.exchange", observed):
                result = self.invoke("run", self.manifest, "--approve", pin, code=int(name != "ok"))
            self.assertEqual(result["status"], expected)
