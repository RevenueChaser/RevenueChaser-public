"""#2648: the build applies a split on the session the closes show it, and holds back one they never show.

The rule itself (``split_days.decide``) is tested on plain lists, with the shapes the boards' copy was tested on
(``module_sec_13f/tests/test_sec13f_short_576.py``). The builds run over the world of ``test_prices_incremental``:
AAPL, whose Alpaca split is dated wrong while Compustat's rows carry the closes, each build on the live copy against a
whole one."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata.build import dirty
from revenuechaser.rcdata.build.prices import serving as prices_serving
from revenuechaser.rcdata.build.prices import stage, wrds_history

from .prices_incremental_world import (  # noqa: F401 (the shared world and its fixtures)
    AAPL, _aapl_day, _note, _open_issues, _q, _same_as_whole, _secd_rows, _serve, _write_secd, env, fake, live
)

EX = date(2026, 10, 15)


def _decide(splits, closes, cash=(), others=()):
    """``decide`` over one security: ``splits`` and ``closes`` by days from ``EX``; the answer likewise."""
    from revenuechaser.rcdata.build.prices import split_days
    got = split_days.decide([("s", EX + timedelta(days=d), move) for d, move in splits],
                            {"s": [(EX + timedelta(days=d), c) for d, c in closes]},
                            {"s": [(EX + timedelta(days=d), a) for d, a in cash]},
                            [("s", EX + timedelta(days=d), move) for d, move in others])
    return {(ex - EX).days: day and (day - EX).days for (_, ex), day in got.items()}


@pytest.mark.parametrize("closes, want", [
    ([(-2, 1.0), (-1, 1.0), (0, 50.0), (1, 51.0)], {}),                # traded on its day
    ([(-2, 1.0), (-1, 1.0), (0, 1.0), (1, 1.0), (4, 49.0)], {0: 4}),   # ... some sessions late
    ([(-28, 1.0), (-27, 50.0), (-1, 50.0), (0, 50.0)], {0: -27}),      # ... weeks before the record (INLF)
    ([(-2, 1.0), (-1, 1.0), (0, 1.0), (1, 1.0)], {0: None}),           # no jump (BOLD, POLA, IMTE)
    ([(-1, 1.0), (0, 1.0), (5, 1.0), (6, 12.0)], {0: None}),           # a news jump, too far off the ratio (SVRE)
    ([(-1, 1.0), (0, 30.0), (5, 0.6), (6, 30.0)], {}),                 # its day fits, a later jump is nearer
    ([(-90, 1.0), (4, 58.0), (5, 57.0)], {}),                          # the gap holds the jump (PMI)
    ([(-90, 1.0), (4, 1.1), (5, 1.0)], {}),                            # a long gap without it proves nothing
    ([(-400, 1.0), (4, 1.1), (5, 1.0)], {}),                           # ... nor does a close of over a year ago
    ([(4, 58.0), (5, 57.0)], {}),                                      # no close before: the record stands
    ([(-2, 1.0), (-1, 1.0)], {}),                                      # no close since: likewise
])
def test_a_split_is_judged_on_closes_from_both_sides(closes, want):
    assert _decide([(0, 50.0)], closes) == want


@pytest.mark.parametrize("move, before, after, cash, stands", [
    (30.0, 3.87, 10.40, 3.6082, True),     # split and special dividend on one day (FULC)
    (3.0, 20.75, 19.20, 45.0, True),       # a dividend over the whole close, per new share (NVRI)
    (30.0, 2.66, 0.43, 2.25, False),       # the dividend came off, the split did not trade (BOLD)
    (3.0, 1.00, 1.70, None, True),         # a real split on a day the stock fell 43 %
    (3.0, 1.00, 1.25, None, True),         # ... and on one it lost 58 % (OIO, 24 Apr 2026)
    (3.0, 1.00, 1.05, None, False),        # five per cent up is no 1-for-3
    (0.1, 100.0, 10.2, None, True),        # a 10-for-1 that traded
    (0.1, 100.0, 99.0, None, False),       # ... and one that did not
])
def test_a_dividend_or_a_bad_day_does_not_hide_a_split(move, before, after, cash, stands):
    got = _decide([(0, move)], [(-1, before), (0, after)], [(0, cash)] if cash else [])
    assert got == ({} if stands else {0: None})


def test_a_jump_of_the_ratio_wins_over_half_a_move_on_the_ex_date():
    """A recorded 1-for-3: +65 % on its day, x2.5 ten days later. Read as postponed, by choice (``decide``)."""
    assert _decide([(0, 3.0)], [(-1, 1.0), (0, 1.65), (9, 1.6), (10, 4.0)]) == {0: 10}


def test_one_price_move_shows_one_split():
    """GFAI: 1-for-40 on two days, one jump, on the second."""
    assert _decide([(-7, 40.0), (0, 40.0)], [(-8, 0.13), (-7, 0.12), (-1, 0.085), (0, 2.9)]) == {-7: None}


@pytest.mark.parametrize("other, want", [
    ([(-5, 30.0)], {0: None}),      # an applied split that is not judged took the move: the second record waits
    ([(-5, 1.05)], {0: -5}),        # a small stock dividend that day does not show in a 30x move
    ([(-9, 30.0)], {0: -5}),        # ... nor does one whose own day shows nothing
])
def test_an_applied_split_that_is_not_judged_still_takes_its_move(other, want):
    closes = [(-10, 1.0), (-9, 1.0), (-6, 1.0), (-5, 30.0), (-1, 30.0), (0, 30.0)]
    assert _decide([(0, 30.0)], closes, others=other) == want


@pytest.mark.parametrize("move, cash, closes, want", [
    (30.0, 3.6082, [(-1, 3.87), (0, 3.87), (3, 3.87), (4, 10.4)], {0: 4}),       # FULC's prices, four days late
    (0.1, 60.0, [(-1, 100.0), (0, 100.0), (4, 100.0), (5, 4.1)], {0: 5}),        # a 10-for-1 with 60 paid out
])
def test_a_split_and_its_dividend_both_recorded_on_the_wrong_day_move_together(move, cash, closes, want):
    """#2717: the dividend came off the close only where it was recorded, which made a still day look like the split."""
    assert _decide([(0, move)], closes, [(0, cash)]) == want
    # BOLD's shape: the dividend did come off on its day, so a rise two days before is no split.
    fell = [(-3, 10.0), (-2, 10.9), (-1, 10.9), (0, 1.9), (1, 1.9)]
    assert _decide([(0, 10.0)], fell, [(0, 9.0)]) == {0: None}
    # NVRI's shape: split and dividend cancel out on their day, so a 6 % fall three weeks later is no better a day.
    still = [(-1, 20.75), (0, 19.2), (22, 22.0), (23, 20.72)]
    assert _decide([(0, 3.0)], still, [(0, 45.0)]) == {}


