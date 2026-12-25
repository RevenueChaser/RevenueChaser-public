"""``module_backtest/engine.py`` on small made-up panels, worked by hand."""
from __future__ import annotations

import json
from datetime import date

import duckdb
import numpy as np
import pytest

from revenuechaser.module_backtest import engine, panel, rules
from revenuechaser.module_backtest.tests.test_panel import _days

DAYS = _days(date(1998, 11, 2), date(1999, 12, 31))
FREE = lambda cap, early: np.zeros(len(cap))  # noqa: E731


def _panel(root, idx, *, days=DAYS, raw=None, listed=None, traded=None, bad=None, endings=(), **columns):
    """A panel folder from ``idx`` (sessions x companies; NaN = no row)."""
    root.mkdir(parents=True, exist_ok=True)
    n, size = idx.shape
    full = lambda v: np.broadcast_to(v, idx.shape)  # noqa: E731
    cols = {"idx": idx, "idx_raw": idx if raw is None else raw, "bad": full(0) if bad is None else bad, "cap": full(1e9),
            "listed": full(True) if listed is None else listed, "traded": full(True) if traded is None else traded, **columns}
    con = duckdb.connect()
    con.execute("CREATE TABLE t (pos INTEGER, sid INTEGER, " + ", ".join(
        f"{c} {'BOOLEAN' if c in ('listed', 'traded') else 'DOUBLE'}" for c in cols) + ")")
    con.executemany(f"INSERT INTO t VALUES (?, ?{', ?' * len(cols)})",
                    [[t, s, *(cols[c][t, s].item() for c in cols)] for t in range(n) for s in range(size) if np.isfinite(idx[t, s])])
    con.execute("CREATE TABLE s (pos INTEGER, d DATE)")
    con.executemany("INSERT INTO s VALUES (?, ?)", list(enumerate(days)))
    for year in {d.year for d in days}:
        con.execute(f"COPY (SELECT t.* FROM t JOIN s USING (pos) WHERE year(d) = {year}) TO '{root / f'year={year}.parquet'}' (FORMAT parquet)")
    con.execute(f"COPY s TO '{root / 'sessions.parquet'}' (FORMAT parquet)")
    con.execute(f"COPY (SELECT i::INTEGER AS sid FROM range({size}) r(i)) TO '{root / 'ids.parquet'}' (FORMAT parquet)")
    con.execute("CREATE TABLE e (sid INTEGER, pos INTEGER, delret DOUBLE, delactiontype TEXT)")
    for row in endings:
        con.execute("INSERT INTO e VALUES (?, ?, ?, ?)", row)
    con.execute(f"COPY e TO '{root / 'endings.parquet'}' (FORMAT parquet)")
    (root / "panel.json").write_text(json.dumps({"version": panel.VERSION, "panel": "test"}))
    return engine.Panel(root)


def _grow(rates, n=len(DAYS)):
    return (1 + np.array(rates)) ** np.arange(n)[:, None]


def _buy(*wanted):
    """Buys company ``sid`` on session ``at`` for each (at, sid)."""
    return lambda evening, pool, at: np.array([s for t, s in wanted if t == at and s in pool], dtype=np.int64)


def test_one_purchase_against_the_list_by_hand(tmp_path):
    p = _panel(tmp_path, _grow([0.01, 0.0, 0.0, 0.0]))
    book, = engine.run(p, [_buy((10, 0))], 5, (), lambda cap, early: np.full(len(cap), 0.001))
    mine = 1.01 ** np.arange(6)
    assert np.flatnonzero(book.held).tolist() == [11, 12, 13, 14, 15]
    assert book.gain[0, 11:16] == pytest.approx(np.diff(mine), rel=1e-4)
    assert book.base[0, 11:16] == pytest.approx(mine[:-1], rel=1e-6)
    assert book.list_gain[0, 11:16] == pytest.approx(np.diff(mine) / 4, rel=1e-4)
    assert book.list_base[0, 11:16] == pytest.approx((mine[:-1] + 3) / 4, rel=1e-6)
    assert np.flatnonzero(book.cost[0]).tolist() == [11, 15]
    assert book.cost[0, [11, 15]] == pytest.approx([0.001, 0.001 * mine[-1]], rel=1e-5)
    assert (book.trades, book.rounds) == (1, 0)


def test_stakes_drift_and_are_not_rebalanced(tmp_path):
    p = _panel(tmp_path, _grow([0.10, 0.0]))
    book, = engine.run(p, [_buy((10, 0), (10, 1))], 5, (), FREE)
    day = book.gain[0][11:16] / book.base[0][11:16]
    grown = 1.1 ** np.arange(6)
    assert day == pytest.approx((grown[1:] + 1) / (grown[:-1] + 1) - 1, rel=1e-5)


