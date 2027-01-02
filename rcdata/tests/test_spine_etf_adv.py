"""``etf.adv_usd_20d``: the 20-session average daily dollar volume, read from Compustat's raw ``comp.secd``.

Issue #357, avo's decision B of 5 Nov 2026: a fund N-CEN gives no AUM for (GLD, SLV, IBIT) is decided on its own
dollar volume, and that volume is measured from the **raw Compustat Parquet**, not from the live ``prices.duckdb``.
The prices store keeps only today's universe (#382), so reading it would mean a fund already outside the universe
could never enter it again.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.rcdata.build.prices import stage as prices_stage, wrds_history
from revenuechaser.rcdata.build.spine import etf, my_universe

PROVENANCE = {"source_as_of": date(2026, 11, 2), "fetched_at": 1.0, "run_id": "test"}


def _row(gvkey: str, iid: str, day: date, tic: str, close: float, volume: float, **over) -> dict:
    row = {"gvkey": gvkey, "iid": iid, "datadate": day, "tic": tic, "cusip": "78462F103", "curcdd": "USD",
           "prccd": close, "prcod": close, "prchd": close, "prcld": close, "cshtrd": volume, "cshoc": 1e9,
           "ajexdi": 1.0, "trfd": 1.0, "exchg": 17, **PROVENANCE}
    row.update(over)
    return row


def put_secd(rows: list[dict]) -> None:
    """``rows`` written into Compustat's secd Parquet partitions, one file per year, as the fetch writes them."""
    by_year: dict[int, list[dict]] = {}
    for r in rows:
        by_year.setdefault(r["datadate"].year, []).append(r)
    for year, part in by_year.items():
        prices_stage.write_rows(part, wrds_history.SECD + wrds_history.PROVENANCE,
                                wrds_history.partition_path("secd", year), order="gvkey, iid, datadate")


def series(gvkey: str, iid: str, tic: str, sessions: int, dollars: float, *, close: float = 100.0,
           last: date = date(2026, 11, 2), **over) -> list[dict]:
    """``sessions`` priced days of one Compustat series whose close times volume is ``dollars``, newest ``last``."""
    return [_row(gvkey, iid, last - timedelta(days=i), tic, close, dollars / close, **over) for i in range(sessions)]


def test_a_fund_with_twenty_sessions_gets_its_average_dollar_volume():
    put_secd(series("131855", "01", "GLD", 20, 2_000_000_000.0))
    assert etf.adv_usd_20d(["GLD"]) == pytest.approx({"GLD": 2_000_000_000.0})


def test_a_fund_with_fewer_than_twenty_sessions_stays_unmeasured():
    """avo's rule is the last 20 sessions: an average over three of them is not that number, so the fund is
    absent from the answer and its ``adv_usd_20d`` stays NULL (undecided, not thin)."""
    put_secd(series("131855", "01", "GLD", 19, 2_000_000_000.0))
    assert etf.adv_usd_20d(["GLD"]) == {}


def test_only_the_newest_twenty_sessions_count():
    rows = series("131855", "01", "GLD", 20, 1_000_000_000.0)
    rows += series("131855", "01", "GLD", 20, 9_000_000_000.0, last=date(2026, 9, 1))
    put_secd(rows)
    assert etf.adv_usd_20d(["GLD"]) == pytest.approx({"GLD": 1_000_000_000.0})


def test_a_dot_class_ticker_is_read_with_the_spines_dash():
    put_secd(series("012345", "01", "BRK.B", 20, 500_000_000.0))
    assert etf.adv_usd_20d(["BRK-B"]) == pytest.approx({"BRK-B": 500_000_000.0})


def test_a_series_that_carried_the_ticker_long_ago_is_not_this_fund():
    """A reused ticker: the old series' newest priced day is far behind Compustat's own newest, so it does not
    name the fund (``TIC_RECENT_DAYS``, the rule of PR 420's ``UNIVERSE_SQL``)."""
    rows = series("099999", "01", "IBIT", 20, 8_000_000_000.0, last=date(2024, 3, 1))
    rows += series("131855", "01", "GLD", 20, 2_000_000_000.0)
    put_secd(rows)
    assert etf.adv_usd_20d(["IBIT", "GLD"]) == pytest.approx({"GLD": 2_000_000_000.0})


