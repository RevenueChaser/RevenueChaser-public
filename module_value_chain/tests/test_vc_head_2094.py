"""#2094: the ``vc-head`` part (plan claude-coordinator board_value_chain/plans/archived/2026-12-13_0950_claude-b_vc-head-part-plan.md
v2, H1-H3 and H8). The tiles, notes and help sentences of v1's page and of v2's part come from one function each, so
the two cannot drift; the part is an allowlist, so ``private_review`` never reaches a page."""
from __future__ import annotations

import gzip
import json

from revenuechaser.core import v2_envelope
from revenuechaser.module_value_chain import engine, report


def _edge(relation):
    return {"src": "A", "dst_ticker": "B", "relation": relation}


# Every branch v1 has: pending from fetch, misses and no CIK, precision failing its gate, kept, profile_hidden.
P1 = {"filings": [{}] * 1234, "edges": [_edge("supplier")] * 3 + [_edge("customer")] * 2 + [_edge("mention")],
      "universe_total": 5326, "pending": None, "fetch": {"pending": 7}, "corpus": "layer", "misses": 2, "no_cik": 1,
      "precision": {"n": 194, "tp": 166, "fp": 28, "precision": 0.625, "lower_bound": 0.555, "passes": False,
                    "status": "fail", "links": 8304, "covered": 194},
      "kept": True, "profile_hidden": 12, "private_review": [{"key": "SECRET CO"}],
      "theme_catalog": {"run:t1": {"label": "Chips", "level": "coarse", "parent": None}}}
# Nothing measured, the EDGAR corpus, a zero pending that must not fall back to fetch's.
P2 = {"filings": [], "edges": [], "universe_total": 0, "pending": 0, "fetch": {"pending": 9}, "corpus": "chain_filings",
      "precision": None}
# A precision with no lower bound and no pair count.
P3 = {"precision": {"precision": 0.9, "lower_bound": None, "passes": True}}

# v1's HTML for these payloads, captured from main 097dc73f before the split; the thousands commas came with #3452.
V1_TILES = {
    "P1": '<div class="stat"><div class="v">1,234</div><div class="l">Filings</div><div class="d">latest annual report</div></div><div class="stat"><div class="v">5</div><div class="l">Links drawn</div><div class="d">supplier / customer links served · 8,304 distinct pairs</div></div><div class="stat"><div class="v">5,326</div><div class="l">Universe</div><div class="d">operating companies, no market-cap floor</div></div><div class="stat"><div class="v">7</div><div class="l">Pending</div><div class="d">not in the SEC layer yet · 2 with no 10-K / 20-F · 1 with no CIK</div></div><div class="stat warn"><div class="v">62%</div><div class="l">Precision</div><div class="d">hand-checked n=194 · lower bound 56% · gate 70% · labels cover 194 of 8,304 distinct pairs</div></div>',  # noqa: E501
    "P2": '<div class="stat"><div class="v">0</div><div class="l">Filings</div><div class="d">latest annual report</div></div><div class="stat"><div class="v">0</div><div class="l">Links drawn</div><div class="d">supplier / customer links served</div></div><div class="stat"><div class="v">0</div><div class="l">Universe</div><div class="d">operating companies, no market-cap floor</div></div><div class="stat"><div class="v">0</div><div class="l">Pending</div><div class="d">not yet fetched</div></div><div class="stat"><div class="v">—</div><div class="l">Precision</div><div class="d">not measured</div></div>',  # noqa: E501
    "P3": '<div class="stat"><div class="v">0</div><div class="l">Filings</div><div class="d">latest annual report</div></div><div class="stat"><div class="v">0</div><div class="l">Links drawn</div><div class="d">supplier / customer links served</div></div><div class="stat"><div class="v">0</div><div class="l">Universe</div><div class="d">operating companies, no market-cap floor</div></div><div class="stat"><div class="v">0</div><div class="l">Pending</div><div class="d">not yet fetched</div></div><div class="stat"><div class="v">90%</div><div class="l">Precision</div><div class="d">hand-checked n=0 · no lower bound · gate 70%</div></div>',  # noqa: E501
}
V1_NOTES_P1 = '<div class="note">⚠ Edges from an earlier run: the last sync found none, so the board shows the stored ones.</div><div class="note">⚠ Profile relationships not yet verified: 12 links read from company profiles are hidden until a hand-checked sample clears them. The board shows the customers each filing tags in its XBRL.</div><div class="note">⚠ A link is what the filing states, not a confirmed relationship: read its source line before relying on one.</div>'  # noqa: E501


