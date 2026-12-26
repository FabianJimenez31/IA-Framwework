"""Adapter protocol, path confinement and subprocess lifecycle."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.harness.autonomy import adapters


class TestAdapters(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cwd = self.root / "worker"
        self.cwd.mkdir()

    def invoke(self, profile="fake", path="src/task.txt", **kwargs):
        options = dict(
            prompt=json.dumps({"goal": "hello", "claims": [path]}),
            cwd=self.cwd,
            timeout=5,
            readonly=False,
            cancelled=lambda: False,
        )
        return adapters.run(profile, **{**options, **kwargs})

    def test_fake_is_deterministic_and_never_overwrites(self):
        self.invoke()
        self.assertEqual((self.cwd / "src/task.txt").read_text(), "hello\n")
        self.assertEqual(self.invoke(readonly=True)["text"], "APPROVE")
        with self.assertRaises(RuntimeError):
            self.invoke()

    def test_rejects_unsafe_paths_and_bad_input(self):
        (self.cwd / "link").symlink_to(self.root)
        for path in (
            "link/oops",
            ".git/config",
            "/tmp/no",
            "../oops",
            "a/../b",
            "./b",
            "a//b",
            "",
            ".GIT/hooks/x",
            "a\\b",
        ):
            with self.subTest(path=path), self.assertRaises(RuntimeError):
                self.invoke(path=path)
        self.assertFalse((self.root / "oops").exists())
        for extra in (
            dict(prompt="{}"),
            dict(cancelled=lambda: True),
            dict(timeout=0),
            dict(profile="unsupported"),
            dict(timeout=float("nan")),
        ):
            with self.assertRaises(RuntimeError):
                self.invoke(**extra)

    def test_cli_requires_isolation(self):
        with patch.dict(os.environ, {"PRODUCTION_PASSWORD": "sensitive"}):
            cmd = adapters._command(self.cwd, True)
            self.assertNotIn("PRODUCTION_PASSWORD", adapters._environment())
        self.assertIn("--ephemeral", cmd)
        self.assertIn("--strict-config", cmd)
        self.assertIn("never", cmd)
        self.assertIn("permissions.task.network.enabled=false", cmd)
        self.assertNotIn("danger-full-access", cmd)
        self.assertNotIn('="write"', " ".join(cmd))
        self.assertIn('="write"', " ".join(adapters._command(self.cwd, False)))
        (self.cwd / ".codex").mkdir()
        with self.assertRaises(RuntimeError):
            self.invoke("codex")

    def _child(self, code, **kwargs):
        with patch.object(adapters, "_command", return_value=[sys.executable, "-I", "-c", code]):
            return self.invoke("codex", **kwargs)

    def test_final_text_and_usage_only(self):
        events = [
            {"type": "item.completed", "item": {"type": "reasoning", "text": "private"}},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "APPROVE"}},
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 5, "output_tokens": 2, "extra": "private"},
            },
        ]
        lines = "\n".join(map(json.dumps, events))
        receipt = self._child(f"import sys; assert 'hello' in sys.stdin.read(); print({lines!r})")
        self.assertEqual(
            receipt, {"text": "APPROVE", "usage": {"input_tokens": 5, "output_tokens": 2}}
        )

    def test_missing_failed_malformed_or_oversize(self):
        for code in (
            "pass",
            "print('sensitive')",
            "raise SystemExit(3)",
            "print('xxx' * 20000)",
            "print('[]')",
            'print(\'{"type":"turn.failed"}\')',
        ):
            with self.subTest(code=code), self.assertRaises(RuntimeError) as error:
                with patch.object(adapters, "_MAX_BYTES", 1024):
                    self._child(code)
            self.assertNotIn("sensitive", str(error.exception))

    def test_timeout_and_cancel_bound_child_lifetime(self):
        for options in [dict(timeout=0.10), dict(cancelled=iter([False, False, True]).__next__)]:
            start = time.monotonic()
            with self.assertRaisesRegex(RuntimeError, "cancelled|timeout"):
                self._child("import time; time.sleep(10)", **options)
            self.assertLess(time.monotonic() - start, 3)
