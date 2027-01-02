"""The insider trades list of v2's ticker page (#3259): one row per insider, day and kind of trade, from Form 4 lines.
Offline, at the ``rcdata.read`` boundary; every name is invented."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core import ownership
from revenuechaser.rcdata import read

TODAY = date(2026, 12, 23)
DAY = date(2026, 12, 1)


def _tx(owner="1", day=DAY, code="P", shares=100.0, price=10.0, after=1000.0, accession="a", **more):
    return {"ticker": "AAA", "accession": accession, "owner_cik": owner, "owner_name": f"Owner {owner}", "owners": 1,
            "transaction_date": day, "code": code, "shares": shares, "price": price, "shares_after": after,
            "tx_table": "non_derivative", "security_title": "Common Stock", "is_officer": True, "is_director": False,
            "is_ten_pct": False, "officer_title": "CFO", "aff10b5one": None, **more}


@pytest.fixture
def trades(monkeypatch):
    """The list made of the given lines; the stock closed at 10 on every day, and is a receipt when asked."""
    def make(*lines, kind="common"):
        monkeypatch.setattr(read, "company_insider_transactions", lambda ticker, start=None, end=None: list(lines))
        monkeypatch.setattr(read, "insider_transactions", lambda tickers, start=None, end=None: list(lines))
        monkeypatch.setattr(read, "company_tickers", lambda ticker: [ticker])
        monkeypatch.setattr(read, "identity", lambda tickers=None: [{"ticker": "AAA", "security_type": kind}])
        monkeypatch.setattr(ownership, "_day_closes", lambda tickers, start, end: {"AAA": [(DAY, 10.0)]})
        return ownership.insider_trades("AAA", TODAY)
    return make


def test_each_kind_of_trade_is_named_and_only_open_market_trades_have_a_side(trades):
    got = trades(*(_tx(owner=code, code=code) for code in "PSAMXFGCDJ"))
    assert {r["name"][-1]: (r["trade"], r["side"]) for r in got} == {
        "P": ("Buy", "buy"), "S": ("Sale", "sale"), "A": ("Grant", None), "M": ("Option exercise", None),
        "X": ("Option exercise", None), "F": ("Shares kept for tax", None), "G": ("Gift", None), "C": ("Conversion", None),
        "D": ("Sale to the company", None), "J": ("Other", None)}


def test_the_fills_of_one_sale_are_one_row_with_the_average_price(trades):
    got = trades(_tx(code="S", shares=100.0, price=10.0, after=900.0), _tx(code="S", shares=300.0, price=12.0, after=600.0),
                 _tx(code="S", day=date(2026, 12, 2), after=500.0))
    assert [(r["day"], r["shares"], r["price"], r["value"]) for r in got] == [
        ("2026-12-02", 100.0, 10.0, 1000.0), ("2026-12-01", 400.0, 11.5, 4600.0)]


def test_a_trade_two_filings_tell_counts_once_and_two_holders_stay_two(trades):
    owner, group = _tx("1", accession="a", is_ten_pct=True), _tx("2", accession="b")
    assert len(trades(owner, group)) == 1
    assert len(trades(_tx("1", accession="a"), _tx("1", accession="b"))) == 1            # the amended filing
    assert len(trades(_tx("1", accession="a"), _tx("2", accession="b"))) == 2


def test_a_corrected_filing_takes_the_place_of_the_first_one(trades):
    first = {"accession": "a", "filed": date(2026, 12, 2)}
    fix = {"accession": "b", "filed": date(2026, 12, 9), "form": "4/A"}
    def told(*lines):
        return [(r["shares"], r["value"]) for r in trades(*lines)]
    assert told(_tx(after=2000.0, **fix), _tx(**first)) == [(100.0, 1000.0)]                      # the shares held after
    assert told(_tx(price=11.0, **fix), _tx(**first)) == [(100.0, 1100.0)]                        # the price
    assert told(_tx(shares=90.0, **fix), _tx(**first)) == [(90.0, 900.0)]                         # the shares
    assert told(_tx(shares=7.0, after=1007.0, **fix), _tx(**first)) == [(107.0, 1070.0)]          # a fill the first one forgot
    assert told(_tx(shares=90.0, **{**fix, "form": "4"}), _tx(**first)) == [(190.0, 1900.0)]      # not a correction
    two = [_tx(after=900.0, **first), _tx(after=800.0, **first)]
    assert told(_tx(after=700.0, **fix), _tx(after=900.0, **fix), *two) == [(200.0, 2000.0)]      # both fills told again, one changed
    fills = [_tx(after=8.0, **first), _tx(after=7.0, **first)]
    for again in ((9.0, 8.0, 7.0), (7.0, 8.0, 9.0)):                                             # a fill the first one forgot, beside the
        assert told(*(_tx(after=n, **fix) for n in again), *fills) == [(300.0, 3000.0)]          # others: none of theirs is taken for it
    assert trades(_tx(code="S", aff10b5one=True, **fix), _tx(code="S", **first))[0]["notes"] == ["10b5-1 plan"]
    assert trades(_tx("2", is_ten_pct=True, **fix), _tx("1", **first))[0]["name"] == "Owner 1"    # under who filed it first


def test_a_correction_that_changes_more_than_one_number_is_told_once(trades):
    """The shapes of 306 real corrections of 2026, with invented numbers."""
    def sale(shares, price, after, form="4", held="D"):
        return _tx(code="S", shares=shares, price=price, after=after, acquired_disposed="D", direct_indirect=held, form=form,
                   accession=form, filed=date(2026, 12, 2 if form == "4" else 9))

    def told(first, fix):
        return sum(r["shares"] for r in trades(*(sale(*x, form="4/A") if len(x) == 3 else sale(*x[:3], "4/A", x[3]) for x in fix),
                                               *(sale(*x) if len(x) == 3 else sale(*x[:3], "4", x[3]) for x in first)))
    assert told([(500.0, 10.0, 500.0)], [(50.0, 11.0, 950.0)]) == 50.0                              # both from 1,000 shares held
    assert told([(100.0, 10.0, 900.0)], [(60.0, 10.5, 940.0), (40.0, 9.5, 900.0)]) == 100.0         # one line told as two
    assert told([(60.0, 10.5, 940.0), (40.0, 9.5, 900.0)], [(100.0, 10.1, 900.0)]) == 100.0         # two lines told as one
    assert told([(300.0, 10.0, 700.0), (200.0, 10.0, 0.0, "I")], [(500.0, 10.0, 500.0)]) == 500.0   # the insider's own, not a trust's
    assert told([(100.0, 10.0, 900.0)], [(100.0, 10.004, 5000.0)]) == 100.0                         # the exact price, another holding
    # what the first filing forgot stays beside it: a sale that goes on where the other ended, and one of another ownership
    assert told([(100.0, 10.0, 900.0)], [(30.0, 10.0, 870.0)]) == 130.0
    assert told([(100.0, 10.0, 900.0)], [(20.0, 9.0, 80.0, "I")]) == 120.0
    assert told([(100.0, 10.0, 900.0)], [(100.0, 10.004, 800.0)]) == 200.0                          # an equal lot at nearly the price
    assert told([(50.0, 10.0, 500.0, "I")], [(40.0, 10.0, 200.0, "I")]) == 90.0                     # another trust, the same price
    assert told([(100.0, 10.0, 900.0), (100.0, 11.0, 800.0)], [(100.0, 10.5, 900.0), (100.0, 12.0, 700.0)]) == 300.0


def test_a_correction_of_a_grant_takes_its_own_line_and_else_none(trades):
    """Grants of a day have one price, 0, so only the size and the holding tell them apart."""
    def left(first, *fix):
        lines = [_tx(code="A", price=0.0, shares=n, after=after, accession=form, form=form, filed=date(2026, 12, 2 if form == "4" else 9))
                 for form, told in (("4/A", fix), ("4", first)) for n, after in told]
        return sorted(r["shares"] for _, r in ownership._share_lines(lines, date(2026, 1, 1), TODAY))
    two = [(1000.0, 5000.0), (1600.0, 6600.0)]                                  # from 4,000 shares held, then from 5,000
    assert left(two, (1100.0, 6400.0)) == [1100.0, 1600.0]                      # the nearest size, not the nearest holding
    assert left(two, (300.0, 6000.0)) == [300.0, 1000.0, 1600.0]                # a grant the first filing forgot
    assert left(two, (800.0, 9000.0)) == [800.0, 1000.0, 1600.0]                # far from both holdings: not certain, so beside them
    assert left([(100.0, 1100.0)], (900.0, 1900.0)) == [900.0]                  # both from 1,000 shares held
    assert left([(1000.0, 5000.0)], (500.0, 4600.0)) == [500.0]                 # the only one on both sides: half the size will do
    assert left([(1000.0, 5000.0)], (500.0, 5500.0)) == [500.0, 1000.0]         # but not where it goes on from the other
    assert left([(1000.0, 5000.0)], (300.0, 4600.0)) == [300.0, 1000.0]         # nor at a third of it


def test_a_trade_two_holders_tell_is_corrected_by_either(trades):
    first, second = _tx("1", accession="a", filed=date(2026, 12, 2), is_ten_pct=True), _tx("2", accession="b", filed=date(2026, 12, 3))
    fix = [_tx("2", after=900.0, accession="c", filed=date(2026, 12, 9), form="4/A"),
           _tx("1", after=900.0, accession="d", filed=date(2026, 12, 10), form="4/A", is_ten_pct=True)]
    for told in (fix[:1], fix[1:], fix):
        assert [(r["name"], r["shares"]) for r in trades(*told, second, first)] == [("Owner 1", 100.0)]


def test_a_correction_takes_no_line_of_another_kind_of_share(trades):
    first, fix = {"accession": "a", "filed": date(2026, 12, 2)}, {"accession": "b", "filed": date(2026, 12, 9), "form": "4/A"}
    for one, other in (("Series A Common Stock", "Series C Common Stock"), ("Series A Preferred Stock", "Common Stock"), ("Common Shares", "Common Stock")):
        lines = [_tx(code="A", price=0.0, after=500.0, security_title=one, **first), _tx(code="A", price=0.0, after=700.0, security_title=other, **first)]
        got = ownership._share_lines([_tx(code="A", price=0.0, after=750.0, security_title=other, **fix), *lines], date(2026, 1, 1), TODAY)
        assert {(r["security_title"], r["shares_after"]) for _, r in got} == {(one, 500.0), (other, 750.0)}
    pref, common = {"security_title": "Series A Preferred Stock"}, {"security_title": "Common Stock"}
    assert [r["side"] for r in trades(_tx(**common, **fix), _tx(**pref, **first))] == ["buy"]                 # only the title was wrong
    assert sorted(str(r["side"]) for r in trades(_tx(**common, **fix), _tx(**pref, **fix), _tx(**pref, **first))) == ["None", "buy"]     # a line it forgot
    late = {"accession": "c", "filed": date(2026, 12, 10)}                                                    # the second holder's filing
    assert [r["side"] for r in trades(_tx("2", **common, **late), _tx(**common, **fix), _tx(is_ten_pct=True, **pref, **first))] == ["buy"]
    two = [_tx(o, is_ten_pct=True, security_title=t, **f) for o, f in (("1", first), ("2", late)) for t in ("Series A Common Stock", "Series C Common Stock")]
    assert len(ownership._share_lines(two, date(2026, 1, 1), TODAY)) == 2


def test_a_plan_sale_and_a_preferred_share_are_said(trades):
    plan, pref = trades(_tx("1", code="S", aff10b5one=True), _tx("2", security_title="Series A Preferred Stock"))
    if plan["side"] is None:
        plan, pref = pref, plan
    assert plan["notes"] == ["10b5-1 plan"] and plan["side"] == "sale"
    assert pref["notes"] == ["preferred share"] and pref["side"] is None and pref["trade"] == "Buy"
    assert trades(_tx(security_title="Preferred ADS"), kind="adr")[0]["notes"] == []


def test_a_price_that_cannot_be_right_keeps_the_trade_without_its_value(trades):
    (row,) = trades(_tx(price=1000.0))
    assert (row["shares"], row["price"], row["value"], row["notes"]) == (100.0, None, None, ["price in the filing cannot be right"])
    assert trades(_tx(code="M", price=1000.0))[0]["value"] == 100_000.0             # an exercise price is no market price
    assert trades(_tx(price=1.0), kind="adr")[0]["price"] == 1.0                    # a receipt can stand for many shares


def test_a_price_with_no_close_to_check_it_against_says_so(trades):
    (row,) = trades(_tx(day=date(2026, 11, 2), price=2_270_000.0))
    assert row["notes"] == [ownership.PRICE_UNCHECKED] and row["value"] == 227_000_000.0
    assert trades(_tx(day=date(2026, 11, 2), code="A"))[0]["notes"] == []


def test_a_trade_without_a_price_has_no_value_and_never_zero(trades):
    (row,) = trades(_tx(code="A", price=0.0))
    assert row["price"] is None and row["value"] is None


def test_the_window_the_option_lines_and_the_roles(trades):
    got = trades(_tx("1", day=date(2025, 12, 22)), _tx("2", day=date(2026, 12, 24)), _tx("3", tx_table="derivative"),
                 _tx("4", shares=None), _tx("5", day=date(2025, 12, 23), is_director=True, is_ten_pct=True, owners=3))
    assert [(r["name"], r["role"], r["others"]) for r in got] == [("Owner 5", "CFO, Director, 10% owner", 2)]
    assert trades(_tx(is_officer=False))[0]["role"] == "Other" and trades() == []


def test_the_buys_of_the_list_add_up_to_the_13f_boards_figure(trades):
    lines = [_tx("1", shares=100.0, after=1.0), _tx("1", shares=50.0, price=11.0, after=2.0), _tx("2", shares=30.0, accession="b"),
             _tx("2", shares=30.0, accession="c", is_ten_pct=True), _tx("3", price=5000.0), _tx("4", code="S"),
             _tx("5", security_title="Preferred Stock")]
    bought = [r["value"] for r in trades(*lines) if r["side"] == "buy" and r["value"] is not None]
    assert sum(bought) == ownership.insider_buys(["AAA"], today=TODAY)["AAA"]["usd"] == 1850.0


def test_the_filed_trades_are_the_large_ones_first_filed_in_the_window(monkeypatch):
    """#3256: a correction of a trade filed before the window is no new filing, and small fills add up to one trade."""
    since, late = date(2026, 12, 10), date(2026, 3, 2)
    lines = [_tx("1", shares=30_000.0, after=1.0, filed=date(2026, 12, 11)), _tx("1", shares=30_000.0, after=2.0, filed=date(2026, 12, 11)),
             _tx("2", shares=49_999.0, after=3.0, filed=date(2026, 12, 11), accession="b"),
             _tx("3", shares=70_000.0, after=4.0, filed=date(2026, 12, 3), accession="c"),
             _tx("3", shares=70_000.0, after=4.0, filed=date(2026, 12, 12), accession="d"),
             _tx("4", code="A", shares=90_000.0, after=5.0, filed=date(2026, 12, 11), accession="e"),
             _tx("9", shares=60_000.0, after=8.0, filed=date(2026, 12, 11), accession="j"),                        # a second holder of the
             _tx("8", shares=60_000.0, after=8.0, filed=date(2026, 12, 3), accession="i", is_ten_pct=True),         # trade files a week later
             _tx("10", shares=30_000.0, after=9.0, filed=date(2026, 12, 11), accession="k"),
             _tx("10", shares=30_000.0, after=10.0, filed=date(2026, 12, 12), accession="l", form="4/A")]          # corrected, not doubled
    lines = [{**r, "issuer_cik": "0000000111"} for r in lines]
    two = {"issuer_cik": "222", "price": 20.0, "shares": 50_000.0, "filed": date(2026, 12, 11)}
    lines += [_tx("5", accession="f", **{**two, "ticker": None}, security_title="Class A Common Stock"),       # its symbol box holds two
              _tx("6", accession="g", **{**two, "issuer_cik": "333", "ticker": "NOT"}),                       # not a name we keep
              _tx("7", accession="h", day=late, **{**two, "issuer_cik": "444", "ticker": "LAT"}),              # filed nine months late
              _tx("11", accession="m", **{**two, "issuer_cik": "555", "ticker": "NOC"})]                      # no close to check its price against
    asked = []

    def filed(start, ciks=None, days=()):
        asked.append((ciks and sorted(ciks), sorted(days)))
        return [r for r in lines if r["filed"] >= start and (ciks is None or r["issuer_cik"].lstrip("0") in ciks)]
    monkeypatch.setattr(read, "my_universe", lambda: [{"ticker": t} for t in ("AAA", "HEI", "HEI-A", "LAT", "NOC")])
    monkeypatch.setattr(read, "insider_transactions_filed", filed)
    monkeypatch.setattr(read, "identity", lambda: [{"ticker": t, "cik": c, "security_type": "common"} for t, c in
                                                   (("AAA", "111"), ("HEI", "222"), ("HEI-A", "222"), ("LAT", "444"), ("NOC", "555"), ("NOT", "333"), ("ODD", None))])
    closes = {"AAA": [(DAY, 10.0)], "HEI": [(DAY, 25.0)], "HEI-A": [(DAY, 20.0)], "LAT": [(late, 20.0)]}
    ranges = []
    monkeypatch.setattr(ownership, "_day_closes", lambda tickers, start, end: ranges.append((sorted(tickers), start)) or {t: closes[t] for t in tickers if t in closes})
    got = ownership.insider_trades_filed(since, 500_000, TODAY)
    assert [(r["ticker"], r["tickers"], r["name"], r["value"], r["filed"], r["notes"]) for r in got] == [
        ("AAA", ["AAA"], "Owner 1", 600_000.0, "2026-12-11", []), ("HEI", ["HEI", "HEI-A"], "Owner 5", 1_000_000.0, "2026-12-11", ["Class A"]),
        ("LAT", ["LAT"], "Owner 7", 1_000_000.0, "2026-12-11", [])] and {r["cik"] for r in got} == {"111", "222", "444"}
    assert ranges == [(["AAA", "HEI", "HEI-A", "NOC"], date(2026, 11, 21)), (["LAT"], date(2026, 2, 20))]
    assert asked == [(None, []), (["111", "222", "444", "555"], [late, DAY])]      # one read for all names, however many, and of the trades' days only
    assert ownership.insider_trades_filed(since, 5_000_000, TODAY) == []


