"""Evaluate verifier evidence or trusted 002 checks. Only exit code 0 passes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .evaluation import evaluate, run_executables
from .manifest import read_json


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default message can contain paths and raw argument values.
        raise ValueError("invalid arguments")


def _read(path: Path):
    if not path.is_file():
        raise ValueError("expected a regular file")
    return read_json(path)


def _run(argv):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--candidate-sha", required=True, help="full candidate Git revision")
    parser.add_argument("--policy-sha", required=True, help="full trusted policy Git revision")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--suite", type=Path, help="trusted versioned JSON policy")
    source.add_argument(
        "--executables", type=Path, help="absolute path to a verified operator-owned 002 directory"
    )
    parser.add_argument("--observations", type=Path, help="JSON array from the trusted verifier")
    parser.add_argument("--baseline", type=Path, help="JSON array of reference trials")
    parser.add_argument("--timeout", type=float, help="overall seconds for executable checks (30)")
    args = parser.parse_args(argv)
    revisions = {"candidate_sha": args.candidate_sha, "policy_sha": args.policy_sha}
    if args.executables is not None:
        if args.observations is not None or args.baseline is not None:
            parser.error("incompatible observation arguments")
        timeout = 30 if args.timeout is None else args.timeout
        return run_executables(args.executables, timeout=timeout, **revisions)
    if args.observations is None or args.timeout is not None:
        parser.error("missing observations or incompatible timeout")
    baseline = None
    if args.baseline is not None:
        baseline = _read(args.baseline)
        if not isinstance(baseline, list):
            raise ValueError("invalid baseline")
    return evaluate(_read(args.suite), _read(args.observations), baseline=baseline, **revisions)


def main(argv=None) -> int:
    try:
        result = _run(argv)
    except (OSError, ValueError, RecursionError):
        result = {"status": "inconclusive", "reason": "invalid_or_unavailable_input"}
    print(json.dumps(result, allow_nan=False, sort_keys=True))
    return {"pass": 0, "fail": 1, "inconclusive": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