def test_two_real_splits_between_the_same_two_trades_both_stand():
    """#2717: a halt over a 1-for-5 and a 1-for-6; one of them was held back. One split under two days, or one the
    price does not clearly show twice, still counts once."""
    halt = [(-1, 1.0), (5, 31.0), (6, 30.0)]
    assert _decide([(0, 5.0), (3, 6.0)], halt) == {}
    assert _decide([(0, 30.0), (3, 30.0)], halt) == {3: None}
    assert _decide([(0, 5.0), (3, 30.0)], halt) == {0: None}                     # the nearer ratio keeps the move
    assert _decide([(0, 2.5), (3, 2.5)], [(-1, 1.0), (5, 4.0)]) == {3: None}


def test_one_split_under_two_ratios_is_applied_once():
    """#2717: 2-for-1 at one source (too small to be judged) and 2.5-for-1 ten days later at another, the price between."""
    assert _decide([(10, 2.5)], [(-1, 1.0), (0, 2.4), (9, 2.4), (10, 2.4)], others=[(0, 2.0)]) == {10: None}
    # Over a weekend too, though the second ratio is the nearer one: the first is applied whatever the closes say.
    assert _decide([(0, 2.5)], [(-3, 1.0), (0, 2.56)], others=[(-1, 2.4)]) == {0: None}


# ── Through the build ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("splits, others, want", [
    ([(-2, 10.0), (0, 10.0)], (), {0: None}),       # one split under two days, the first on the weekend before
    ([(0, 10.0), (3, 3.0)], (), {3: None}),         # a second ratio some days later, which the half move fits
    ([(0, 10.0)], [(-2, 2.4)], {0: None}),          # an unjudged split is applied whatever is said here: it has the move
    ([(0, 10.0)], (), {}),                          # alone it stands, as before
])
def test_a_split_that_stands_on_half_its_move_has_taken_it(splits, others, want):
    """#3421: the price goes from 1 to 3 at a 1-for-10. Both records were applied, 100 for 10."""
    assert _decide(splits, [(-4, 1.0), (-3, 1.0), (0, 3.0), (1, 3.0), (4, 3.0), (5, 3.0)], others=others) == want


