"""The Long-term list (#61): percentiles, the 3-of-4 rule, the partial mark, and what reaches the page. Offline."""
from __future__ import annotations

import json
from datetime import date

import duckdb
import pytest

from revenuechaser.core import ledger, rawstore
from revenuechaser.module_fundamentals import config, freeze, long_term, report
from revenuechaser.rcdata import read

GOOD = {"ro40": 60.0, "ro40_basis": "TTM", "roic": 0.30, "gross_margin": 0.70, "net_debt_ebitda": -1.0,
        "ttm_revenue": 5e9, "dist_52w_pct": 0.95, "rs_6m": 0.20}


def _r(ticker, **metrics):
    return {"ticker": ticker, "name": ticker, "price": 10.0, "market_cap": 1e9, "sector": "Technology",
            "metrics": {**GOOD, **metrics}}


def test_percentile_is_the_mid_rank():
    assert [long_term.percentile([1, 2, 2, 4], x) for x in (1, 2, 4)] == [12.5, 50.0, 87.5]


def test_the_better_name_ranks_first_and_a_missing_leaps_part_counts_neutral():
    out = long_term.build([_r("AMD", ro40=20.0, roic=0.10, gross_margin=0.40, net_debt_ebitda=2.0,
                              dist_52w_pct=0.60, rs_6m=-0.10), _r("NVDA")])
    first, second = out["long_term"]
    assert (first["ticker"], first["rank"], second["ticker"], second["rank"]) == ("NVDA", 1, "AMD", 2)
    assert (first["f"], first["m"]) == (75.0, 75.0) and first["score"] == round((75 + 75 + config.LT_NEUTRAL) / 3, 1)
    assert first["parts"] == "2/3" and first["lt_partial"] is True and "l" not in first
    assert out["long_term_summary"] == {"scanned": 2, "ranked": 2, "three_parts": 0}


def _o(ticker, net, sessions=10, **kw):
    return {"ticker": ticker, "net": net, "gross": 10_000, "largest": 1_000, "sessions": sessions,
            "first": date(2026, 12, 7), "last": date(2026, 12, 23), "days": 13, **kw}


def test_the_leaps_scale_is_anchored_at_zero():
    got = long_term.leaps_scores({"A": 4.0, "B": 1.0, "ZERO": 0.0, "C": -1.0, "D": -4.0})
    assert got == {"A": 87.5, "B": 62.5, "ZERO": 50.0, "C": 37.5, "D": 12.5}


def test_a_reading_needs_sessions_a_cap_and_a_price_and_is_relative_to_company_size():
    assert long_term.leaps_reading(_o("A", 50), 1000.0, 10.0) == 50.0          # 5,000 shares of a company of 100
    assert long_term.leaps_reading(_o("A", 50, sessions=config.LT_MIN_SESSIONS - 1), 1e9, 10.0) is None
    assert long_term.leaps_reading(_o("A", 50), None, 10.0) is None
    assert long_term.leaps_reading(_o("A", 50), 1e9, 0) is None
    assert long_term.leaps_reading(None, 1e9, 10.0) is None


def test_no_reading_for_an_adr_a_thin_name_or_one_big_contract():
    assert long_term.leaps_reading(_o("A", 50), 1000.0, 10.0, True) is None
    floor = config.LT_MIN_NOTIONAL / 100 / 10.0
    assert long_term.leaps_reading(_o("A", 50, gross=floor, largest=1), 1000.0, 10.0) == 50.0
    assert long_term.leaps_reading(_o("A", 50, gross=floor - 1, largest=1), 1000.0, 10.0) is None
    assert long_term.leaps_reading(_o("A", 50, largest=5_000), 1000.0, 10.0) == 50.0
    assert long_term.leaps_reading(_o("A", 50, largest=5_001), 1000.0, 10.0) is None


def test_a_small_net_debt_is_not_net_cash():
    small, cash = (long_term.inputs({**GOOD, "net_debt_ebitda": x})["leverage"] for x in (0.004, -0.004))
    assert small == -0.004 and cash == 0.0


def test_a_full_score_carries_no_mark_and_the_summary_the_window():
    out = long_term.build([_r("NVDA"), _r("AMD")], [_o("NVDA", 500)])
    rows = {r["ticker"]: r for r in out["long_term"]}
    assert (rows["NVDA"]["l"], rows["NVDA"]["l_net"], rows["NVDA"]["l_sessions"]) == (75.0, 500, 10)
    assert "parts" not in rows["NVDA"] and rows["AMD"]["parts"] == "2/3"
    assert out["long_term_summary"] == {"scanned": 2, "ranked": 2, "three_parts": 1, "leaps_first": "2026-12-07",
                                        "leaps_last": "2026-12-23", "leaps_days": 13}
    assert long_term.dates_line(out).endswith("LEAPS 7 Dec 2026 to 23 Dec 2026 (13 of 20 sessions) · offers not read")
    json.dumps(out)