def test_two_live_series_on_one_ticker_leave_the_larger_volume():
    rows = series("131855", "01", "GLD", 20, 2_000_000_000.0)
    rows += series("222222", "02", "GLD", 20, 5_000_000.0)
    put_secd(rows)
    assert etf.adv_usd_20d(["GLD"]) == pytest.approx({"GLD": 2_000_000_000.0})


def test_a_non_usd_or_unpriced_or_volumeless_day_is_no_session():
    put_secd(series("888888", "01", "MAPLE", 20, 2_000_000_000.0, curcdd="CAD")
             + series("777777", "01", "DEAD", 20, 2_000_000_000.0, prccd=0.0)
             + series("666666", "01", "QUIET", 20, 2_000_000_000.0, cshtrd=None))
    assert etf.adv_usd_20d(["MAPLE", "DEAD", "QUIET"]) == {}


def test_a_day_after_the_builds_date_is_not_read():
    """A rebuild as of an earlier day sees that day's Compustat, not today's rows (the build is reproducible)."""
    put_secd(series("131855", "01", "GLD", 20, 2_000_000_000.0, last=date(2026, 11, 2))
             + series("131855", "01", "GLD", 20, 9_000_000_000.0, last=date(2026, 12, 1), close=200.0))
    assert etf.adv_usd_20d(["GLD"], as_of=date(2026, 11, 2)) == pytest.approx({"GLD": 2_000_000_000.0})


def test_the_funds_exchange_code_is_not_a_filter():
    """The funds this rule exists for are listed on NYSE Arca (``exchg`` 17: SPY, GLD, SLV, DIA) or Nasdaq (14:
    IBIT), and ``spine/security.US_EXCHG`` keeps only 11, 12 and 14. This reader asks Compustat by **ticker** and
    filters no exchange at all, so an Arca fund's sessions count like any other (measured on homesrv, 5 Nov 2026).
    What the stored partitions hold is the fetch's scope, not this reader's: see ``prices/wrds_history``."""
    put_secd(series("131855", "01", "GLD", 20, 2_000_000_000.0, exchg=17)
             + series("200002", "01", "IBIT", 20, 3_000_000_000.0, exchg=14)
             + series("200003", "01", "NOEX", 20, 4_000_000_000.0, exchg=None))
    assert etf.adv_usd_20d(["GLD", "IBIT", "NOEX"]) == pytest.approx(
        {"GLD": 2_000_000_000.0, "IBIT": 3_000_000_000.0, "NOEX": 4_000_000_000.0})


def test_a_window_that_crosses_the_year_reads_both_partitions():
    """The window is 20 sessions, the partitions are calendar years: a build in early January reads last year's
    file too (:data:`etf.ADV_YEARS`)."""
    put_secd(series("131855", "01", "GLD", 20, 2_000_000_000.0, last=date(2027, 1, 5)))
    assert etf.adv_usd_20d(["GLD"]) == pytest.approx({"GLD": 2_000_000_000.0})


def test_no_compustat_partition_at_all_answers_nothing():
    assert etf.adv_usd_20d(["GLD"]) == {}


def test_the_answer_does_not_read_the_live_prices_store(monkeypatch):
    """The source is the raw Parquet: a live ``prices.duckdb`` is not opened at all (#382 filters it to the
    universe, so a fund outside it has no bar there)."""
    from revenuechaser.rcdata import serving
    put_secd(series("131855", "01", "GLD", 20, 2_000_000_000.0))

    def refuse(kind, *a, **k):
        raise AssertionError(f"the spine build opened the live {kind} store")

    monkeypatch.setattr(serving, "live_path", refuse)
    assert etf.adv_usd_20d(["GLD"]) == pytest.approx({"GLD": 2_000_000_000.0})


# ── shares x close (#357) ────────────────────────────────────────────────────────────────────────────────────

def test_shares_times_close_of_the_newest_day_with_a_share_count():
    rows = series("131855", "01", "SPY", 3, 1.0, close=700.0, cshoc=1e9)
    rows[0]["cshoc"] = None                                   # the newest day has no count yet: the day before answers
    rows[1]["prccd"] = 690.0
    put_secd(rows)
    assert etf.shares_x_close(["SPY", "NONE"]) == {"SPY": (690.0 * 1e9, date(2026, 11, 1))}


