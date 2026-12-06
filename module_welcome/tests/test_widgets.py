"""The Welcome board's v2 widget parts (#1820): the breadth part, its size, and the envelope that indexes it."""
from __future__ import annotations

import gzip
import json
from datetime import date, timedelta

from revenuechaser.core import rawstore
from revenuechaser.core import reporting_common as rc
from revenuechaser.core import v2_envelope as env
from revenuechaser.core import v2_parts
from revenuechaser.module_welcome import build as wb
from revenuechaser.module_welcome import widgets


def _rows(n=25):
    start = date(2026, 11, 2)
    return [{"session_date": start + timedelta(days=i), "universe": 5325, "names": 5310 - i, "advancers": 2000 + i,
             "decliners": 3000 - i, "above_50d": 1900 + i, "above_50d_of": 5264, "near_high": 500 + i,
             "near_high_of": 4980, "run_id": "r", "run_at": 1.0} for i in range(n)]


def test_no_stored_breadth_is_no_part():
    assert widgets.breadth_part([]) is None
    assert widgets.parts() == {}


def test_the_breadth_part_is_the_newest_session_with_a_line_of_the_stored_ones():
    rawstore.write_rows(wb.BREADTH, _rows())
    part = widgets.parts()[widgets.BREADTH]
    assert part["as_of"] == "2026-11-26"
    assert (part["names"], part["universe"]) == (5286, 5325)
    assert part["pct_above_50d"] == round(100 * 1924 / 5264, 1)
    assert len(part["line"]["session_date"]) == wb.SPARK_DAYS == len(part["line"]["ad_net"])
    assert part["line"]["session_date"][0] < part["line"]["session_date"][-1]       # oldest first


def test_a_zero_denominator_is_no_percentage():
    row = {**_rows(1)[0], "above_50d_of": 0, "above_50d": 0}
    assert widgets.breadth_part([row])["pct_above_50d"] is None


def test_the_written_part_is_under_the_widget_line_and_the_envelope_indexes_it(tmp_path):
    rawstore.write_rows(wb.BREADTH, _rows())
    parts = widgets.parts()
    html = tmp_path / "welcome_latest.html"
    rc.write_board(html, "<html></html>", widgets.payload(parts, "2026-11-26T22:00:00Z"), board="module_welcome",
                   asof="2026-11-26", extras=parts)
    raw = v2_parts.part_path(html, widgets.BREADTH).read_bytes()
    assert env.part_verdict(widgets.BREADTH, len(raw)) == env.OK
    envelope = json.loads(gzip.decompress(env.envelope_path(html).read_bytes()))
    assert envelope["board"] == "module_welcome"
    assert envelope["data"]["parts"] == {widgets.BREADTH: "2026-11-26"}


# ── steps 2-4: the curve, the VIX term structure and the macro tiles, from the snapshot rows ──────────────────────

def _snap(series, day, close, spark=None, change=0.01):
    return {"series": series, "session_date": day, "close": close, "prev_close": close - change, "change": change,
            "change_pct": None, "spark": json.dumps(spark if spark is not None else [close - 0.1, close]),
            "run_id": "r", "run_at": 1.0}


D, OLD = date(2026, 12, 3), date(2026, 12, 2)


def test_the_curve_is_the_newest_session_and_3m10y_is_par_minus_par_on_one_session():
    rows = [_snap(f"UST_PAR_{t}", D, 3.5 + i / 10) for i, t in enumerate(wb.CURVE_TENORS)]
    rows[0] = _snap("UST_PAR_1M", OLD, 3.4)                           # one tenor a session behind
    rows.append(_snap("T10Y2Y", OLD, 0.55))
    rawstore.write_rows(wb.SNAPSHOT, rows)
    part = widgets.parts()[widgets.CURVE]
    assert part["as_of"] == "2026-12-03" and "par" in part["source"]
    assert [t["tenor"] for t in part["tenors"]] == list(wb.CURVE_TENORS[1:]) and part["tenors_older"] == 1
    ten = 3.5 + wb.CURVE_TENORS.index("10Y") / 10
    three = 3.5 + wb.CURVE_TENORS.index("3M") / 10
    assert part["spreads"]["3m10y"]["value"] == round(ten - three, 4)
    assert part["spreads"]["2s10s"]["value"] == 0.55 and part["spreads"]["2s10s"]["source"] == "FRED T10Y2Y"


def test_no_3m10y_when_the_two_tenors_are_on_different_sessions():
    rawstore.write_rows(wb.SNAPSHOT, [_snap("UST_PAR_10Y", D, 4.1), _snap("UST_PAR_3M", OLD, 3.9)])
    assert widgets.parts()[widgets.CURVE]["spreads"]["3m10y"] is None


