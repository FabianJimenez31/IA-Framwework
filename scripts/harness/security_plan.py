"""Security inputs from the same paths as CI lanes. Never inspect the worktree."""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from scripts.harness import ci_lanes

MAX_FILE = 10 * 1024 * 1024  # Existing pre-push file limit.
MAX_TOTAL = 64 * 1024 * 1024
MAX_PATHS = 4096
MAX_STAGE_FILES = 256
MAGIC = (b"MZ", b"%PDF-", b"PK\x03\x04", b"PK\x05\x06", b"{\\rtf", b"\x7fELF")
LFS = b"version https://git-lfs.github.com/spec/v1"


class Incomplete(Exception):
    """A control cannot establish coverage. Only fixed reason codes reach the UI."""


@dataclass
class Plan:
    base: str
    head: str
    lanes: tuple[str, ...]
    changed: int
    review: bool = False
    av: dict[str, bytes] = field(default_factory=dict)
    deps: dict[str, bytes] = field(default_factory=dict)
    iac: dict[str, bytes] = field(default_factory=dict)

    def scope(self) -> dict:
        return {
            "changed": self.changed,
            "lanes": list(self.lanes),
            "review": self.review,
            "av": len(self.av),
            "deps": len(self.deps),
            "iac": len(self.iac),
        }


def _git(*args: str, data: bytes = b"") -> bytes:
    try:
        return subprocess.run(
            ["git", "--literal-pathspecs", *args],
            input=data,
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise Incomplete("GIT_UNAVAILABLE") from exc


def _resolve(ref: str) -> str:
    if not ref or ref == ci_lanes.ZERO_SHA:
        raise Incomplete("DIFF_UNAVAILABLE")
    return _git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def _read_blobs(tree: str, paths: Iterable[str]) -> dict[str, bytes]:
    """One size check and a batch read, scoped to changed paths and companion locks."""
    names = sorted(set(paths))
    if len(names) > MAX_PATHS:
        raise Incomplete("TOO_MANY_FILES")
    entries = []
    total = 0
    for offset in range(0, len(names), 96):
        chunk = names[offset : offset + 96]
        listing = _git("ls-tree", "-lz", "--full-name", tree, "--", *chunk)
        for line in listing.split(b"\0"):
            if not line:
                continue
            info, raw = line.split(b"\t", 1)
            mode, kind, oid, size = info.split()
            if kind == b"tree":
                continue  # A former file became a directory; its new children are in the diff.
            if mode not in (b"100644", b"100755") or kind != b"blob":
                raise Incomplete("UNSUPPORTED_GIT_ENTRY")
            if int(size) > MAX_FILE:
                raise Incomplete("FILE_TOO_LARGE")
            total += int(size)
            if total > MAX_TOTAL:
                raise Incomplete("BATCH_TOO_LARGE")
            entries.append((os.fsdecode(raw), oid, int(size)))
    if not entries:
        return {}
    batch = _git("cat-file", "--batch", data=b"".join(oid + b"\n" for _, oid, _ in entries))
    blobs = {}
    pos = 0
    for name, oid, size in entries:
        header = oid + b" blob " + str(size).encode() + b"\n"
        if not batch.startswith(header, pos):
            raise Incomplete("MISSING_GIT_BLOB")
        pos += len(header)
        blobs[name] = batch[pos : pos + size]
        pos += size
        if batch[pos : pos + 1] != b"\n" or blobs[name].startswith(LFS):
            raise Incomplete("UNRESOLVED_BLOB")
        pos += 1
    return blobs


def needs_antivirus(path: PurePosixPath, content: bytes, rules: dict) -> bool:
    if path.suffix.lower() in rules["antivirus_extensions"]:
        return True
    if {part.lower() for part in path.parts[:-1]}.intersection(rules["external_dirs"]):
        return True
    if b"\0" in content or content.lstrip()[:8].startswith(MAGIC):
        return True
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _requires_review(path: str, config: ci_lanes.LaneConfig) -> bool:
    lowered = path.lower()
    return (
        path in config.pipeline_paths
        or lowered.startswith(tuple(config.security["review_prefixes"]))
        or PurePosixPath(lowered).name in config.security["review_files"]
    )


def _is_lock(name: str, locks: set[str]) -> bool:
    return name in locks or bool(re.fullmatch(r"requirements(?:[-.][\w.-]+)?\.txt", name))


def build_plan(base: str, head: str = "HEAD", *, staged: bool = False) -> Plan:
    config = ci_lanes.load_config()
    rules = config.security
    if not rules:
        raise Incomplete("MISSING_SECURITY_RULES")
    if staged:
        head = _git("write-tree").decode().strip()
        try:
            base = _resolve("HEAD")
        except Incomplete:
            # Only an unborn branch can legitimately use the empty tree.
            ref = _git("symbolic-ref", "HEAD").decode().strip()
            if _git("for-each-ref", "--format=%(refname)", ref).strip():
                raise
            base = _git("mktree").decode().strip()
    else:
        base, head = _resolve(base), _resolve(head)
    paths = ci_lanes.changed_files(base, head)
    if paths is None:
        raise Incomplete("DIFF_UNAVAILABLE")
    plan = Plan(base, head, ci_lanes.ci_lanes(paths, config), len(paths))
    plan.review = any(_requires_review(s, config) for s in paths)

    manifests = rules["manifests"]
    locks = {lock for family in manifests.values() for lock in family}
    companions = {
        s: [str(PurePosixPath(s).with_name(lock)) for lock in manifests[PurePosixPath(s).name]]
        for s in paths
        if PurePosixPath(s).name in manifests
    }
    # A removed lock is not a clean scan if the corresponding manifest remains.
    owners = {
        s: [
            str(PurePosixPath(s).with_name(name))
            for name, family in manifests.items()
            if PurePosixPath(s).name in family
        ]
        for s in paths
        if PurePosixPath(s).name in locks
    }
    related = {p for group in (*companions.values(), *owners.values()) for p in group}
    blobs = _read_blobs(head, set(paths) | related)
    for s in paths:
        if s not in blobs:
            if any(owner in blobs for owner in owners.get(s, ())):
                raise Incomplete("REMOVED_LOCK")
            continue  # Deletions still count for lanes, review and Git history.
        path, content = PurePosixPath(s), blobs[s]
        if needs_antivirus(path, content, rules):
            plan.av[s] = content
        if any(fnmatch.fnmatchcase(path.name.lower(), pat) for pat in rules["iac"]):
            plan.iac[s] = content
        if _is_lock(path.name, locks):
            plan.deps[s] = content
        if s in companions:
            found = [lock for lock in companions[s] if lock in blobs]
            if not found:
                raise Incomplete("MISSING_LOCK")
            plan.deps.update({lock: blobs[lock] for lock in found})
    if len(plan.deps) + len(plan.iac) > MAX_STAGE_FILES:
        raise Incomplete("TOO_MANY_INPUTS")
    return plan
