"""Git-object integration tests. No daemon, network access or repository writes."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.harness import ci_lanes
from scripts.harness import security_audit as audit
from scripts.harness import security_plan as risk

pytestmark = pytest.mark.integration


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.PIPE).decode().strip()


def edit(name, content=b"ordinary text\n"):
    file = Path(name)
    file.parent.mkdir(exist_ok=True, parents=True)
    file.write_bytes(content)
    git("--literal-pathspecs", "add", "--", name)


def commit():
    git("commit", "-qm", "fixture")
    return git("rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Do not inherit a developer's index, signing keys, hooks or Git identity.
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GITHUB_OUTPUT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    git("init", "-q", "-b", "main")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    return tmp_path


@pytest.fixture
def base(repo):
    edit("README.md")
    return commit()


@pytest.mark.parametrize(
    "path,lanes,review",
    [
        ("src/example.py", ("backend",), False),
        ("frontend/src/example.ts", ("frontend",), False),
        ("docs/guide.md", (), False),
        ("AGENTS.md", (), True),
        ("agents/sample/SOUL.md", (), True),
        (".claude/hooks/check.sh", (), True),
        (".github/workflows/secondary.yml", (), True),
        ("scripts/harness/security.rego", ("frontend", "backend"), True),
        ("tests/harness/security_test.rego", ("frontend", "backend"), True),
        ("Makefile", ("frontend", "backend"), True),
        ("scripts/memory/is_enabled.sh", ("frontend", "backend"), True),
    ],
)
def test_normal_text_never_touches_antivirus(path, lanes, review, base, monkeypatch, capsys):
    edit(path)
    plan = risk.build_plan(base, commit())
    assert (plan.lanes, plan.review) == (lanes, review)
    monkeypatch.setattr(audit.checks, "secrets", lambda *_: "PASSED")
    monkeypatch.setattr(audit.checks, "run", lambda *_: pytest.fail("unexpected heavy scanner"))
    assert audit.main(["audit", "--base", base]) == 0
    msg = json.loads(capsys.readouterr().out)
    assert msg["scanners"]["av"] == "NOT_APPLICABLE"
    assert msg["scope"]["av"] == 0
    if review:
        assert ci_lanes.deploy_lanes([path], ci_lanes.load_config()) == ()


@pytest.mark.parametrize(
    "path,content",
    [
        ("manual.PdF", b"sample"),
        ("sample.dat", b"PK\x03\x04artificial"),
        ("image.txt", b"\x01\0"),
        ("foo.bak", b"\xff"),
        ("src/vendor/demo.py", b"example"),
        ("downloads/demo.sh", b"sample"),
        ("docs/a\nb.pdf", b"sample"),
        ("docs/ :*.zip", b"sample"),
        ("-option.docx", b"sample"),
    ],
)
def test_staged_bytes_are_not_worktree_bytes(base, path, content):
    edit(path, content)
    Path(path).write_bytes(b"later edit")
    plan = risk.build_plan(base, staged=True)
    assert plan.av == {path: content}
    assert plan.changed == 1


def test_first_commit_and_rename(repo):
    edit("sample.txt")
    assert risk.build_plan("", staged=True).changed == 1
    base = commit()
    git("mv", "sample.txt", "test.zip")
    plan = risk.build_plan(base, commit())
    assert set(plan.av) == {"test.zip"}
    assert plan.changed == 2


def test_removed_file_is_not_opened_but_permissions_still_require_review(base):
    edit("agents/archive.zip")
    previous = commit()
    git("rm", "-q", "agents/archive.zip")
    plan = risk.build_plan(previous, commit())
    assert plan.review and not plan.av


def test_manifest_uses_sibling_lock_not_untouched_blobs(base):
    edit("frontend/pnpm-lock.yaml", b"inventory")
    edit("big/archive.zip")
    previous = commit()
    edit("frontend/package.json", b"{}")
    plan = risk.build_plan(previous, commit())
    assert plan.deps == {"frontend/pnpm-lock.yaml": b"inventory"}
    assert not plan.av
    git("rm", "-q", "frontend/pnpm-lock.yaml")
    with pytest.raises(risk.Incomplete, match="REMOVED_LOCK"):
        risk.build_plan(plan.head, commit())


def test_unresolved_manifest_is_incomplete(base):
    edit("pubspec.yaml")
    with pytest.raises(risk.Incomplete, match="MISSING_LOCK"):
        risk.build_plan(base, commit())


def test_mixed_terraform_and_dependencies(base):
    edit("dev/requirements-dev.txt")
    edit("infra/main.tf")
    edit("Dockerfile.release")
    plan = risk.build_plan(base, commit())
    assert set(plan.deps) == {"dev/requirements-dev.txt"}
    assert set(plan.iac) == {"Dockerfile.release", "infra/main.tf"}
    assert not plan.av


@pytest.mark.parametrize("trigger", ["link", "lfs", "oversize", "batch", "paths"])
def test_ambiguous_inputs_never_pass(base, trigger, monkeypatch):
    if trigger == "link":
        Path("alias").symlink_to("README.md")
        git("add", "alias")
    elif trigger == "lfs":
        edit("blob", risk.LFS + b"\n")
    else:
        field = {"paths": "MAX_PATHS", "batch": "MAX_TOTAL", "oversize": "MAX_FILE"}[trigger]
        monkeypatch.setattr(risk, field, 0)
        edit("new")
    with pytest.raises(risk.Incomplete):
        risk.build_plan(base, commit())


def test_missing_base_and_invalid_revision_fail_without_raw_output(base, capsys):
    for value in (ci_lanes.ZERO_SHA, "not-a-ref"):
        assert audit.main(["plan", "--base", value]) == 2
        captured = capsys.readouterr()
        assert json.loads(captured.out)["status"] == "INCOMPLETE"
        assert value not in captured.out and not captured.err


def test_ci_exports_only_known_states_bound_to_head(base, monkeypatch, capsys):
    edit("docs/untrusted-name.md")
    head = commit()
    output = Path.cwd() / "env"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_SHA", head)
    monkeypatch.setattr(audit.checks, "secrets", lambda *_: "PASSED")
    assert audit.main(["plan", "--ci", "--base", base]) == 0
    assert audit.main(["audit", "--ci", "--base", base]) == 0
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert values["need_av"] == "false" and values["av"] == "NOT_APPLICABLE"
    assert values["scan_status"] == "PASSED" and values["revision"] == head
    assert values["any"] == "false"
    assert "untrusted-name" not in output.read_text() + capsys.readouterr().out
    monkeypatch.setenv("GITHUB_SHA", base)
    assert audit.main(["plan", "--ci", "--base", base]) == 2


def test_real_gitleaks_on_synthetic_history(base):
    if not shutil.which("gitleaks"):
        pytest.skip("CLI integration is exercised in the preflight runner")
    edit("guide.md")
    assert audit.main(["audit", "--base", base, "--head", commit()]) == 0