def test_a_company_is_kept_for_another_round_and_pays_only_the_way_back_to_one_stake(tmp_path):
    p = _panel(tmp_path, _grow([0.02, 0.0]))
    always = lambda evening, pool, at: np.array([0]) if 10 <= at <= 20 else np.array([], dtype=np.int64)  # noqa: E731
    book, = engine.run(p, [always], 5, (), lambda cap, early: np.full(len(cap), 0.01))
    # bought on 10, kept on 15 and on 20, sold on 25
    assert (book.trades, book.rounds) == (1, 2)
    assert np.flatnonzero(book.held).tolist() == list(range(11, 26))
    worth = 1.02 ** 5
    assert np.flatnonzero(book.cost[0]).tolist() == [11, 15, 20, 25]
    assert book.cost[0, [11, 15, 20, 25]] == pytest.approx([0.01, 0.01 * (worth - 1), 0.01 * (worth - 1), 0.01 * worth], rel=1e-4)
    assert book.base[0, [11, 16, 21]] == pytest.approx([1, 1, 1])


def test_a_company_kept_pays_what_a_trade_costs_now(tmp_path):
    p = _panel(tmp_path, _grow([0.02, 0.0]), cap=np.where(np.arange(len(DAYS))[:, None] < 13, [1e9, 1e9], 1e7))
    book, = engine.run(p, [_buy((10, 0), (15, 0))], 5, (), lambda cap, early: np.where(cap < 1e8, 0.03, 0.01))
    worth = 1.02 ** 5
    assert (book.trades, book.rounds, book.small) == (1, 1, 0)          # small by its value when it was bought
    assert book.cost[0, [11, 15, 20]] == pytest.approx([0.01, 0.03 * (worth - 1), 0.03 * worth], rel=1e-4)


def test_a_sale_pays_by_the_size_the_company_has_that_day(tmp_path):
    cap = np.full((len(DAYS), 2), 1e9)
    cap[13:, 0] = 1e7                                                   # it shrinks while it is held
    cap[13:, 1] = np.nan                                                # its size is not known again: the last one stands
    p = _panel(tmp_path, _grow([0.0, 0.0]), cap=cap)
    by_size = lambda cap, early: np.where(cap >= 1e8, 0.01, 0.03)  # noqa: E731
    fell, unknown = engine.run(p, [_buy((10, 0)), _buy((10, 1))], 5, (), by_size)
    assert fell.cost[0, [11, 15]] == pytest.approx([0.01, 0.03])
    assert unknown.cost[0, [11, 15]] == pytest.approx([0.01, 0.01])
    end = len(DAYS) - 1                                                 # a round still open on the last day is sold there
    late, = engine.run(p, [_buy((end - 2, 0))], 5, (), by_size)
    assert late.cost[0, [end - 1, end]] == pytest.approx([0.03, 0.03])


def test_purchases_of_the_smallest_companies_are_counted(tmp_path):
    p = _panel(tmp_path, _grow([0.0, 0.0, 0.0]), cap=np.tile([49e6, 50e6, np.nan], (len(DAYS), 1)))
    book, = engine.run(p, [_buy((10, 0), (10, 1), (10, 2), (15, 0))], 5, (), FREE)
    assert (book.trades, book.rounds, book.small) == (3, 1, 2)


def test_a_signal_is_bought_a_day_later_and_a_day_without_trade_is_no_purchase(tmp_path):
    idx = _grow([0.0, 0.0, 0.0])
    idx[31:, :2] *= 1.5                         # the day after the signal moves by half: nobody who waits for the close gets it
    r1 = np.zeros_like(idx)
    r1[30, :2] = 0.06
    traded = np.ones_like(idx, dtype=bool)
    traded[31, 1] = False
    p = _panel(tmp_path, idx, r1=r1, traded=traded)
    rule = rules.parse({"buy": [{"kind": "day", "side": "up", "percent": 5}], "hold": 5})
    book, = engine.run(p, [engine.rule_picker(rule)], 5, rules.columns(rule), FREE)
    assert np.flatnonzero(book.held).tolist() == [32, 33, 34, 35, 36]
    assert book.held.max() == 1
    assert np.abs(book.gain).max() == 0
    assert (book.trades, book.skipped) == (1, 1)


def test_a_holding_runs_over_the_turn_of_the_year(tmp_path):
    turn = next(i for i, d in enumerate(DAYS) if d.year == 1999)
    p = _panel(tmp_path, _grow([0.01, 0.0]))
    book, = engine.run(p, [_buy((turn - 2, 0))], 20, (), FREE)
    assert np.flatnonzero(book.held).tolist() == list(range(turn - 1, turn + 19))
    assert book.gain[0].sum() == pytest.approx(1.01 ** 20 - 1, rel=1e-4)


