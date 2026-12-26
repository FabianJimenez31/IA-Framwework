"""Exercise recovery and fencing against real on-disk SQLite transactions."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from scripts.harness.autonomy.ledger import Ledger, StaleLease


def task(name, *deps, **options):
    return dict(
        {
            "id": name,
            "depends_on": list(deps),
            "claims": [name],
            "cost_limit": 10,
            "timeout": 10,
            "max_attempts": 2,
            "idempotent": True,
        },
        **options,
    )


class TestLedger(TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.path = Path(home.name) / "ledger.db"
        self.now = 10
        self.db = self.restart()
        self.receipt = {"candidate_sha": "a" * 40}
        self.plan = {
            "id": "r",
            "source_revision": "b" * 40,
            "max_parallel": 2,
            "cost_limit": 100,
            "deadline": 200,
            "tasks": [task("a")],
        }

    def restart(self):
        return Ledger(self.path, clock=lambda: self.now)

    def claim(self, name="worker"):
        return self.db.claim("r", name)

    def state(self):
        return self.db.status("r")

    def test_identity_and_immutable_manifest(self):
        self.db.submit(self.plan)
        self.db.submit(deepcopy(self.plan))
        self.assertEqual(self.db.manifest("r"), self.plan)
        with self.assertRaises(ValueError):
            self.db.submit(dict(self.plan, deadline=300))
        with self.assertRaises(ValueError):
            self.db.status("missing")

    def test_dag_claims_and_parallelism(self):
        self.plan["tasks"] = [
            task("first", claims=["src/lib"]),
            task("child", claims=["src/lib/x.py"]),
            task("other", claims=["src/library"]),
            task("b"),
            task("joined", "first", "other", "child", "b"),
        ]
        self.db.submit(self.plan)
        with ThreadPoolExecutor(max_workers=6) as pool:
            leases = list(filter(None, pool.map(self.claim, map(str, range(6)))))
        self.assertEqual({x["task"]["id"] for x in leases}, {"first", "other"})
        for lease in leases:
            self.db.verify(lease["token"], self.receipt, cost=4)
            self.db.review(lease["token"], "reviewer", True, self.receipt)
        for expected in ["child", "b", "joined"]:
            lease = self.claim()
            self.assertEqual(lease["task"]["id"], expected)
            self.db.verify(lease["token"], self.receipt, cost=1)
            self.db.review(lease["token"], "reviewer", True, self.receipt)
        self.assertEqual(self.restart().status("r")["status"], "SUCCEEDED")
        self.assertEqual(self.state()["spent"], 11)
        self.assertIsNone(self.claim())

    def test_persistent_review_fenced_by_revision_and_identity(self):
        self.db.submit(self.plan)
        token = self.claim()["token"]
        with self.assertRaises(ValueError):
            self.db.verify(token, {})
        self.db.verify(token, self.receipt, cost=2)
        self.now += 50
        self.db = self.restart()
        state = self.state()
        self.assertEqual(state["status"], "REVIEW_REQUIRED")
        self.assertEqual(state["tasks"][0]["token"], token)
        self.assertEqual(state["tasks"][0]["evidence"], self.receipt)
        self.assertIsNone(self.claim())
        with self.assertRaises(ValueError):
            self.db.review(token, "worker", True, self.receipt)
        with self.assertRaises(ValueError):
            self.db.review(token, "reviewer", True, {"candidate_sha": "b" * 40})
        self.db.review(token, "reviewer", True, self.receipt)
        with self.assertRaises(StaleLease):
            self.db.review(token, "reviewer", True, self.receipt)
        self.assertEqual(self.state()["tasks"][0]["reviewer"], "reviewer")

    def test_rejected_review_blocks_descendants(self):
        self.plan["tasks"].append(task("child", "a"))
        self.db.submit(self.plan)
        token = self.claim()["token"]
        self.db.verify(token, self.receipt)
        self.db.review(token, "rev", False, self.receipt)
        self.assertIsNone(self.claim())
        self.assertEqual(self.state()["tasks"][1]["status"], "BLOCKED")
        self.assertEqual(self.state()["status"], "BLOCKED")

    def test_recover_lost_worker(self):
        self.db.submit(self.plan)
        old = self.claim()
        self.db.checkpoint(old["token"], {"cursor": 3})
        self.assertTrue(self.db.active(old["token"]))
        self.now += 10
        self.db = self.restart()
        self.db.recover("r")
        new = self.claim()
        self.assertEqual(new["checkpoint"], {"cursor": 3})
        self.assertEqual(new["idempotency_key"], old["idempotency_key"])
        self.assertNotEqual(new["token"], old["token"])
        self.assertFalse(self.db.active(old["token"]))
        with self.assertRaises(StaleLease):
            self.db.verify(old["token"], self.receipt)
        self.now += 10
        self.assertIsNone(self.claim())
        self.assertEqual(self.state()["status"], "FAILED")
        self.assertEqual(self.state()["spent"], 20)
        self.assertTrue(self.db.events("r"))

    def test_ambiguous_side_effect(self):
        self.plan["tasks"][0]["idempotent"] = False
        self.db.submit(self.plan)
        self.claim()
        self.now += 11
        self.assertIsNone(self.claim())
        self.assertEqual(self.state()["status"], "BLOCKED")

    def test_pause_resume_and_cancel(self):
        self.db.submit(self.plan)
        self.db.pause("r")
        self.assertIsNone(self.claim())
        self.assertEqual(self.state()["status"], "PAUSED")
        self.db.resume("r")
        token = self.claim()["token"]
        self.db.cancel("r")
        self.assertEqual(self.state()["status"], "CANCELLED")
        self.assertFalse(self.db.active(token))
        with self.assertRaises(StaleLease):
            self.db.checkpoint(token, {"cursor": 4})
        self.db.resume("r")
        self.assertIsNone(self.claim())
        self.assertEqual(self.state()["spent"], 10)

    def test_deadline(self):
        self.plan["deadline"] = 12
        self.db.submit(self.plan)
        lease = self.claim()
        self.assertEqual(lease["expires"], 12)
        self.now = 12
        with self.assertRaises(StaleLease):
            self.db.verify(lease["token"], self.receipt)
        self.assertEqual(self.state()["status"], "BLOCKED")

    def test_cost_reservation_and_retry(self):
        self.plan.update(cost_limit=15, tasks=[task("a"), task("b")])
        self.db.submit(self.plan)
        token = self.claim()["token"]
        self.assertEqual(self.state()["reserved"], 10)
        self.assertIsNone(self.claim())
        with self.assertRaises(ValueError):
            self.db.fail(token, "bad", cost=-1)
        self.db.fail(token, "offline", cost=3, retryable=True)
        retry = self.claim()
        self.assertEqual(retry["attempt"], 2)
        self.db.fail(retry["token"], "error", cost=8, retryable=True)
        self.assertIsNone(self.claim())
        self.assertEqual(self.state()["tasks"][1]["status"], "BLOCKED")

    def test_overrun_stops_run(self):
        self.plan["tasks"].append(task("b"))
        self.db.submit(self.plan)
        first = self.claim()
        second = self.claim()
        self.db.verify(first["token"], self.receipt, cost=11)
        self.assertFalse(self.db.active(second["token"]))
        self.assertEqual(self.state()["status"], "BLOCKED")

    def test_cross_run_conflicts(self):
        self.db.submit(self.plan)
        self.db.submit(dict(self.plan, id="another"))
        self.claim()
        self.assertIsNone(self.db.claim("another", "agent"))
        self.now += 10
        self.assertTrue(self.db.claim("another", "agent"))

    def test_process_death_preserves_completed_tasks_and_checkpoint(self):
        import os
        import signal
        import subprocess
        import sys

        self.plan["tasks"].append(task("b", "a"))
        self.db.submit(self.plan)
        first = self.claim()["token"]
        self.db.verify(first, self.receipt, cost=1)
        self.db.review(first, "independent", True, self.receipt)
        # End a real coordinator process before teardown or final settlement.
        child = """
