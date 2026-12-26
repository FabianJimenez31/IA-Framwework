"""Per-attempt POSIX adapters. Prompts, stderr and event logs stay out of evidence.

The Codex CLI must run in a dedicated worker environment with trusted system
configuration, account, PATH and CODEX_HOME. Restrict outbound traffic at the
host too. The CLI needs provider access, its generated commands do not.
"""

from __future__ import annotations

import json
import math
import os
import selectors
import signal
import subprocess
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from typing import Callable

from . import cli_profiles

_MAX_BYTES = 8 * 1024 * 1024


def _fake(cwd: Path, prompt: str, readonly: bool) -> dict:
    if readonly:
        return {"text": "APPROVE", "usage": {}}
    data = json.loads(prompt)
    claims, goal = data["claims"], data["goal"]
    if not isinstance(claims, list) or not isinstance(goal, str) or not isinstance(claims[0], str):
        raise RuntimeError("invalid fake instruction")
    parts = claims[0].split("/")
    if any(p.casefold() in ("", ".", "..", ".git") or "\\" in p for p in parts):
        raise RuntimeError("invalid fake claim")
    # Pin each parent directory and never follow a link or overwrite a hard link.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(cwd, flags)
    try:
        for name in parts[:-1]:
            with suppress(FileExistsError):
                os.mkdir(name, mode=0o700, dir_fd=parent)
            child = os.open(name, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(
            parts[-1],
            os.O_CREAT | os.O_WRONLY | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=parent,
        )
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(goal + "\n")
    finally:
        os.close(parent)
    return {"text": "CREATED", "usage": {}}


def _environment() -> dict:
    # Never inherit arbitrary secrets, agent/session IDs or Git credentials.
    keys = ("PATH", "HOME", "CODEX_HOME", "LANG", "LC_ALL", "SSL_CERT_FILE")
    return {key: os.environ[key] for key in keys if key in os.environ}


def _command(cwd: Path, readonly: bool) -> list[str]:
    if os.path.lexists(cwd / ".codex"):
        raise RuntimeError("project Codex configuration is not permitted")
    # Unlike the workspace-write preset, this profile does not expose all of
    # the host filesystem. Reserve Git metadata for the trusted supervisor.
    mode = "read" if readonly else "write"
    root = json.dumps(str(cwd), ensure_ascii=False)
    git = json.dumps(str(cwd / ".git"), ensure_ascii=False)
    cmd = [
        "codex",
        "--no-daemon",
        "--ask-for-approval",
        "never",
        "exec",
        "--strict-config",
        "--ignore-user-config",
        "--ephemeral",
        "--skip-git-repo-check",
        "--json",
        "-c",
        'default_permissions="task"',
        "-c",
        f'permissions.task.filesystem={{":minimal"="read",{root}="{mode}",{git}="read"}}',
        "-c",
        "permissions.task.network.enabled=false",
        "-c",
        'web_search="disabled"',
        "-c",
        'shell_environment_policy.inherit="none"',
        "-c",
        "mcp_servers={}",
    ]
    for feature in (
        "apps",
        "plugins",
        "multi_agent",
        "multi_agent_v2",
        "hooks",
        "browser_use",
        "computer_use",
        "image_generation",
    ):
        cmd.extend(["--disable", feature])
    return [*cmd, "-"]


def _receipt(output: bytearray) -> dict:
    message = None
    usage = None
    for line in output.splitlines():
        event = json.loads(line)
        kind = event["type"]
        if kind == "turn.failed":
            raise RuntimeError("Codex turn failed")
        if kind == "item.completed" and event["item"]["type"] == "agent_message":
            message = event["item"]["text"]
        if kind == "turn.completed":
            data = event.get("usage") or {}
            usage = {
                k: data[k]
                for k in ("input_tokens", "cached_input_tokens", "output_tokens")
                if type(data.get(k)) is int and data[k] >= 0
            }
    if not isinstance(message, str) or not message.strip() or usage is None:
        raise RuntimeError("incomplete Codex response")
    return {"text": message, "usage": usage}


def _check(deadline: float, cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise RuntimeError("adapter cancelled")
    if time.monotonic() >= deadline:
        raise RuntimeError("adapter timeout")


def _execute(command, cwd, env, prompt, deadline, cancelled):
    _check(deadline, cancelled)
    output = bytearray()
    # An anonymous file avoids blocking on a child which stops reading stdin.
    with tempfile.TemporaryFile() as source, selectors.DefaultSelector() as selector:
        source.write(prompt.encode())
        source.seek(0)
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=source,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                _check(deadline, cancelled)
                if selector.select(timeout=0.1):
                    chunk = os.read(process.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    output.extend(chunk)
                    if len(output) > _MAX_BYTES:
                        raise RuntimeError("CLI response exceeds limit")
            while process.poll() is None:
                _check(deadline, cancelled)
                time.sleep(0.03)
            if process.returncode:
                raise RuntimeError(f"CLI exited with status {process.returncode}")
        finally:
            # Include child commands still holding stdout after CLI termination.
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.stdout.close()
            process.wait()
    return output


def _codex(cwd, prompt, readonly, deadline, cancelled):
    return _receipt(
        _execute(_command(cwd, readonly), cwd, _environment(), prompt, deadline, cancelled)
    )


def run(
    profile: str,
    *,
    prompt: str,
    cwd: Path,
    timeout: float,
    readonly: bool,
    cancelled: Callable[[], bool],
    model: str | None = None,
) -> dict:
    """Submit a fresh task or isolated review. Never switch adapters on failure."""
    if (
        profile not in ("codex", "fake", *cli_profiles.HEADLESS)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise RuntimeError("unsupported profile or invalid timeout")
    deadline = time.monotonic() + timeout
    _check(deadline, cancelled)
    try:
        root = Path(cwd).resolve(strict=True)
        cli_profiles.validate_model(profile, model)
        if profile == "fake":
            result = _fake(root, prompt, readonly)
        elif profile in cli_profiles.HEADLESS:
            result = cli_profiles.invoke(
                profile,
                model,
                prompt,
                lambda cmd, work, env, data: _execute(cmd, work, env, data, deadline, cancelled),
            )
        else:
            result = _codex(root, prompt, readonly, deadline, cancelled)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        raise RuntimeError("adapter unavailable or invalid protocol") from None
    _check(deadline, cancelled)
    return result
