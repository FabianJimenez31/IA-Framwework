"""End-to-end checks over disposable repositories and real Git object storage."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from scripts.harness.autonomy import adapters, cli_profiles
from scripts.harness.autonomy.candidates import Candidates, Rejected
from scripts.harness.autonomy.ledger import Ledger
from scripts.harness.autonomy.runner import Runner


def task(name, *deps):
    path = name + ".txt"
    return {
        "id": name,
        "goal": name,
        "claims": [path],
        "depends_on": list(deps),
        "inputs": [d + ".txt" for d in deps],
        "timeout": 12,
        "max_attempts": 2,
        "idempotent": True,
        "cost_limit": 100,
        "checks": [{"path": path, "kind": "equals", "value": name + "\n"}],
    }


class TestRunner(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name) / "project"
        self.state = Path(home.name) / "state"
        spec = self.root / "specs" / "001-demo"
        spec.mkdir(parents=True)
        for path in ("spec.md", "plan.md", "tasks.md"):
            (spec / path).write_text(
                "Generate one text file per ticket and verify each result before assembly."
            )
        subprocess.run(
            ["git", "init", "--quiet", "--object-format=sha1", "-b", "main"],
            cwd=self.root,
            env={
                "PATH": os.environ["PATH"],
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
            },
            check=True,
        )
        self.git = Candidates(self.root).git
        self.git("add", "specs")
        self.git("commit", "-qm", "Base specification")
        self.source = self.git("rev-parse", "HEAD")
        self.manifest = {
            "id": "suite",
            "source_revision": self.source,
            "version": 1,
            "spec": "001-demo",
            "deadline": int(time.time()) + 120,
            "max_parallel": 2,
            "cost_limit": 2000,
            "profile": "fake",
            "tasks": [task("alpha")],
        }
        self.db = Ledger(self.state / "ledger.db")
        self.audit = patch.object(
            Candidates,
            "audit",
            side_effect=lambda base, sha, **kw: {
                "revision": sha,
                "status": "PASSED",
                "scope": {"review": False},
            },
        )
        self.audit.start()
        self.addCleanup(self.audit.stop)

    def runner(self):
        self.db.submit(self.manifest)
        return Runner(self.root, self.state, "suite")

    def test_five_tasks_parallel_review_and_one_branch(self):
        self.manifest["tasks"] += [
            task("beta"),
            task("both", "alpha", "beta"),
            task("notes", "alpha"),
            task("result", "both", "notes"),
        ]
        runner = self.runner()
        barrier = threading.Barrier(2, timeout=5)
        invoke = adapters.run

        def observe(*args, **kw):
            request = json.loads(kw["prompt"])
            if kw["readonly"]:
                self.assertNotIn("idempotency_key", request)
                self.assertEqual(request["candidate_sha"], request["evidence"]["candidate_sha"])
            elif request["task"] in ("alpha", "beta"):
                barrier.wait()
            return invoke(*args, **kw)

        with patch.object(adapters, "run", observe):
            status = runner.execute()
        self.assertEqual(status["status"], "SUCCEEDED")
        for t in status["tasks"]:
            self.assertNotIn("token", t)
            self.assertNotIn("idempotency_key", t)
            self.assertNotEqual(t["worker"], t["reviewer"])
            self.assertEqual(t["evidence"]["candidate_sha"], t["review"]["candidate_sha"])
        assembled = runner.assemble()
        sha = assembled["candidate_sha"]
        self.assertEqual(sha, self.git("rev-parse", assembled["branch"]))
        self.assertEqual(sha, runner.assemble()["candidate_sha"])
        self.assertEqual(self.source, self.git("rev-parse", "HEAD"))
        self.assertEqual("", self.git("status", "--porcelain"))
        for t in self.manifest["tasks"]:
            self.assertEqual(t["id"], self.git("show", sha + ":" + t["claims"][0]))

    def test_conflicting_branch_is_never_overwritten(self):
        runner = self.runner()
        runner.execute()
        branch = runner.assemble()["branch"]
        self.git("update-ref", branch, self.source)
        with self.assertRaises(Rejected):
            runner.assemble()
        self.assertEqual(self.git("rev-parse", branch), self.source)

    def test_restart_after_candidate_skips_worker_rechecks_revision(self):
        runner = self.runner()
        lease = runner.db.claim("suite", "worker")
        with (
            patch.object(runner.db, "verify", side_effect=SystemExit),
            self.assertRaises(SystemExit),
        ):
            runner.work(lease)
        saved = self.db.status("suite")["tasks"][0]["checkpoint"]
        self.assertEqual(saved["phase"], "candidate")
        self.db.clock = lambda: lease["expires"] + 1
        self.db.recover("suite")
        restarted = self.runner()
        with patch.object(restarted, "invoke", wraps=restarted.invoke) as calls:
            state = restarted.execute()
        self.assertEqual(state["status"], "SUCCEEDED")
        self.assertEqual(state["tasks"][0]["attempt"], 2)
        self.assertEqual(saved["candidate_sha"], state["tasks"][0]["evidence"]["candidate_sha"])
        self.assertEqual([call.kwargs["reviewing"] for call in calls.call_args_list], [True])

    def test_unapproved_review_blocks_output(self):
        runner = self.runner()
        worker = adapters.run

        def reject(*args, **kw):
            return {"text": "maybe"} if kw["readonly"] else worker(*args, **kw)

        with patch.object(adapters, "run", reject):
            self.assertEqual(runner.execute()["status"], "BLOCKED")
        with self.assertRaises(Rejected):
            runner.assemble()

    def test_unexpected_output_fails_before_audit(self):
        runner = self.runner()
        worker = adapters.run

        def extra(*args, **kw):
            (kw["cwd"] / "surprise").write_text("extra")
            return worker(*args, **kw)

        with patch.object(adapters, "run", extra):
            result = runner.execute()
        self.assertEqual(result["tasks"][0]["reason"], "unexpected_output")
        self.assertEqual(result["status"], "FAILED")
        runner.repo.audit.assert_not_called()

    def test_deadline_blocks_dispatch(self):
        self.manifest["deadline"] = int(time.time()) - 1
        with patch.object(adapters, "run") as execute:
            self.assertEqual(self.runner().execute()["status"], "BLOCKED")
        execute.assert_not_called()

    def test_cancel_in_flight(self):
        runner = self.runner()

        def cancel(*args, **kw):
            self.db.cancel("suite")
            self.assertTrue(kw["cancelled"]())
            raise RuntimeError("cancelled")

        with patch.object(adapters, "run", cancel):
            self.assertEqual(runner.execute()["status"], "CANCELLED")

    def test_acceptance_retry_bound(self):
        self.manifest["tasks"][0]["checks"][0]["value"] = "unexpected"
        runner = self.runner()
        result = runner.execute()
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["tasks"][0]["attempt"], 2)
        self.assertEqual(result["tasks"][0]["reason"], "acceptance")

    def test_mixed_cli_profiles_and_review_evidence(self):
        self.manifest.update(profile="claude", model="sonnet")
        self.manifest["tasks"][0].update(
            reviewer_profile="opencode", reviewer_model="openrouter/example"
        )
        self.manifest["tasks"].append(
            dict(
                task("beta", "alpha"),
                profile="opencode",
                model="openai/example",
                reviewer_profile="claude",
                reviewer_model="opus",
            )
        )
        runner = self.runner()
        calls = []

        def provider(profile, **kw):
            request = json.loads(kw["prompt"])
            calls.append((profile, kw["model"], request["role"], request["task"]))
            if request["task"] == "beta":
                self.assertEqual(request["files"]["alpha.txt"], "alpha\n")
            if kw["readonly"]:
                self.assertIn("candidate_sha", request)
                return {"text": "APPROVE", "usage": {"input_tokens": 2}}
            self.assertIn("JSON object", request["instruction"])
            return {
                "text": json.dumps({"files": {request["claims"][0]: request["task"] + "\n"}}),
                "usage": {"output_tokens": 3},
            }

        with patch.object(adapters, "run", side_effect=provider):
            result = runner.execute()
        self.assertEqual(result["status"], "SUCCEEDED")
        self.assertEqual(
            calls,
            [
                ("claude", "sonnet", "worker", "alpha"),
                ("opencode", "openrouter/example", "reviewer", "alpha"),
                ("opencode", "openai/example", "worker", "beta"),
                ("claude", "opus", "reviewer", "beta"),
            ],
        )
        tasks = {t["id"]: t for t in result["tasks"]}
        self.assertEqual(tasks["alpha"]["evidence"]["profile"], "claude")
        self.assertEqual(tasks["alpha"]["evidence"]["model"], "sonnet")
        self.assertEqual(tasks["beta"]["review"]["profile"], "claude")
        self.assertEqual(tasks["beta"]["review"]["model"], "opus")
        self.assertEqual(tasks["beta"]["review"]["usage"], {"input_tokens": 2})
        self.assertEqual(self.git("show", runner.assemble()["candidate_sha"] + ":beta.txt"), "beta")

    def test_native_login_failure_is_terminal_and_bounded(self):
        self.manifest.update(profile="claude", model="sonnet")
        runner = self.runner()
        with patch.object(
            adapters, "run", side_effect=cli_profiles.NativeLoginRequired("private")
        ) as provider:
            result = runner.execute()
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["tasks"][0]["reason"], "native_login_required")
        self.assertEqual(provider.call_count, 1)
        self.assertNotIn("private", json.dumps(result))
        runner.repo.audit.assert_not_called()

    def test_native_review_login_failure_is_inconclusive(self):
        self.manifest.update(profile="claude", model="sonnet")
        self.manifest["tasks"][0].update(
            reviewer_profile="opencode", reviewer_model="openrouter/example"
        )
        runner = self.runner()

        def provider(profile, **kw):
            if kw["readonly"]:
                raise cli_profiles.NativeLoginRequired("private")
            return {"text": json.dumps({"files": {"alpha.txt": "alpha\n"}})}

        with patch.object(adapters, "run", side_effect=provider):
            result = runner.execute()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["tasks"][0]["review"]["reason"], "native_login_required")
        self.assertNotIn("private", json.dumps(result))

    def test_headless_wrong_outputs_fail_before_audit(self):
        self.manifest.update(profile="claude", model="sonnet")
        runner = self.runner()
        with patch.object(
            adapters,
            "run",
            return_value={"text": '{"files":{"../escape":"unexpected"}}'},
        ):
            result = runner.execute()
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["tasks"][0]["reason"], "wrong_outputs")
        runner.repo.audit.assert_not_called()

    def test_bridge(self):
        self.manifest["profile"] = "bridge"
        runner = self.runner()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(runner.execute)
            try:
                for role in ("worker", "reviewer"):
                    folder = self.state / "inbox" / role
                    stop = time.monotonic() + 5
                    while True:
                        path = next(folder.glob("*.request.json"), None)
                        if path:
                            break
                        self.assertLess(time.monotonic(), stop)
                        time.sleep(0.01)
                    request = json.loads(path.read_text())
                    self.assertEqual(request["role"], role)
                    reply = {"request_id": request["request_id"]}
                    if role == "worker":
                        reply.update(files={"alpha.txt": "alpha\n"})
                    else:
                        reply.update(candidate_sha=request["candidate_sha"], decision="APPROVE")
                    temporary = folder / "pending"
                    temporary.write_text(json.dumps(reply))
                    temporary.rename(folder / (request["request_id"] + ".reply.json"))
                self.assertEqual(future.result(timeout=5)["status"], "SUCCEEDED")
            finally:
                self.db.cancel("suite")
        self.assertFalse(list(self.state.rglob("*.json")))

    @unittest.skipUnless(shutil.which("gitleaks"), "real preflight needs gitleaks")
    def test_real_preflight(self):
        self.audit.stop()
        runner = self.runner()
        state = runner.execute()
        self.assertEqual(state["status"], "SUCCEEDED", state)
        artifact = runner.assemble()
        self.assertEqual(artifact["candidate_sha"], artifact["security"]["revision"])
