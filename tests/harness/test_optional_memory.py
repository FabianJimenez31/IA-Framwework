"""Exercise the actual Git hooks in an isolated repo; never contact a memory store."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
BRANCH = "feature/901-local-example"


def executable(path, body):
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(0o755)


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "local-project"
    repo.mkdir()
    for directory in (".claude", ".specify", "scripts/harness"):
        shutil.copytree(ROOT / directory, repo / directory)
    for filename in ("install.sh", "Makefile", ".gitignore"):
        shutil.copy2(ROOT / filename, repo / filename)

    # Copy only the opt-in predicate. Nothing else here can ever run the real
    # memory scripts, launch a daemon, install packages, or inherit a session.
    memory = repo / "scripts/memory"
    memory.mkdir()
    shutil.copy2(ROOT / "scripts/memory/is_enabled.sh", memory)
    trap = 'echo unexpected >> "$HOME/memory-called"; exit 91'
    for script in (
        "engram_client.sh",
        "capture_stage.sh",
        "memory_gate.sh",
        "ingest_ci_outcome.sh",
    ):
        executable(memory / script, trap)
    tools = tmp_path / "bin"
    tools.mkdir()
    for name in ("curl", "engram", "brew"):
        executable(tools / name, trap)
    executable(tools / "pytest", 'echo suite >> "$HOME/test-runs"; test ! -e "$HOME/fail-suite"')

    # An unrelated global preference must not activate a repository.
    (tmp_path / ".gitconfig").write_text("[iaframework]\n    engram = true\n")
    env = {
        "HOME": str(tmp_path),
        "PATH": f"{tools}:{os.environ['PATH']}",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "file",
        "LC_ALL": "C",
    }

    def run(*args, data="", success=True):
        result = subprocess.run(
            args,
            input=data,
            env=env,
            cwd=repo,
            text=True,
            timeout=15,
            check=False,
            capture_output=True,
        )
        assert (result.returncode == 0) == success, (
            f"unexpected {args[0]} status: {result.returncode}"
        )
        assert not (tmp_path / "memory-called").exists()
        return result.stdout + result.stderr

    run("git", "init", "-q", "-b", "main")
    run("git", "config", "user.name", "Fixture")
    run("git", "config", "user.email", "fixture@example.invalid")
    run("git", "commit", "--allow-empty", "-qm", "fixture base")
    run("git", "init", "--bare", "-q", str(tmp_path / "receiver.git"))
    run("git", "remote", "add", "receiver", str(tmp_path / "receiver.git"))
    run("bash", "install.sh")
    assert not (repo / ".engram").exists()
    assert ".claude/hooks/git" in run("git", "config", "--get", "core.hooksPath")
    return run, repo


def test_normal_feature_flow_without_engram(project, tmp_path):
    run, repo = project
    run("make", "spec-new", data="901-local-example\n")
    run("bash", ".claude/hooks/session-start.sh")
    run(
        "bash",
        ".claude/hooks/post-edit.sh",
        data=json.dumps({"tool_input": {"file_path": "specs/901-local-example/plan.md"}}),
    )
    run("git", "add", "specs")
    run("git", "commit", "-qm", "fixture")
    run("git", "push", "-q", "receiver", BRANCH)
    assert run("git", "rev-parse", "HEAD").strip() in run("git", "ls-remote", "receiver", BRANCH)
    assert (tmp_path / "test-runs").read_text().splitlines() == ["suite"]
    assert not (repo / "temp/.engram_session").exists()


def test_failed_suite_still_blocks_push_even_with_local_opt_in(project, tmp_path):
    run, _ = project
    run("make", "spec-new", data="901-local-example\n")
    run("git", "add", "specs")
    run("git", "commit", "-qm", "fixture")
    run("git", "config", "--local", "iaframework.engram", "true")
    run("bash", "scripts/memory/is_enabled.sh")
    (tmp_path / "fail-suite").touch()
    run("git", "push", "-q", "receiver", BRANCH, success=False)
    assert not run("git", "ls-remote", "receiver", BRANCH).strip()
    assert (tmp_path / "test-runs").read_text().splitlines() == ["suite"]
    (tmp_path / "fail-suite").unlink()
    run("git", "push", "-q", "receiver", BRANCH)
    assert run("git", "rev-parse", "HEAD").strip() in run("git", "ls-remote", "receiver", BRANCH)


def test_protected_branch_still_blocks_commit(project):
    run, repo = project
    (repo / "README.md").write_text("inert fixture\n")
    run("git", "add", "README.md")
    response = run("git", "commit", "-qm", "fixture", success=False)
    assert "Direct commits" in response


def test_legacy_make_targets_do_not_report_a_pass_or_call_memory(project):
    run, _ = project
    run("bash", "scripts/memory/is_enabled.sh", success=False)
    result = run("make", "mem-check", "mem-context", "mem-capture", "mem-doctor", "mem-ingest")
    assert result.count("DISABLED") == 5
    assert "PASSED" not in result
    run("git", "config", "--local", "iaframework.engram", "invalid")
    run("bash", "scripts/memory/is_enabled.sh", success=False)
    assert "DISABLED" in run("make", "mem-check")


def test_project_mcp_is_disabled():
    servers = json.loads((ROOT / ".kiro/settings/mcp.json").read_text())["mcpServers"]
    assert servers["engram"]["disabled"] is True
