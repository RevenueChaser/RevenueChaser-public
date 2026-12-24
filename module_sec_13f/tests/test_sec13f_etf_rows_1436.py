"""ETF rows (#1436; avo S5, 2 Dec 2026): a fund shows its 13F holders and $ held, each with its change on the
settled quarter before, and never a % of its units outstanding, which change every day."""
from __future__ import annotations

import pytest

from revenuechaser.core import ownership
from revenuechaser.module_sec_13f import report
from revenuechaser.rcdata import read as rcread


def _q(holders, value, complete=True):
    return {"holders": holders, "value": value, "complete": complete}


def test_the_newest_two_settled_quarters_give_the_change(monkeypatch):
    monkeypatch.setattr(rcread, "etf_tickers", lambda ts: {t for t in ts if t in ("IVV", "NEW")})
    monkeypatch.setattr(ownership, "sec13f_totals", lambda ts: {
        "IVV": {"2026-03-31": _q(1000, 600e9), "2026-06-30": _q(1031, 618e9), "2026-09-30": _q(900, 1e9, False)},
        "NEW": {"2026-09-30": _q(5, 1e6, False)}})
    rows = ownership.etf_13f(["IVV", "NEW", "AAPL"])
    assert rows["IVV"] == {"period": "2026-06-30", "holders": 1031, "value": 618e9, "holders_chg": 31,
                           "value_chg_pct": pytest.approx(3.0)}
    assert rows["NEW"] == {} and "AAPL" not in rows       # a fund with no settled quarter; no fund at all
    assert ownership.etf_13f_text(rows["IVV"]) == ("1,031 (+31)", "$618.0B (+3.0%)")
    assert ownership.etf_13f_text({}) == ("—", "—")


def test_the_boards_own_totals_are_not_read_again_2787(monkeypatch):
    monkeypatch.setattr(rcread, "etf_tickers", lambda ts: {t for t in ts if t in ("IVV", "NONE")})
    monkeypatch.setattr(ownership, "sec13f_totals", lambda ts=None: pytest.fail("read again"))
    rows = ownership.etf_13f(["IVV", "NONE", "AAPL"], {"IVV": {"2026-06-30": _q(1031, 618e9)},
                                                       "AAPL": {"2026-06-30": _q(9, 9e9)}})
    assert set(rows) == {"IVV"} and rows["IVV"]["holders"] == 1031


def test_an_etf_row_shows_holders_where_a_stock_shows_pct_out():
    totals = {"IVV": {"2026-03-31": {"shares": 100.0, "value": 600.0, "holders": 10, "new_holders": 1,
                                     "exited_holders": 0, "top10_pct": 50.0, "hhi": 900.0, "buy_flow": 1.0,
                                     "sell_flow": 0.0},
                      "2026-06-30": {"shares": 110.0, "value": 618.0, "holders": 12, "new_holders": 2,
                                     "exited_holders": 0, "top10_pct": 50.0, "hhi": 900.0, "buy_flow": 10.0,
                                     "sell_flow": 0.0}}}
    etf = {"period": "2026-06-30", "holders": 12, "value": 618.0, "holders_chg": 2, "value_chg_pct": 3.0}
    payload = report.board_payload(totals, {"IVV": {"name": "iShares Core S&P 500"}}, {"IVV": {"etf_13f": etf}})
    cells = dict(zip(payload["cols"], payload["rows"][0][3]))
    assert cells["value"][:2] == ["$618 (+3.0%)", 618.0]
    assert cells["pct_out"][:2] == ["12 (+2)", None]
    assert "no % of units outstanding" in cells["pct_out"][3]
    assert cells["short"][0] == "—"


def test_a_fund_the_spine_holds_only_in_etf_is_named(monkeypatch):
    """#2163: ``security`` names stocks and some funds; a fund the spine holds only in ``etf`` (IVV) is named from
    there, one only avo's list names (HELD) from the list, and a ``security`` row with no name (SPY) from ``etf``.
    A fund is an ETF on the board, an ``etp`` row included (it used to read as a Stock)."""
    from revenuechaser.module_sec_13f import engine
    monkeypatch.setattr(rcread, "identity", lambda ts: [
        {"ticker": "AAA", "name": "A Co", "sector": "Technology", "security_type": "common"},
        {"ticker": "SPY", "name": "", "sector": None, "security_type": "etp"}])
    monkeypatch.setattr(rcread, "etf_names", lambda ts: [
        {"ticker": t, "name": n} for t, n in (("IVV", "iShares Core S&P 500 ETF"), ("SPY", "SPDR S&P 500"))
        if t in set(ts)])
    monkeypatch.setattr(rcread, "my_universe", lambda kinds=(): [
        {"ticker": "HELD", "name": "Held Fund", "kind": "etf"}, {"ticker": "AAA", "name": "List A", "kind": "stock"}])
    meta = engine.load_sec13f_meta(("AAA", "SPY", "IVV", "HELD", "NONE"))
    assert meta["IVV"] == {"name": "iShares Core S&P 500 ETF", "sector": "Unclassified", "type": "ETF"}
    assert meta["HELD"] == {"name": "Held Fund", "sector": "Unclassified", "type": "ETF"}
    assert meta["SPY"]["name"] == "SPDR S&P 500" and meta["SPY"]["type"] == "ETF"
    assert meta["AAA"] == {"name": "A Co", "sector": "Technology", "type": "Stock"}
    assert "NONE" not in meta