def test_a_name_with_a_merger_filing_stays_and_carries_the_day():
    rows = long_term.build([_r("NVDA"), _r("AMD")], None, {"AMD": date(2026, 11, 16)})["long_term"]
    assert {r["ticker"]: r.get("merger_filed") for r in rows} == {"NVDA": None, "AMD": "2026-11-16"}


def test_a_name_whose_price_is_tied_to_an_offer_gets_no_rank_and_is_named_in_the_footer():
    names = [_r("NVDA"), _r("VRNS", ro40=50.0), _r("AMD", ro40=20.0)]
    before = {r["ticker"]: r for r in long_term.build(names, None, None, set())["long_term"]}
    out = long_term.build(names, None, None, {"VRNS"})
    assert [(r["ticker"], r["rank"]) for r in out["long_term"]] == [("NVDA", 1), ("AMD", 2)]
    assert {r["ticker"]: r["score"] for r in out["long_term"]} == {t: before[t]["score"] for t in ("NVDA", "AMD")}
    assert out["long_term_summary"]["ranked"] == 2 and out["long_term_summary"]["left_out_top"] == ["VRNS"]
    assert long_term.dates_line(out).endswith("1 left out, price tied to an offer (VRNS)")


def test_a_failed_leaps_read_never_stops_the_fetch(monkeypatch):
    def broken(sessions):
        raise OSError("no file")
    monkeypatch.setattr(read, "far_opened", broken)
    assert long_term.read_leaps() == []
    monkeypatch.setattr(long_term.merger_filings, "newest", lambda *_: broken(0))
    assert long_term.read_mergers([_r("NVDA")], "2026-12-23") == {}
    monkeypatch.setattr(long_term.merger_filings, "tied", lambda *_: broken(0))
    assert long_term.read_tied([_r("NVDA")], "2026-12-23") is None


def test_far_opened_nets_calls_and_puts_over_the_newest_matched_evenings(monkeypatch):
    con = duckdb.connect()
    con.execute("CREATE TABLE option_far_contract (session_date DATE, ticker VARCHAR, option_symbol VARCHAR, "
                "option_type VARCHAR, volume BIGINT, oi_change BIGINT, oi_status VARCHAR, source VARCHAR)")
    con.executemany("INSERT INTO option_far_contract VALUES (?, 'NVDA', ?, ?, 100, ?, ?, ?)", [
        ("2026-12-21", "C1", "call", 90, "matched", "thetadata"),       # older than the two-session window
        ("2026-12-22", "C1", "call", 60, "matched", "thetadata"), ("2026-12-22", "P1", "put", 20, "matched", "thetadata"),
        ("2026-12-23", "C1", "call", -10, "matched", "thetadata"),
        ("2026-12-23", "C2", "call", 101, "matched", "thetadata"),      # more than its volume: no opening
        ("2026-12-23", "C3", "call", 50, "matched", "uw"),              # another source's sweep
        ("2026-12-24", "C1", "call", 80, "pending", "thetadata")])

    def rows(table, sql, params, **kw):
        cur = con.execute(sql, params)
        return [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()]
    monkeypatch.setattr(read, "_rows", rows)
    assert read.far_opened(2) == [{"ticker": "NVDA", "net": 30, "gross": 90, "largest": 70, "sessions": 2,
                                   "first": date(2026, 12, 22), "last": date(2026, 12, 23), "days": 2}]


def test_three_of_four_fundamentals_and_both_momentum_inputs_are_needed():
    out = long_term.build([_r("ALL"), _r("THREE", roic=None), _r("TWO", roic=None, gross_margin=None),
                           _r("NOMOM", rs_6m=None)])
    rows = {r["ticker"]: r for r in out["long_term"]}
    assert set(rows) == {"ALL", "THREE"}
    assert rows["THREE"]["f_parts"] == "3/4" and "f_parts" not in rows["ALL"]


def test_leverage_net_cash_ties_best_and_debt_without_ebitda_is_worst():
    lev = lambda **m: long_term.inputs({**GOOD, **m})["leverage"]
    assert lev(net_debt_ebitda=-9.0) == lev(net_debt_ebitda=-0.1) == lev(net_debt_ebitda=None, net_cash=True) == 0
    assert lev(net_debt_ebitda=1.0) > lev(net_debt_ebitda=3.0) > lev(net_debt_ebitda=None, net_cash=False)


def test_a_set_aside_input_is_missing():
    assert "ro40" not in long_term.inputs({**GOOD, "ro40_basis": "FY EBITDA"})
    assert not {"roic", "gross_margin", "leverage"} & set(long_term.inputs({**GOOD, "old_period": True}))


