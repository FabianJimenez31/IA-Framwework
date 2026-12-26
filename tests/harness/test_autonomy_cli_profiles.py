"""Contract tests using disposable CLI executables; no paid provider calls."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.harness.autonomy import adapters, cli_profiles


def events(*items):
    return bytearray("\n".join(json.dumps(item) for item in items).encode())


CLAUDE = [
    {"type": "system", "subtype": "init", "tools": [], "mcp_servers": []},
    {
        "type": "assistant",
        "message": {"content": [{"type": "text", "text": "APPROVE"}]},
    },
    {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "APPROVE",
        "stop_reason": "end_turn",
        "usage": {
            "input_tokens": 12,
            "output_tokens": 2,
            "cache_read_input_tokens": 1,
            "extra": "private",
        },
    },
]


def openevent(kind, part):
    return {"type": kind, "sessionID": "ses-fixture", "part": part}


OPEN = [
    openevent("step_start", {"type": "step-start"}),
    openevent("reasoning", {"type": "reasoning", "text": "private"}),
    openevent("text", {"type": "text", "text": "APPRO"}),
    openevent("text", {"type": "text", "text": "VE"}),
    openevent(
        "step_finish",
        {
            "type": "step-finish",
            "reason": "stop",
            "tokens": {
                "input": 7,
                "output": 2,
                "reasoning": 1,
                "cache": {"read": 3, "write": 4},
            },
        },
    ),
]


class TestHeadless(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.cwd = self.root / "caller"
        self.cwd.mkdir()
        (self.cwd / "sensitive.txt").write_text("must not be visible in CLI workspace")
        self.operator = self.root / "operator"
        self.operator.mkdir(mode=0o700)
        (self.operator / ".claude").mkdir(mode=0o700)
        self.native_data = self.operator / ".local/share"
        (self.native_data / "opencode").mkdir(parents=True, mode=0o700)
        env = {
            "PATH": str(self.bin),
            "HOME": str(self.operator),
            "PRODUCTION_SECRET": "private",
            "OPENCODE_CONFIG_CONTENT": '{"permission":"allow"}',
        }
        context = patch.dict(os.environ, env, clear=True)
        context.start()
        self.addCleanup(context.stop)

    def executable(self, name, code):
        path = self.bin / name
        path.write_text(f"#!{sys.executable}\n" + code)
        path.chmod(0o700)

    def call(self, profile, *, timeout=5, model=None, cancelled=lambda: False):
        return adapters.run(
            profile,
            prompt='{"role":"reviewer"}',
            cwd=self.cwd,
            readonly=True,
            timeout=timeout,
            cancelled=cancelled,
            model=model or ("sonnet" if profile == "claude" else "openrouter/example"),
        )

    def test_claude_subprocess(self):
        self.executable(
            "claude",
            f"""
import os, pathlib, sys
args = sys.argv[1:]
assert os.environ['HOME'] == {str(self.operator)!r}
assert os.environ['CLAUDE_CONFIG_DIR'] == {str(self.operator / ".claude")!r}
assert os.environ['CLAUDE_CODE_SAFE_MODE'] == '1'
assert 'ANTHROPIC_API_KEY' not in os.environ and 'CLAUDE_CODE_OAUTH_TOKEN' not in os.environ
if args == ['auth', 'status']:
    print('{{"loggedIn":true,"authMethod":"claude.ai"}}')
    sys.exit()
assert '--bare' not in args and '--safe-mode' in args and '--restricted' in args
assert '--no-session-persistence' in args
assert args[args.index('--tools')+1] == ''
assert args[args.index('--disallowedTools')+1] == '*'
assert args[args.index('--model')+1] == 'sonnet'
assert '--strict-mcp-config' in args and '--no-chrome' in args
assert args[args.index('--permission-mode')+1] == 'dontAsk'
assert os.environ['CLAUDE_CODE_DISABLE_ARTIFACT'] == '1'
assert not list(pathlib.Path.cwd().iterdir())
assert os.environ['HOME'] == {str(self.operator)!r}
assert 'PRODUCTION_SECRET' not in os.environ and 'OPENROUTER_API_KEY' not in os.environ
assert sys.stdin.read() == '{{"role":"reviewer"}}'
sys.stdout.buffer.write({bytes(events(*CLAUDE))!r})
""",
        )
        self.assertEqual(
            self.call("claude"),
            {
                "text": "APPROVE",
                "usage": {
                    "input_tokens": 12,
                    "output_tokens": 2,
                    "cached_input_tokens": 1,
                },
            },
        )

    def test_opencode_subprocess(self):
        self.executable(
            "opencode",
            f"""
import json, os, pathlib, sys
if '--version' in sys.argv:
    print('1.19.6')
    sys.exit()
