"""#1866: the Hiring tile, on companies above $200B only and outside the score. Offline."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core.tests.board_js import run_board_js
from revenuechaser.module_asymmetric_growth import hiring, report
from revenuechaser.module_asymmetric_growth.tests.test_ag_payload_route_380 import _card, _result
from revenuechaser.rcdata import read

QUARTERS = (date(2026, 9, 30), date(2026, 6, 30), date(2026, 3, 31), date(2025, 12, 31),
            date(2025, 9, 30), date(2025, 6, 30), date(2025, 3, 31), date(2024, 12, 31))
TODAY = date(2026, 12, 22)


@pytest.fixture
def store(monkeypatch):
    """``store(BIG=(newest, ...))`` serves those counts, the newest quarter first; a None is a missing quarter."""
    def serve(**counts):
        rows = [{"series_id": f"LCA_H1B.{t}", "obs_date": q, "value": float(v)}
                for t, values in counts.items() for q, v in zip(QUARTERS, values) if v is not None]
        monkeypatch.setattr(read, "market_series", lambda *a, prefix=None, **k: rows if prefix == "LCA_H1B." else [])
    return serve


def test_the_count_is_four_quarters_against_the_same_four_a_year_earlier(store):
    store(BIG=(40, 30, 20, 10, 20, 15, 10, 5))
    assert hiring.by_ticker(TODAY) == {"BIG": {"count": 100, "before": 50, "to": "2026-09-30"}}


def test_a_thin_or_missing_year_before_gives_no_change(store):
    store(THIN=(3, 0, 2, 1, 1, 1, 1, 1), NEW=(3, 0, 2, 1), HOLE=(3, 0, 2, 1, 9, None, 9, 9))
    got = hiring.by_ticker(TODAY)
    assert {t: (v["count"], v["before"]) for t, v in got.items()} == {
        "THIN": (6, None), "NEW": (6, None), "HOLE": (6, None)}


def test_no_count_without_four_quarters_or_with_none_filed(store):
    store(GAP=(5, None, 5, 5, 9, 9, 9, 9), LATE=(None, 5, 5, 5, 5), ZERO=(0,) * 8)
    assert hiring.by_ticker(TODAY) == {}


def test_counts_older_than_the_need_allows_are_not_shown(store):
    store(BIG=(40, 30, 20, 10))
    assert hiring.by_ticker(date(2027, 4, 18)) and not hiring.by_ticker(date(2027, 4, 19))      # 200 and 201 days


def test_a_store_that_cannot_be_read_leaves_the_board_as_it_was(monkeypatch, rawstore_tmp_db):
    def broken(*args, **kwargs):
        raise OSError("no store")
    monkeypatch.setattr(read, "market_series", broken)
    assert "hiring" not in report.board_payload(_result([_card("BIG", market_cap=3e11)]))


_SHOW = "setTier('all');\nconsole.log(JSON.stringify(Object.fromEntries(DATA.map(c => [c.ticker, cardHtml(c)]))));"


def _cards(tmp_path, hiring_counts):
    result = _result([_card("BIG", market_cap=200e9), _card("DOWN", market_cap=4e11), _card("NONE", market_cap=4e11),
                      _card("SAME", market_cap=4e11),
                      _card("SMALL", market_cap=199.9e9), _card("BLANK", market_cap=None)])
    payload = report.board_payload(result)
    if hiring_counts:
        payload["hiring"] = hiring_counts
    return run_board_js(report.render_asymmetric_growth_hunter_html(result), _SHOW, tmp_path, payload=payload)


def test_the_tile_is_drawn_from_200_billion_up(tmp_path, rawstore_tmp_db):
    counts = {"BIG": {"count": 26043, "before": 23382, "to": "2026-09-30"},
              "DOWN": {"count": 50, "before": 100, "to": "2026-09-30"},
              "SAME": {"count": 9999, "before": 10000, "to": "2026-09-30"},
              "SMALL": {"count": 9, "before": None, "to": "2026-09-30"}}
    cards = _cards(tmp_path, counts)
    assert '<div class="val">26,043</div><div class="chg up">+11.4%</div>' in cards["BIG"]
    assert '<div class="chg down">-50.0%</div>' in cards["DOWN"]
    assert '<div class="chg up">+0.0%</div>' in cards["SAME"]                                  # not "-0.0%" in red
    assert 'Hiring</div><div class="val">—</div>' in cards["NONE"]
    assert "Hiring" not in cards["SMALL"] and "Hiring" not in cards["BLANK"]


def test_no_tile_anywhere_while_the_store_holds_no_counts(tmp_path, rawstore_tmp_db):
    assert not any("Hiring" in card for card in _cards(tmp_path, None).values())
