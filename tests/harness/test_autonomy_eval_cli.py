"""Exercise the public command including its JSON-only error contract."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from scripts.harness.autonomy.eval_cli import main

FIXTURES = Path(__file__).resolve().parents[2] / "examples/autonomy"
REVISIONS = ["--candidate-sha", "a" * 40, "--policy-sha", "b" * 40]
SUITE = ["--suite", str(FIXTURES / "suite.json")]
ROWS = ["--observations", str(FIXTURES / "observations.json")]
BASELINE = ["--baseline", str(FIXTURES / "baseline.json")]


class EvalCLI(unittest.TestCase):
    def invoke(self, args, expected):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            self.assertEqual(main(args), expected)
        self.assertEqual(errors.getvalue(), "")
        self.assertNotIn("private-input", output.getvalue())
        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], ("pass", "fail", "inconclusive")[expected])
        return result

    def test_examples(self):
        self.invoke(REVISIONS + SUITE + ROWS, 0)
        result = self.invoke(REVISIONS + SUITE + ROWS + BASELINE, 0)
        self.assertEqual(result["summary"]["delta"], 0)

    def test_bad_arguments_and_paths_are_redacted(self):
        for args in [
            [],
            SUITE + ROWS,
            REVISIONS + SUITE,
            REVISIONS + SUITE + ROWS + ["--private-input"],
            REVISIONS + SUITE + ROWS + ["--timeout", "1"],
            REVISIONS + ["--executables", "/private-input"] + ROWS,
            REVISIONS + ["--executables", "/private-input"] + BASELINE,
            REVISIONS + ["--executables", "/private-input"] + SUITE + ROWS,
            REVISIONS + ["--suite", "/private-input"] + ROWS,
            REVISIONS + ["--suite", str(FIXTURES)] + ROWS,
        ]:
            with self.subTest(args=args):
                self.invoke(args, 2)

    def test_duplicate_keys_invalid_json_and_failed_case(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "private-input.json"
            args = REVISIONS + SUITE + ["--observations", str(path)]
            for text in ("[", '[{"cost":1,"cost":2}]', "[NaN]", "null"):
                path.write_text(text)
                self.invoke(args, 2)
            path.write_text(
                (FIXTURES / "observations.json").read_text().replace("ok", "private-input")
            )
            self.invoke(args, 1)

    @unittest.skipUnless(os.name == "posix", "002 checks require POSIX")
    def test_executable_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder).resolve()
            script = directory / "check"
            script.write_text("#!/bin/sh\necho private-input\nexit 0\n")
            script.chmod(0o700)
            args = REVISIONS + ["--executables", str(directory)]
            self.invoke(args, 0)
            self.invoke(args + ["--timeout", "0"], 2)
            script.write_text("#!/bin/sh\nexit 1\n")
            self.invoke(args, 1)
