#!/usr/bin/env python3
"""Plan a change or run its required scanners. Only Security Audit Gate decides CI."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__":
    # The CLI may live in a separate trusted checkout from the candidate being read.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.harness import security_scanners as checks
from scripts.harness.security_plan import MAX_FILE, Incomplete, Plan, build_plan


def _cache() -> Path:
    return Path.home() / ".cache/ia-framework/av-v1"


def _scan_one(fn) -> str:
    try:
        with tempfile.TemporaryDirectory(prefix="ia-check-") as private:
            return fn(Path(private))
    except (Incomplete, OSError, ValueError, TypeError, AttributeError, KeyError):
        return checks.PENDING


def inspect_file(path: Path) -> str:
    """Force AV regardless of name. Inspect bytes without following a final symlink."""
    original = path.lstat()
    if not stat.S_ISREG(original.st_mode) or not 0 < original.st_size <= MAX_FILE:
        return checks.PENDING
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not os.path.samestat(os.fstat(fd), original):
            return checks.PENDING
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(MAX_FILE + 1)
            if len(data) != original.st_size:
                return checks.PENDING
        result = _scan_one(lambda tmp: checks.antivirus({"input": data}, tmp, _cache()))
        after = path.lstat()
        if not os.path.samestat(original, after) or original.st_ctime_ns != after.st_ctime_ns:
            return checks.PENDING
        return result
    finally:
        os.close(fd)


def scan(plan: Plan, *, ci: bool, priority: dict | None = None) -> dict[str, str]:
    jobs = {"secrets": lambda tmp: checks.secrets(plan, tmp)}
    if plan.av:
        jobs["av"] = lambda tmp: checks.antivirus(plan.av, tmp, None if ci else _cache())
    if plan.deps:
        jobs["deps"] = lambda tmp: checks.dependencies(plan, tmp, ci=ci, priority=priority)
    if plan.iac:
        jobs["iac"] = lambda tmp: checks.infrastructure(plan, tmp)
    results = {name: checks.NA for name in ("av", "deps", "iac")}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {key: pool.submit(_scan_one, job) for key, job in jobs.items()}
        for key, future in futures.items():
            results[key] = future.result()
    return results


def status(results: dict[str, str]) -> str:
    if checks.BLOCKED in results.values():
        return checks.BLOCKED
    if not results or set(results.values()) - {checks.PASSED, checks.NA}:
        return checks.PENDING
    return checks.PASSED


def _emit_ci(pairs: dict) -> None:
    # Only constants, booleans, revision IDs and counts, never scanner output.
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        stream.writelines(f"{key}={value}\n" for key, value in pairs.items())


def _flags(plan: Plan) -> dict[str, str]:
    flags = {lane: lane in plan.lanes for lane in ("frontend", "backend")}
    flags.update(
        any=bool(plan.lanes),
        review=plan.review,
        need_av=bool(plan.av),
        need_deps=bool(plan.deps),
        need_iac=bool(plan.iac),
    )
    return {key: str(value).lower() for key, value in flags.items()}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "audit", "staged", "file"))
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--index", action="store_true")
    parser.add_argument("--ci", action="store_true")
    args = parser.parse_args(argv)
    if (args.ci and (args.index or args.mode not in ("plan", "audit"))) or (
        args.index and args.mode != "plan"
    ):
        parser.error("Only a local plan can use --index; CI requires an exact commit range.")
    receipt = {"phase": args.mode, "status": checks.PENDING}
    try:
        if args.mode == "file":
            receipt["status"] = inspect_file(Path(os.environ["FILE"]))
        else:
            plan = build_plan(args.base, args.head, staged=args.index or args.mode == "staged")
            receipt.update(scope=plan.scope(), revision=plan.head)
            if args.ci and plan.head != os.environ["GITHUB_SHA"]:
                raise Incomplete("REVISION_MISMATCH")
            if args.mode == "plan":
                if args.ci:
                    _emit_ci(_flags(plan))
                receipt["status"] = "PLANNED"
            elif args.mode == "staged":
                receipt["status"] = (
                    _scan_one(lambda tmp: checks.antivirus(plan.av, tmp, _cache()))
                    if plan.av
                    else checks.NA
                )
            else:
                priority = {}
                results = scan(plan, ci=args.ci, priority=priority)
                if priority:
                    receipt["priority"] = priority
                receipt.update(scanners=results, status=status(results))
                if args.ci:
                    _emit_ci({**results, "revision": plan.head, "scan_status": receipt["status"]})
                    receipt["phase"] = "preflight"
    except Incomplete as exc:
        receipt["reason"] = str(exc)
    except (KeyError, OSError, TypeError, ValueError, AttributeError):
        receipt["reason"] = "AUDIT_UNAVAILABLE"
    print(json.dumps(receipt, sort_keys=True))
    return {checks.BLOCKED: 1, checks.PENDING: 2}.get(receipt["status"], 0)


if __name__ == "__main__":
    sys.exit(main())
