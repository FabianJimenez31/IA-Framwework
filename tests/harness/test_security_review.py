import json
import subprocess
from unittest.mock import Mock

import pytest

from scripts.harness import security_review as r

pytestmark = pytest.mark.unit

REPO = "example/template"
SHA = "b" * 40
PR = {
    "number": 11,
    "user": {"id": 1},
    "head": {"sha": "a" * 40},
    "base": {"ref": "main"},
    "merged_at": "done",
    "merge_commit_sha": SHA,
}
EVENT = {"pull_request": PR, "number": 11, "repository": {"full_name": REPO}}
APPROVAL = {
    "id": 2,
    "commit_id": PR["head"]["sha"],
    "user": {"type": "User", "id": 2},
    "state": "APPROVED",
    "author_association": "MEMBER",
}


@pytest.mark.parametrize(
    "change",
    [
        {"commit_id": SHA},
        {"user": {"type": "User", "id": 1}},
        {"author_association": "NONE"},
        {"user": {"type": "Bot", "id": 2}},
        {"state": "DISMISSED"},
    ],
)
def test_only_independent_approval_counts(change):
    assert not r.approved(PR, [dict(APPROVAL, **change)])


def test_dismissed_vote_and_comments():
    assert not r.approved(PR, [dict(APPROVAL, id=5, state="DISMISSED"), APPROVAL])
    assert not r.approved(PR, [APPROVAL, dict(APPROVAL, id=6, state="CHANGES_REQUESTED")])
    assert r.approved(PR, [APPROVAL, dict(APPROVAL, id=4, state="COMMENTED")])


def test_an_unresolved_trusted_objection_prevents_approval():
    objection = dict(APPROVAL, id=3, state="CHANGES_REQUESTED", user={"type": "User", "id": 3})
    assert not r.approved(PR, [APPROVAL, objection])
    assert r.approved(PR, [APPROVAL, objection, dict(objection, id=4, state="DISMISSED")])


def test_revision_bound_to_pr_and_push(monkeypatch):
    pages = Mock(side_effect=[[APPROVAL], [PR], [APPROVAL], [], [PR], []])
    monkeypatch.setattr(r, "_pages", pages)
    assert r.review_state(EVENT, SHA, REPO) == "PASSED"
    assert r.review_state({"ref": "refs/heads/main"}, SHA, REPO) == "PASSED"
    assert r.review_state({"ref": "refs/heads/main"}, SHA, REPO) == "INCOMPLETE"
    assert r.review_state({"ref": "refs/heads/main"}, SHA, REPO) == "INCOMPLETE"
    assert r.review_state(EVENT, "bad", REPO) == "INCOMPLETE"
    assert r.review_state(EVENT, SHA, "another/repo") == "INCOMPLETE"
    assert r.review_state({**EVENT, "number": 44}, SHA, REPO) == "INCOMPLETE"


def test_cli_hides_api_response(monkeypatch, capsys, tmp_path):
    event = tmp_path / "event.json"
    event.write_text(json.dumps(EVENT))
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_SHA", SHA)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    raw = json.dumps([[], [APPROVAL]]).encode()
    run = Mock(return_value=subprocess.CompletedProcess([], 0, stdout=raw))
    monkeypatch.setattr(r.subprocess, "run", run)
    r.main()
    assert capsys.readouterr().out == "review=PASSED\n"
    assert "--paginate" in run.call_args.args[0]
    run.side_effect = subprocess.CalledProcessError(1, "never log")
    r.main()
    assert capsys.readouterr().out == "review=INCOMPLETE\n"
