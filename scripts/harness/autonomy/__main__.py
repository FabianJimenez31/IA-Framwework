"""Operate an approved, repository-scoped DAG on a single POSIX host."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import time
from pathlib import Path

from .candidates import Candidates, Rejected
from .ledger import Ledger
from .manifest import digest, identifier, policy_digest, read_json, runtime, validate
from .runner import Runner, public_status


def state_dir(root: Path) -> Path:
    # Scope each operator's ledger to one repository. Never put it in a worktree.
    base = Path(os.getenv("IA_STATE_HOME") or Path.home() / ".local/state/ia-framework")
    if not base.is_absolute() or base.resolve().is_relative_to(root):
        raise Rejected("state_must_be_outside_checkout")
    state = base / digest(str(root))
    state.mkdir(mode=0o700, exist_ok=True, parents=True)
    if state.is_symlink() or state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077:
        raise Rejected("state_requires_private_directory")
    return state


def command(args, root):
    if args.command in {"plan", "submit", "run"}:
        manifest = read_json(args.manifest)
        order = validate(manifest)
        Candidates(root).check_spec(manifest)
        fingerprint = policy_digest(manifest)
        if args.command == "plan":
            return {"approval": fingerprint, "order": order, "manifest": manifest}
        if fingerprint != args.approve or manifest["deadline"] <= time.time():
            raise Rejected("expired_or_unapproved_manifest")
        rid = manifest["id"]
    else:
        rid = identifier(args.id)
    state = state_dir(root)
    db = Ledger(state / "ledger.db")
    if args.command in {"submit", "run"}:
        db.submit(manifest, policy_sha=fingerprint)
    if args.command in {"pause", "cancel", "resume"}:
        getattr(db, args.command)(rid)
    if args.command == "events":
        db.status(rid)
        return {"events": db.events(rid)}
    if args.command == "assemble":
        return Runner(root, state, rid).assemble()
    if args.command in {"run", "resume", "dispatch"}:
        return Runner(root, state, rid).execute()
    report = public_status(db.status(rid))
    saved = db.manifest(rid)
    if any(
        "behavior" in t or any(runtime(saved, t, r)[0] == "bridge" for r in (False, True))
        for t in saved["tasks"]
    ):
        report["inbox"] = str(state / "inbox")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    options = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "submit", "run"):
        sub = options.add_parser(name)
        sub.add_argument("manifest", type=Path)
        if name != "plan":
            sub.add_argument("--approve", required=True, help="reviewed manifest digest")
    for name in (
        "dispatch",
        "status",
        "events",
        "pause",
        "resume",
        "cancel",
        "assemble",
    ):
        options.add_parser(name).add_argument("id")
    args = parser.parse_args(argv)
    try:
        result = command(args, Path.cwd().resolve())
    except Rejected as exc:
        result = {"error": str(exc)}
    except BlockingIOError:
        result = {"error": "dispatcher_already_running"}
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as exc:
        result = {"error": type(exc).__name__, "operation": args.command}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    if "error" in result:
        return 2
    if args.command in ("run", "resume", "dispatch") and result["status"] != "SUCCEEDED":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
