"""C18 lane (RC-AG) scoring rules: #2400, #2252 F1/F6/F7/M1, #2399 and the served earnings calendar (#2338).

Synthetic records, no network.
"""
from __future__ import annotations

import copy
import logging
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from revenuechaser.core import earnings_dates
from revenuechaser.module_asymmetric_growth import engine
from revenuechaser.module_asymmetric_growth.engine import score_ticker
from revenuechaser.rcdata import needs

TECH = {"price": 100.0, "dist_52w_pct": 0.05, "vol_ratio": 1.6, "above_sma50": True}


def _rec(fy, revenue, **kw):
    base = {"fiscal_year": fy, "revenue": revenue,
            "gross_profit": revenue * 0.5 if revenue else None,
            "operating_cash_flow": revenue * 0.25, "capex": revenue * 0.05,
            "total_debt": 50.0, "cash": 200.0, "total_assets": 1000.0,
            "rd_expense": revenue * 0.2, "diluted_shares": 100.0}
    base.update(kw)
    return base


def _card(annual):
    fin = {"info": {"country": "United States", "exchange": "NMS", "longName": "C18 Co"},
           "annual": annual, "market_cap": 5e9, "source": "sec_edgar"}
    return score_ticker("C18", fin, TECH, spine={})


def _sub(card, param):
    return next(s for sig in card["signals"] for s in sig["subs"] if s["param"] == param)


# ── #2400: a suspicious growth gives no acceleration point either ────────────

def test_suspicious_growth_leaves_acceleration_unknown_too():
    card = _card([_rec(2024, 100.0), _rec(2025, 700.0)])
    assert "suspicious_growth" in card["flags"]
    assert _sub(card, "rev_growth")["suspicious"] is True
    assert _sub(card, "rev_growth")["passed"] is None
    accel = _sub(card, "accelerating")
    assert accel["suspicious"] is True and accel["passed"] is None


def test_a_clean_growth_acceleration_keeps_its_point():
    card = _card([_rec(2023, 100.0), _rec(2024, 130.0), _rec(2025, 190.0)])
    accel = _sub(card, "accelerating")
    assert accel["suspicious"] is False and accel["passed"] is True


# ── #2252 F1: the trailing year only when the quarters add up to the year ────

TTM_FLOWS = ("revenue", "gross_profit", "operating_cash_flow", "capex", "rd_expense")
TTM_YEARS = {2023: 800.0, 2024: 1000.0, 2025: 1200.0}


def _ttm_annual(fy, revenue):
    shares = {2023: 100.0, 2024: 101.0, 2025: 102.0}[fy]
    vals = {"revenue": revenue, "gross_profit": revenue / 2, "operating_cash_flow": revenue / 8,
            "capex": revenue / 64, "rd_expense": revenue * 2 / 15}
    return {"fiscal_year": str(fy), **vals, "total_debt": 50.0, "cash": 200.0, "total_assets": 1000.0,
            "diluted_shares": shares,
            "period_starts": {f: f"{fy}-01-01" for f in TTM_FLOWS},
            "period_ends": {f: f"{fy}-12-31" for f in TTM_FLOWS}}


def _ttm_quarters():
    quarterly = []
    for fy in (2023, 2024, 2025):
        rev = TTM_YEARS[fy]
        shares = {2023: 100.0, 2024: 101.0, 2025: 102.0}[fy]
        for n, end in enumerate(("03-31", "06-30", "09-30", "12-31"), start=1):
            start = f"{fy}-{({1: '01-01', 2: '04-01', 3: '07-01', 4: '10-01'})[n]}"
            vals = {"revenue": rev / 4, "gross_profit": rev / 8, "operating_cash_flow": rev / 32,
                    "capex": rev / 256, "rd_expense": rev / 30}
            rec = {"period": f"{fy}-{end}", **vals, "total_debt": 50.0, "cash": 200.0,
                   "total_assets": 1000.0, "diluted_shares": shares,
                   "period_starts": {f: start for f in TTM_FLOWS}}
            if n <= 3:
                rec["ytd"] = {f: {"start": f"{fy}-01-01", "months": 3 * n, "val": v * n}
                              for f, v in vals.items()}
            quarterly.append(rec)
    for n, end in enumerate(("03-31", "06-30"), start=1):
        vals = {"revenue": 330.0, "gross_profit": 165.0, "operating_cash_flow": 40.0,
                "capex": 5.0, "rd_expense": 50.0}
        start = "2026-01-01" if n == 1 else "2026-04-01"
        quarterly.append({"period": f"2026-{end}", **vals, "total_debt": 60.0, "cash": 400.0,
                          "total_assets": 1200.0, "diluted_shares": 110.0,
                          "period_starts": {f: start for f in TTM_FLOWS},
                          "ytd": {f: {"start": "2026-01-01", "months": 3 * n, "val": v * n}
                                  for f, v in vals.items()}})
    return quarterly


