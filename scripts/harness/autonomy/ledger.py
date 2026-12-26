"""Single-host ledger for prevalidated manifests, isolated by trusted operator.

Only the coordinator opens this database. Workers receive opaque idempotency keys,
never database handles. Inputs for checkpoints, evidence and reasons must be
redacted by the trusted caller. All times are UTC epoch seconds, costs are
nonnegative integer micros. A missing cost consumes the reserved amount.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

TERMINAL = frozenset({"FAILED", "SUCCEEDED", "CANCELLED", "BLOCKED"})


class StaleLease(ValueError):
    """This attempt is expired, superseded, cancelled or in the wrong stage."""


def _json(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _conflicts(proposed, held):
    return any(
        left == right or left.startswith(right + "/") or right.startswith(left + "/")
        for left in proposed
        for right in held
    )


def _new_task(task):
    return {
        "id": task["id"],
        "status": "QUEUED",
        "attempt": 0,
        "worker": None,
        "token": None,
        "expires": None,
        "checkpoint": None,
        "evidence": None,
        "reviewer": None,
        "review": None,
        "reason": None,
        "idempotency_key": uuid.uuid4().hex,
    }


class _Run:
    """Mutable view within one BEGIN IMMEDIATE transaction."""

    def __init__(self, manifest, state, now):
        self.manifest, self.state, self.now = manifest, state, now
        self.specs = {t["id"]: t for t in manifest["tasks"]}
        self.tasks = {t["id"]: t for t in state["tasks"]}
        self.log = []

    def event(self, task, stage, **details):
        entry = {"at": self.now, "run_id": self.state["id"], "status": stage}
        if task:
            entry.update(task_id=task["id"], attempt=task["attempt"])
        self.log.append({**entry, **details})

    def move(self, task, stage, reason=None, **details):
        task.update(status=stage, reason=reason)
        if stage in TERMINAL or stage == "QUEUED":
            task.update(token=None, expires=None)
        self.event(task, stage, reason=reason, **details)

    def settle(self, task, cost):
        cap = self.specs[task["id"]]["cost_limit"]
        if cost is not None and (type(cost) is not int or cost < 0):
            raise ValueError("invalid cost")
        self.state["reserved"] -= cap
        self.state["spent"] += cap if cost is None else cost
        self.event(task, "SETTLED", cost=cost, reservation=cap)
        return cost is not None and cost > cap

    def stop(self, status, reason):
        for task in self.tasks.values():
            if task["status"] in TERMINAL:
                continue
            if task["status"] == "RUNNING":
                self.settle(task, None)
            self.move(task, status, reason)

    def fail(self, task, reason, retryable, cost):
        spec = self.specs[task["id"]]
        if self.settle(task, cost):
            self.move(task, "BLOCKED", "cost_overrun")
            self.stop("BLOCKED", "cost_overrun")
        elif not spec["idempotent"]:
            self.move(task, "BLOCKED", "reconciliation_required", cause=reason)
        elif retryable and task["attempt"] < spec["max_attempts"]:
            self.move(task, "QUEUED", reason)
        else:
            self.move(task, "FAILED", reason)

    def recover(self):
        if self.state["status"] in TERMINAL:
            return
        if self.now >= self.manifest["deadline"]:
            self.stop("BLOCKED", "deadline")
        for task in self.tasks.values():
            if task["status"] == "RUNNING" and self.now >= task["expires"]:
                self.fail(task, "lease_expired", True, None)
        self.refresh()

    def refresh(self):
        # A blocked ancestor can occur later in the manifest than its child.
        changed = True
        while changed:
            changed = False
            for name, task in self.tasks.items():
                if task["status"] not in ("READY", "QUEUED"):
                    continue
                spec = self.specs[name]
                deps = {self.tasks[x]["status"] for x in spec["depends_on"]}
                if deps & {"BLOCKED", "FAILED", "CANCELLED"}:
                    self.move(task, "BLOCKED", "dependency")
                    changed = True
                elif self.state["spent"] + spec["cost_limit"] > self.manifest["cost_limit"]:
                    self.move(task, "BLOCKED", "budget")
                    changed = True
                elif task["status"] == "QUEUED" and deps <= {"SUCCEEDED"}:
                    self.move(task, "READY")

        stages = {t["status"] for t in self.tasks.values()}
        if stages <= TERMINAL:
            status = next(s for s in ("CANCELLED", "FAILED", "BLOCKED", "SUCCEEDED") if s in stages)
        elif self.state["status"] == "PAUSED":
            return
        elif "REVIEW_REQUIRED" in stages and "RUNNING" not in stages:
            status = "REVIEW_REQUIRED"
        else:
            status = "RUNNING"
        if status != self.state["status"]:
            self.state["status"] = status
            self.event(None, status)

    def claim(self, worker, held):
        if self.state["status"] == "PAUSED":
            return None
        running = sum(t["status"] == "RUNNING" for t in self.tasks.values())
        if running >= self.manifest["max_parallel"]:
            return None
        for name, task in self.tasks.items():
            spec = self.specs[name]
            if task["status"] != "READY" or _conflicts(spec["claims"], held):
                continue
            if (
                self.state["spent"] + self.state["reserved"] + spec["cost_limit"]
                > self.manifest["cost_limit"]
            ):
                continue
            self.state["reserved"] += spec["cost_limit"]
            task.update(
                token=uuid.uuid4().hex,
                attempt=task["attempt"] + 1,
                worker=worker,
                expires=min(self.now + spec["timeout"], self.manifest["deadline"]),
            )
            self.event(task, "LEASED", worker=worker, expires=task["expires"])
            self.move(task, "RUNNING")
            keys = ("token", "attempt", "expires", "checkpoint", "idempotency_key")
            return {"task": spec, **{k: task[k] for k in keys}}
        return None


class Ledger:
    """Use one private directory per trusted scope. Leases span all runs in it."""

    def __init__(self, path, *, clock=time.time):
        self.path, self.clock = Path(path), clock
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs(
                    id TEXT PRIMARY KEY, manifest TEXT NOT NULL, state TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS leases(
                    token TEXT PRIMARY KEY, run_id TEXT NOT NULL, expires REAL NOT NULL,
                    claims TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS by_run ON leases(run_id);
                CREATE TABLE IF NOT EXISTS events(
                    seq INTEGER PRIMARY KEY, run_id TEXT NOT NULL, data TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS ordered_events ON events(run_id, seq);
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.execute("PRAGMA synchronous=FULL")
        return db

    @contextmanager
    def _write(self):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _save(db, run):
        if not run.log:
            return
        rid = run.state["id"]
        db.execute("UPDATE runs SET state=? WHERE id=?", (_json(run.state), rid))
        db.execute("DELETE FROM leases WHERE run_id=?", (rid,))
        db.executemany(
            "INSERT INTO leases VALUES(?,?,?,?)",
            (
                (t["token"], rid, t["expires"], _json(run.specs[t["id"]]["claims"]))
                for t in run.tasks.values()
                if t["token"]
            ),
        )
        db.executemany(
            "INSERT INTO events(run_id,data) VALUES(?,?)", ((rid, _json(e)) for e in run.log)
        )

    @contextmanager
    def _run(self, run_id=None, *, token=None, expected=None):
        with self._write() as db:
            if expected:
                row = db.execute("SELECT run_id FROM leases WHERE token=?", (token,)).fetchone()
                if not row:
                    raise StaleLease("unknown attempt")
                run_id = row[0]
            row = db.execute("SELECT manifest,state FROM runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                raise ValueError("unknown run")
            run = _Run(json.loads(row[0]), json.loads(row[1]), self.clock())
            run.recover()
            task = None
            if expected:
                task = next((t for t in run.tasks.values() if t["token"] == token), None)
                if not task or task["status"] != expected:
                    self._save(db, run)
                    db.commit()
                    raise StaleLease("lease no longer valid for this operation")
            yield db, run, task
            run.refresh()
            self._save(db, run)

    def submit(self, manifest, *, policy_sha=None):
        """Call only after manifest validation. Replays require identical inputs."""
        rid, encoded = manifest["id"], _json(manifest)
        with self._write() as db:
            found = db.execute("SELECT manifest,state FROM runs WHERE id=?", (rid,)).fetchone()
            if found:
                if found[0] != encoded or json.loads(found[1]).get("policy_sha") != policy_sha:
                    raise ValueError("run id already bound to another manifest")
                return
            state = {
                "id": rid,
                "policy_sha": policy_sha,
                "status": "QUEUED",
                "spent": 0,
                "reserved": 0,
                "tasks": [_new_task(t) for t in manifest["tasks"]],
            }
            run = _Run(manifest, state, self.clock())
            db.execute("INSERT INTO runs VALUES(?,?,?)", (rid, encoded, _json(state)))
            run.event(None, "SUBMITTED", source_revision=manifest["source_revision"])
            run.recover()
            self._save(db, run)

    def manifest(self, run_id):
        with self._run(run_id) as (_, run, _):
            return run.manifest

    def status(self, run_id):
        with self._run(run_id) as (_, run, _):
            return run.state

    def events(self, run_id):
        with closing(self._connect()) as db:
            return [
                json.loads(data)
                for (data,) in db.execute(
                    "SELECT data FROM events WHERE run_id=? ORDER BY seq", (run_id,)
                )
            ]

    def claim(self, run_id, worker):
        if not isinstance(worker, str) or not worker.strip():
            raise ValueError("worker identity required")
        with self._run(run_id) as (db, run, _):
            held = {
                c
                for (claims,) in db.execute("SELECT claims FROM leases WHERE expires>?", (run.now,))
                for c in json.loads(claims)
            }
            return run.claim(worker, held)

    def recover(self, run_id):
        return self.status(run_id)

    def active(self, token):
        with closing(self._connect()) as db:
            result = db.execute("SELECT expires FROM leases WHERE token=?", (token,)).fetchone()
            return bool(result and result[0] > self.clock())

    def checkpoint(self, token, data):
        if not isinstance(data, dict):
            raise ValueError("checkpoint must be an object")
        with self._run(token=token, expected="RUNNING") as (_, run, task):
            task["checkpoint"] = data
            run.event(task, "CHECKPOINT")

    def verify(self, token, evidence, cost=None):
        """Record passed verification, release spend and retain claims pending review."""
        with self._run(token=token, expected="RUNNING") as (_, run, task):
            sha = evidence.get("candidate_sha") if isinstance(evidence, dict) else None
            if not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", sha):
                raise ValueError("candidate revision required")
            if run.settle(task, cost):
                run.move(task, "BLOCKED", "cost_overrun")
                run.stop("BLOCKED", "cost_overrun")
                return
            run.event(task, "VERIFYING")
            task.update(evidence=evidence, expires=run.manifest["deadline"])
            run.move(task, "REVIEW_REQUIRED", evidence=evidence)

    def begin_review(self, token):
        """Never reissue a chargeable review after an ambiguous interruption."""
        with self._run(token=token, expected="REVIEW_REQUIRED") as (_, run, task):
            if task.get("review_started"):
                run.move(task, "BLOCKED", "review_reconciliation_required")
                return False
            task["review_started"] = True
            run.event(task, "REVIEW_STARTED")
            return True

    def review(self, token, reviewer, approved, evidence):
        with self._run(token=token, expected="REVIEW_REQUIRED") as (_, run, task):
            if (
                not isinstance(reviewer, str)
                or not reviewer.strip()
                or (reviewer.strip().casefold() == task["worker"].strip().casefold())
            ):
                raise ValueError("independent reviewer required")
            if not isinstance(evidence, dict) or (
                evidence.get("candidate_sha") != task["evidence"]["candidate_sha"]
            ):
                raise ValueError("review revision mismatch")
            if type(approved) is not bool:
                raise ValueError("explicit review decision required")
            task.update(review=evidence, reviewer=reviewer)
            run.move(
                task,
                "SUCCEEDED" if approved else "BLOCKED",
                None if approved else "review_rejected",
                reviewer=reviewer,
                review=evidence,
            )

    def fail(self, token, reason, *, retryable=False, cost=None):
        with self._run(token=token, expected="RUNNING") as (_, run, task):
            run.fail(task, reason, retryable, cost)

    def pause(self, run_id):
        with self._run(run_id) as (_, run, _):
            if run.state["status"] not in TERMINAL:
                run.state["status"] = "PAUSED"
                run.event(None, "PAUSED")

    def resume(self, run_id):
        with self._run(run_id) as (_, run, _):
            if run.state["status"] == "PAUSED":
                run.state["status"] = "RUNNING"
                run.event(None, "RESUMED")

    def cancel(self, run_id):
        with self._run(run_id) as (_, run, _):
            run.stop("CANCELLED", "operator_cancelled")
