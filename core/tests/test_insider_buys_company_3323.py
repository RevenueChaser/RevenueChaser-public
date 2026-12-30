"""Insider buys are read by company, and a corrected Form 4 takes the place of the first one (#3323, #3335). Offline, at the
``rcdata.read`` boundary; every name is invented."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core import ownership
from revenuechaser.rcdata import read

TODAY = date(2026, 12, 23)
DAY = date(2026, 12, 1)
SECURITIES = [("AAA.A", "0000000011", "common"), ("AAA.B", "0000000011", "common"), ("AAA-PA", "0000000011", "preferred"),
              ("AAAW", "0000000011", "warrant"), ("FND1", "0000000022", "etp"), ("FND2", "0000000022", "etp"), ("SOLO", None, "common")]


def _tx(ticker="AAA.A", cik="11", line=1, accession="a", **more):
    return {"ticker": ticker, "issuer_cik": cik, "accession": accession, "line": line, "filed": date(2026, 12, 2), "form": "4",
            "owner_cik": "1", "owner_name": "Owner 1", "transaction_date": DAY, "code": "P", "shares": 30_000.0, "price": 10.0,
            "shares_after": 31_000.0, "tx_table": "non_derivative", "security_title": "Common Stock", "direct_indirect": "D",
            "acquired_disposed": "A", "is_officer": True, "is_director": False, "is_ten_pct": False, **more}


@pytest.fixture
def buys(monkeypatch):
    """``insider_buys`` over the given lines, read by ticker and by company as the store answers."""
    def make(*lines, asked=("AAA.A", "AAA.B"), closes=None, receipts=()):
        monkeypatch.setattr(read, "identity", lambda tickers=None: [
            {"ticker": t, "cik": cik, "security_type": kind} for t, cik, kind in SECURITIES if tickers is None or t in tickers])
        monkeypatch.setattr(read, "insider_transactions", lambda tickers, start=None, end=None: [
            r for r in lines if r["ticker"] in tickers])
        monkeypatch.setattr(read, "insider_transactions_filed", lambda since, ciks=None, days=(): [
            r for r in lines if r["issuer_cik"].lstrip("0") in ciks])
        monkeypatch.setattr(ownership, "_day_closes", lambda tickers, start, end: {
            t: [(DAY, c)] for t, c in (closes or {}).items() if t in tickers})
        return {t: (b["usd"], b["buys"], b["dropped"]) for t, b in ownership.insider_buys(
            asked, today=TODAY, receipts=receipts).items()}
    return make


@pytest.mark.parametrize("named", ["AAA.B", "AAA.A", None, "AAAW"])
def test_every_share_class_shows_the_companys_buys_once(buys, named):
    """The store names one class, or none ("HEI, HEI.A"), or the warrant; both classes show the one purchase."""
    assert buys(_tx(named)) == {"AAA.A": (300_000.0, 1, 0), "AAA.B": (300_000.0, 1, 0)}
    assert buys(_tx(named), asked=["AAA.B"]) == {"AAA.B": (300_000.0, 1, 0)}
    assert set(buys(_tx(named), asked=["AAA.A", "AAAW"])) == {"AAA.A"} | ({"AAAW"} if named == "AAAW" else set())


def test_an_etf_a_preferred_share_and_a_share_without_a_company_are_read_by_their_ticker(buys):
    """An ETF's company number is its trust's: a buy of one is no buy of the next, as it is with two share classes."""
    assert buys(_tx("AAA.A"), asked=["AAA-PA", "AAA.B"]) == {"AAA.B": (300_000.0, 1, 0)}
    assert buys(_tx("FND1", "22"), asked=["FND1", "FND2"]) == {"FND1": (300_000.0, 1, 0)}
    assert buys(_tx("SOLO", "33"), asked=["SOLO"]) == {"SOLO": (300_000.0, 1, 0)}


def test_a_price_is_right_when_it_fits_one_of_the_classes(buys):
    """One class can cost many times the other (BRK-A, BRK-B)."""
    dear = _tx("AAA.A", price=15_000.0, shares=1.0)
    assert buys(dear, closes={"AAA.A": 15_100.0, "AAA.B": 10.0}) == {"AAA.A": (15_000.0, 1, 0), "AAA.B": (15_000.0, 1, 0)}
    assert buys(_tx(price=900.0), closes={"AAA.A": 15_100.0, "AAA.B": 10.0})["AAA.A"] == (None, 0, 1)


@pytest.mark.parametrize("fixed, usd", [({"shares_after": 32_000.0}, 300_000.0), ({"price": 11.0}, 330_000.0),
                                        ({"shares": 29_000.0}, 290_000.0)])
def test_a_corrected_filing_is_no_second_purchase(buys, fixed, usd):
    fix = _tx(accession="b", form="4/A", filed=date(2026, 12, 9), **fixed)
    assert buys(_tx(), fix, asked=["AAA.A"]) == {"AAA.A": (usd, 1, 0)}


def test_a_purchase_two_owners_told_counts_when_the_first_ticks_no_role(buys):
    """GROW, 6 Nov 2026: of two joint owners the first to file ticks no role, the other is the 10 % owner."""
    group = _tx(accession="b", owner_cik="2", owner_name="Owner 2", is_officer=False, is_ten_pct=True, filed=date(2026, 12, 9))
    assert buys(_tx(is_officer=False), group) == {"AAA.A": (300_000.0, 1, 0), "AAA.B": (300_000.0, 1, 0)}
    assert buys(_tx(is_officer=False)) == {}


def test_a_correction_by_the_other_owner_leaves_the_role_of_the_first():
    """The trade stands under its first owner; the other's role beside that name is wrong, and without the 10 % mark a third
    owner's filing of the trade counted again."""
    first = _tx(is_officer=False, is_ten_pct=True)
    other = {"owner_cik": "2", "owner_name": "Owner 2", "is_officer": False, "is_director": True}
    fix = _tx(accession="c", form="4/A", filed=date(2026, 12, 9), price=11.0, **other)
    third = _tx(accession="d", owner_cik="3", filed=date(2026, 12, 10), price=11.0)
    lines = ownership._share_lines([first, _tx(accession="b", filed=date(2026, 12, 3), **other), fix, third], DAY, TODAY)
    assert [(r["owner_name"], r["is_ten_pct"], r["is_director"], r["price"]) for _, r in lines] == [("Owner 1", True, False, 11.0)]
    joint = _tx(accession="b", filed=date(2026, 12, 3), **other)
    assert [r["owner_name"] for _, r in ownership._share_lines([_tx(is_officer=False), {**joint, "is_ten_pct": True}], DAY, TODAY)] == ["Owner 2"]