import os, signal, sys
from scripts.harness.autonomy.ledger import Ledger
db = Ledger(sys.argv[1], clock=lambda: 10)
work = db.claim("r", "lost")
db.checkpoint(work["token"], {"offset": 7})
os.kill(os.getpid(), signal.SIGKILL)
"""
        result = subprocess.run(
            [sys.executable, "-c", child, str(self.path)],
            cwd=Path(__file__).resolve().parents[2],
            timeout=10,
        )
        self.assertEqual(result.returncode, -signal.SIGKILL)
        self.now = 21
        self.db = self.restart()
        lease = self.claim()
        self.assertEqual(lease["task"]["id"], "b")
        self.assertEqual(lease["attempt"], 2)
        self.assertEqual(lease["checkpoint"], {"offset": 7})
        self.assertEqual(self.state()["tasks"][0]["attempt"], 1)
        self.assertEqual(os.stat(self.path).st_mode & 0o077, 0)

    def test_stale_completion_alone_recovers_lease(self):
        self.db.submit(self.plan)
        first = self.claim()
        self.now += 11
        with self.assertRaises(StaleLease):
            self.db.fail(first["token"], "late")
        self.assertEqual(self.db.events("r")[-1]["status"], "READY")
        self.assertEqual(self.claim()["attempt"], 2)

    def test_reject_wrong_stage_and_empty_identity(self):
        self.db.submit(self.plan)
        with self.assertRaises(ValueError):
            self.claim(" ")
        token = self.claim()["token"]
        with self.assertRaises(ValueError):
            self.db.checkpoint(token, [])
        with self.assertRaises(StaleLease):
            self.db.review(token, "other", True, self.receipt)
        self.db.verify(token, self.receipt)
        with self.assertRaises(ValueError):
            self.db.review(token, "other", "no", self.receipt)
        self.db.cancel("r")
        self.assertFalse(self.db.active(token))
        self.assertEqual(self.state()["reserved"], 0)
        self.assertEqual(self.state()["spent"], 10)

    def test_cost_overrun_on_worker_failure(self):
        self.db.submit(self.plan)
        self.db.fail(self.claim()["token"], "error", cost=11)
        self.assertEqual(self.state()["status"], "BLOCKED")
        self.assertEqual(self.state()["spent"], 11)

    def test_lost_review_is_not_dispatched_twice(self):
        self.db.submit(self.plan)
        lease = self.claim()
        self.db.verify(lease["token"], self.receipt)
        self.assertTrue(self.db.begin_review(lease["token"]))
        self.assertFalse(self.restart().begin_review(lease["token"]))
        self.assertEqual(self.state()["status"], "BLOCKED")