def test_the_list_of_all_names_has_the_small_trades_and_every_other_kind_when_asked(monkeypatch):
    """The Insiders tab of SEC 13F (#3259): what the company's own list holds, of every name we keep."""
    filed = date(2026, 12, 11)
    lines = [_tx("1", filed=filed, aff10b5one=True, code="S"), _tx("2", filed=filed, price=900.0, accession="b"),
             _tx("3", filed=filed, code="A", price=None, accession="c"), _tx("4", filed=filed, code="F", accession="d"),
             _tx("5", filed=filed, ticker="NOC", issuer_cik="222", accession="e"),
             _tx("6", filed=filed, ticker="NOT", issuer_cik="333", accession="f")]
    lines = [{"issuer_cik": "111", **r} for r in lines]
    monkeypatch.setattr(read, "my_universe", lambda: [{"ticker": "AAA"}, {"ticker": "NOC"}])
    monkeypatch.setattr(read, "insider_transactions_filed", lambda since, ciks=None, days=(): [
        r for r in lines if ciks is None or r["issuer_cik"] in ciks])
    monkeypatch.setattr(read, "identity", lambda: [{"ticker": t, "cik": c, "security_type": "common"} for t, c in
                                                   (("AAA", "111"), ("NOC", "222"), ("NOT", "333"))])
    monkeypatch.setattr(ownership, "_day_closes", lambda tickers, start, end: {"AAA": [(DAY, 10.0)]})

    def got(**kw):
        return {(r["ticker"], r["name"][-1]): (r["trade"], r["side"], r["value"], r["notes"], r["filed"])
                for r in ownership.insider_trades_filed(date(2026, 11, 23), 0, TODAY, **kw)}
    sided = {("AAA", "1"): ("Sale", "sale", 1000.0, ["10b5-1 plan"], "2026-12-11"),
             ("AAA", "2"): ("Buy", "buy", None, ["price in the filing cannot be right"], "2026-12-11"),
             ("NOC", "5"): ("Buy", "buy", 1000.0, [ownership.PRICE_UNCHECKED], "2026-12-11")}
    assert got(checked=False) == sided
    assert got(sided=False, checked=False) == {**sided, ("AAA", "3"): ("Grant", None, None, [], "2026-12-11"),
                                               ("AAA", "4"): ("Shares kept for tax", None, 1000.0, [], "2026-12-11")}
    assert ("NOC", "5") not in got()                     # an alert waits for the price (#3256)


