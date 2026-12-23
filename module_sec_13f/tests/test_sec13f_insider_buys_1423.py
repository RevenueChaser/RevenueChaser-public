"""avo, 2 Dec 2026: the first unread ownership table on a board. The 13F board's ``Insider buys 90d`` is the $ of
open-market purchases (Form 4 code P) by officers, directors and 10 % owners in the last 90 days, how many insiders
bought, and a cluster mark when two or more bought within 30 days. Offline, at the ``rcdata.read`` boundary.
"""
from __future__ import annotations

from datetime import date

from revenuechaser.core import ownership
from revenuechaser.module_sec_13f import report

TODAY = date(2026, 12, 2)


def _tx(ticker, owner, day, code="P", shares=100.0, price=10.0, table="non_derivative", officer=True):
    return {"ticker": ticker, "owner_cik": owner, "transaction_date": day, "code": code, "shares": shares,
            "price": price, "tx_table": table, "is_officer": officer, "is_director": False, "is_ten_pct": False}


def test_only_open_market_buys_of_insiders_in_the_window_count(monkeypatch):
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "insider_transactions", lambda tickers, start=None, end=None: [
        _tx("AAA", "1", date(2026, 11, 1)),
        _tx("AAA", "2", date(2026, 11, 20), shares=50.0, price=20.0),
        _tx("AAA", "3", date(2026, 11, 2), code="S"),                      # a sale is not a buy
        _tx("AAA", "4", date(2026, 11, 3), code="A"),                      # an award is not a buy
        _tx("AAA", "5", date(2026, 11, 4), table="derivative"),            # an option line is not a buy
        _tx("AAA", "6", date(2026, 11, 5), officer=False),                 # not an insider
        _tx("AAA", "7", date(2026, 8, 1)),                                 # outside the 90 days
        _tx("BBB", "8", date(2026, 9, 10)), _tx("BBB", "9", date(2026, 11, 25))])   # two buyers, 76 days apart
    got = ownership.insider_buys(["AAA", "BBB", "CCC"], today=TODAY)
    assert set(got) == {"AAA", "BBB"}                                     # no buy: no key, never 0
    assert got["AAA"] == {"usd": 2000.0, "buys": 2, "buyers": 2, "cluster": True, "newest": "2026-11-20",
                          "dropped": 0}
    assert got["BBB"]["buyers"] == 2 and got["BBB"]["cluster"] is False


def test_the_cell_shows_dollars_buyers_and_the_cluster_mark():
    totals = {"AAA": {"2026-06-30": {"shares": 100.0, "value": 1.0, "holders": 2}},
              "BBB": {"2026-06-30": {"shares": 50.0, "value": 1.0, "holders": 1}}}
    enr = {"AAA": {"insider_buys": {"usd": 2_500_000.0, "buys": 3, "buyers": 2, "cluster": True,
                                    "newest": "2026-11-20"}}}
    payload = report.board_payload(totals, {"AAA": {"name": "A"}, "BBB": {"name": "B"}}, enr)
    cells = {row[0]: dict(zip(payload["cols"], row[3]))["insider_buys"] for row in payload["rows"]}
    assert cells["AAA"][0] == "$2.50M · 2 ✱" and "cluster" in cells["AAA"][3]
    assert cells["BBB"][0] == "—"


def test_a_line_priced_far_from_the_close_is_a_typo_and_is_left_out(monkeypatch):
    """SLBT, 29 Sep 2026: the filing put the total ($2.27M) in the price box, which read as a $10.3T buy."""
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "insider_transactions", lambda tickers, start=None, end=None: [
        _tx("AAA", "1", date(2026, 11, 1), price=12.0), _tx("AAA", "2", date(2026, 11, 2), price=2_272_653.0),
        _tx("BBB", "3", date(2026, 11, 2), price=2_272_653.0)])
    got = ownership.insider_buys(["AAA", "BBB"], today=TODAY, ref_price={"AAA": 10.0, "BBB": 10.0})
    assert got["AAA"]["usd"] == 1200.0 and got["AAA"]["dropped"] == 1
    assert "BBB" not in got                                            # only a typo: no buy


