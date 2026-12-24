"""#576 (decision A, avo 16 Nov 2026): the 13F board's Short% is FINRA's newest settlement short interest, read through
the one FINRA reader the Earnings board uses too (``core.ownership.finra_short``), over the shares outstanding % Out
divides by, and the cell names its settlement day. Offline, at the ``rcdata.read`` boundary.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core import ownership
from revenuechaser.module_sec_13f import enrich, report


def _finra(rows):
    def reader(tickers, start=None, end=None):
        return [r for r in rows if r["ticker"] in set(tickers) and start <= r["settlement_date"] <= end]
    return reader


def test_the_newest_settlement_wins_and_a_tie_takes_the_tickers_own_symbol(monkeypatch):
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "finra_short_interest", _finra([
        {"ticker": "AAA", "symbol": "AAA", "settlement_date": date(2026, 10, 15), "current_short": 10.0},
        {"ticker": "AAA", "symbol": "AAA.X", "settlement_date": date(2026, 10, 31), "current_short": 20.0},
        {"ticker": "AAA", "symbol": "AAA", "settlement_date": date(2026, 10, 31), "current_short": 30.0},
        {"ticker": "BBB", "symbol": "BBB", "settlement_date": date(2025, 1, 15), "current_short": 5.0}]))
    got = ownership.finra_short(["AAA", "BBB"], date(2026, 10, 1), date(2026, 11, 16))
    assert set(got) == {"AAA"}                                       # BBB's only settlement is outside the window
    assert got["AAA"]["current_short"] == 30.0 and got["AAA"]["settlement_date"] == date(2026, 10, 31)


def test_load_inputs_puts_short_over_the_shares_outstanding(monkeypatch):
    monkeypatch.setattr(ownership, "shares_outstanding", lambda tickers, **_: {
        "AAA": {"shares": 1000.0, "as_of": None, "source": "cover", "note": None},
        "BBB": {"shares": None, "as_of": None, "source": None, "note": "no shares count"}})
    monkeypatch.setattr(enrich, "_short_interest", lambda tickers: {
        "AAA": {"current_short": 50.0, "settlement_date": date(2026, 10, 31)},
        "BBB": {"current_short": 50.0, "settlement_date": date(2026, 10, 31)}})
    monkeypatch.setattr(enrich, "quarter_end_closes", lambda tickers, quarters: {})
    monkeypatch.setattr(ownership, "split_factors_13f", lambda wanted, misdated: {})
    from revenuechaser.module_sec_13f import store
    monkeypatch.setattr(store, "read_breaks", lambda tickers: {})
    got = enrich.load_inputs({"AAA": {"2026-06-30": {}}, "BBB": {"2026-06-30": {}}})
    assert got["AAA"]["short_pct"] == pytest.approx(5.0) and got["AAA"]["short_pct_as_of"] == "2026-10-31"
    assert "short_pct" not in got["BBB"]                             # no shares: no Short%, never 0


def test_a_reverse_split_does_not_inflate_short_pct(monkeypatch):
    """FINRA's pre-split 300 shares over a post-split count of 100: 10 %, not 300 % (1-for-30 on 11 Nov 2026). The
    count is on today's basis whatever its own day (#2399), so an old one still divides a short put on today's."""
    from revenuechaser.module_sec_13f import store
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "security_ids", lambda tickers: {t: "sec:1" for t in tickers})
    monkeypatch.setattr(read, "_split_factors", lambda ids: {"sec:1": [
        {"valid_from": None, "valid_to": date(2026, 6, 1), "split_factor": 900.0},
        {"valid_from": date(2026, 6, 1), "valid_to": date(2026, 11, 11), "split_factor": 30.0}]})
    monkeypatch.setattr(ownership, "shares_outstanding", lambda tickers, **_: {
        "AAA": {"shares": 100.0, "as_of": date(2026, 11, 13), "source": "cover", "note": None},
        "OLD": {"shares": 100.0, "as_of": date(2026, 3, 1), "source": "cover", "note": None}})
    monkeypatch.setattr(enrich, "_short_interest", lambda tickers: {
        "AAA": {"current_short": 300.0, "settlement_date": date(2026, 10, 31)},
        "OLD": {"current_short": 300.0, "settlement_date": date(2026, 10, 31)}})
    monkeypatch.setattr(enrich, "quarter_end_closes", lambda tickers, quarters: {})
    monkeypatch.setattr(ownership, "split_factors_13f", lambda wanted, misdated: {})
    monkeypatch.setattr(store, "read_breaks", lambda tickers: {})
    got = enrich.load_inputs({"AAA": {"2026-06-30": {}}, "OLD": {"2026-06-30": {}}})
    assert (got["AAA"]["short_pct"], got["OLD"]["short_pct"]) == (pytest.approx(10.0), pytest.approx(10.0))


@pytest.mark.parametrize("after, count, want, factor", [
    ([1.0, 1.02], 1_000.0, 3.0, 1.0),                  # no close shows it: nothing is divided (BOLD, POLA, IMTE)
    ([], 1_000.0 / 30, 3.0, 30.0),                     # no close since: the record stands
    ([1.0, 1.0, 1.0, 29.0], 1_000.0 / 30, 3.0, 30.0),  # it trades three sessions late: everything is
    ([31.0], 1_000.0, 0.1, 30.0),                      # traded, the count as filed fits cap ÷ price: new stock (RUBI)
])
def test_a_split_no_close_shows_divides_neither_the_count_nor_the_short(monkeypatch, after, count, want, factor):
    """22 Dec 2026: the share count stood as filed while the short was divided by a split that had not happened."""
    from datetime import timedelta

    from revenuechaser.rcdata import read
    today, ex = date.today(), date.today() - timedelta(days=8)
    monkeypatch.setattr(read, "security_ids", lambda tickers: {t: "sec:1" for t in tickers})
    monkeypatch.setattr(read, "_split_factors", lambda ids: {"sec:1": [
        {"valid_from": None, "valid_to": ex, "split_factor": 30.0}]})
    monkeypatch.setattr(read, "bars", lambda ids, start=None, end=None, basis="nominal": [
        {"security_id": "sec:1", "session_date": ex + timedelta(days=i), "close": c, "volume": 1.0,
         "split_factor": 30.0 if i < 0 else 1.0}
        for i, c in enumerate([1.0, 1.0, *after], start=-2) if start <= ex + timedelta(days=i) <= end])
    monkeypatch.setattr(read, "shares", lambda ids, measure=None: [
        {"security_id": "sec:1", "value": 1_000.0, "as_of": ex - timedelta(days=60)}])
    monkeypatch.setattr(read, "identity", lambda tickers: [{"ticker": "AAA", "security_type": "common"}])
    monkeypatch.setattr(read, "latest_market", lambda tickers: {
        "AAA": {"market_cap": count * 9.0, "price": 9.0}})
    got = ownership.shares_outstanding(["AAA"])["AAA"]["shares"]
    assert got == pytest.approx(count)
    pct = ownership.short_pct({"AAA": (30.0, ex - timedelta(days=20), got, today)})["AAA"]
    assert pct == pytest.approx(want)
    quarter = (ex - timedelta(days=1)).isoformat()                      # the 13F shares over the same count
    assert ownership.split_factors_13f({"AAA": [quarter]}) == {"AAA": {quarter: pytest.approx(factor)}}
    if len(after) == 4:                    # settled between the recorded day and the real one: still the old shares
        late = ownership.short_pct({"AAA": (30.0, ex + timedelta(days=1), got, today)})["AAA"]
        assert late == pytest.approx(want)
    if len(after) == 2:                    # a cap the store built over the recorded split is no reason for a blank
        monkeypatch.setattr(read, "latest_market", lambda tickers: {
            "AAA": {"market_cap": count / 30 * 9.0, "price": 9.0}})
        assert ownership.shares_outstanding(["AAA"])["AAA"]["shares"] == pytest.approx(count)


def test_one_price_move_shows_one_split(monkeypatch):
    """A postponed split stored under both dates divides once."""
    from datetime import timedelta

    from revenuechaser.rcdata import read
    day = date(2026, 12, 15)
    monkeypatch.setattr(read, "bars", lambda ids, start=None, end=None: [
        {"security_id": "s", "session_date": day + timedelta(days=d), "close": c, "volume": 1.0}
        for d, c in [(-15, 1.0), (-14, 1.0), (-1, 1.0), (0, 30.0)]])
    got = ownership.misdated_splits({"s": [
        {"valid_from": None, "valid_to": date(2026, 12, 1), "split_factor": 900.0},
        {"valid_from": date(2026, 12, 1), "valid_to": day, "split_factor": 30.0}]})
    assert got == {"s": [(date(2026, 12, 1), 30.0, None)]}


@pytest.mark.parametrize("closes, want", [
    ([(-90, 1.0), (4, 58.0), (5, 57.0)], {}),                          # the gap holds the jump (PMI)
    ([(-90, 1.0), (4, 1.1), (5, 1.0)], {}),                            # a long gap without it proves nothing
    ([(4, 58.0), (5, 57.0)], {}),                                      # no close before: the record stands
    ([(-28, 1.0), (-27, 50.0), (-1, 50.0), (0, 50.0)], {"s": -27}),    # it traded weeks before the record (INLF)
    ([(-2, 1.0), (-1, 1.0), (0, 1.0), (1, 1.0)], {"s": None}),         # closes on both sides, no jump
    ([(-1, 1.0), (0, 30.0), (5, 0.6), (6, 30.0)], {}),                 # the recorded day fits, a later jump is nearer
    ([(-1, 1.0), (0, 1.0), (5, 1.0), (6, 12.0)], {"s": None}),         # a news jump, too far off the ratio (SVRE)
])
def test_a_split_is_judged_only_on_closes_from_both_sides(monkeypatch, closes, want):
    from datetime import timedelta

    from revenuechaser.rcdata import read
    ex = date(2026, 10, 15)
    monkeypatch.setattr(read, "bars", lambda ids, start=None, end=None: [
        {"security_id": "s", "session_date": ex + timedelta(days=d), "close": c, "volume": 1.0}
        for d, c in closes if start <= ex + timedelta(days=d) <= end])
    got = ownership.misdated_splits({"s": [{"valid_from": None, "valid_to": ex, "split_factor": 50.0}]})
    assert got == {s: [(ex, 50.0, d and ex + timedelta(days=d))] for s, d in want.items()}


@pytest.mark.parametrize("enr, text, note", [
    ({"short_pct": 5.0, "short_pct_as_of": "2026-10-31", "shares_outstanding": 1000.0, "shares_source": "cover"},
     "5.0%", "settlement 2026-10-31"),
    ({"short_pct": 5.0, "short_pct_as_of": "2026-10-31", "shares_outstanding": 1000.0, "shares_source": "estimate"},
     "≈5.0%", "estimate"),
    ({}, "—", None),
])
def test_the_short_cell_names_its_settlement(enr, text, note):
    totals = {"AAA": {"2026-06-30": {"shares": 100.0, "value": 1.0, "holders": 2}}}
    payload = report.board_payload(totals, {"AAA": {"name": "A"}}, {"AAA": enr})
    cell = dict(zip(payload["cols"], payload["rows"][0][3]))["short"]
    assert cell[0] == text
    if note:
        assert note in cell[3]


def test_a_split_recorded_twice_divides_the_count_once(monkeypatch):
    """GFAI, 24 Nov 2026: 1-for-40 on the 17th and the 24th, one jump; Short% read 0.07 for about 2.7."""
    from datetime import timedelta

    from revenuechaser.rcdata import read
    today, ex = date.today(), date.today() - timedelta(days=10)
    first = ex - timedelta(days=7)
    monkeypatch.setattr(read, "security_ids", lambda tickers: {t: "s" for t in tickers})
    monkeypatch.setattr(read, "_split_factors", lambda ids: {"s": [
        {"valid_from": None, "valid_to": first, "split_factor": 1600.0},
        {"valid_from": first, "valid_to": ex, "split_factor": 40.0}]})
    monkeypatch.setattr(read, "bars", lambda ids, start=None, end=None: [
        {"security_id": "s", "session_date": ex + timedelta(days=d), "close": c, "volume": 1.0}
        for d, c in [(-8, 0.13), (-7, 0.12), (-1, 0.085), (0, 2.9)]])
    monkeypatch.setattr(read, "shares", lambda ids, measure=None: [
        {"security_id": "s", "value": 24_350_000.0, "as_of": ex - timedelta(days=200)}])
    monkeypatch.setattr(read, "identity", lambda tickers: [{"ticker": "GFAI", "security_type": "common"}])
    # Under 1.25x the count (#2748): further up, new shares were issued and cap ÷ price stands in.
    monkeypatch.setattr(read, "latest_market", lambda tickers: {"GFAI": {"market_cap": 719_000.0, "price": 1.0}})
    assert ownership.shares_outstanding(["GFAI"], today)["GFAI"]["shares"] == pytest.approx(24_350_000 / 40)


@pytest.mark.parametrize("factor, before, after, cash, want", [
    (30.0, 3.87, 10.40, 3.6082, "stands"),     # split and special dividend on one day (FULC, 15 Dec 2026)
    (3.0, 20.75, 19.20, 45.0, "stands"),       # a dividend over the whole close, per new share (NVRI, 2 Jun 2026)
    (30.0, 2.66, 0.43, 2.25, None),            # the dividend came off, the split did not trade (BOLD)
    (3.0, 1.00, 1.70, None, "stands"),         # a real split on a day the stock fell 43 %
    (3.0, 1.00, 1.25, None, "stands"),         # ... or 58 %, as the prices build judges it (OIO, 24 Apr 2026)
    (0.1, 100.0, 10.2, None, "stands"),        # a 10-for-1 split that traded
    (0.1, 100.0, 99.0, None, None),            # ... and one that did not
])
def test_a_dividend_or_a_bad_day_does_not_hide_a_split(monkeypatch, factor, before, after, cash, want):
    from datetime import timedelta

    from revenuechaser.rcdata import read
    ex = date(2026, 12, 15)
    monkeypatch.setattr(read, "bars", lambda ids, start=None, end=None: [
        {"security_id": "s", "session_date": ex + timedelta(days=d), "close": c, "volume": 1.0}
        for d, c in [(-1, before), (0, after)]])
    monkeypatch.setattr(read, "actions", lambda ids, start=None, end=None: [
        {"security_id": "s", "ex_date": ex, "action": "cash_dividend", "amount": cash, "applied": False,
         "not_applied_why": "the amount is not below the close"}])
    got = ownership.misdated_splits({"s": [{"valid_from": None, "valid_to": ex, "split_factor": factor}]})
    assert got == ({} if want else {"s": [(ex, factor, None)]})


def test_a_dividend_the_prices_build_left_out_does_not_hide_a_split(monkeypatch):
    """Alpaca's cash twin of a 4-for-1 stock dividend is not cash: the 4.00 to 1.00 is the split."""
    from datetime import timedelta

    from revenuechaser.rcdata import read
    ex = date(2026, 12, 15)
    monkeypatch.setattr(read, "bars", lambda ids, start=None, end=None: [
        {"security_id": "s", "session_date": ex + timedelta(days=d), "close": c, "volume": 1.0}
        for d, c in [(-1, 4.0), (0, 1.0)]])
    monkeypatch.setattr(read, "actions", lambda ids, start=None, end=None: [
        {"security_id": "s", "ex_date": ex, "action": "cash_dividend", "amount": 3.0, "applied": False,
         "not_applied_why": "the same rate as Alpaca's stock dividend that day"}])
    assert ownership.misdated_splits({"s": [{"valid_from": None, "valid_to": ex, "split_factor": 0.25}]}) == {}


@pytest.mark.parametrize("recorded, small, want", [
    (date(2026, 12, 1), 2.4, None),              # the smaller split shows its own ratio: that move is taken
    (date(2026, 12, 1), 1.0, date(2026, 12, 15)),     # without it the move is the late 1-for-3
    (date(2025, 12, 19), 1.0, "stands"),         # recorded before the first day that is checked
])
def test_a_smaller_split_keeps_its_own_move(monkeypatch, recorded, small, want):
    from datetime import timedelta

    from revenuechaser.rcdata import read
    late = recorded + timedelta(days=14)
    monkeypatch.setattr(read, "bars", lambda ids, start=None, end=None: [
        {"security_id": "s", "session_date": recorded + timedelta(days=d), "close": c, "volume": 1.0}
        for d, c in [(-1, 1.0), (0, 1.0), (13, 1.0), (14, 2.4)]])
    got = ownership.misdated_splits({"s": [
        {"valid_from": None, "valid_to": recorded, "split_factor": 3.0 * small},
        {"valid_from": recorded, "valid_to": late, "split_factor": small}]})
    assert got == ({} if want == "stands" else {"s": [(recorded, pytest.approx(3.0), want)]})