def test_each_share_class_is_told_apart_and_checked_against_its_own_price(trades, monkeypatch):
    """BRK-A and BRK-B: one list for the company, a class A share worth 1,500 of class B, and a sale of both on one day."""
    trades()
    lines = [_tx(code="S", price=750.0, security_title="Class A Common Stock"), _tx(code="S", price=0.5, after=2.0, security_title="Class B Common Stock"),
             _tx("2", price=9000.0, security_title="Class B Common Stock"), _tx("3", price=0.5, security_title="Common Stock")]
    monkeypatch.setattr(read, "company_insider_transactions", lambda ticker, start=None, end=None: lines)
    monkeypatch.setattr(read, "company_tickers", lambda ticker: ["AAA", "AAB", "AAN"])
    monkeypatch.setattr(read, "identity", lambda tickers: [{"ticker": t, "security_type": k} for t, k in
                                                            (("AAA", "common"), ("AAB", "common"), ("AAN", "note"))])
    asked = []
    monkeypatch.setattr(ownership, "_day_closes", lambda tickers, start, end: asked.append(tickers) or {"AAA": [(DAY, 750.0)], "AAB": [(DAY, 0.5)]})
    got = {(r["name"], *r["notes"]): r["price"] for r in ownership.insider_trades("AAB", TODAY)}
    assert got == {("Owner 1", "Class A"): 750.0, ("Owner 1", "Class B"): 0.5, ("Owner 3",): 0.5,
                   ("Owner 2", "Class B", "price in the filing cannot be right"): None}
    assert asked == [["AAA", "AAB"]]
    lines[:] = [_tx(security_title="Series A Common Stock"), _tx(price=20.0, after=2.0, security_title="Series C Common Stock")]
    assert {r["notes"][0]: r["shares"] for r in ownership.insider_trades("AAB", TODAY)} == {"Series A": 100.0, "Series C": 100.0}
    ownership.insider_trades("AAN", TODAY)
    assert asked[-1] == ["AAA", "AAB", "AAN"]            # a note's page lists the trades in the shares, and checks them there