def _ttm_fin(quarterly=None):
    annual = [_ttm_annual(fy, rev) for fy, rev in TTM_YEARS.items()]
    return {"info": {"country": "United States", "exchange": "NMS", "longName": "TTM Co"},
            "annual": annual, "quarterly": quarterly if quarterly is not None else _ttm_quarters(),
            "market_cap": 5e9, "source": "sec_edgar"}


def test_trailing_year_only_when_the_quarters_add_up_to_the_year():
    # One test for both cases, so the red-on-base check sees the consistent case beside the restated one.
    bases = {}
    for case, (period, revenue) in {"consistent": ("2025-09-30", 300.0), "anchor": ("2025-09-30", 500.0),
                                    "prior": ("2024-09-30", 400.0)}.items():
        quarterly = _ttm_quarters()
        q = next(q for q in quarterly if q["period"] == period)
        q["revenue"] = revenue
        bases[case] = score_ticker("TEST", _ttm_fin(quarterly), TECH, spine={})["basis"]
    # A restated anchor year or a restated year before it keeps the card on fiscal years (both calls, #2252 F1).
    assert bases == {"consistent": "TTM", "anchor": "FY", "prior": "FY"}


# ── #2252 F6: zero FCF has no runway ─────────────────────────────────────────

def test_zero_fcf_has_no_runway():
    card = _card([_rec(2024, 800.0), _rec(2025, 1000.0, operating_cash_flow=50.0, capex=50.0)])
    assert card["fcf"] == 0.0
    assert card["runway_years"] is None
    runway = _sub(card, "runway")
    assert runway["not_needed"] is False and runway["passed"] is None


# ── #2252 F7: non-positive assets give no net-debt share ─────────────────────

def test_nonpositive_assets_give_no_net_debt_share():
    for assets in (0.0, -100.0):
        sub = _sub(_card([_rec(2024, 800.0), _rec(2025, 1000.0, total_assets=assets)]), "net_debt_assets")
        assert sub["value"] is None and sub["passed"] is None
    sub = _sub(_card([_rec(2024, 800.0), _rec(2025, 1000.0, total_assets=1000.0)]), "net_debt_assets")
    assert sub["value"] == pytest.approx(-0.15)


# ── #2252 M1: ADRs leave as foreign by the universe security type ────────────

ANNUAL = [{"period_end": "2025-12-31", "revenue": 100.0, "filed": "2026-02-01"}]


@pytest.mark.parametrize("security_type, country", [("adr", "Foreign"), ("ADR", "Foreign"),
                                                     (" adr ", "Foreign"), ("common", engine.US_COUNTRY),
                                                     (None, engine.US_COUNTRY)])
def test_an_adr_is_foreign_by_security_type(security_type, country):
    meta = {"is_us": True, "business_country": "US", "entity_name": "Adr Co"}
    preload = {"edgar": {"ADR": (copy.deepcopy(ANNUAL), meta)}}
    fin = engine._cached_financials("ADR", no_fetch=True, preload=preload, spine_country="US",
                                    security_type=security_type)
    assert fin["info"]["country"] == country


def test_the_foreign_funnel_step_names_depositary_receipts():
    label = next(lbl for key, lbl, _ in engine._DROP_STEPS if key == "foreign")
    assert "depositary receipts" in label and "an ADR" in label


# ── #2399: 13F share above 100 % and the QoQ change on one split basis ───────

def _p(shares):
    return {"holders": 10, "new_holders": 2, "exited_holders": 1, "buy_flow": 5.0, "sell_flow": 1.0,
            "shares": shares}


def test_a_13f_share_above_100_pct_is_unknown_and_flagged():
    out = engine._institutional("AAA", {"AAA": {"2026-03-31": _p(185.0)}}, shares_outstanding=100.0)
    assert out["inst_ownership_pct"] is None
    assert out["inst_over_100"] is True
    assert out["ownership"]["over_100"] is True


def test_a_13f_share_at_exactly_100_pct_is_kept():
    out = engine._institutional("AAA", {"AAA": {"2026-03-31": _p(100.0)}}, shares_outstanding=100.0)
    assert out["inst_ownership_pct"] == 1.0
    assert out["inst_over_100"] is False
    assert out["ownership"]["over_100"] is False


