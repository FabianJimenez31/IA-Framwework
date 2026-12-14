"""Independent review on the exact PR head; never log GitHub identities or responses."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path


def approved(pr: dict, reviews: list) -> bool:
    # A later rejection or dismissal invalidates an earlier approval.
    latest = {}
    for review in sorted(reviews, key=lambda item: item["id"]):
        reviewer = review["user"]
        if (
            reviewer["type"] != "User"
            or reviewer["id"] == pr["user"]["id"]
            or review["state"] not in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")
        ):
            continue
        latest[reviewer["id"]] = review
    trusted = [
        r for r in latest.values() if r["author_association"] in ("OWNER", "MEMBER", "COLLABORATOR")
    ]
    if any(r["state"] == "CHANGES_REQUESTED" for r in trusted):
        return False
    return any(r["state"] == "APPROVED" and r["commit_id"] == pr["head"]["sha"] for r in trusted)


def _pages(path: str) -> list:
    response = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", path],
        check=True,
        timeout=40,
        capture_output=True,
        stdin=subprocess.DEVNULL,
    )
    return [value for page in json.loads(response.stdout) for value in page]


def review_state(event: dict, revision: str, repo: str) -> str:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        return "INCOMPLETE"
    if "pull_request" in event:
        pr = event["pull_request"]
        if event["number"] != pr["number"] or event["repository"]["full_name"] != repo:
            return "INCOMPLETE"
    else:
        candidates = _pages(f"repos/{repo}/commits/{revision}/pulls")
        matches = [
            p
            for p in candidates
            if p["merge_commit_sha"] == revision
            and p.get("merged_at")
            and "refs/heads/" + p["base"]["ref"] == event["ref"]
        ]
        if len(matches) != 1:
            return "INCOMPLETE"
        pr = matches[0]
    reviews = _pages(f"repos/{repo}/pulls/{int(pr['number'])}/reviews")
    return "PASSED" if approved(pr, reviews) else "INCOMPLETE"


def main() -> None:
    try:
        state = review_state(
            json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes()),
            os.environ["GITHUB_SHA"],
            os.environ["GITHUB_REPOSITORY"],
        )
    except (ValueError, KeyError, AttributeError, TypeError, OSError, subprocess.SubprocessError):
        state = "INCOMPLETE"
    print(f"review={state}")


if __name__ == "__main__":
    main()