def test_shares_times_close_needs_a_positive_count_a_price_and_dollars():
    put_secd(series("888888", "01", "MAPLE", 3, 1.0, curcdd="CAD") + series("777777", "01", "ZERO", 3, 1.0, cshoc=0.0)
             + series("666666", "01", "DEAD", 3, 1.0, prccd=0.0))
    assert etf.shares_x_close(["MAPLE", "ZERO", "DEAD"]) == {}


def test_shares_times_close_ignores_a_series_that_carried_the_ticker_long_ago_and_a_later_day():
    put_secd(series("099999", "01", "IBIT", 3, 1.0, last=date(2024, 3, 1), cshoc=9e9)
             + series("131855", "01", "GLD", 3, 1.0, close=300.0, cshoc=1e8)
             + series("131855", "01", "GLD", 3, 1.0, close=999.0, cshoc=1e8, last=date(2026, 12, 1)))
    assert etf.shares_x_close(["IBIT", "GLD"], as_of=date(2026, 11, 2)) == {"GLD": (3e10, date(2026, 11, 2))}


def test_two_live_series_on_one_ticker_leave_the_larger_figure_and_a_dot_is_a_dash():
    put_secd(series("131855", "01", "BRK.B", 3, 1.0, cshoc=1e9) + series("222222", "02", "BRK.B", 3, 1.0, cshoc=1e6))
    assert etf.shares_x_close(["BRK-B"]) == {"BRK-B": (1e11, date(2026, 11, 2))}


def _counted(tic: str, *newest_first: tuple[float, float]) -> list[dict]:
    """One series' newest days as ``(share count in millions, close)``, 2 Nov 2026 first."""
    return [_row("131855", "01", date(2026, 11, 2) - timedelta(days=i), tic, close, 1000.0, cshoc=m * 1e6)
            for i, (m, close) in enumerate(newest_first)]


COUNTS = (
    ([(4, 33), (2, 33), (2, 33), (2, 33), (2, 33)], 66e6),       # PBJA on 22 Dec 2026: the first doubled day
    ([(4, 33), (4, 33), (2, 33), (2, 33), (2, 33)], 66e6),       # ... on 23 Dec: the second
    ([(2, 33), (4, 33), (4, 33), (2, 33), (2, 33)], 66e6),       # ... on 24 Dec, corrected: today's count at once
    ([(4, 33), (4, 33), (4, 33), (2, 33), (2, 33)], 132e6),      # a creation that stays: used from its third session
    ([(1, 33), (4, 33), (4, 33), (4, 33), (4, 33)], 132e6),      # a count that falls away waits as well
    ([(2.9, 33), (2, 33), (2, 33), (2, 33), (2, 33)], 95.7e6),   # under 1.5 times: a day's creations
    ([(4, 16.5), (2, 33), (2, 33), (2, 33), (2, 33)], 66e6),     # a 2-for-1 split: count doubles, size does not
    ([(4, 16.5), (4, 33), (2, 33), (2, 33), (2, 33)], 66e6),     # ... with the count a day before the price
    ([(4, 16.5), (2, 16.5), (2, 33), (2, 33), (2, 33)], 66e6),   # ... with the price a day before the count
    ([(4, 33)], 132e6),                                          # a first day has nothing to be compared with
    ([(3.1, 33), (1, 33), (1, 33), (1, 33), (1, 33)], 33e6),     # small before, but the new count would let it in
    ([(.39, 20), (.03, 20), (.03, 20), (.03, 20), (.03, 20)], 7.8e6),    # too small for either count to let it in
    ([(.39, 20), (.03, 20), (.39, 20), (.03, 20), (.03, 20)], 7.8e6),    # ... swinging: never three sessions the same
    ([(.03, 20), (.39, 20), (.39, 20), (.39, 20), (.39, 20)], 0.6e6))    # ... and down


