"""The Swing board's ``swing-head`` part (#1834 N7): the regime as the board prints it, and its one reader."""
from __future__ import annotations

import gzip
import json

from revenuechaser.core import v2_parts
from revenuechaser.module_swing_potential import head

PAYLOAD = {"regime": "RISK-OFF", "data_as_of": "2026-12-08", "candidates": [{"ticker": "AAA"}],
           "summary": {"regime": "RISK-OFF", "spy_price": 724.36, "spy_sma200": 732.84,
                       "spy_missing": False, "spy_3m_return": 1.2}}


def test_the_part_carries_the_regime_its_inputs_and_the_data_day():
    assert head.part(PAYLOAD) == {"swing-head": {"regime": "RISK-OFF", "spy_price": 724.36, "spy_sma200": 732.84,
                                                 "spy_missing": False, "data_as_of": "2026-12-08"}}


def test_the_part_carries_no_flag_that_nothing_sets():
    """``spy_stale`` was read by two screens and the freeze, and no code set it for SPY (#3082)."""
    assert "spy_stale" not in head.SUMMARY_KEYS


def test_no_payload_is_a_part_with_no_regime():
    assert head.part(None)["swing-head"]["regime"] is None


def test_the_reader_returns_what_the_board_wrote(tmp_path):
    html = tmp_path / "swing_potential_latest.html"
    envelope = {"board": "module_swing_potential", "run_id": "r1", "data_asof": "2026-12-08"}
    for path, gz in v2_parts.build_all(html, envelope, head.part(PAYLOAD)).items():
        path.write_bytes(gz)
    assert head.read(html) == head.part(PAYLOAD)["swing-head"]


def test_the_default_path_is_the_boards_page_at_call_time(tmp_path, monkeypatch):
    from revenuechaser.module_swing_potential import config
    html = tmp_path / "swing_potential_latest.html"
    monkeypatch.setattr(config, "SWING_LATEST", html)
    envelope = {"board": "module_swing_potential", "run_id": "r1", "data_asof": "2026-12-08"}
    for path, gz in v2_parts.build_all(html, envelope, head.part(PAYLOAD)).items():
        path.write_bytes(gz)
    assert head.read()["regime"] == "RISK-OFF"


def test_the_summary_word_wins_as_in_the_board_header():
    payload = {**PAYLOAD, "regime": None}
    assert head.part(payload)["swing-head"]["regime"] == "RISK-OFF"


def test_no_part_file_or_a_broken_one_reads_as_none(tmp_path):
    html = tmp_path / "swing_potential_latest.html"
    assert head.read(html) is None
    v2_parts.part_path(html, head.KEY).write_bytes(b"not gzip")
    assert head.read(html) is None
    v2_parts.part_path(html, head.KEY).write_bytes(gzip.compress(json.dumps({"data": []}).encode()))
    assert head.read(html) is None


def test_the_part_regime_is_the_header_regime_with_spy_there_or_missing():
    """One resolver (Grok PR review, #2101): the tile prints the regime the board header prints, SPY missing too."""
    import re

    from revenuechaser.module_swing_potential import report

    for flags in ({}, {"spy_missing": True}):
        for word in ("RISK-ON", "RISK-OFF", None, "SIDEWAYS"):
            summary = {**PAYLOAD["summary"], **flags, "regime": word}
            shown = re.search(r"Regime ([^<]+)</span>", report._summary_html(summary)).group(1)
            stored = head.part({**PAYLOAD, "regime": None, "summary": summary})["swing-head"]["regime"]
            assert (stored or "—") == shown, (flags, word)