assert sys.argv[1:] == ['run','--format','json','--agent','ia-framework','--model','openrouter/example']
assert not list(pathlib.Path.cwd().iterdir())
assert os.environ['HOME'] != {str(self.operator)!r}
assert os.environ['XDG_DATA_HOME'] == {str(self.native_data)!r}
assert pathlib.Path(os.environ['OPENCODE_DB']).parent == pathlib.Path(os.environ['HOME'])
assert 'OPENROUTER_API_KEY' not in os.environ
assert os.environ['OPENCODE_PURE'] == 'true'
assert 'ANTHROPIC_API_KEY' not in os.environ and 'OPENAI_API_KEY' not in os.environ
assert 'PRODUCTION_SECRET' not in os.environ
config = json.loads(os.environ['OPENCODE_CONFIG_CONTENT'])
assert config['permission'] == {{'*': 'deny'}}
assert config['agent']['ia-framework']['permission'] == {{'*':'deny'}}
assert config['share'] == 'disabled' and config['plugin'] == [] and config['mcp'] == {{}}
assert sys.stdin.read() == '{{"role":"reviewer"}}'
sys.stdout.buffer.write({bytes(events(*OPEN))!r})
""",
        )
        self.assertEqual(
            self.call("opencode"),
            {
                "text": "APPROVE",
                "usage": {
                    "input_tokens": 7,
                    "output_tokens": 2,
                    "reasoning_tokens": 1,
                    "cached_input_tokens": 3,
                    "cache_creation_input_tokens": 4,
                },
            },
        )

    def test_opencode_v2_uses_private_server_and_version_specific_policy(self):
        self.executable(
            "opencode",
            f"""
import json, os, pathlib, sys
if '--version' in sys.argv:
    print('2.6.7')
    sys.exit()
assert sys.argv[1:] == ['run','--standalone','--archived','--format','json','--agent','ia-framework','--model','openrouter/example']
assert 'OPENCODE_PERMISSION' not in os.environ and 'OPENCODE_CONFIG_CONTENT' not in os.environ
assert os.environ['XDG_DATA_HOME'] == {str(self.native_data)!r}
assert 'OPENCODE_DB' not in os.environ
assert 'OPENROUTER_API_KEY' not in os.environ
config = json.loads((pathlib.Path(os.environ['OPENCODE_CONFIG_DIR']) / 'opencode.json').read_text())
deny = [{{'action': '*', 'resource': '*', 'effect': 'deny'}}]
assert config['permissions'] == deny
assert config['agents']['ia-framework']['permissions'] == deny
for action in ('tool.use', 'mcp.use', 'skill.use', 'plugin.use', 'websearch.use'):
    assert {{'action': action, 'resource':'*', 'effect':'deny'}} in config['policies']
assert config['policies'][-1] == {{'action':'provider.use','resource':'openrouter','effect':'allow'}}
assert config['update'] == 'disable'
assert sys.stdin.read() == '{{"role":"reviewer"}}'
sys.stdout.buffer.write({bytes(events(*OPEN))!r})
""",
        )
        self.assertEqual(self.call("opencode")["text"], "APPROVE")
        self.executable("opencode", "print('2.5.0')")
        with self.assertRaisesRegex(RuntimeError, "requires 2.6.7"):
            self.call("opencode")

    def test_opencode_rejects_parent_config(self):
        (self.root / "opencode.json").write_text('{"permission":"allow"}')
        child = self.root / "work"
        child.mkdir()
        with self.assertRaisesRegex(RuntimeError, "clean temporary ancestry"):
            cli_profiles._no_parent_config(child)

    def test_bad_version_missing_credential_missing_cli_and_bad_model(self):
        self.executable("opencode", "print('3.0.0')")
        with self.assertRaisesRegex(RuntimeError, "unsupported OpenCode version"):
            self.call("opencode")
        with self.assertRaises(RuntimeError):
            self.call("claude")
        for profile, model in (
            ("opencode", "unknown/model"),
            ("claude", "--help"),
            ("claude", "provider/model"),
        ):
            with self.assertRaises(RuntimeError):
                self.call(profile, model=model)
        (self.operator / ".claude").rmdir()
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fixture"}):
            with self.assertRaisesRegex(
                cli_profiles.NativeLoginRequired, "native account directory"
            ):
                self.call("claude")
        (self.native_data / "opencode").rmdir()
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "fixture"}):
            with self.assertRaises(cli_profiles.NativeLoginRequired):
                self.call("opencode")

    def test_native_auth_status_failures_never_invoke_model(self):
        for status in (
            {"loggedIn": False, "authMethod": "none"},
            {"loggedIn": True, "authMethod": "api_key"},
            {"loggedIn": True, "authMethod": "api_key_helper"},
            {"loggedIn": True, "authMethod": "claude.ai", "configDirectory": "/wrong"},
        ):
            self.executable(
                "claude",
                f"""