def test_a_share_count_that_jumps_waits_for_its_third_session():
    """#3005: Compustat gave twice the shares of nine funds on 22 and 23 Dec 2026 and took them back on 24 Dec; five
    entered ``my_universe`` on the doubled size. One test: the cases the rule must leave alone pass without it too."""
    for days, aum in COUNTS:
        put_secd(_counted("PBJA", *days))
        assert etf.shares_x_close(["PBJA"]) == {"PBJA": (pytest.approx(aum), date(2026, 11, 2))}, days


SHORT = (
    ([(1, 33), (2, 33)], 66e6),                                  # halved on its second day: waits, as a double does
    ([(4, 33), (2, 33)], 66e6),
    ([(1, 33), (2, 33), (2, 33), (2, 33)], 66e6),                # four days: the first day of a jump ...
    ([(4, 33), (2, 33), (2, 33), (2, 33)], 66e6),
    ([(1, 33), (1, 33), (2, 33), (2, 33)], 66e6),                # ... and the second, down and up
    ([(4, 33), (4, 33), (2, 33), (2, 33)], 66e6),
    ([(1, 33), (1, 33), (1, 33), (2, 33)], 33e6),                # the third session: taken
    ([(4, 33), (4, 33), (4, 33), (2, 33)], 132e6),
    ([(2, 33), (4, 33), (4, 33), (4, 33), (2, 33)], 132e6),      # a three-session fault holds its correction back ...
    ([(2, 33), (2, 33), (4, 33), (4, 33), (4, 33)], 132e6),
    ([(2, 33), (2, 33), (2, 33), (4, 33), (4, 33)], 66e6))       # ... until the correction's own third session


def test_a_fund_with_few_counts_believes_a_halved_count_no_sooner_than_a_doubled_one():
    """#3137: of two or four counts the lower middle let a wrong half in at once while a wrong double waited. The last
    three cases are the rule's known limit (``COUNT_JUMP``'s ``shortcut``), written down so that a change is seen."""
    for days, aum in SHORT:
        put_secd(_counted("PBJA", *days))
        assert etf.shares_x_close(["PBJA"]) == {"PBJA": (pytest.approx(aum), date(2026, 11, 2))}, days


STEPS = (
    ([(2, 16.5), (2, 33), (2, 33), (2, 33), (2, 33)], 66e6),      # a 2-for-1 split, the count comes tomorrow
    ([(2, 330), (2, 33), (2, 33), (2, 33), (2, 33)], 66e6),       # a 1-for-10
    ([(2, 16.5), (2, 33)], 66e6),                                 # a fund of two days
    ([(2, 16.5), (2, 16.5), (2, 33), (2, 33), (2, 33)], 33e6),    # the day after: the price has really halved
    ([(2, 33), (2, 3.3), (2, 33), (2, 33), (2, 33)], 66e6),       # the day after a wrong close
    ([(2, 33), (2, 3.3), (2, 3.3), (2, 33), (2, 33)], 66e6),      # the day after two of them
    ([(2, 20), (2, 33), (2, 33), (2, 33), (2, 33)], 40e6),        # a fall of 39 % is a price
    ([(4, 16.5), (4, 33), (4, 33), (2, 33), (2, 33)], 66e6))      # the count came two days before the price


def test_a_split_whose_price_comes_a_day_before_its_count_does_not_move_the_size():
    """#3137: a 110 M$ fund read 55 M$ that day and left ``my_universe``; a reverse split read ten times the size."""
    for days, aum in STEPS:
        put_secd(_counted("PBJA", *days))
        assert etf.shares_x_close(["PBJA"]) == {"PBJA": (pytest.approx(aum), date(2026, 11, 2))}, days


def test_a_share_count_waits_wherever_it_could_decide_who_is_in_my_universe():
    """Under ``COUNT_HOLD_USD`` a jump is taken at once, so it must not lie over the floor a member leaves at."""
    assert etf.COUNT_HOLD_USD <= my_universe.load_rules().etf_aum_exit_floor


def test_the_window_and_the_recency_rule_are_the_numbers_the_plan_names():
    assert etf.ADV_SESSIONS == 20
    # Two weeks, the same recency rule as the prices build's own ticker-to-series step
    # (``prices/universe.ETF_TIC_RECENT_DAYS`` of PR 382, which is not on main yet).
    assert etf.TIC_RECENT_DAYS == 14