def test_qoq_change_puts_both_quarters_on_one_split_basis():
    totals = {"ERNA": {"2026-03-31": _p(3_574_375.0), "2026-06-30": _p(35_525.0)}}
    factors = {"2026-03-31": 100.0, "2026-06-30": 1.0}
    out = engine._institutional("ERNA", totals, shares_outstanding=10_000_000.0, factors=factors)
    expected = (35_525.0 - 3_574_375.0 / 100.0) / (3_574_375.0 / 100.0)
    assert out["inst_shares_delta_pct"] == pytest.approx(expected)
    assert out["ownership"]["split_factor"] == 1.0


@pytest.mark.parametrize("factors", [{"2026-03-31": 100.0}, {"2026-06-30": 1.0}])
def test_qoq_change_is_unknown_when_a_quarters_split_factor_is_missing(factors):
    totals = {"ERNA": {"2026-03-31": _p(3_574_375.0), "2026-06-30": _p(35_525.0)}}
    out = engine._institutional("ERNA", totals, shares_outstanding=10_000_000.0, factors=factors)
    assert out["inst_shares_delta_pct"] is None


def test_ownership_counts_skips_a_card_whose_share_is_unknown():
    mark = {"source": "sec13f", "session": "2026-06-30", "shares_out": "stored",
            "split_factor": None, "over_100": True}
    cards = [
        {"ticker": "AAA", "ownership": mark, "inst_ownership_pct": None},
        {"ticker": "BBB", "ownership": {"source": "sec13f", "session": "2026-03-31"},
         "inst_ownership_pct": 0.4},
        {"ticker": "CCC", "ownership": None, "inst_ownership_pct": 0.5},
    ]
    assert engine._ownership_counts(cards) == {"sec13f": 1, "quarter": "2026-03-31"}


# ── #2338: the served earnings calendar, Finnhub then Alpha Vantage ──────────

def test_calendar_next_dates_reads_the_served_calendar(monkeypatch):
    today = date(2026, 12, 10)
    rows = [
        {"ticker": "AAA", "report_date": "2026-12-18", "source": earnings_dates.FINNHUB_CALENDAR_SOURCE,
         "source_as_of": "2026-12-10"},
        {"ticker": "AAA", "report_date": "2026-12-20", "source": earnings_dates.FINNHUB_CALENDAR_SOURCE,
         "source_as_of": "2026-12-10"},
        {"ticker": "AAA", "report_date": "2026-12-11", "source": earnings_dates.FINNHUB_CALENDAR_SOURCE,
         "source_as_of": "2026-12-08"},          # an older (still fresh) snapshot for the same ticker is ignored
        {"ticker": "AAA", "report_date": "2026-12-09", "source": earnings_dates.FINNHUB_CALENDAR_SOURCE,
         "source_as_of": "2026-12-10"},          # before today is not a coming report
        {"ticker": "DDD", "report_date": "2026-12-10", "source": earnings_dates.FINNHUB_CALENDAR_SOURCE,
         "source_as_of": "2026-12-10"},          # a report today is kept
        {"ticker": "BBB", "report_date": "2026-12-15", "source": earnings_dates.AV_CALENDAR_SOURCE,
         "source_as_of": "2026-12-05"},
        {"ticker": "EEE", "report_date": "2026-12-12", "source": earnings_dates.FINNHUB_CALENDAR_SOURCE,
         "source_as_of": "2026-12-01"},          # listed only by a snapshot older than Finnhub's 4 days: not read
        {"ticker": "FFF", "report_date": "2026-12-12", "source": earnings_dates.FINNHUB_CALENDAR_SOURCE,
         "source_as_of": "2026-12-01"},          # a stale Finnhub row does not hide ...
        {"ticker": "FFF", "report_date": "2026-12-14", "source": earnings_dates.AV_CALENDAR_SOURCE,
         "source_as_of": "2026-12-05"},          # ... a fresh Alpha Vantage row
    ]
    calls = []

    def fake_ask(need, *, as_of=None, **params):
        calls.append((need, as_of, params))
        return SimpleNamespace(rows=rows)

    monkeypatch.setattr(needs, "ask", fake_ask)
    out = earnings_dates.calendar_next_dates(today)
    assert calls == [("fundamentals.earnings_event", today,
                      {"start": today, "end": today + timedelta(days=earnings_dates.CALENDAR_DAYS)})]
    assert out == {"AAA": date(2026, 12, 18), "BBB": date(2026, 12, 15), "DDD": date(2026, 12, 10),
                   "FFF": date(2026, 12, 14)}


