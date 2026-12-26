"""Restricted, text-only CLI runtimes; never grant the model shell or file tools."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

HEADLESS = ("claude", "opencode")
# Built-in OpenCode providers supported by this restricted configuration.
PROVIDERS = (
    "anthropic",
    "openai",
    "openrouter",
    "google",
    "deepseek",
    "mistral",
    "groq",
    "xai",
    "opencode",
    "opencode-go",
)
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,159}")


def validate_model(profile, model):
    if profile not in HEADLESS:
        if model is not None:
            raise ValueError("model requires a headless profile")
        return
    if not isinstance(model, str) or not MODEL.fullmatch(model):
        raise ValueError("explicit model required")
    if profile == "claude" and "/" in model:
        raise ValueError("Claude expects an Anthropic model name")
    if profile == "opencode":
        provider, sep, name = model.partition("/")
        if not sep or not name or provider not in PROVIDERS:
            raise ValueError("OpenCode expects a supported provider/model")


class NativeLoginRequired(RuntimeError):
    """A bounded failure before a model invocation; never include status output."""


class CLIExit(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"CLI exited with status {status}")


def _owned_directory(path):
    """Accept only an existing directory controlled by the current OS user."""
    try:
        path = Path(path)
        if not path.is_absolute():
            raise ValueError("absolute path required")
        path = path.resolve(strict=True)
        info = path.stat()
        if not path.is_dir() or info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise ValueError("directory not trusted")
    except (OSError, ValueError):
        raise NativeLoginRequired("native account directory unavailable or insecure") from None
    return path


def _environment(profile, home):
    # Never export provider API keys, OAuth tokens, proxy credentials, agent
    # session IDs or arbitrary operator configuration to the subprocess.
    operator = _owned_directory(os.environ.get("HOME", ""))
    env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "SSL_CERT_FILE") if k in os.environ}
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / "config"),
        XDG_DATA_HOME=str(home / "data"),
        XDG_CACHE_HOME=str(home / "cache"),
        XDG_STATE_HOME=str(home / "state"),
        TMPDIR=str(home / "tmp"),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
    )
    (home / "tmp").mkdir()
    if profile == "claude":
        config = _owned_directory(os.environ.get("CLAUDE_CONFIG_DIR") or operator / ".claude")
        # Claude owns its OAuth login and refresh. Keep the authenticating
        # user's HOME/config, but never run in their project or load hooks.
        env.update(
            HOME=str(operator),
            CLAUDE_CONFIG_DIR=str(config),
            CLAUDE_CODE_SAFE_MODE="1",
            CLAUDE_CODE_DISABLE_ARTIFACT="1",
            DISABLE_AUTOUPDATER="1",
            DISABLE_TELEMETRY="1",
            DISABLE_ERROR_REPORTING="1",
        )
    else:
        data = _owned_directory(os.environ.get("XDG_DATA_HOME") or operator / ".local/share")
        _owned_directory(data / "opencode")
        # V1 and V2 load accounts through their own native data store. Other
        # configuration, cache and state directories remain ephemeral.
        env.update(
            XDG_DATA_HOME=str(data),
            OPENCODE_PURE="true",
            OPENCODE_DISABLE_DEFAULT_PLUGINS="true",
            OPENCODE_DISABLE_PROJECT_CONFIG="true",
            OPENCODE_DISABLE_CLAUDE_CODE="true",
            OPENCODE_DISABLE_EXTERNAL_SKILLS="true",
            OPENCODE_DISABLE_AUTOUPDATE="true",
            OPENCODE_DISABLE_LSP_DOWNLOAD="true",
            OPENCODE_DISABLE_AUTOCOMPACT="true",
            OPENCODE_DISABLE_PRUNE="true",
            OPENCODE_LOG_LEVEL="ERROR",
        )
    return env


def _claude_auth_status(cwd, env, execute):
    # This command is handled by the CLI, not a direct read of its credential
    # files. Never log the output, which may contain account information.
    try:
        status = json.loads(execute(["claude", "auth", "status"], cwd, env, ""))
    except CLIExit as exc:
        if exc.status == 1:
            raise NativeLoginRequired("Claude native login required") from None
        raise
    if not isinstance(status, dict) or status.get("loggedIn") is not True:
        raise NativeLoginRequired("Claude native login required")
    # The first value is documented; claudeAiOauth is reported by the server
    # pilot's installed client. Never accept API-key/helper authentication.
    if status.get("authMethod") not in ("claude.ai", "claudeAiOauth", "oauth_token"):
        raise NativeLoginRequired("Claude native OAuth login required")
    config = status.get("configDirectory")
    if config is not None and (
        not isinstance(config, str) or Path(config).resolve() != Path(env["CLAUDE_CONFIG_DIR"])
    ):
        raise NativeLoginRequired("Claude native account directory mismatch")


def _opencode_command(version, model, env, home):
    """V1 and V2 have different permission schemas and process models."""
    if not re.fullmatch(r"[12]\.\d+\.\d+", version):
        raise RuntimeError("unsupported OpenCode version")
    major, minor, patch = map(int, version.split("."))
    provider = model.split("/")[0]
    command = ["opencode", "run"]
    if major == 1:
        deny = {"*": "deny"}
        config = {
            "permission": deny,
            "agent": {"ia-framework": {"mode": "primary", "permission": deny}},
            "enabled_providers": [provider],
            "model": model,
            "small_model": model,
            "mcp": {},
            "plugin": [],
            "share": "disabled",
            "autoupdate": False,
            "formatter": False,
            "lsp": False,
        }
        env.update(
            OPENCODE_CONFIG_CONTENT=json.dumps(config),
            OPENCODE_PERMISSION=json.dumps(deny),
            # V1 accounts are managed by auth.json, not the session database.
            OPENCODE_DB=str(home / "sessions.db"),
        )
    else:
        if (minor, patch) < (6, 7):
            raise RuntimeError("OpenCode V2 requires 2.6.7 or later")
        # V2 uses ordered permissions and a private server, not V1's
        # permission object or the user's shared background service.
        deny = [{"action": "*", "resource": "*", "effect": "deny"}]
        policies = [
            {"action": action, "resource": "*", "effect": "deny"}
            for action in (
                "tool.use",
                "skill.use",
                "plugin.use",
                "mcp.use",
                "websearch.use",
                "integration.connect",
                "provider.use",
            )
        ]
        policies.append({"action": "provider.use", "resource": provider, "effect": "allow"})
        config = {
            "permissions": deny,
            "agents": {"ia-framework": {"mode": "primary", "permissions": deny}},
            "policies": policies,
            "mcp": {"servers": {}},
            "plugins": [],
            "update": "disable",
            "formatter": False,
            "snapshots": False,
            "compaction": {"auto": False},
        }
        config_dir = home / "opencode"
        config_dir.mkdir(mode=0o700)
        config_file = config_dir / "opencode.json"
        config_file.write_text(json.dumps(config), encoding="utf-8")
        env["OPENCODE_CONFIG_DIR"] = str(config_dir)
        # V2 stores native accounts in its database. A new empty database
        # would lose authentication. Respect an explicitly configured native
        # database path; do not read or copy the database ourselves.
        native_db = os.environ.get("OPENCODE_DB")
        if native_db:
            if native_db == ":memory:":
                raise NativeLoginRequired("OpenCode V2 requires a persistent native account")
            db = Path(native_db)
            if not db.is_absolute():
                db = Path(env["XDG_DATA_HOME"]) / "opencode" / db
            parent = _owned_directory(db.parent)
            env["OPENCODE_DB"] = str(parent / db.name)
        command.extend(["--standalone", "--archived"])
    return [*command, "--format", "json", "--agent", "ia-framework", "--model", model]


def _no_parent_config(cwd):
    # OpenCode V2 walks up to filesystem root for project config and instructions.
    # Do not invoke against a parent project, even if a CLI flag is ignored.
    names = (
        "opencode.json",
        "opencode.jsonc",
        ".opencode",
        ".claude",
        "AGENTS.md",
        "CLAUDE.md",
        ".env",
        ".git",
    )
    if any(os.path.lexists(parent / name) for parent in cwd.parents for name in names):
        raise RuntimeError("CLI runtime needs a clean temporary ancestry")


def _claude_command(model):
    return [
        "claude",
        "--safe-mode",
        "--restricted",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--no-session-persistence",
        "--no-chrome",
        "--tools",
        "",
        "--disallowedTools",
        "*",
        "--strict-mcp-config",
        "--mcp-config",
        '{"mcpServers":{}}',
        "--permission-mode",
        "dontAsk",
        "--max-turns",
        "1",
        "--model",
        model,
        "--settings",
        '{"disableAllHooks":true,"enableArtifact":false,"permissions":{"deny":["*"]}}',
    ]


def _tokens(data, mapping):
    if not isinstance(data, dict):
        raise ValueError("invalid usage")
    return {
        dest: data[src]
        for src, dest in mapping.items()
        if type(data.get(src)) is int and data[src] >= 0
    }


def _claude_receipt(output):
    result = None
    for line in output.splitlines():
        event = json.loads(line)
        if result is not None:
            raise ValueError("trailing Claude events")
        kind = event["type"]
        if kind == "assistant":
            for block in event["message"]["content"]:
                if block["type"] not in ("text", "thinking", "redacted_thinking"):
                    raise ValueError("unexpected Claude content")
        elif kind == "result":
            if event["subtype"] != "success" or event["is_error"] is not False:
                raise RuntimeError("Claude turn failed")
            if event.get("stop_reason") not in (None, "end_turn", "stop_sequence"):
                raise RuntimeError("Claude did not complete")
            result = {
                "text": event["result"],
                "usage": _tokens(
                    event["usage"],
                    {
                        "input_tokens": "input_tokens",
                        "output_tokens": "output_tokens",
                        "cache_read_input_tokens": "cached_input_tokens",
                        "cache_creation_input_tokens": "cache_creation_input_tokens",
                    },
                ),
            }
        elif kind == "system":
            if event.get("subtype") == "init" and (event.get("tools") or event.get("mcp_servers")):
                raise RuntimeError("unexpected Claude tools")
        elif kind != "rate_limit_event":
            raise ValueError("unexpected Claude event")
    if result is None or not isinstance(result["text"], str) or not result["text"].strip():
        raise RuntimeError("incomplete Claude response")
    return result


def _opencode_receipt(output):
    text = []
    session = None
    usage = None
    started = False
    for line in output.splitlines():
        event = json.loads(line)
        kind = event["type"]
        sid = event["sessionID"]
        if not isinstance(sid, str) or not sid or (session is not None and sid != session):
            raise ValueError("unexpected OpenCode session")
        session = sid
        if usage is not None:
            raise ValueError("trailing OpenCode events")
        part = event["part"]
        if kind == "step_start" and part["type"] == "step-start" and not started:
            started = True
        elif kind == "text" and part["type"] == "text" and started:
            text.append(part["text"])
        elif kind == "reasoning" and part["type"] == "reasoning" and started:
            continue
        elif kind == "step_finish" and part["type"] == "step-finish" and started:
            if part["reason"] != "stop":
                raise RuntimeError("OpenCode did not complete")
            tokens = part["tokens"]
            usage = _tokens(
                tokens,
                {
                    "input": "input_tokens",
                    "output": "output_tokens",
                    "reasoning": "reasoning_tokens",
                },
            )
            usage.update(
                _tokens(
                    tokens.get("cache", {}),
                    {
                        "read": "cached_input_tokens",
                        "write": "cache_creation_input_tokens",
                    },
                )
            )
        else:
            raise RuntimeError("unexpected OpenCode event")
    message = "".join(text)
    if not message.strip() or usage is None:
        raise RuntimeError("incomplete OpenCode response")
    return {"text": message, "usage": usage}


def invoke(profile, model, prompt, execute):
    """Run a fresh restricted request using the existing native client login."""
    validate_model(profile, model)
    with tempfile.TemporaryDirectory(prefix="ia-headless-") as tmp:
        home = Path(tmp) / "home"
        cwd = Path(tmp) / "work"
        home.mkdir(mode=0o700)
        cwd.mkdir(mode=0o700)
        _no_parent_config(cwd)
        env = _environment(profile, home)
        if profile == "claude":
            _claude_auth_status(cwd, env, execute)
            return _claude_receipt(execute(_claude_command(model), cwd, env, prompt))
        version = execute(["opencode", "--version"], cwd, env, "").decode().strip()
        command = _opencode_command(version, model, env, home)
        return _opencode_receipt(execute(command, cwd, env, prompt))