def test_the_vix_part_is_the_index_term_structure_with_the_3m_ratio():
    rawstore.write_rows(wb.SNAPSHOT, [_snap("VIX9D", D, 14.0), _snap("VIX", D, 16.0), _snap("VIX3M", D, 18.0),
                                      _snap("VIX1Y", OLD, 20.0), _snap("VVIX", D, 90.0)])
    part = widgets.parts()[widgets.VIX]
    assert [c["series"] for c in part["curve"]] == ["VIX9D", "VIX", "VIX3M"]        # VIX1Y is a session behind
    assert part["vix3m_over_vix"] == round(18.0 / 16.0, 4) and "not futures" in part["source"]
    assert part["vvix"]["value"] == 90.0


def test_the_macro_tiles_carry_their_own_session_and_source():
    rawstore.write_rows(wb.SNAPSHOT, [_snap("DGS2", D, 3.9), _snap("WALCL", OLD, 6_500_000.0)])
    part = widgets.parts()[widgets.SERIES]
    assert [(t["series"], t["as_of"]) for t in part["tiles"]] == [("DGS2", "2026-12-03"), ("WALCL", "2026-12-02")]
    assert part["as_of"] == "2026-12-03" and all(t["source"] for t in part["tiles"])


def test_all_four_parts_on_stored_rows_stay_under_the_widget_line(tmp_path):
    rawstore.write_rows(wb.BREADTH, _rows())
    rawstore.write_rows(wb.SNAPSHOT, [_snap(k, D, 4.0, spark=[4.0] * wb.SPARK_DAYS)
                                      for k in list(wb.WIDGET_SERIES) + ["US10Y", "MOVE", "VIX"]])
    parts = widgets.parts()
    assert set(parts) == {widgets.BREADTH, widgets.CURVE, widgets.VIX, widgets.SERIES}
    html = tmp_path / "welcome_latest.html"
    rc.write_board(html, "<html></html>", widgets.payload(parts, "t"), board="module_welcome", asof="t",
                   extras=parts)
    for key in parts:
        assert env.part_verdict(key, len(v2_parts.part_path(html, key).read_bytes())) == env.OK, key


# ── step 5: the economic calendar, from the News board's file ────────────────────────────────────────────────────

def _events(now, rows, importance=2):
    rawstore.write_rows("news_events", [
        {"event_ts": now + h * 3600.0, "event": e, "type": t, "importance": importance, "forecast": None, "prev": None,
         "reported_period": None, "first_seen": 1.0, "last_seen": 1.0, "retired_at": r, "run_id": "t", "run_at": now}
        for h, e, t, r in rows])


def test_the_calendar_part_is_the_next_live_releases_without_fda_dates():
    now = 1_765_000_000.0
    _events(now, [(-1, "Already out", "report", None), (2, "CPI, Y/Y%", "report", None),
                  (3, "FOMC press conference", "fomc", None), (4, "PDUFA date", "fda", None),
                  (5, "Retired release", "report", 1.0), (24 * 8, "Next week+", "report", None)])
    part = widgets.calendar_part(now)
    assert [e["event"] for e in part["events"]] == ["CPI, Y/Y%", "FOMC press conference"]
    assert "Board members only" in part["note"]


def test_no_news_board_is_no_calendar_part():
    assert widgets.calendar_part(1_765_000_000.0) is None


def test_the_calendar_is_capped():
    now = 1_765_000_000.0
    _events(now, [(1 + i / 10, f"Release {i:02d}", "report", None) for i in range(widgets.CALENDAR_LIMIT + 5)])
    assert len(widgets.calendar_part(now)["events"]) == widgets.CALENDAR_LIMIT


def test_the_calendar_keeps_the_most_important_releases_in_time_order():
    """Live 6 Dec 2026: the first 12 releases by time were importance-1 auctions; the part keeps the big ones."""
    now = 1_765_000_000.0
    _events(now, [(1 + i / 10, f"Auction {i:02d}", "report", None) for i in range(widgets.CALENDAR_LIMIT + 3)],
            importance=1)
    _events(now, [(48, "Nonfarm Payrolls", "report", None), (30, "CPI, Y/Y%", "report", None)], importance=3)
    events = [e["event"] for e in widgets.calendar_part(now)["events"]]
    assert len(events) == widgets.CALENDAR_LIMIT
    assert events[-2:] == ["CPI, Y/Y%", "Nonfarm Payrolls"]
    assert events[:10] == [f"Auction {i:02d}" for i in range(10)]