def test_v1_tiles_and_notes_are_unchanged_by_the_split():
    for name, payload in (("P1", P1), ("P2", P2), ("P3", P3)):
        assert report._summary_html(payload) == V1_TILES[name], name
    assert report._status_notes(P1) == V1_NOTES_P1


def test_the_part_carries_the_strings_v1_draws():
    head = report.v2_head_part(P1)["vc-head"]
    assert [t["value"] for t in head["tiles"]] == ["1,234", "5", "5,326", "7", "62%"]
    assert [t["label"] for t in head["tiles"]] == ["Filings", "Links drawn", "Universe", "Pending", "Precision"]
    assert [t["warn"] for t in head["tiles"]] == [False, False, False, False, True]
    assert head["tiles"][3]["detail"] == "not in the SEC layer yet · 2 with no 10-K / 20-F · 1 with no CIK"
    assert len(head["notes"]) == 3 and head["notes"][0].startswith("Edges from an earlier run")
    assert head["help"]["fetch"].startswith("Fetch reads the filings the SEC service has stored")
    assert report.help_sentences(P2)["fetch"].startswith("Fetch (EDGAR) downloads")
    assert report.head_tiles(P2)[3]["value"] == "0"          # a zero pending is not replaced by fetch's 9


def test_the_part_is_an_allowlist():
    head = report.v2_head_part(P1)["vc-head"]
    assert set(head) == {"tiles", "notes", "help", "filters"}
    assert all(set(t) == {"value", "label", "detail", "warn"} for t in head["tiles"])
    assert set(head["help"]) == {"profile", "fetch"}
    assert set(head["filters"]) == {"board", "earnings_mode", "themes", "indexes", "index_labels"}
    assert head["filters"]["themes"] == P1["theme_catalog"]
    text = json.dumps(head)
    assert "SECRET CO" not in text and "private_review" not in text and "tp" not in head["tiles"][4]


def test_the_part_carries_the_health_v1_draws_its_banner_from():
    health = {"provider": "SEC EDGAR", "calls": 10, "failed": 2, "auth_error": None,
              "failures": [{"endpoint": "AAA.1", "error": "timeout"}, {"endpoint": "BBB.1", "error": "timeout"}]}
    part = report.v2_head_part({**P1, "provider_health": health})["vc-head"]["provider_health"]
    assert part == {**health, "failures": health["failures"][:1]}
    assert report.provider_health_html(part) == report.provider_health_html(health) != ""
    assert "provider_health" not in report.v2_head_part(P1)["vc-head"]      # a Refresh


def test_the_part_stays_under_the_widget_line():
    catalog = {f"emb-2026-11-17T15:21:26+00:00:f{i}": {"label": f"Theme number {i}", "level": "fine",
                                                     "parent": f"emb-2026-11-17T15:21:26+00:00:m{i // 5}"}
               for i in range(200)}
    head = report.v2_head_part({**P1, "theme_catalog": catalog})["vc-head"]
    size = len(gzip.compress(json.dumps(head).encode()))
    assert v2_envelope.part_verdict("vc-head", size) == "ok", size


def test_a_refresh_payload_keeps_what_the_part_reads(rawstore_tmp_db, monkeypatch):
    def _boom(*a, **k):  # pragma: no cover - must not run
        raise AssertionError("a Refresh must not fetch")
    monkeypatch.setattr(engine.edgar_text, "fetch_filing", _boom)
    payload = engine.run(no_fetch=True, tickers=["NVDA"])
    for key in ("theme_catalog", "precision", "filings", "edges", "corpus", "misses", "no_cik", "pending", "fetch"):
        assert key in payload, key
    assert set(report.v2_head_part(payload)["vc-head"]) == {"tiles", "notes", "help", "filters"}
