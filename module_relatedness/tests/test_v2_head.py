"""What the Relatedness board writes for v2: the ``rel-head`` part beside its rows and peers, by a dashboard job only
(the board's v2 plan of 23 Dec 2026, PR A)."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from revenuechaser.app import dashboard, runners
from revenuechaser.core import reporting_common as rc
from revenuechaser.core import v2_envelope, v2_parts
from revenuechaser.core.html_safe import plain
from revenuechaser.module_relatedness import engine, report, v2_split
from revenuechaser.module_relatedness.tests.test_envelope_split_1760 import _payload

RUNS = [
    {},
    {"similarity": "embedding", "n_pairs": 12982060, "model": "m<x>", "writer": {"provider": "w", "model": "main"}},
    {"no_text": 1200, "short_text": 3, "shell": 44, "no_cik": 5, "no_parties": ["A"] * 1500, "pending": 1252},
    {"n": 0, "companies": [], "peers": {}},
]


def _read(path) -> dict:
    return json.loads(gzip.decompress(Path(path).read_bytes()))


def _head(**over) -> dict:
    return v2_split.head_part({**_payload(), **over})["rel-head"]


@pytest.mark.parametrize("over", RUNS)
def test_every_text_of_the_head_stands_on_v1s_page(over):
    page = plain(report.render_relatedness_dashboard({**_payload(), **over}).replace("><", "> <"))
    head = _head(**over)
    tiles = [t for tile in head["tiles"] for t in (tile["value"], tile["label"], *tile["lines"])]
    for text in [head["sync_text"], head["sub"], head["help"], *tiles]:
        assert text in page, text
    assert [t["key"] for t in head["tiles"]] == ["profiled", "pending", "universe", "pairs"]


def test_a_reason_without_a_name_is_left_out_and_each_other_one_is_a_line():
    assert _head()["tiles"][1]["lines"] == ["no SEC service read yet"]
    assert _head(**RUNS[2])["tiles"][1] == {
        "key": "pending", "value": "1,252", "label": "Pending",
        "lines": ["no SEC service read yet", "1,200 without filing text", "3 with too short a filing text",
                  "44 shell companies", "5 without a company record"]}
    assert _head(**RUNS[2])["tiles"][0]["lines"][1] == "1,500 name no customer, supplier or competitor"


def test_the_last_sync_is_amsterdam_time_with_its_day_winter_and_summer():
    assert _head(as_of="2026-12-27T21:15:00+00:00")["sync_text"] == "27 Dec 2026 22:15 Amsterdam"
    assert _head(as_of="2026-07-05T22:30:00+00:00")["sync_text"] == "6 Jul 2026 00:30 Amsterdam"


def test_every_count_of_the_head_has_its_thousands_comma():
    head = _head(n=5000, universe_total=5230)
    assert [t["value"] for t in head["tiles"]][::2] == ["5,000", "5,230"]
    assert "5,000 companies" in head["help"]


def test_the_head_carries_the_numbers_and_the_filters_the_page_script_has():
    head = _head(**RUNS[1])
    assert (head["visible_peers"], head["top_peers"], head["beyond_h"]) == (10, 25, 1)
    assert head["writer"] == "w/main" and _head()["writer"] is None
    assert head["method"] == "blend" and _head(similarity="tags")["method"] == "tags"
    assert head["filters"]["earnings_mode"] == "filter"
    assert head["filters"]["facets"] == ["index", "mc", "gics", "earnings"]     # no Theme here
    assert "provider_health" not in head


def test_the_health_banner_names_one_failure():
    health = {"provider": "yfinance", "calls": 9, "failed": 2, "failures": [{"path": "a"}, {"path": "b"}], "x": 1}
    assert _head(provider_health=health)["provider_health"] == {
        "provider": "yfinance", "calls": 9, "failed": 2, "auth_error": None, "failures": [{"path": "a"}]}


# ── who writes v2's files ──
@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setattr(runners, "RELATEDNESS_LATEST", tmp_path / "relatedness_latest.html")
    monkeypatch.setattr(runners, "RELATEDNESS_JSON", tmp_path / "relatedness" / "relatedness_latest.json")
    monkeypatch.setattr(runners, "RELATEDNESS_PEERS_DIR", tmp_path / "relatedness" / "peers")
    asked = []
    monkeypatch.setattr(engine, "run", lambda **kw: asked.append(kw) or _payload())
    return runners.RELATEDNESS_LATEST, asked


def test_a_job_writes_the_head_beside_the_rows(out):
    html, _ = out
    runners.run_relatedness(None, no_fetch=True)
    part, envelope = _read(v2_parts.part_path(html, "rel-head")), _read(v2_envelope.envelope_path(html))
    assert part["run_id"] == envelope["run_id"]
    assert part["data"] == _head()


@pytest.mark.parametrize("query", ["?refresh=1", ""])
def test_a_v1_page_load_leaves_v2s_files_alone(out, monkeypatch, query, rawstore_tmp_db):
    html, asked = out
    monkeypatch.setattr(dashboard, "_module_file", lambda mod: html)
    monkeypatch.setattr(dashboard, "_universe_loading", lambda mod: False)

    def v2_files() -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in html.parent.glob("*.v2.*")}

    runners.run_relatedness(None, no_fetch=True)
    before = v2_files()
    if not query:
        html.unlink()                                              # the self-heal of a missing page
    dashboard.app.config["TESTING"] = True
    assert dashboard.app.test_client().get(f"/view/module_relatedness{query}").status_code == 200
    assert len(asked) == 2 and len(before) > 3
    assert v2_files() == before
    assert rc.payload_path(html).exists() and html.exists()        # v1's own page and rows are written as before
