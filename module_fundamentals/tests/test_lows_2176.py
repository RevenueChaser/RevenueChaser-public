"""#2176 lows: effective settings reach the prefilter (L1), unreadable settings are reported (L12), one audit read (L13)."""
from __future__ import annotations

from datetime import date, timedelta

from revenuechaser.rcdata.tests import universe_store
from revenuechaser.core import calendar as cal
from revenuechaser.core import screen_common
from revenuechaser.core.tests import screen_parity as scn
from revenuechaser.module_fundamentals import config, events, pipeline, settings

ANNUAL = [{"revenue": 100.0 * (i + 1), "gross_profit": 50.0, "operating_cash_flow": 20.0,
           "capex": 5.0, "total_debt": 10.0, "cash": 30.0, "total_assets": 200.0,
           "total_equity": 100.0, "net_income": 10.0} for i in range(3)]


def test_run_scan_passes_the_effective_settings_to_the_prefilter(rawstore_tmp_db, monkeypatch):
    """L1 (#2176): the scan's prefilter gets the run's Effective, not a fresh read."""
    rows = [{"ticker": "AAA", "market_cap": 1e9, "price": 10.0, "name": "AAA", "sector": "Technology"}]
    universe_store.replace(rows)
    seen = []

    def fake_prefilter(r, eff=None):
        seen.append(eff)
        return screen_common.Prefiltered(list(r))

    monkeypatch.setattr(pipeline, "prefilter", fake_prefilter)
    monkeypatch.setattr(pipeline.sec_edgar, "get_fundamentals", lambda *a, **k: (ANNUAL, [], {}))
    monkeypatch.setattr(cal, "_now", lambda: scn.NOW)
    for t in ("AAA", "SPY"):
        scn.seed_d01(t, scn._bars("up", 0.001, 300))
    monkeypatch.setattr("yfinance.Ticker", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    pipeline.run_scan()
    assert len(seen) == 1 and isinstance(seen[0], settings.Effective)


def test_unreadable_settings_warn_and_report_config_defaults(monkeypatch, caplog):
    """L12 (#2176): a store read that fails is a warning and a flag, never a silent default."""
    def boom(board):
        raise RuntimeError("settings store locked")

    monkeypatch.setattr(settings.board_settings, "values", boom)
    with caplog.at_level("WARNING", logger=settings.__name__):
        eff = settings.effective()
    assert eff.settings_unreadable is True
    assert eff.min_price == config.MIN_PRICE
    assert eff.min_dollar_volume == config.MIN_DOLLAR_VOLUME
    assert eff.operating_only == bool(config.OPERATING_ONLY)
    assert "locked" in caplog.text


def test_a_normal_settings_read_is_not_marked_unreadable(rawstore_tmp_db):
    assert settings.effective().settings_unreadable is False


def test_settings_unreadable_is_marked_on_a_fetch_only(monkeypatch, rawstore_tmp_db):
    def boom(board):
        raise RuntimeError("locked")

    monkeypatch.setattr(settings.board_settings, "values", boom)
    monkeypatch.setattr(screen_common, "run_screen", lambda **kw: {"data_quality": {"dropped": {}}})
    monkeypatch.setattr(pipeline, "_note_non_usd", lambda *a: None)
    fetched = pipeline.run_scan()
    assert fetched["data_quality"].get("settings_unreadable") is True
    refreshed = pipeline.run_scan(no_fetch=True)
    assert "settings_unreadable" not in refreshed["data_quality"]


TODAY = date(2026, 12, 2)


def test_audit_badges_reads_all_flags_once_and_filters_to_the_tickers(monkeypatch):
    """L13 (#2176): one audit_flags call, filtered to the mapped CIKs, fanned out as before."""
    from revenuechaser.rcdata import read as rc_read
    companies = [{"ticker": "A", "cik": "0000000001"},
                 {"ticker": "B", "cik": "0000000002"},
                 {"ticker": "C", "cik": "0000000003"}]
    monkeypatch.setattr(rc_read, "fundamental_companies",
                        lambda tickers: [r for r in companies if r["ticker"] in set(tickers)])
    calls = []

    def fake_audit_flags(*args, **kwargs):
        calls.append((args, kwargs))
        return [
            {"cik": "1", "kind": "restatement", "file_date": date(2026, 1, 10), "form": "10-K",
             "action": "Restated", "flags": ["accounting"]},                       # A: in the window
            {"cik": "2", "kind": "restatement", "file_date": date(2022, 1, 1), "form": "10-Q",
             "action": "Restated", "flags": ["accounting"]},                       # B: outside it
        ]

    monkeypatch.setattr(rc_read, "audit_flags", fake_audit_flags)
    got = events.audit_badges(["A", "B", "C"], today=TODAY)
    assert len(calls) == 1
    assert calls[0] == ((), {"start": TODAY - timedelta(days=config.AUDIT_BADGE_DAYS["restatement"]),
                              "end": TODAY})
    assert got == {"A": [{"kind": "restatement", "date": "2026-01-10", "form": "10-K",
                          "action": "Restated", "flags": ["accounting"]}]}


def test_an_auditors_opinion_makes_no_badge_with_or_without_its_warning():
    """#3457: ``audit_flag`` holds a fourth kind now. It is for Credit Report; this board's badges stay what they were."""
    rows = [{"ticker": "A", "cik": "1", "kind": "audit_opinion", "file_date": date(2026, 11, 20), "form": "10-K",
             "action": None, "flags": flags} for flags in (["going_concern"], [])]
    late = {"ticker": "A", "cik": "1", "kind": "late_filing", "file_date": date(2026, 11, 1),
            "form": config.AUDIT_LATE_FORMS[0], "action": None, "flags": []}
    assert events.audit_badges(["A"], today=TODAY, rows=rows) == {}
    assert [b["kind"] for b in events.audit_badges(["A"], today=TODAY, rows=[*rows, late])["A"]] == ["late_filing"]
