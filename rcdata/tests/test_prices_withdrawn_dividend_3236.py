"""``serving._withdrawn_dividends`` (#3236): a cash dividend Alpaca replaced under a new id is not applied beside the
new one, and Compustat's total of the day says which of the two amounts counts.

A bare connection with the four tables the rule reads. The names are the live cases of 28 Dec 2026; the amounts are made
up in their proportions."""
from __future__ import annotations

from datetime import date, timedelta

import duckdb
import pytest

from revenuechaser.rcdata.build.prices import serving as prices_serving

ALPACA = prices_serving.ALPACA_ACTIONS
EX, PAID = date(2026, 12, 8), date(2027, 1, 8)
LAST = date(2026, 12, 28)                                   # the newest answer
OLD = date(2026, 11, 26)                                    # the last answer that had a withdrawn row


def _held(rows: list[tuple], total: float | None = None, answers: tuple[date, ...] = (date(2026, 12, 24), LAST),
          alias: str | None = None, currency: str = "USD", fetched: dict[date, date] | None = None) -> set[str]:
    """The ids held back. ``rows``: ``(id, rate, last answer that had it)``, all of one security, ex ``EX``, paid ``PAID``;
    a fourth value is another process date. ``fetched``: the day an answer was really asked, where that is not its own."""
    def at(day: date) -> float:
        return float((fetched or {}).get(day, day).toordinal())

    con = duckdb.connect()
    con.execute("CREATE TABLE _act (source TEXT, security_id TEXT, action_id TEXT, action_type TEXT, ex_date DATE, "
                "process_date DATE, rate DOUBLE, currency TEXT, source_as_of DATE, fetched_at DOUBLE)")
    for aid, rate, seen, *paid in rows:
        con.execute("INSERT INTO _act VALUES (?, 'X:01', ?, 'cash_dividend', ?, ?, ?, ?, ?, ?)",
                    [ALPACA, aid, EX, paid[0] if paid else PAID, rate, currency, seen, at(seen)])
    con.execute("CREATE TABLE stg_alpaca_actions (source_as_of DATE, fetched_at DOUBLE)")
    con.executemany("INSERT INTO stg_alpaca_actions VALUES (?, ?)",
                    [[d, at(d)] for d in {*answers, *(r[2] for r in rows)}])
    con.execute("CREATE TABLE _gvkey_alias (gid TEXT, security_id TEXT)")
    if alias:
        con.execute("INSERT INTO _gvkey_alias VALUES (?, 'X:01')", [alias])
    con.execute("CREATE TABLE stg_wrds_secd (gvkey TEXT, iid TEXT, datadate DATE, div DOUBLE, divd DOUBLE, divsp DOUBLE, "
                "curcddv TEXT)")
    gvkey, iid = (alias or "X:01").split(":")
    con.execute("INSERT INTO stg_wrds_secd VALUES (?, ?, ?, ?, ?, NULL, 'USD')", [gvkey, iid, EX, total, total])
    prices_serving._withdrawn_dividends(con)
    return {r[0] for r in con.execute("SELECT action_id FROM _div_held").fetchall()}


def test_the_new_amount_counts_when_compustat_agrees_with_it():
    """MWH, E."""
    assert _held([("old", 1.03, OLD), ("new", 0.98, LAST)], total=0.98) == {"old"}


def test_the_withdrawn_amount_counts_when_compustat_agrees_with_it():
    """CHA, VIPS, DCBO: the new amount is the payment less a fee or a tax, the price falls by the whole one."""
    assert _held([("old", 2.0, OLD), ("new", 1.7, LAST)], total=2.0) == {"new"}


def test_one_row_replaced_by_its_two_parts():
    """RLI, CQP: both sides have the same total, and the rows still listed stay."""
    assert _held([("old", 3.2, OLD), ("base", 0.2, LAST), ("special", 3.0, LAST)], total=3.2) == {"old"}


def test_without_a_compustat_amount_the_listed_row_counts():
    assert _held([("old", 1.0, OLD), ("new", 0.9, LAST)]) == {"old"}


def test_a_dividend_neither_source_has_any_more_is_not_applied():
    """AES, CGAU."""
    assert _held([("old", 0.06, OLD)]) == {"old"}


def test_a_withdrawn_row_alone_stays_when_compustat_confirms_it_and_gives_way_when_not():
    assert _held([("old", 0.5, OLD)], total=0.5) == set()
    assert _held([("old", 0.5, OLD)], total=0.7) == {"old"}


def test_nothing_changes_when_no_side_fits():
    """GRFS: which amount is right is not known."""
    assert _held([("old", 0.27, OLD), ("new", 0.13, LAST)], total=0.16) == set()


def test_two_payments_of_one_day_both_stay_when_compustat_has_their_sum():
    assert _held([("base", 0.3, OLD), ("special", 0.7, LAST)], total=1.0) == set()


def test_compustats_total_is_found_through_the_alias():
    assert _held([("old", 2.0, OLD), ("new", 1.7, LAST)], total=2.0, alias="Y:01") == {"new"}


@pytest.mark.parametrize("answers, held", [((LAST,), set()), ((date(2026, 12, 24), LAST), {"old"})],
                         ids=["one answer without it", "two answers without it"])
def test_one_short_answer_withdraws_nothing(answers, held):
    assert _held([("old", 0.5, OLD)], answers=answers) == held


def test_a_dividend_that_left_the_window_by_age_is_not_withdrawn():
    """Each answer reaches 14 days back: a paid dividend's row was last seen two weeks after its payment."""
    paid = date(2026, 12, 9)
    assert _held([("old", 0.5, paid + timedelta(days=14), paid)]) == set()


def test_another_currency_is_left_alone():
    """Such a row is not applied anyway (``paid in CAD``)."""
    assert _held([("old", 1.0, OLD), ("new", 0.9, LAST)], currency="CAD") == set()


def test_a_past_day_fetched_late_withdraws_nothing():
    """A missed day fetched afterwards sets every row it returns back to that day; the answers of the days after it were
    fetched before, so they do not say the row is gone."""
    assert _held([("old", 0.5, OLD)], fetched={OLD: LAST}) == set()
    assert _held([("old", 0.5, OLD)], fetched={OLD: OLD}) == {"old"}