def test_a_buy_before_a_ten_for_one_split_is_not_a_typo(monkeypatch):
    """#2251 M2: the reference close is on today's share basis, the Form 4 price on the buy day's. A buy at 100 before
    a 10-for-1 split, against a close of 10 after it, is a real buy, not a price 10x off."""
    from datetime import timedelta

    from revenuechaser.core import prices
    from revenuechaser.module_sec_13f import enrich
    from revenuechaser.rcdata import read
    today = date.today()
    monkeypatch.setattr(read, "insider_transactions", lambda tickers, start=None, end=None: [
        _tx("AAA", "1", today - timedelta(days=20), shares=10.0, price=100.0)])
    monkeypatch.setattr(prices, "_read", lambda sql, params, layer=False: [
        {"ticker": "AAA", "action": "split", "ex_date": today - timedelta(days=10), "value": 10.0}])
    got = enrich._insider_buys(["AAA"], {"AAA": {"2026-09-30": 10.0}})
    assert got["AAA"]["usd"] == 1000.0 and got["AAA"]["dropped"] == 0


def test_only_a_split_after_the_buy_moves_its_price_and_a_typo_still_drops(monkeypatch):
    """#2251 M2: a split on or before the buy day leaves the price alone; a 1-for-10 reverse split after it (0.1)
    multiplies it; a price far off even on today's basis is still a typo."""
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "insider_transactions", lambda tickers, start=None, end=None: [
        _tx("AAA", "1", date(2026, 11, 10), shares=10.0, price=10.0),          # split 1 Nov is before the buy
        _tx("BBB", "2", date(2026, 11, 1), shares=10.0, price=1.0),            # reverse split 10 Nov is after it
        _tx("CCC", "3", date(2026, 11, 1), shares=10.0, price=2_272_653.0)])   # a typo, split or not
    splits = {"AAA": [(date(2026, 11, 1), 10.0)], "BBB": [(date(2026, 11, 10), 0.1)],
              "CCC": [(date(2026, 11, 10), 10.0)]}
    got = ownership.insider_buys(["AAA", "BBB", "CCC"], today=TODAY, splits=splits,
                                 ref_price={"AAA": 10.0, "BBB": 10.0, "CCC": 10.0})
    assert got["AAA"]["usd"] == 100.0 and got["BBB"]["usd"] == 10.0
    assert got["AAA"]["dropped"] == got["BBB"]["dropped"] == 0 and "CCC" not in got


def test_the_home_share_behind_a_depositary_receipt_is_a_buy_not_a_typo(monkeypatch):
    """#2659, TSM: 30 insiders bought the Taiwan share at about $70 while the receipt (5 shares) closed near $450, and
    every line was left out. A price far too high is still a typo there, and a common share keeps both limits."""
    from revenuechaser.core import prices
    from revenuechaser.rcdata import read
    today = date.today()
    monkeypatch.setattr(prices, "_read", lambda sql, params, layer=False: [])
    monkeypatch.setattr(read, "identity", lambda tickers=None: [
        {"ticker": "TSM", "security_type": "adr"}, {"ticker": "AAA", "security_type": "common"}])
    monkeypatch.setattr(read, "insider_transactions", lambda tickers, start=None, end=None: [
        _tx("TSM", "1", today, price=70.0), _tx("TSM", "2", today, price=440.0), _tx("TSM", "3", today, price=90_850.0),
        _tx("AAA", "4", today, price=70.0), _tx("AAA", "5", today, price=440.0)])
    got = ownership.insider_buys_checked(["TSM", "AAA"], {t: {"2026-09-30": 450.0} for t in ("TSM", "AAA")})
    assert (got["TSM"]["usd"], got["TSM"]["buyers"], got["TSM"]["dropped"]) == (51_000.0, 2, 1)
    assert (got["AAA"]["usd"], got["AAA"]["buyers"], got["AAA"]["dropped"]) == (44_000.0, 1, 1)