def test_two_splits_over_a_gap_that_shows_neither_stand_as_before():
    """#3421: a gap without the move proves nothing, so neither record takes it."""
    assert _decide([(0, 50.0), (2, 20.0)], [(-90, 1.0), (4, 1.1), (5, 1.0)]) == {}


def _clock(day: date) -> None:
    """22:00 UTC: the world's own 21:00 is the closing bell itself in winter time, so the day is not complete yet."""
    calendar._now = lambda: datetime(day.year, day.month, day.day, 22, 0, tzinfo=timezone.utc)


def _add_days(closes: dict[date, float], **extra) -> None:
    for year in sorted({d.year for d in closes}):
        _write_secd(year, _secd_rows(year) + [_aapl_day(d, c, cshoc=None, **extra)
                                              for d, c in closes.items() if d.year == year])


def _cover() -> None:
    """A count from before the split, so the caps rest on the split factor."""
    from revenuechaser.rcdata.build.prices import cover_shares
    path = cover_shares.partition_path(2026)
    stage.write_rows(stage.read_rows(path) + [{
        "cik": "320193", "accession": "0000320193-26-000101", "form": "10-Q", "filed": date(2026, 10, 2),
        "period_end": date(2026, 9, 26), "class_member": "", "symbol": "AAPL", "shares": 15_000_000_000.0,
        "as_of": date(2026, 10, 1), "source_as_of": date(2026, 10, 2), "fetched_at": 9.0, "run_id": "c-x"}],
        cover_shares.SCHEMA, path)


def _alpaca(*rows: dict) -> None:
    """Add Alpaca actions of AAPL (``ex_date`` and what differs from its stored dividend)."""
    from revenuechaser.rcdata.build.prices import actions
    path = actions.partition_path(2026)
    held = stage.read_rows(path)
    stage.write_rows(held + [{**held[0], "effective_date": r["ex_date"], "process_date": r["ex_date"], **r}
                             for r in rows], actions.SCHEMA, path)


def _reverse(ex: date, action_id: str = "rs-1") -> dict:
    return {"action_id": action_id, "action_type": "reverse_split", "old_rate": 30.0, "new_rate": 1.0, "rate": None,
            "ex_date": ex}


def _splits() -> list[tuple]:
    return [(r["source_id"], r["ex_date"], r["applied"]) for r in _q(
        "SELECT source_id, ex_date, applied FROM corporate_action WHERE security_id = ? AND source = ? "
        "AND action = 'split' ORDER BY ex_date", [AAPL, prices_serving.ALPACA_ACTIONS])]


def test_a_postponed_split_waits_and_is_then_applied_on_the_day_it_trades(live, monkeypatch):
    ex, traded = date(2026, 10, 28), date(2026, 11, 2)
    _cover()
    _alpaca(_reverse(ex))
    _add_days({ex: 203.0})
    _clock(ex)
    row = _serve()
    assert _splits() == [("rs-1", ex, False)], _note(row)
    assert {"kind": "action_not_applied", "key": "rs-1"} in _open_issues()
    assert not _q("SELECT 1 FROM adj_factor WHERE security_id = ? AND valid_to = ?", [AAPL, ex])
    _same_as_whole(monkeypatch, row)

    _add_days({date(2026, 10, 29): 204.0, date(2026, 10, 30): 202.0, traded: 6090.0})
    _clock(traded)
    row = _serve()
    assert _splits() == [("rs-1", traded, True)], _note(row)
    assert {"kind": "split_traded_other_day", "key": f"{AAPL}:{ex}"} in _open_issues()
    factor = _q("SELECT split_factor FROM adj_factor WHERE security_id = ? AND valid_to = ?", [AAPL, traded])
    assert factor == [{"split_factor": pytest.approx(30.0)}]
    _same_as_whole(monkeypatch, row)
    row = _serve()                                  # and it stays there on the next build of the same tree
    assert _splits() == [("rs-1", traded, True)], _note(row)