@pytest.mark.parametrize("delret,why,main,harsh", [(-0.5, "GDR", 0.5, 0.5), (None, None, 1.0, 0.7), (None, "MER", 1.0, 1.0), (None, panel.GOES_ON, 1.0, 1.0), (0.2, "MER", 1.2, 1.2)])
def test_a_company_whose_closes_stop(tmp_path, delret, why, main, harsh):
    idx = _grow([0.0, 0.0])
    idx[13:, 0] = np.nan
    p = _panel(tmp_path, idx, endings=[(0, 12, delret, why)])
    book, = engine.run(p, [_buy((10, 0))], 5, (), lambda cap, early: np.full(len(cap), 0.01))
    assert np.flatnonzero(book.cost[0]).tolist() == [11]                            # nothing is left to sell
    assert book.gain[engine.MAIN, 13] == pytest.approx(main - 1, abs=1e-6)
    assert book.gain[engine.LOSS, 13] == pytest.approx(harsh - 1, abs=1e-6)
    assert book.gain[engine.MAIN].sum() == pytest.approx(main - 1, abs=1e-6)       # cash from then on
    assert book.list_gain[engine.MAIN].sum() == pytest.approx((main - 1) / 2, abs=1e-6)
    assert (book.ended, book.ended_unknown) == (1, int(harsh == 0.7))
    assert np.flatnonzero(book.held).tolist() == [11, 12, 13, 14, 15]


def test_a_window_over_an_unexplained_turn_is_left_out_of_rule_and_list(tmp_path):
    idx = _grow([0.0, 0.0, 0.0])
    idx[13:, 0] *= 7
    bad = np.zeros_like(idx)
    bad[13:, 0] = 1
    p = _panel(tmp_path, idx, bad=bad)
    book, = engine.run(p, [_buy((10, 0), (10, 1), (14, 0))], 5, (), FREE)
    assert book.held[11] == 1 and book.held[16] == 1
    assert np.abs(book.gain).max() == 0 and np.abs(book.list_gain).max() == 0


def test_nothing_up_to_a_day_changes_when_everything_after_it_does(tmp_path):
    rng = np.random.default_rng(5)
    moves = rng.normal(0, 0.03, (len(DAYS), 40))
    cut, books = 200, []
    for case in range(2):
        m = moves.copy()
        m[cut + 1:] = m[cut + 1:] * (1 - 2 * case)
        idx = np.exp(np.cumsum(m, axis=0))
        r5 = np.full_like(idx, np.nan)
        r5[5:] = idx[5:] / idx[:-5] - 1
        p = _panel(tmp_path / str(case), idx, r1=np.expm1(m), r5=r5)
        rule = rules.parse({"buy": [{"kind": "rank", "days": 5, "side": "bottom", "percent": 20}, {"kind": "day", "side": "down", "percent": 3}], "hold": 20})
        books += engine.run(p, [engine.rule_picker(rule)], 20, rules.columns(rule), FREE)
    assert books[0].held[:cut + 1].sum() > 100
    for name in ("held", "gain", "base", "list_gain", "list_base"):
        a, b = getattr(books[0], name), getattr(books[1], name)
        assert np.array_equal(a[..., :cut + 1], b[..., :cut + 1]), name
    assert not np.array_equal(books[0].gain, books[1].gain)


def test_random_rules_do_not_beat_the_list(tmp_path):
    rng = np.random.default_rng(6)
    idx = np.exp(np.cumsum(rng.normal(0, 0.02, (len(DAYS), 60)), axis=0))
    books = engine.run(_panel(tmp_path, idx), [engine.random_picker(8, seed) for seed in range(40)], 5, (), FREE)
    gaps = [float((b.gain[0] - b.list_gain[0]).sum() / b.base[0].sum()) for b in books]
    assert abs(np.mean(gaps)) < 2.5 * np.std(gaps) / np.sqrt(len(gaps))


def test_the_closed_years_are_refused(tmp_path):
    days = _days(date(2016, 12, 1), date(2017, 1, 5))
    with pytest.raises(panel.PanelError, match="2017"):
        _panel(tmp_path, _grow([0.0], len(days)), days=days)


def test_months_count_only_with_a_holding_every_session_and_ten_on_average(tmp_path):
    p = _panel(tmp_path, _grow([0.01] * 10 + [0.0] * 10))
    first = next(i for i, d in enumerate(DAYS) if (d.year, d.month) == (1999, 2))
    always = lambda evening, pool, at: pool[pool < (10 if at >= first - 1 else 9)]  # noqa: E731
    book, = engine.run(p, [always], 5, (), FREE)
    got = engine.monthly(book, p.days)
    assert got["month"][-1] == "1999-12"
    assert "1998-12" not in got["month"]
    sessions = sum((d.year, d.month) == (1999, 12) for d in DAYS)
    assert got["gross"][0, -1] == pytest.approx(1.01 ** sessions - 1, rel=1e-3)
    assert got["gross"].shape == (3, len(got["month"])) == got["list"].shape
