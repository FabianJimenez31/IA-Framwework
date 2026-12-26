"""Keep Git and the policy outside each disposable worker's file view."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from .evaluation import evaluate
from .manifest import MAX_TEXT, digest, reject, unique

AUDIT = Path(__file__).resolve().parents[1] / "security_audit.py"


class Rejected(ValueError):
    """A bounded, non-sensitive failure reason."""


class Candidates:
    """Write trees through a private index, never the operator's index or HEAD."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.env = {
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_LITERAL_PATHSPECS": "1",
            "GIT_AUTHOR_NAME": "IA Framework",
            "GIT_COMMITTER_NAME": "IA Framework",
            "GIT_AUTHOR_EMAIL": "runner@example.invalid",
            "GIT_COMMITTER_EMAIL": "runner@example.invalid",
        }
        if self.git("rev-parse", "--show-toplevel") != str(self.root):
            raise Rejected("run from trusted repository root")

    def git(self, *args, data=None, index=None, raw=False):
        env = dict(self.env)
        if index:
            env["GIT_INDEX_FILE"] = index
        result = subprocess.run(
            ["git", *args],
            cwd=self.root,
            env=env,
            input=data,
            capture_output=True,
            check=True,
            timeout=30,
        )
        return result.stdout if raw else result.stdout.decode().strip()

    def check_spec(self, manifest):
        rev = manifest["source_revision"]
        if self.git("cat-file", "-t", rev) != "commit":
            raise Rejected("invalid_source")
        for file in ("spec.md", "plan.md", "tasks.md"):
            path = "specs/" + manifest["spec"] + "/" + file
            value = self.read(rev, path)
            if not value or len(value.strip()) < 50:
                raise Rejected("incomplete_spec")

    def entry(self, rev, path):
        item = self.git("ls-tree", "-z", rev, "--", path, raw=True)
        if not item:
            return None
        meta, name = item[:-1].split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        if name.decode() != path or kind != "blob" or mode not in {"100644", "100755"}:
            raise Rejected("unsafe_tree_entry")
        return mode, oid

    def read(self, rev, path):
        entry = self.entry(rev, path)
        if entry is None:
            return None
        oid = entry[1]
        if int(self.git("cat-file", "-s", oid)) > MAX_TEXT:
            raise Rejected("input_too_large")
        return self.git("cat-file", "blob", oid, raw=True).decode()

    def snapshot(self, base, task):
        files = {}
        for path in dict.fromkeys(task["claims"] + task.get("inputs", [])):
            value = self.read(base, path)
            if value is not None:
                files[path] = value
            elif path not in task["claims"]:
                raise Rejected("missing_input")
        if sum(len(v.encode()) for v in files.values()) > 768 * 1024:
            raise Rejected("input_too_large")
        return files

    def _commit(self, source, entries, message):
        with tempfile.TemporaryDirectory() as tmp:
            index = str(Path(tmp) / "index")
            self.git("read-tree", source, index=index)
            for path, (mode, oid) in sorted(entries.items()):
                self.git("update-index", "--add", "--cacheinfo", mode, oid, path, index=index)
            tree = self.git("write-tree", index=index)
        if self.git("rev-parse", source + "^{tree}") == tree:
            raise Rejected("empty_diff")
        return self.git("commit-tree", tree, "-p", source, "-m", message)

    def candidate(self, base, outputs, label):
        entries = {}
        for path, value in outputs.items():
            previous = self.entry(base, path)
            mode = previous[0] if previous else "100644"
            entries[path] = mode, self.git("hash-object", "-w", "--stdin", data=value.encode())
        sha = self._commit(base, entries, "Task " + label)
        actual = set(
            self.git("diff", "--name-only", "--no-renames", "-z", base, sha, raw=True)
            .decode()
            .rstrip("\0")
            .split("\0")
        )
        if not actual <= outputs.keys():
            raise Rejected("unexpected_change")
        # Pin the checkpoint against Git GC without creating or switching branches.
        self.git("update-ref", "refs/autonomy/candidates/" + sha, sha)
        return sha

    def screened_candidate(self, source, base, outputs, label, timeout):
        # Quarantine all unverified blobs, including candidates rejected for secrets.
        # Never check out or run worker code in the trusted repository.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.git("init", "-q", "--template=", str(root))
            objects = self.git("rev-parse", "--path-format=absolute", "--git-path", "objects")
            (root / ".git/objects/info/alternates").write_text(objects + "\n")
            quarantine = Candidates(root)
            sha = quarantine.candidate(base, outputs, label)
            report = quarantine.audit(source, sha, timeout=timeout)
            ref = "refs/autonomy/candidates/" + sha
            self.git(
                "fetch",
                "--no-tags",
                "--no-write-fetch-head",
                "--no-recurse-submodules",
                "--no-auto-maintenance",
                str(root),
                f"{ref}:{ref}",
            )
            return sha, report

    def compose(self, manifest, order, status, target=None):
        """Compose only successful transitive dependencies or the entire reviewed DAG."""
        specs = {t["id"]: t for t in manifest["tasks"]}
        tasks = {t["id"]: t for t in status["tasks"]}
        wanted = set(specs) if target is None else set(specs[target]["depends_on"])
        for name in reversed(order):
            if name in wanted:
                wanted.update(specs[name]["depends_on"])
        source = manifest["source_revision"]
        if not wanted:
            return source
        entries = {}
        for name in order:
            if name not in wanted:
                continue
            item = tasks[name]
            if item["status"] != "SUCCEEDED":
                raise Rejected("unreviewed_dependency")
            for path in specs[name]["claims"]:
                entry = self.entry(item["evidence"]["candidate_sha"], path)
                if not entry:
                    raise Rejected("missing_candidate_output")
                entries[path] = entry
        return self._commit(source, entries, "Reviewed tasks for " + manifest["id"])

    def audit(self, base, sha, timeout=120):
        proc = subprocess.run(
            [sys.executable, "-I", str(AUDIT), "audit", "--base", base, "--head", sha],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        report = json.loads(proc.stdout)
        if proc.returncode or report.get("revision") != sha or report.get("status") != "PASSED":
            raise Rejected("security_preflight_" + report.get("status", "unknown").lower())
        if report["scope"]["review"]:
            raise Rejected("protected_change")
        return report


def materialize(folder, inputs):
    for path, value in inputs.items():
        dest = folder / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(value.encode())


def collect(folder, inputs, claims):
    """Read only regular text, reject extra outputs and changed read-only inputs."""
    files = {}
    for path in folder.rglob("*"):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        name = path.relative_to(folder).as_posix()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_size > MAX_TEXT
            or (name not in inputs and name not in claims)
        ):
            raise Rejected("unexpected_output")
        value = path.read_bytes().decode()
        if "\0" in value or (name in claims and len(value.splitlines()) > 1000):
            raise Rejected("output_limit")
        files[name] = value
    if not set(claims) <= files.keys() or any(
        files.get(name) != value for name, value in inputs.items() if name not in claims
    ):
        raise Rejected("missing_output_or_modified_input")
    if sum(len(files[c].encode()) for c in claims) > 512 * 1024:
        raise Rejected("output_limit")
    return {c: files[c] for c in claims}


def accepts(check, text):
    try:
        if check["kind"] == "python":
            compile(text, "<candidate>", "exec", dont_inherit=True)
            return bool(text.strip())
        if check["kind"] == "json":
            json.loads(
                text, object_pairs_hook=unique, parse_constant=lambda _: reject("non-finite JSON")
            )
            return True
        if check["kind"] == "contains":
            return check["value"] in text
        return text == check["value"]
    except (ValueError, SyntaxError, RecursionError):
        return False


def assess(task, outputs, sha, policy, attempt):
    cases, rows = [], []
    for number, check in enumerate(task["checks"]):
        name = f"accept-{number}"
        ok = accepts(check, outputs[check["path"]])
        cases.append({"id": name, "outcome": "ok", "allowed_tools": []})
        rows.append(
            {
                "id": name,
                "outcome": "ok" if ok else "mismatch",
                "completed": True,
                "tools": [],
                "trial": 1,
                "retries": attempt - 1,
            }
        )
    suite = {"version": digest(task["checks"]), "cases": cases}
    return evaluate(suite, rows, candidate_sha=sha, policy_sha=policy)