def test_a_split_that_traded_before_its_record_restates_the_caps_in_between(live, monkeypatch):
    """The price moved in December, the record says 4 January: when that day gets its session the split moves back
    over days no changed file touches, and the caps there were made without it."""
    moved, ex = date(2026, 12, 28), date(2027, 1, 4)
    _cover()
    _alpaca(_reverse(ex))
    _add_days({date(2026, 12, 23): 203.0, moved: 6090.0, date(2026, 12, 31): 6100.0})
    _clock(date(2026, 12, 31))
    _serve()
    assert _splits() == [("rs-1", ex, False)]                    # not yet ex
    _add_days({ex: 6110.0})
    _clock(ex)
    row = _serve()
    assert "rebuilt from 2027-01-01" in _note(row), _note(row)   # else the case is not tested
    assert _splits() == [("rs-1", moved, True)], _note(row)
    shares = _q("SELECT shares FROM market_cap_daily WHERE security_id = ? AND session_date = ?", [AAPL, moved])
    assert shares == [{"shares": pytest.approx(15e9 / 30)}]
    _same_as_whole(monkeypatch, row)


def test_a_split_first_heard_of_months_later_restates_the_caps_before_its_record(live, monkeypatch):
    moved, ex, late = date(2026, 12, 28), date(2027, 1, 4), date(2027, 3, 15)
    _cover()
    _add_days({date(2026, 12, 23): 203.0, moved: 6090.0, date(2026, 12, 31): 6100.0, ex: 6110.0, late: 6120.0})
    _clock(late)
    _serve()
    _alpaca(_reverse(ex))
    _add_days({date(2027, 3, 16): 6130.0})
    _clock(date(2027, 3, 16))
    row = _serve()
    assert _splits() == [("rs-1", moved, True)], _note(row)
    shares = _q("SELECT shares FROM market_cap_daily WHERE security_id = ? AND session_date = ?", [AAPL, moved])
    assert shares == [{"shares": pytest.approx(15e9 / 30)}]
    _same_as_whole(monkeypatch, row)


def test_a_late_split_displaces_another_sources_record_from_before_the_move(live, monkeypatch):
    """Compustat recorded it 27 days before it traded, Alpaca 23 days after, and Alpaca's row arrives months later
    (over 60 days, so no other reason rebuilds these days):
    Compustat's has to be written again, or both stay applied until the next whole build."""
    recorded, traded, ex, late = date(2026, 12, 1), date(2026, 12, 28), date(2027, 1, 20), date(2027, 4, 15)
    _add_days({recorded: 203.0, date(2026, 12, 23): 204.0, traded: 6090.0, ex: 6100.0, late: 6120.0}, ajexdi=30.0)
    _clock(late)
    _serve()
    compustat = ("SELECT applied FROM corporate_action WHERE security_id = ? AND source = ? AND ex_date = ? "
                 "AND action = 'split'", [AAPL, wrds_history.NAME, recorded])
    assert _q(*compustat) == [{"applied": True}]
    _alpaca(_reverse(ex))
    _add_days({date(2027, 4, 16): 6130.0}, ajexdi=30.0)
    _clock(date(2027, 4, 16))
    row = _serve()
    assert _splits() == [("rs-1", traded, True)], _note(row)
    assert _q(*compustat) == [{"applied": False}], _note(row)
    _same_as_whole(monkeypatch, row)


def test_a_split_from_before_the_first_checked_day_keeps_its_move(live):
    """Compustat has it on 19 Dec 2025, the day it traded; Alpaca's record of ten days later is not a second one."""
    traded, ex, end = date(2025, 12, 19), date(2025, 12, 29), date(2025, 12, 30)
    _alpaca(_reverse(ex))
    _add_days({date(2025, 12, 18): 203.0})
    _add_days({traded: 6090.0, ex: 6100.0, end: 6110.0}, ajexdi=30.0)
    row = _serve()
    assert _q("SELECT applied FROM corporate_action WHERE security_id = ? AND source = ? AND ex_date = ? "
              "AND action = 'split'", [AAPL, wrds_history.NAME, traded]) == [{"applied": True}], _note(row)
    assert _splits() == [("rs-1", ex, False)], _note(row)


def test_a_split_written_twice_on_one_day_is_applied_once(live):
    ex = date(2026, 10, 28)
    _alpaca(_reverse(ex), _reverse(ex, "rs-2"))
    _add_days({ex: 6090.0})
    _clock(ex)
    row = _serve()
    assert sorted(_splits()) == [("rs-1", ex, True), ("rs-2", ex, False)], _note(row)


def test_a_split_written_twice_with_a_rounded_ratio_is_applied_once(live):
    """#2717: 1-for-30 and 1-for-29.9 on one day are one split."""
    ex = date(2026, 10, 28)
    _alpaca(_reverse(ex), {**_reverse(ex, "rs-2"), "old_rate": 29.9})
    _add_days({ex: 6090.0})
    _clock(ex)
    row = _serve()
    assert sorted(_splits()) == [("rs-1", ex, True), ("rs-2", ex, False)], _note(row)


