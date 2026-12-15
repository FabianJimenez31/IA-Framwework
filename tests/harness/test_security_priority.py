"""Offline synthetic feeds. Priority can never convert a match into a pass."""

import gzip
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts.harness import security_priority as priority

pytestmark = pytest.mark.unit

SAMPLE = "CVE-2099-0001"
DATE = datetime.now(timezone.utc).date().isoformat()
MATCHES = [{"id": "MAL-SAMPLE", "aliases": [SAMPLE]}, {"id": SAMPLE}, {"id": "CVE-2099-0002"}]


def epss(score=0.42, day=DATE):
    return gzip.compress(
        f"#model_version:fixture,score_date:{day}\ncve,epss\n{SAMPLE},{score}\n".encode()
    )


def test_bulk_download_does_not_query_a_package_or_identifier(tmp_path, monkeypatch):
    requests = []

    def fake(cmd, **kw):
        dest = Path(cmd[cmd.index("--output") + 1])
        requests.append(cmd[-1])
        assert SAMPLE not in str(cmd) and kw["timeout"] > 0
        assert dest.parent == tmp_path
        if dest.name == "kev.json":
            dest.write_text(json.dumps({"count": 1, "vulnerabilities": [{"cveID": SAMPLE}]}))
        else:
            dest.write_bytes(epss())

    monkeypatch.setattr(subprocess, "run", fake)
    result = priority.enrich(MATCHES, tmp_path, ci=True)
    assert requests == list(priority.FEEDS.values())
    assert result == {"malicious": 1, "cves": 2, "kev": 1, "epss_covered": 1, "max_epss": 0.42}
    assert SAMPLE not in str(result)


def test_no_cve_needs_no_external_requests(tmp_path, monkeypatch):
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    result = priority.enrich([{"id": "MAL-SAMPLE"}], tmp_path, ci=True)
    assert result["malicious"] == 1 and result["kev"] is None
    run.assert_not_called()


@pytest.mark.parametrize(
    "content", [b"bad", epss(day="2000-01-01"), epss(score=1.3), epss(score="nan")]
)
def test_bad_scores_and_old_catalog_are_unknown(tmp_path, content):
    catalog = tmp_path / "kev.json"
    catalog.write_text(json.dumps({"count": 1, "vulnerabilities": [{"cveID": SAMPLE}]}))
    os.utime(catalog, (0, 0))
    (tmp_path / "epss.csv.gz").write_bytes(content)
    result = priority.enrich(MATCHES, tmp_path, ci=False)
    assert result["kev"] is None and result["max_epss"] is None
    assert result["cves"] == 2 and result["malicious"] == 1


def test_incomplete_catalog_does_not_hide_other_feed(tmp_path):
    (tmp_path / "kev.json").write_text(
        json.dumps({"count": 2, "vulnerabilities": [{"cveID": SAMPLE}]})
    )
    (tmp_path / "epss.csv.gz").write_bytes(epss(0))
    result = priority.enrich(MATCHES, tmp_path, ci=False)
    assert result["kev"] is None
    assert result["max_epss"] == 0 and result["epss_covered"] == 1


def test_absent_sources_do_not_erase_a_detection(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired("curl", 15)))
    result = priority.enrich(MATCHES, tmp_path, ci=True)
    assert result["malicious"] == 1 and result["kev"] is None and result["max_epss"] is None
