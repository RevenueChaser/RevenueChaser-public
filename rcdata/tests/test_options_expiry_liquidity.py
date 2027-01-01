"""``option_expiry_liquidity`` (options 4): the nightly Alpaca chain summed per name and expiry, for the Earnings Radar
liquidity gate without UW. The sums (``alpaca_chain.expiry_rows``) and the read of the newest session."""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata import read
from revenuechaser.rcdata.build.options import alpaca_chain, tables

from . import screener_fixture

D = date(2026, 12, 8)
E1, E2 = date(2026, 12, 11), date(2026, 12, 18)
PROV = {"source": "alpaca", "source_as_of": D, "fetched_at": 1.0, "run_id": "r", "observed": True}


def _c(expiry, right, strike, *, vol=0, vwap=None, close=None, oi=0, mid=None, spot=100.0):
    return {"session_date": D, "ticker": "AAA", "expiry": expiry, "right": right, "strike": strike,
            "day_volume": vol, "day_vwap": vwap, "day_close": close, "open_interest": oi, "mid": mid, "spot": spot,
            **PROV}


def test_an_expiry_sums_its_calls_and_puts_and_prices_its_premium_at_the_vwap():
    rows = [_c(E1, "C", 100, vol=10, vwap=2.0, oi=50, mid=2.1), _c(E1, "P", 100, vol=4, close=1.5, oi=30, mid=1.9),
            _c(E1, "C", 105, vol=0, vwap=None, oi=20, mid=0.4), _c(E2, "P", 95, vol=3, vwap=1.0, oi=7)]
    by = {r["expiry"]: r for r in alpaca_chain.expiry_rows(rows)}
    one = by[E1]
    assert (one["call_volume"], one["put_volume"]) == (10, 4)
    assert (one["call_open_interest"], one["put_open_interest"]) == (70, 30)
    assert one["call_premium"] == 10 * 2.0 * 100
    assert one["put_premium"] == 4 * 1.5 * 100, "no VWAP: the close prices the premium"
    assert one["contracts"] == 3 and one["source"] == "alpaca"
    assert by[E2]["put_premium"] == 300.0 and by[E2]["call_volume"] == 0


def test_a_side_without_any_open_interest_stays_empty_and_a_known_zero_stays_zero():
    rows = [_c(E1, "C", 100, vol=5, oi=None), _c(E1, "C", 105, oi=None), _c(E1, "P", 100, oi=0),
            _c(E2, "C", 100, oi=None), _c(E2, "C", 105, oi=7)]
    one, two = alpaca_chain.expiry_rows(rows)
    assert (one["call_open_interest"], one["put_open_interest"], one["call_volume"]) == (None, 0, 5)
    assert (two["call_open_interest"], two["put_open_interest"]) == (7, None), "what is known is summed"


def test_the_at_the_money_pair_is_the_strike_nearest_the_spot_with_both_mids():
    rows = [_c(E1, "C", 100, mid=3.0), _c(E1, "P", 100, mid=None),          # nearest, but no put mid
            _c(E1, "C", 102, mid=2.0), _c(E1, "P", 102, mid=3.5),
            _c(E1, "C", 90, mid=11.0), _c(E1, "P", 90, mid=0.5)]
    (row,) = alpaca_chain.expiry_rows(rows)
    assert (row["atm_strike"], row["atm_call_mid"], row["atm_put_mid"]) == (102, 2.0, 3.5)


def test_no_spot_means_no_at_the_money_pair():
    (row,) = alpaca_chain.expiry_rows([_c(E1, "C", 100, mid=3.0, spot=None), _c(E1, "P", 100, mid=2.0, spot=None)])
    assert row["atm_strike"] is None and row["atm_call_mid"] is None


def test_the_read_answers_the_newest_session_only():
    old = {**alpaca_chain.expiry_rows([_c(E1, "C", 100, vol=1)])[0], "session_date": date(2026, 12, 7)}
    new = alpaca_chain.expiry_rows([_c(E1, "C", 100, vol=9), _c(E2, "P", 100, vol=2)])
    screener_fixture._write(tables.OPTION_EXPIRY_LIQUIDITY, [old, *new])
    rows = read.expiry_liquidity(["aaa"])
    assert [(r["session_date"], r["expiry"]) for r in rows] == [(D, E1), (D, E2)]
    assert read.expiry_liquidity(["ZZZ"]) == []


def _quotes(ticker, session, contracts):
    """``option_quote`` rows of ``(expiry, strike, right, bid, ask)`` contracts, with a spot of 100."""
    return [{"session_date": session, "ticker": ticker, "option_symbol": f"{ticker}{i}", "expiry": e, "strike": k,
             "option_type": "call" if right == "C" else "put", "bid": bid, "ask": ask, "spot": 100.0,
             "source": "thetadata", "source_as_of": session, "fetched_at": 1.0, "run_id": "r", "observed": True}
            for i, (e, k, right, bid, ask) in enumerate(contracts)]


def test_the_straddle_before_a_report_is_the_one_the_liquidity_row_of_that_evening_held():
    """The same contracts through both ways: the nearest strike with two mids, a crossed and a one-sided quote left out."""
    chain = [(E1, 100.0, "C", 2.0, 2.2), (E1, 100.0, "P", None, 1.0), (E1, 101.0, "C", 1.5, 1.7), (E1, 101.0, "P", 2.4, 2.6),
             (E1, 99.0, "C", 2.8, 3.0), (E1, 99.0, "P", 1.9, 1.7), (E2, 110.0, "C", 0.5, 0.7), (E2, 90.0, "P", 0.4, 0.6)]
    screener_fixture._write(tables.OPTION_QUOTE, _quotes("AAA", D, chain))
    kept = alpaca_chain.expiry_rows([_c(e, right, k, mid=alpaca_chain.mid(bid, ask)) for e, k, right, bid, ask in chain])
    got = read.straddles_before({"aaa": date(2026, 12, 9)}, 5)
    pair = ("atm_call_mid", "atm_put_mid")
    assert [(r["expiry"], *(r[k] for k in pair)) for r in got if None not in (r[pair[0]], r[pair[1]])] == [
        (r["expiry"], *(r[k] for k in pair)) for r in kept if r["atm_strike"] is not None]
    assert (got[0]["atm_strike"], got[0]["spot"], got[0]["session_date"]) == (101.0, 100.0, D) and len(got) == 2


def test_the_evening_is_the_newest_strictly_before_the_day_and_within_the_reach():
    pair = [(E2, 100.0, "C", 2.0, 2.0), (E2, 100.0, "P", 2.0, 2.0)]
    for day in (4, 7, 8, 9):
        screener_fixture._write(tables.OPTION_QUOTE, _quotes("AAA", date(2026, 12, day), pair)
                                + (_quotes("BBB", date(2026, 12, day), pair) if day == 4 else []))
    got = read.straddles_before({"AAA": date(2026, 12, 9), "BBB": date(2026, 12, 10), "CCC": date(2026, 12, 9)}, 5)
    assert [(r["ticker"], r["session_date"]) for r in got] == [("AAA", date(2026, 12, 8))]
    assert read.straddles_before({"BBB": date(2026, 12, 9)}, 5)[0]["session_date"] == date(2026, 12, 4)
    assert read.straddles_before({}, 5) == []