def test_calendar_next_dates_defaults_to_new_york_today(monkeypatch):
    monkeypatch.setattr(earnings_dates.calendar, "today_ny", lambda: date(2026, 12, 10))
    seen = {}

    def fake_ask(need, *, as_of=None, **params):
        seen["as_of"] = as_of
        return SimpleNamespace(rows=[])

    monkeypatch.setattr(needs, "ask", fake_ask)
    assert earnings_dates.calendar_next_dates() == {}
    assert seen["as_of"] == date(2026, 12, 10)


def test_calendar_next_dates_returns_empty_when_the_calendar_fails(monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("offline")

    monkeypatch.setattr(needs, "ask", boom)
    with caplog.at_level(logging.WARNING):
        assert earnings_dates.calendar_next_dates(date(2026, 12, 10)) == {}
    assert "earnings calendar could not be read" in caplog.text


# ── the scan wires it together: both 13F quarters, the flag, the provenance, the calendar ─

def test_the_scan_wires_the_13f_basis_the_provenance_and_the_calendar(monkeypatch, rawstore_tmp_db):
    from revenuechaser.core import index_registry
    from revenuechaser.module_asymmetric_growth import freeze
    seen, asked = {}, {}
    monkeypatch.setattr(engine._spine, "universe_with_stats",
                        lambda *a, **k: ([{"ticker": "ERNA"}, {"ticker": "BIG"}], {}))
    monkeypatch.setattr(engine._spine, "excluded_tickers", lambda: set())
    monkeypatch.setattr(engine._spine, "spine_gics", lambda: {})
    monkeypatch.setattr(engine, "_price_session", lambda: date(2026, 11, 20))
    monkeypatch.setattr(engine, "_preload", lambda t, no_fetch, session=None: {
        "edgar": {}, "quarterly": {}, "themes": {}, "bars": {}, "bars_adjusted": {}, "session": date(2026, 11, 20)})

    def card(ticker, meta, no_fetch=False, spine=None, preload=None):
        seen["earnings"] = preload["earnings"]
        return {"ticker": ticker, "sector": "Technology", "total_points": 5, "tier": None, "themes": [],
                "tech_breakthrough": False, "signals": [], "flags": [], "source": "sec_edgar"}

    def factors(periods):
        asked.update(periods)
        return {"ERNA": {"2026-03-31": 100.0, "2026-06-30": 1.0}, "BIG": {"2026-06-30": 1.0}}

    monkeypatch.setattr(engine, "enrich_and_score", card)
    monkeypatch.setattr(engine.earnings_dates, "stored_next_dates", lambda: {"ERNA": date(2026, 12, 1)})
    monkeypatch.setattr(engine.earnings_dates, "calendar_next_dates",
                        lambda: {"ERNA": date(2026, 12, 9), "BIG": date(2026, 12, 2)})
    monkeypatch.setattr(engine.ownership, "sec13f_totals", lambda: {
        "ERNA": {"2026-03-31": _p(3_574_375.0), "2026-06-30": _p(35_525.0)}, "BIG": {"2026-06-30": _p(185.0)}})
    monkeypatch.setattr(engine.ownership, "shares_outstanding", lambda t: {
        "ERNA": {"shares": 10_000_000.0, "source": "cover"}, "BIG": {"shares": 100.0, "source": "cover"}})
    monkeypatch.setattr(engine.ownership, "split_factors_13f", factors)
    monkeypatch.setattr(index_registry, "annotate_cards", lambda cards: None)
    monkeypatch.setattr(freeze, "model_version", lambda: "test")
    result = engine.run_asymmetric_growth_hunter(no_fetch=True)
    by = {c["ticker"]: c for c in result["cards"]}
    assert asked["ERNA"] == ["2026-03-31", "2026-06-30"]                  # both quarters the change reads
    assert seen["earnings"] == {"ERNA": date(2026, 12, 1), "BIG": date(2026, 12, 2)}   # the screener wins
    assert by["ERNA"]["inst_shares_delta_pct"] == pytest.approx((35_525.0 - 35_743.75) / 35_743.75)
    assert "inst_pct_over_100" in by["BIG"]["flags"] and by["BIG"]["inst_ownership_pct"] is None
    assert "inst_pct_over_100" not in by["ERNA"]["flags"]
    assert all(c["period_ends"]["inst_13f_source"] == c["ownership"] for c in result["cards"])
    assert result["summary"]["ownership"] == {"sec13f": 1, "quarter": "2026-06-30"}