import sys
assert sys.argv[1:] == ['auth', 'status']
print({json.dumps(status)!r})
""",
            )
            with self.assertRaises(cli_profiles.NativeLoginRequired):
                self.call("claude")
        self.executable("claude", "import sys; sys.exit(1)")
        with self.assertRaises(cli_profiles.NativeLoginRequired):
            self.call("claude")

    def test_native_auth_custom_paths_and_no_secret_passthrough(self):
        config = self.operator / "custom-claude"
        config.mkdir(mode=0o700)
        data = self.operator / "custom-data"
        (data / "opencode").mkdir(parents=True)
        runtime = self.root / "runtime-claude"
        runtime.mkdir()
        with patch.dict(
            os.environ,
            {
                "CLAUDE_CONFIG_DIR": str(config),
                "XDG_DATA_HOME": str(data),
                "ANTHROPIC_API_KEY": "fixture",
                "OPENAI_API_KEY": "fixture",
                "CLAUDE_CODE_OAUTH_TOKEN": "fixture",
                "OPENCODE_API_KEY": "fixture",
            },
        ):
            env = cli_profiles._environment("claude", runtime)
            self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(config))
            self.assertEqual(env["HOME"], str(self.operator))
            self.assertTrue(
                not any(
                    key in env
                    for key in (
                        "ANTHROPIC_API_KEY",
                        "OPENAI_API_KEY",
                        "CLAUDE_CODE_OAUTH_TOKEN",
                        "OPENCODE_API_KEY",
                    )
                )
            )
            runtime = self.root / "runtime-opencode"
            runtime.mkdir()
            env = cli_profiles._environment("opencode", runtime)
            self.assertEqual(env["XDG_DATA_HOME"], str(data))
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotIn("OPENCODE_API_KEY", env)
            self.assertEqual(cli_profiles.validate_model("opencode", "opencode-go/example"), None)

    def test_claude_observed_oauth_and_matching_profile(self):
        config = str(self.operator / ".claude")
        env = {"CLAUDE_CONFIG_DIR": config}
        for method in ("claudeAiOauth", "claude.ai", "oauth_token"):
            status = {"loggedIn": True, "authMethod": method, "configDirectory": config}
            cli_profiles._claude_auth_status(
                self.cwd, env, lambda *args: json.dumps(status).encode()
            )

    def test_native_directory_rejects_group_writable_or_relative(self):
        directory = self.operator / ".claude"
        directory.chmod(0o770)
        with self.assertRaises(cli_profiles.NativeLoginRequired):
            cli_profiles._owned_directory(directory)
        with self.assertRaises(cli_profiles.NativeLoginRequired):
            cli_profiles._owned_directory("relative")

    def test_opencode_v2_custom_database_and_in_memory_rejection(self):
        runtime = self.root / "runtime-db"
        runtime.mkdir()
        env = cli_profiles._environment("opencode", runtime)
        with patch.dict(os.environ, {"OPENCODE_DB": "custom.db"}):
            command = cli_profiles._opencode_command("2.6.7", "openai/example", env, runtime)
            self.assertIn("--standalone", command)
            self.assertIn("--archived", command)
            self.assertEqual(env["OPENCODE_DB"], str(self.native_data / "opencode/custom.db"))
        other = self.root / "runtime-db-2"
        other.mkdir()
        env = cli_profiles._environment("opencode", other)
        with patch.dict(os.environ, {"OPENCODE_DB": ":memory:"}):
            with self.assertRaises(cli_profiles.NativeLoginRequired):
                cli_profiles._opencode_command("2.6.7", "openai/example", env, other)

    def test_process_timeout_and_cancellation(self):
        self.executable("claude", "import time; time.sleep(20)")
        with self.assertRaisesRegex(RuntimeError, "timeout"):
            self.call("claude", timeout=0.1)
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            self.call("claude", cancelled=iter([False, False, False, True]).__next__)

    def test_claude_rejects_bad_event_streams(self):
        for data in (
            [],
            CLAUDE[:-1],
            [*CLAUDE, CLAUDE[-1]],
            [*CLAUDE[:-1], dict(CLAUDE[-1], subtype="error_max_turns")],
            [*CLAUDE[:-1], dict(CLAUDE[-1], is_error=True)],
            [*CLAUDE[:-1], dict(CLAUDE[-1], stop_reason="max_tokens")],
            [*CLAUDE[:-1], dict(CLAUDE[-1], result="")],
            [
                CLAUDE[0],
                {"type": "assistant", "message": {"content": [{"type": "tool_use"}]}},
                CLAUDE[-1],
            ],
            [CLAUDE[0], {"type": "user"}, CLAUDE[-1]],
            [dict(CLAUDE[0], tools=["Bash"]), *CLAUDE[1:]],
            [dict(CLAUDE[0], mcp_servers=[{"name": "unexpected"}]), *CLAUDE[1:]],
        ):
            with self.subTest(data=data), self.assertRaises((RuntimeError, ValueError)):
                cli_profiles._claude_receipt(events(*data))

    def test_opencode_rejects_bad_event_streams(self):
        for data in (
            [],
            OPEN[:-1],
            [*OPEN, OPEN[-1]],
            OPEN[1:],
            [OPEN[0], OPEN[-1]],
            [*OPEN[:-1], dict(OPEN[-1], sessionID="different")],
            [*OPEN[:-1], dict(OPEN[-1], part=dict(OPEN[-1]["part"], reason="length"))],
            [OPEN[0], openevent("tool_use", {"type": "tool"}), *OPEN[1:]],
            [OPEN[0], openevent("error", {"type": "error"}), *OPEN[1:]],
        ):
            with self.subTest(data=data), self.assertRaises((RuntimeError, ValueError)):
                cli_profiles._opencode_receipt(events(*data))