def test_the_page_gets_the_first_rows_and_the_head_only_the_counts(monkeypatch):
    monkeypatch.setattr(config, "LT_SHOWN", 1)
    monkeypatch.setattr(report, "_theme_catalog", lambda: {})
    payload = {"candidates": [], "selection_version": config.SELECTION_VERSION, "data_as_of": "2026-12-23",
               "facts_build": "20261224T053523Z-aa > 20261225T053523Z-bb", **long_term.build([_r("NVDA"), _r("AMD")])}
    assert len(report.render_fundamental_board(payload)[1]["long_term"]) == 1
    head = report.v2_head_part(payload)["fund-head"]
    assert "long_term" not in head and head["long_term_summary"]["ranked"] == 2
    assert head["long_term_dates"].startswith("Statements build 25 Dec 2026 · Prices 23 Dec 2026")


def test_a_payload_stored_before_the_list_draws_no_key():
    head = report.v2_head_part({"candidates": []})["fund-head"]
    assert "long_term_dates" not in head
    assert report.render_fundamental_board({"candidates": []})[1] is None


# ── the frozen list ──────────────────────────────────────────────────────────

def test_the_long_term_model_version_is_golden_and_moves_with_a_saved_setting():
    assert freeze.long_term_model_version({}) == "1+f63516e0"        # a changed number or board version: bump and update
    assert freeze.long_term_model_version({"RO40_MIN": 30.0}) != freeze.long_term_model_version({})


@pytest.fixture
def january(monkeypatch):
    """A ranked list of 100 names on 5 Jan 2027, every bar complete; ``set`` changes the session and the gaps."""
    now = {"session": date(2027, 1, 5), "gaps": {}}
    monkeypatch.setattr(ledger, "session_gate", lambda _now=None: (now["session"], None))
    monkeypatch.setattr(ledger, "spy_anchor_problem", lambda _day: None)
    monkeypatch.setattr(ledger, "ohlc_gaps", lambda _day, _names: now["gaps"])
    rows = [{"ticker": f"T{i}", "rank": i, "score": 90 - i / 10, "f": 80.0, "m": 70.5, **({"l": 60.0} if i % 2 else {})}
            for i in range(1, 101)]
    payload = {"data_quality": {}, "setting_overrides": {}, "long_term": rows, "data_as_of": "2027-01-05",
               "long_term_summary": {"leaps_days": 13, "leaps_last": "2027-01-04", "left_out": 1}}
    return now, payload


def test_the_whole_list_freezes_every_session_with_its_parts(january):
    now, payload = january
    now["gaps"] = {"T3": ledger.NO_SESSION_BAR}
    assert freeze.freeze_long_term(payload, run_id="t61").frozen == 99
    rows = rawstore.query("SELECT subject, rank, bucket FROM forecast_ledger WHERE source = 'fundamentals_long_term' "
                          "ORDER BY rank LIMIT 3", db="forecast")
    assert rows == [{"subject": "T1", "rank": 1, "bucket": "F80.0 M70.5 L60.0"},
                    {"subject": "T2", "rank": 2, "bucket": "F80.0 M70.5 L-"},
                    {"subject": "T4", "rank": 4, "bucket": "F80.0 M70.5 L-"}]
    assert not freeze.freeze_long_term(payload, run_id="t61b").frozen          # the first Fetch of a session stays
    now["session"] = date(2027, 1, 6)
    assert freeze.freeze_long_term({**payload, "data_as_of": "2027-01-06"}, run_id="t61").frozen == 99


def test_what_refuses_the_day(january):
    now, payload = january
    assert "LEAPS part was not read" in freeze.freeze_long_term({**payload, "long_term_summary": {}}).reason
    with_ = lambda **kw: {**payload, "long_term_summary": {**payload["long_term_summary"], **kw}}
    assert "too few sessions" in freeze.freeze_long_term(with_(leaps_days=config.LT_MIN_SESSIONS - 1)).reason
    assert "offers were not read" in freeze.freeze_long_term(with_(left_out=None)).reason
    assert "the scan holds 2027-01-04" in freeze.freeze_long_term({**payload, "data_as_of": "2027-01-04"}).reason
    assert "newest LEAPS evening is 2026-12-29" in freeze.freeze_long_term(with_(leaps_last="2026-12-29")).reason
    now["gaps"] = {f"T{i}": ledger.NO_SESSION_BAR for i in (1, 2, 3)}
    assert "3 of 100 names lack" in freeze.freeze_long_term(payload).reason


def test_two_in_a_hundred_gaps_and_a_leaps_evening_three_sessions_old_still_freeze(january):
    now, payload = january
    now["gaps"] = {f"T{i}": ledger.NO_SESSION_BAR for i in (1, 2)}
    old = {**payload, "long_term_summary": {**payload["long_term_summary"], "leaps_last": "2026-12-30"}}      # 31 Dec, 4 Jan
    assert freeze.freeze_long_term(old, run_id="t61").frozen == 98
