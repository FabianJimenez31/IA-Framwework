"""Optional aggregate prioritization of *existing* findings. Never grants an approval."""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
import subprocess
import time
import zlib
from datetime import date, datetime, timezone
from pathlib import Path

# Fixed public bulk sources: no package name, path, URL or vulnerability is queried.
FEEDS = {
    "kev.json": "https://raw.githubusercontent.com/cisagov/kev-data/main/"
    "known_exploited_vulnerabilities.json",
    "epss.csv.gz": "https://epss.empiricalsecurity.com/epss_scores-current.csv.gz",
}
CVE = re.compile(r"CVE-\d{4}-\d{4,}")
MAX_DOWNLOAD = 16 * 1024 * 1024


def _feed(root: Path, name: str, ci: bool) -> bytes:
    file = root / name
    if ci:
        subprocess.run(
            [
                "curl",
                "-q",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--fail",
                "--silent",
                "--location",
                "--max-time",
                "15",
                "--max-filesize",
                str(MAX_DOWNLOAD),
                "--output",
                str(file),
                FEEDS[name],
            ],
            check=True,
            capture_output=True,
            timeout=18,
        )
    if file.stat().st_size > MAX_DOWNLOAD or not 0 <= time.time() - file.stat().st_mtime < 172800:
        raise ValueError("STALE_FEED")
    return file.read_bytes()


def _known(data: bytes, cves: set[str]) -> int:
    feed = json.loads(data)
    listed = {row["cveID"] for row in feed["vulnerabilities"]}
    if not listed or len(listed) != feed["count"] or not all(map(CVE.fullmatch, listed)):
        raise ValueError("BAD_CATALOG")
    return len(listed & cves)


def _scores(data: bytes, cves: set[str]) -> dict:
    with gzip.open(io.BytesIO(data), "rt", encoding="utf8") as stream:
        header = stream.readline(256)
        day = date.fromisoformat(header.split("score_date:")[1][:10])
        if not 0 <= (datetime.now(timezone.utc).date() - day).days <= 2:
            raise ValueError("STALE_EPSS")
        scores = {}
        reader = csv.DictReader(stream)
        if not {"cve", "epss"}.issubset(reader.fieldnames or []):
            raise ValueError("BAD_EPSS_COLUMNS")
        for number, row in enumerate(reader):
            if number > 1500000:
                raise ValueError("BAD_EPSS_SIZE")
            if row["cve"] in cves:
                score = float(row["epss"])
                if not 0 <= score <= 1:
                    raise ValueError("BAD_SCORE")
                scores[row["cve"]] = score
    return {"epss_covered": len(scores), "max_epss": max(scores.values(), default=None)}


def enrich(advisories: list, root: Path, *, ci: bool) -> dict:
    identifiers = set()
    for advisory in advisories:
        if isinstance(advisory, dict):
            identifiers.add(str(advisory.get("id", "")))
            aliases = advisory.get("aliases")
            if isinstance(aliases, list):
                identifiers.update(str(item) for item in aliases)
    cves = set(filter(CVE.fullmatch, identifiers))
    summary = {
        "malicious": sum(i.startswith("MAL-") for i in identifiers),
        "cves": len(cves),
        "kev": None,
        "epss_covered": None,
        "max_epss": None,
    }
    if not cves:
        return summary
    # An advisory already blocks the preflight. An unavailable source is "unknown",
    # never a clean result, and cannot cancel a finding in the other feed.
    errors = (
        KeyError,
        IndexError,
        ValueError,
        EOFError,
        OSError,
        TypeError,
        subprocess.SubprocessError,
        csv.Error,
        zlib.error,
    )
    try:
        summary["kev"] = _known(_feed(root, "kev.json", ci), cves)
    except errors:
        pass
    try:
        summary.update(_scores(_feed(root, "epss.csv.gz", ci), cves))
    except errors:
        pass
    return summary