def test_a_correction_can_tick_the_role(buys):
    fix = _tx(accession="b", form="4/A", filed=date(2026, 12, 9), price=11.0)
    assert buys(_tx(is_officer=False), fix) == {"AAA.A": (330_000.0, 1, 0), "AAA.B": (330_000.0, 1, 0)}
    assert buys(_tx(), {**fix, "is_officer": False}, asked=["AAA.A"]) == {"AAA.A": (330_000.0, 1, 0)}


@pytest.mark.parametrize("ticker, title", [("AAA-PA", "Depositary Shares, Series A"), ("AAAW", "Warrants to purchase Common Stock")])
def test_a_line_of_the_companys_warrant_or_preferred_share_is_no_buy_of_its_shares(buys, ticker, title):
    lines = _tx(ticker, security_title=title), _tx("AAA.B", accession="b", shares=1_000.0)
    assert buys(*lines, asked=["AAA.A"]) == {"AAA.A": (10_000.0, 1, 0)}


def test_unread_companies_still_show_the_tickers_own_buys_once(buys, monkeypatch):
    buys(_tx(), _tx(accession="b", form="4/A", filed=date(2026, 12, 9), price=11.0))
    monkeypatch.setattr(read, "identity", lambda tickers=None: 1 / 0)
    got = ownership.insider_buys(["AAA.A", "AAA.B"], today=TODAY)
    assert {t: b["usd"] for t, b in got.items()} == {"AAA.A": 330_000.0}