def test_the_check_starts_on_a_fixed_day_and_a_held_back_split_stays_held_back(live):
    before, ex, later = date(2025, 12, 19), date(2026, 10, 28), date(2027, 12, 15)
    _alpaca(_reverse(before, "rs-0"), _reverse(ex))
    _add_days({date(2025, 12, 18): 203.0, before: 204.0, ex: 203.0})
    _clock(ex)
    row = _serve()
    assert _splits() == [("rs-0", before, True), ("rs-1", ex, False)], _note(row)
    _add_days({later: 205.0})
    _clock(later)                                   # over a year on: a rolling window would have let go of it
    row = _serve()
    assert _splits() == [("rs-0", before, True), ("rs-1", ex, False)], _note(row)


@pytest.mark.parametrize("last, applied, kind", [
    (6090.0, True, "split_traded_other_day"),       # traded two days later: named, and left on its recorded day
    (202.0, False, None),                           # never traded: held back, whatever the source
])
def test_another_sources_split_is_named_and_left_or_held_back(live, last, applied, kind):
    ex, end = date(2026, 10, 28), date(2026, 10, 30)
    _add_days({ex: 203.0, date(2026, 10, 29): 204.0, end: last}, ajexdi=30.0)
    _clock(end)
    row = _serve()
    assert _q("SELECT applied FROM corporate_action WHERE security_id = ? AND source = ? AND ex_date = ? "
              "AND action = 'split'", [AAPL, wrds_history.NAME, ex]) == [{"applied": applied}], _note(row)
    assert ({"kind": "split_traded_other_day", "key": f"{AAPL}:{ex}"} in _open_issues()) == (kind is not None)


def test_a_stored_split_outside_the_rebuilt_days_still_claims_its_move(live, monkeypatch):
    """Compustat has the split on the day it traded, Alpaca a week later: Alpaca's is held back, also on a build that
    does not write Compustat's row again."""
    traded, ex = date(2026, 12, 28), date(2027, 1, 4)
    _alpaca(_reverse(ex))
    _add_days({date(2026, 12, 23): 203.0})
    _add_days({traded: 6090.0}, ajexdi=30.0)
    _add_days({ex: 6110.0, date(2027, 3, 15): 6120.0}, ajexdi=30.0)
    _clock(date(2027, 3, 15))
    monkeypatch.setenv(dirty.WHOLE_ENV, "1")
    _serve()
    monkeypatch.delenv(dirty.WHOLE_ENV)
    assert _splits() == [("rs-1", ex, False)]
    _add_days({date(2027, 3, 16): 6130.0}, ajexdi=30.0)
    _clock(date(2027, 3, 16))
    row = _serve()
    assert _splits() == [("rs-1", ex, False)], _note(row)
    assert _q("SELECT applied FROM corporate_action WHERE security_id = ? AND source = ? AND ex_date = ? "
              "AND action = 'split'", [AAPL, wrds_history.NAME, traded]) == [{"applied": True}]
    _same_as_whole(monkeypatch, row)


def test_a_dividend_the_store_leaves_out_does_not_hide_a_split(live, monkeypatch):
    """Item 2 of the issue: a real 3-for-1 beside a cash row in another currency that would explain the whole fall."""
    ex = date(2026, 10, 28)
    _alpaca({"action_id": "fs-1", "action_type": "forward_split", "old_rate": 1.0, "new_rate": 3.0, "rate": None,
             "ex_date": ex},
            {"action_id": "cd-cad", "rate": 135.0, "currency": "CAD", "ex_date": ex})
    _add_days({ex: 67.7})
    _clock(ex)
    row = _serve()
    assert _splits() == [("fs-1", ex, True)], _note(row)


def test_a_chunked_build_moves_the_split_too(live, monkeypatch):
    from .test_prices_chunked import _same_in_chunks
    traded = date(2026, 10, 30)
    _alpaca(_reverse(date(2026, 10, 28)))
    _add_days({date(2026, 10, 28): 203.0, date(2026, 10, 29): 204.0, traded: 6090.0})
    _clock(traded)
    _same_in_chunks(monkeypatch, 2)
    assert _splits() == [("rs-1", traded, True)]


def test_a_change_of_the_rule_forces_a_whole_build():
    assert any(p.name == "split_days.py" for p in dirty.code_files(prices_serving.DATASET))
