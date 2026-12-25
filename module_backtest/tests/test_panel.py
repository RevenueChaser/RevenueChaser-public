"""``module_backtest/panel.py`` on made-up Compustat and CRSP files: the list of a day, returns over year files, false
price steps, companies that leave, the closed years, and that no row looks ahead."""
from __future__ import annotations

from datetime import date, timedelta

import duckdb
import numpy as np
import pytest

from revenuechaser.module_backtest import engine, panel, rules

SECD = ("gvkey TEXT, iid TEXT, datadate DATE, tic TEXT, cusip TEXT, curcdd TEXT, prccd DOUBLE, prchd DOUBLE, prcld DOUBLE, "
        "cshtrd DOUBLE, cshoc DOUBLE, ajexdi DOUBLE, trfd DOUBLE, div DOUBLE, divd DOUBLE, divsp DOUBLE")
DSF = ("permno TEXT, dlycaldt DATE, dlyprc DOUBLE, dlyhigh DOUBLE, dlylow DOUBLE, dlyvol DOUBLE, shrout DOUBLE, dlyret DOUBLE, "
       "hdrcusip TEXT, cusip TEXT")
PROVENANCE = ", source_as_of DATE, fetched_at DOUBLE, run_id TEXT"
PULLED = (date(2026, 11, 20), 1.7954e9)


def _write(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t ({columns}{PROVENANCE})")
    if rows:
        con.executemany(f"INSERT INTO t VALUES ({', '.join('?' * len(rows[0]))})", rows)
    con.execute(f"COPY t TO '{path}' (FORMAT parquet)")
    con.close()


def _days(first, last):
    out = []
    while first <= last:
        if first.weekday() < 5:
            out.append(first)
        first += timedelta(days=1)
    return out


class World:
    """Companies ``name -> {day: (close, more)}`` on weekdays; every company is common, in dollars, on NYSE all along unless
    a test says otherwise. Prices are the raw close; ``ajexdi`` is 1. CRSP prices each of them on the days it stands on an
    exchange, but for the names in ``no_crsp``; ``crsp`` are its other rows, ``(name, day, close, return)``."""

    def __init__(self, root):
        self.root, self.closes, self.more = root, {}, {}
        self.types, self.sic, self.periods, self.splits, self.delist = {}, {}, {}, [], []
        self.gvkey, self.run = {}, lambda name, day: "r1"
        self.old_cusips = {}                  # name -> the CUSIP CRSP knows it by, dated in ``sec_idhist`` only
        self.no_crsp, self.crsp = set(), []

    def add(self, name, closes, gvkey=None, iid="01", periods=(("11", date(1998, 1, 1), None),), tpci="0", sic="3570", **more):
        self.closes[name], self.more[name] = closes, more
        self.gvkey[name] = (gvkey or name, iid)
        self.types[name], self.sic[name], self.periods[name] = tpci, sic, periods

    def write(self, last_year=panel.LAST_YEAR):
        prices, spine = self.root / "prices", self.root / "spine"
        years: dict[int, list] = {y: [] for y in range(panel.FIRST_YEAR, last_year + 1)}
        for name, closes in self.closes.items():
            gvkey, iid = self.gvkey[name]
            for day, close in closes.items():
                more = {k: v(day) for k, v in self.more[name].items()}
                years[day.year].append([gvkey, iid, day, name, f"{name:0<8}X", more.get("currency", "USD"), close, close * 1.01, close * 0.99,
                                        more.get("volume", 1000.0), more.get("shares", 1e6), more.get("ajexdi", 1.0), None,
                                        more.get("dividend"), None, None, *PULLED, self.run(name, day)])
        for year, rows in years.items():
            _write(prices / "secd" / f"year={year}" / "part-0.parquet", SECD, rows)
        _write(prices / "sec_split" / "snapshot=2026-12-01" / "part-0.parquet", "gvkey TEXT, iid TEXT, datadate DATE, split DOUBLE",
               [[*self.gvkey[n], d, x, *PULLED, "s"] for n, d, x in self.splits])
        _write(prices / "stkdelists" / "snapshot=2026-12-01" / "part-0.parquet",
               "permno TEXT, delistingdt DATE, delret DOUBLE, delactiontype TEXT, delreasontype TEXT",
               [[f"p{n}", d, r, a, None, *PULLED, "s"] for n, d, r, a in self.delist])
        cusip = {n: self.old_cusips.get(n, f"{n:0<8}") for n in self.closes}
        known = [[n, cusip[n], a, b or date(9999, 12, 31)] for n in self.closes if n not in self.no_crsp
                 for x, a, b in self.periods[n] if x in ("11", "12", "14")]
        con = duckdb.connect()
        con.execute("CREATE TABLE known (tic TEXT, c8 TEXT, a DATE, b DATE)")
        if known:
            con.executemany("INSERT INTO known VALUES (?, ?, ?, ?)", known)
        for year in years:
            more = [[f"p{n}", d, c, c, c, 1000.0, 1000.0, back, cusip[n], None, *PULLED, "s"] for n, d, c, back in self.crsp if d.year == year]
            path = prices / "dsf" / f"year={year}" / "part-0.parquet"
            _write(path, DSF, more)
            if not years[year]:
                continue
            con.execute(f"""CREATE OR REPLACE TABLE t AS SELECT * FROM read_parquet('{path}', hive_partitioning = false) UNION ALL
                SELECT 'p' || tic, datadate, prccd, prchd, prcld, cshtrd, cshoc / 1000, NULL, c8, NULL, source_as_of, fetched_at, 's'
                FROM read_parquet('{prices / "secd" / f"year={year}" / "part-0.parquet"}', hive_partitioning = false) JOIN known USING (tic) WHERE datadate BETWEEN a AND b""")
            con.execute(f"COPY t TO '{path}' (FORMAT parquet)")
        con.close()
        folder = spine / "sec_idhist" / "snapshot=2026-12-01"
        _write(folder / "security.parquet", "gvkey TEXT, iid TEXT, tic TEXT, tpci TEXT, cusip TEXT",
               [[*self.gvkey[n], n, self.types[n], f"{n:0<8}X", *PULLED, "s"] for n in self.closes])
        _write(folder / "company.parquet", "gvkey TEXT, sic TEXT",
               [[g, self.sic[n], *PULLED, "s"] for g, n in {self.gvkey[n][0]: n for n in self.closes}.items()])
        _write(folder / "sec_idhist.parquet", "gvkey TEXT, iid TEXT, item TEXT, itemvalue TEXT, efffrom DATE, effthru DATE",
               [[*self.gvkey[n], "EXCHG", x, a, b, *PULLED, "s"] for n in self.closes for x, a, b in self.periods[n]]
               + [[*self.gvkey[n], "CUSIP", f"{c}9", date(1998, 1, 1), date(1999, 1, 1), *PULLED, "s"] for n, c in self.old_cusips.items()])
        return prices, spine

    def stage(self, min_names=1):
        prices, spine = self.write()
        con = duckdb.connect()
        src = panel.sources(prices, spine)
        panel.stage(con, src, min_names)
        return con, src


def _column(con, name, column):
    return dict(con.execute(f"""SELECT s.d, p.{column} FROM panel p JOIN sessions s USING (pos) JOIN ids USING (sid)
        JOIN sec USING (gvkey, iid) WHERE sec.tic = ? ORDER BY 1""", [name]).fetchall())


SPAN = _days(date(1998, 1, 1), date(1998, 12, 31))


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_the_list_holds_a_company_only_inside_a_dated_period(world):
    """Of a company CRSP does not know; for the others CRSP's own days decide (next test)."""
    flat = dict.fromkeys(SPAN, 10.0)
    world.no_crsp |= {"LATE", "FIRST", "GONE", "GAP", "NEVER"}
    world.add("LATE", flat, periods=(("19", date(1998, 1, 1), date(1998, 6, 30)), ("14", date(1998, 7, 1), None)))
    world.add("FIRST", flat, periods=(("11", date(1998, 3, 2), None),))
    world.add("GONE", flat, periods=(("11", date(1998, 1, 1), date(1998, 5, 29)),))
    world.add("GAP", flat, periods=(("11", date(1998, 1, 1), date(1998, 2, 27)), ("14", date(1998, 4, 1), None)))
    world.add("NEVER", flat, periods=())
    con, _ = world.stage()
    listed = {n: {d for d, on in _column(con, n, "listed").items() if on} for n in world.closes}
    assert min(listed["LATE"]) == date(1998, 7, 1)
    assert min(listed["FIRST"]) == date(1998, 3, 2)          # which exchange came later is not known before it
    assert max(listed["GONE"]) == date(1998, 5, 29)
    assert listed["GAP"] == {d for d in SPAN if not date(1998, 2, 27) < d < date(1998, 4, 1)}   # nor that it came back
    assert listed["NEVER"] == set()


def test_crsp_says_who_stood_on_an_exchange_that_day(world):
    """Compustat gives a company that was dropped later the OTC code it got then, also on the days before."""
    end = SPAN[150]
    world.add("STAYS", dict.fromkeys(SPAN, 10.0))
    world.add("DROPPED", dict.fromkeys(SPAN, 10.0), periods=(("13", date(1998, 1, 1), None),))
    world.crsp += [("DROPPED", d, 10.0, 0.0) for d in SPAN if d <= end]
    world.add("STALE", dict.fromkeys(SPAN, 10.0), periods=())
    world.crsp += [("STALE", d, 10.0, 0.0) for d in SPAN if d <= end]
    world.add("ARCA", dict.fromkeys(SPAN, 10.0), periods=(("17", date(1998, 1, 1), None),))
    world.crsp += [("ARCA", d, 10.0, 0.0) for d in SPAN]
    con, _ = world.stage()
    con.execute("INSERT INTO ex SELECT sid, DATE '1998-01-01', DATE '9999-12-31', 11 FROM ids WHERE gvkey = 'STALE'")
    con.execute("DROP TABLE panel")
    panel._stage_rows(con)                                    # a period nobody closed does not keep it on the list
    listed = {n: {d for d, on in _column(con, n, "listed").items() if on} for n in world.closes}
    assert listed == {"STAYS": set(SPAN), "DROPPED": set(SPAN[:151]), "STALE": set(SPAN[:151]), "ARCA": set()}


def test_crsp_fills_a_company_and_the_days_compustat_has_no_close_for(world):
    world.add("STAYS", dict.fromkeys(SPAN, 10.0))
    world.add("MISSING", {})                                  # our Compustat pull never asked for it
    world.crsp += [("MISSING", d, 10.0 + i, 1 / (9 + i) if i else None) for i, d in enumerate(SPAN[:100])]
    world.crsp.append(("MISSING", SPAN[100], 21.8, -0.8))     # the row after the delisting day is the delisting return
    world.delist.append(("MISSING", SPAN[99], -0.8, "GDR"))
    world.no_crsp.add("PARTLY")
    world.add("PARTLY", {d: 20.0 for i, d in enumerate(SPAN) if 50 <= i < 100 and i != 70})
    world.crsp += [("PARTLY", d, 20.0 if i < 100 else 22.0, 0.1 if i in (50, 100) else 0.0) for i, d in enumerate(SPAN)]
    con, _ = world.stage()
    r1, close = _column(con, "MISSING", "r1"), _column(con, "MISSING", "close")
    assert list(close) == SPAN[:100] and close[SPAN[99]] == 109.0
    assert r1[SPAN[0]] == 0 and r1[SPAN[1]] == pytest.approx(0.1)
    assert all(_column(con, "MISSING", "listed").values())
    assert con.execute("SELECT s.d, delret, delactiontype, linked FROM endings JOIN sessions s USING (pos)").fetchall() == [
        (SPAN[99], -0.8, "GDR", True)]
    idx = _column(con, "PARTLY", "idx")
    assert SPAN[70] not in idx and len(idx) == len(SPAN) - 1  # never between two of Compustat's closes
    assert idx[SPAN[-1]] / idx[SPAN[0]] == pytest.approx(1.1 * 1.1)
    assert _column(con, "MISSING", "cap")[SPAN[0]] == pytest.approx(10.0 * 1e6)


def test_crsps_share_count_gives_the_size_while_compustat_has_none(world):
    """Compustat's count begins in April 1998; without a size every company would pay the smallest one's costs."""
    world.no_crsp.add("EARLY")
    world.add("EARLY", dict.fromkeys(SPAN, 10.0), shares=lambda d: None if d < SPAN[80] else 2e6)
    world.crsp += [("EARLY", d, 10.0, 0.0) for d in SPAN]
    con, _ = world.stage()
    cap = _column(con, "EARLY", "cap")
    assert (cap[SPAN[0]], cap[SPAN[79]], cap[SPAN[80]]) == pytest.approx((1e7, 1e7, 2e7))


def test_where_the_two_sources_do_not_touch_the_fall_between_them_counts(world):
    """CRSP alone knows the company while it is listed; Compustat's closes begin on OTC, days after the drop."""
    world.add("STAYS", dict.fromkeys(SPAN, 10.0))
    for name, first in (("SOON", 103), ("LATE", 140)):
        world.add(name, dict.fromkeys(SPAN[first:], 4.0), periods=())
        world.crsp += [(name, d, 10.0, 0.0) for d in SPAN[:100]]
        world.delist.append((name, SPAN[99], -0.7, "GDR"))
    con, _ = world.stage()
    assert _column(con, "SOON", "r1")[SPAN[103]] == pytest.approx(-0.6) and _column(con, "SOON", "bad")[SPAN[-1]] == 0
    assert _column(con, "LATE", "r1")[SPAN[140]] == 0 and _column(con, "LATE", "bad")[SPAN[140]] == 1      # not knowable: left out
    assert con.execute("SELECT count(*) FROM endings").fetchone() == (0,)


def test_a_rise_crsp_reports_is_real_and_a_return_it_does_not_know_is_marked(world):
    world.add("STAYS", dict.fromkeys(SPAN, 10.0))
    world.add("CURED", {})
    world.crsp += [("CURED", d, 10.0 if i < 50 else 50.0, 4.0 if i == 50 else None if i == 80 else 0.0) for i, d in enumerate(SPAN)]
    con, _ = world.stage()
    r1, bad = _column(con, "CURED", "r1"), _column(con, "CURED", "bad")
    assert r1[SPAN[50]] == pytest.approx(4.0)
    assert (bad[SPAN[79]], bad[SPAN[80]]) == (0, 1)


def test_a_delisting_row_from_before_the_last_close_does_not_count_the_fall_twice(world):
    world.add("STAYS", dict.fromkeys(SPAN, 10.0))
    world.add("OTC", {d: 10.0 if i < 100 else 5.0 for i, d in enumerate(SPAN[:101])}, periods=(("11", date(1998, 1, 1), SPAN[99]),))
    world.delist.append(("OTC", SPAN[99], -0.5, "GDR"))
    con, _ = world.stage()
    assert _column(con, "OTC", "r1")[SPAN[100]] == pytest.approx(-0.5)
    assert con.execute("SELECT on_exchange, delret FROM endings").fetchall() == [(False, None)]


def test_of_two_permnos_on_one_company_the_one_with_its_close_counts(world):
    world.add("TRUE", dict.fromkeys(SPAN, 10.0))
    world.add("AWRONG", {})
    world.old_cusips["AWRONG"] = f"{'TRUE':0<8}"              # another share under the same CUSIP, first in the alphabet
    world.crsp += [("AWRONG", d, 77.0, 0.5) for d in SPAN]
    con, _ = world.stage()
    assert con.execute("SELECT DISTINCT permno FROM crsp WHERE mine").fetchall() == [("pTRUE",)]


def test_one_share_on_two_compustat_lines_counts_once_and_goes_on(world):
    first, second = {d: 10.0 for d in SPAN[:150]}, {d: 10.0 for d in SPAN[140:]}
    world.add("STAYS", dict.fromkeys(SPAN, 10.0))
    world.add("OLDLINE", first)
    world.add("NEWLINE", second)
    world.no_crsp |= {"OLDLINE", "NEWLINE"}
    world.old_cusips["NEWLINE"] = f"{'OLDLINE':0<8}"          # both lines carry the PERMNO's CUSIP
    world.crsp += [("OLDLINE", d, 10.0, 0.0) for d in SPAN]
    con, _ = world.stage()
    a, b = _column(con, "OLDLINE", "listed"), _column(con, "NEWLINE", "listed")
    assert all(a.get(d, False) + b.get(d, False) == 1 for d in SPAN)
    assert con.execute("SELECT delret, delactiontype FROM endings").fetchall() == [(None, panel.GOES_ON)]
    assert panel.gate(con)["unknown"]["1998-2006"] == (1, 0.0)


def test_only_common_shares_and_one_class_a_company(world):
    flat = dict.fromkeys(SPAN, 10.0)
    world.add("FUND", flat, tpci="%")
    world.add("UNIT", flat, iid="01W")
    world.add("SPAC", flat, sic="6770")
    world.add("AAA", flat, gvkey="G1", iid="01", volume=lambda d: 100.0 if d < date(1998, 7, 1) else 9000.0)
    world.add("BBB", flat, gvkey="G1", iid="02", volume=lambda d: 1000.0)
    con, _ = world.stage()
    assert {r[0] for r in con.execute("SELECT gvkey FROM ids").fetchall()} == {"G1"}
    a, b = _column(con, "AAA", "listed"), _column(con, "BBB", "listed")
    assert all(a[d] != b[d] for d in SPAN)
    assert b[date(1998, 6, 30)] and a[date(1998, 12, 31)]


def test_a_return_over_two_year_files_reads_the_real_split_not_the_changed_basis(world):
    days = _days(date(1998, 12, 1), date(1999, 1, 29))
    # a 1-for-10 made after the first file was asked: only the second file carries it in its basis
    basis = lambda d: 1.0 if d.year == 1998 else 0.1  # noqa: E731
    world.add("LATER", dict.fromkeys(days, 10.0), ajexdi=basis)
    world.splits.append(("LATER", date(2026, 11, 25), 0.1))
    # a real 2-for-1 on the first day of 1999, in the basis of both files
    world.add("REAL", {d: 100.0 if d.year == 1998 else 51.0 for d in days}, ajexdi=lambda d: 2.0 if d.year == 1998 else 1.0)
    world.splits.append(("REAL", date(1999, 1, 1), 2.0))
    world.add("ODD", dict.fromkeys(days, 10.0), ajexdi=lambda d: 1.0 if d.year == 1998 else 0.4)
    world.add("PAYS", {d: 50.0 if d.year == 1998 else 49.0 for d in days},
              dividend=lambda d: 1.0 if d == date(1999, 1, 1) else None)
    world.run = lambda name, day: "r1" if day.year == 1998 else "r2"
    prices, spine = world.write()
    con = duckdb.connect()
    # the 1999 file was asked again on 1 Dec 2026, after the split
    path = prices / "secd" / "year=1999" / "part-0.parquet"
    con.execute(f"CREATE TABLE t AS SELECT * REPLACE (DATE '2026-12-01' AS source_as_of, "
                f"epoch(TIMESTAMP '2026-12-01')::DOUBLE AS fetched_at) FROM read_parquet('{path}')")
    con.execute(f"COPY t TO '{path}' (FORMAT parquet)")
    con.execute("DROP TABLE t")
    panel.stage(con, panel.sources(prices, spine), 1)
    turn = date(1999, 1, 1)
    assert _column(con, "LATER", "r1")[turn] == pytest.approx(0.0)
    assert _column(con, "REAL", "r1")[turn] == pytest.approx(0.02)
    assert _column(con, "PAYS", "r1")[turn] == pytest.approx(0.0)
    assert (_column(con, "ODD", "r1")[turn], _column(con, "ODD", "bad")[turn]) == (0.0, 1)
    assert _column(con, "LATER", "bad")[turn] == 0


def test_false_price_steps(world):
    at = SPAN[100]
    jump = lambda k: {d: 1.0 if d < at else k for d in SPAN}  # noqa: E731
    world.add("RSPLIT", jump(9.5), shares=lambda d: 1e6 if d < SPAN[104] else 1e5)   # the share count follows four days later
    world.add("ERROR", jump(5.0))
    world.add("CRASH", {d: 9.0 if d < at else 2.0 for d in SPAN})
    con, _ = world.stage()
    assert _column(con, "RSPLIT", "r1")[at] == pytest.approx(-0.05)
    assert _column(con, "ERROR", "r1")[at] == 0.0
    assert _column(con, "ERROR", "idx_raw")[at] == pytest.approx(5.0)
    assert _column(con, "CRASH", "r1")[at] == pytest.approx(2 / 9 - 1)
    assert dict(con.execute("SELECT sec.tic, kind FROM steps JOIN ids USING (sid) JOIN sec USING (gvkey, iid)").fetchall()) == {
        "RSPLIT": "split", "ERROR": "rise", "CRASH": "fall"}


@pytest.mark.parametrize("wrong", [1.0, 100.0])
@pytest.mark.parametrize("rows", [1, 3])
def test_a_wrong_print_leaves_no_trace_in_the_main_index(world, wrong, rows):
    world.add("PRINT", {d: wrong if 100 <= i < 100 + rows else 10.0 if i < 100 else 10.2 for i, d in enumerate(SPAN)})
    con, _ = world.stage()
    idx, raw = _column(con, "PRINT", "idx"), _column(con, "PRINT", "idx_raw")
    assert idx[SPAN[100]] == pytest.approx(1.0) and raw[SPAN[100]] == pytest.approx(wrong / 10)
    assert idx[SPAN[-1]] == pytest.approx(1.02) == raw[SPAN[-1]]


def test_rows_in_another_currency_are_out_of_the_chain(world):
    world.add("MOVES", {d: 14.0 if i % 50 == 7 else 10.0 for i, d in enumerate(SPAN)},
              currency=lambda d: "CAD" if SPAN.index(d) % 50 == 7 else "USD")
    con, _ = world.stage()
    assert set(_column(con, "MOVES", "r1").values()) == {0.0}


def test_a_leaver_is_followed_on_its_own_closes_and_ends_by_the_delisting_row_near_the_last_one(world):
    end = SPAN[150]
    until = lambda day: {d: 10.0 for d in SPAN if d <= day}  # noqa: E731
    world.add("STAYS", dict.fromkeys(SPAN, 10.0))
    world.add("MERGED", until(end))
    world.add("LOST", until(end))
    world.add("OTC", until(SPAN[200]), periods=(("11", date(1998, 1, 1), end),))
    world.add("FEWDAYS", until(SPAN[156]), periods=(("11", date(1998, 1, 1), end),))
    world.add("LASTDAYS", until(SPAN[-5]))
    # the nearest row counts, not the newest, and none from the closed years
    world.delist += [("MERGED", end + timedelta(days=1), 0.02, "MER"), ("MERGED", date(2015, 3, 2), -0.9, "GDR"),
                     ("LOST", date(2019, 3, 1), -1.0, "GDR"), ("OTC", end, -0.4, "GDR"),
                     ("FEWDAYS", end, -0.4, "GDR")]
    con, _ = world.stage()
    got = {n: r for n, *r in con.execute("""SELECT sec.tic, s.d, e.on_exchange, e.delret, e.linked FROM endings e JOIN sessions s USING (pos)
        JOIN ids USING (sid) JOIN sec USING (gvkey, iid)""").fetchall()}
    assert got == {"MERGED": [end, True, 0.02, True], "LOST": [end, True, None, False],
                   # its closes elsewhere already hold the fall, also when they are only a few
                   "OTC": [SPAN[200], False, None, False], "FEWDAYS": [SPAN[156], False, None, False]}
    assert con.execute("SELECT max(delistingdt) FROM delist").fetchone()[0].year <= panel.LAST_YEAR


def test_conditions_need_their_whole_history(world):
    rise = {d: 100.0 * 1.001 ** i for i, d in enumerate(SPAN)}
    world.add("RISE", rise)
    con, _ = world.stage()
    r20, over50, high = (_column(con, "RISE", c) for c in ("r20", "over50", "high252"))
    assert r20[SPAN[19]] is None and r20[SPAN[20]] == pytest.approx(1.001 ** 20 - 1)
    assert over50[SPAN[48]] is None and over50[SPAN[49]] > 0
    assert high[SPAN[250]] is None and high[SPAN[251]] == pytest.approx(0.0)


def test_no_row_changes_when_everything_after_it_changes(tmp_path):
    cut = SPAN[180]
    con = {}
    for case, after in (("a", 1.0), ("b", 0.6)):
        w = World(tmp_path / case)
        for i in range(6):
            w.add(f"C{i}", {d: (10 + i + (k * (i + 3)) % 7) * (1.0 if d <= cut else after * (1 + k % 3)) for k, d in enumerate(SPAN)},
                  volume=lambda d, i=i, after=after: 1000.0 * (i + 1) * (1.0 if d <= cut else after))
        w.add("BACKUP", {})                                   # a company only CRSP prices
        w.crsp += [("BACKUP", d, 10.0 if d <= cut else 10.0 * after, 0.0 if d <= cut else after - 1) for d in SPAN]
        con[case], _ = w.stage()
    rows = [[tuple(round(v, 9) if isinstance(v, float) else v for v in row) for row in
             con[c].execute("SELECT * FROM panel JOIN sessions USING (pos) WHERE d <= ? ORDER BY pos, sid", [cut]).fetchall()] for c in "ab"]
    assert len(rows[0]) == 7 * 181
    assert rows[0] == rows[1]


def test_no_closed_year_is_opened(world, tmp_path):
    world.add("AAA", dict.fromkeys(SPAN, 10.0))
    world.add("TAIL", dict.fromkeys(_days(date(2016, 12, 1), date(2016, 12, 30)), 5.0))
    prices, spine = world.write()
    for table in ("secd", "dsf", "sec_divid"):
        bad = prices / table / "year=2017" / "part-0.parquet"
        bad.parent.mkdir(parents=True)
        bad.write_bytes(b"not a parquet file")
    src = panel.sources(prices, spine)
    assert not [p for files in src.values() for p in files if "2017" in p.parent.name]
    con = duckdb.connect()
    panel.stage(con, src, 1)
    facts = panel.write(con, src, tmp_path / "out")
    assert facts["last"] == "2016-12-30"
    assert (tmp_path / "out" / "year=2016.parquet").exists() and (tmp_path / "out" / "panel.json").exists()


def test_a_missing_year_stops_the_build(world):
    world.add("AAA", dict.fromkeys(SPAN, 10.0))
    prices, spine = world.write()
    (prices / "secd" / "year=2005" / "part-0.parquet").unlink()
    with pytest.raises(panel.PanelError, match="2005"):
        panel.sources(prices, spine)


def test_a_dropped_company_that_changed_its_cusip_later_is_still_the_same_company(world):
    world.add("STAYS", dict.fromkeys(SPAN, 10.0))
    world.add("DROPPED", dict.fromkeys(SPAN[:150], 10.0))
    world.old_cusips["DROPPED"] = "OLDCUSIP"
    world.delist.append(("DROPPED", SPAN[149], -0.3, "GDR"))
    con, _ = world.stage()
    assert con.execute("SELECT delret, delactiontype, linked FROM endings").fetchall() == [(-0.3, "GDR", True)]
    bars = panel.gate(con)
    assert bars["found"]["1998-2006", "GDR"] == (1, 100.0) and bars["unknown"]["1998-2006"] == (1, 0.0)


def test_the_gate_and_every_count_run(world):
    for i, year in enumerate((2001, 2012)):
        days = _days(date(year, 1, 1), date(year, 12, 31))
        for k, action in enumerate(("GDR", "MER")):
            name = f"D{i}{k}"
            world.add(name, dict.fromkeys(days[:200], 10.0))
            world.delist.append((name, days[199], 0.0, action))
    world.add("STAYS", dict.fromkeys(_days(date(2001, 1, 1), date(2016, 12, 30)), 10.0))
    con, _ = world.stage()
    said = []
    bars = panel.counts(con, lambda *a: said.append(" ".join(map(str, a))))
    assert bars["found_ok"] and bars["unknown_ok"]
    assert all(n == 1 and pct == 100 for n, pct in bars["found"].values())
    # one company whose closes stop with no row beside them, and one dropped name Compustat does not hold
    con.execute("UPDATE endings SET delret = NULL, delactiontype = NULL")
    con.execute("INSERT INTO delist SELECT 'pX' || i, DATE '2001-05-01', NULL, 'GDR', NULL FROM range(9) t(i)")
    bars = panel.gate(con)
    assert not bars["found_ok"] and not bars["unknown_ok"]


def test_a_dividend_only_the_dividend_file_holds(world):
    at = SPAN[60]
    world.add("PAYS", {d: 50.0 if d < at else 49.0 for d in SPAN})
    prices, spine = world.write()
    _write(prices / "sec_divid" / "year=1998" / "part-0.parquet", "gvkey TEXT, iid TEXT, datadate DATE, div DOUBLE, divd DOUBLE, divsp DOUBLE",
           [["PAYS", "01", at, None, 1.0, None, *PULLED, "s"]])
    con = duckdb.connect()
    panel.stage(con, panel.sources(prices, spine), 1)
    assert _column(con, "PAYS", "r1")[at] == pytest.approx(0.0)


def test_a_later_answer_of_an_identity_table_wins(world):
    world.add("AAA", dict.fromkeys(SPAN, 10.0))
    world.no_crsp.add("AAA")                                  # the dated periods decide only where CRSP does not
    prices, spine = world.write()
    folder = spine / "sec_idhist" / "delta=2026-12-10"
    later = [date(2026, 12, 10), PULLED[1] + 1e6, "s2"]
    _write(folder / "sec_idhist.parquet", "gvkey TEXT, iid TEXT, item TEXT, itemvalue TEXT, efffrom DATE, effthru DATE",
           [["AAA", "01", "EXCHG", "11", date(1998, 1, 1), date(1998, 6, 30), *later], ["AAA", "01", "EXCHG", "19", date(1998, 7, 1), None, *later]])
    con = duckdb.connect()
    panel.stage(con, panel.sources(prices, spine), 1)
    assert max(d for d, on in _column(con, "AAA", "listed").items() if on) == date(1998, 6, 30)


def test_the_old_four_column_delisting_file_is_read_and_misses_the_gate(world):
    world.add("GONE", dict.fromkeys(SPAN[:100], 10.0))
    world.add("STAYS", dict.fromkeys(SPAN, 10.0))
    prices, spine = world.write()
    _write(prices / "stkdelists" / "snapshot=2026-12-01" / "part-0.parquet", "permno TEXT, delistingdt DATE, deldtprc DOUBLE, delret DOUBLE",
           [["pGONE", SPAN[99], 10.0, -0.25, *PULLED, "s"]])
    con = duckdb.connect()
    panel.stage(con, panel.sources(prices, spine), 1)
    assert con.execute("SELECT delret, delactiontype FROM endings").fetchall() == [(-0.25, None)]
    assert not panel.gate(con)["found_ok"]


def test_the_engine_reads_what_the_build_wrote(world, tmp_path):
    """The whole way once: history from 1997, rules from 1998, over the turn of a year."""
    days = _days(date(1997, 1, 1), date(1999, 6, 30))
    world.add("UP", {d: 10.0 * 1.001 ** i for i, d in enumerate(days)})
    for k in range(3):
        world.add(f"FLAT{k}", dict.fromkeys(days, 20.0))
    con, src = world.stage()
    panel.write(con, src, tmp_path / "out")
    rule = rules.parse({"buy": [{"kind": "average", "side": "above", "days": 200}], "hold": 20})
    book, = engine.run(engine.Panel(tmp_path / "out"), [engine.rule_picker(rule)], 20, rules.columns(rule),
                       lambda cap, early: np.zeros(len(cap)))
    first = days.index(date(1998, 1, 1))
    assert np.flatnonzero(book.held).tolist() == list(range(first + 2, len(days)))
    assert set(book.held[first + 2:]) == {1} and book.trades == 1
    assert (book.gain[0] / np.maximum(book.base[0], 1e-9))[first + 2:] == pytest.approx(0.001, rel=1e-2)
    assert (book.list_gain[0] / np.maximum(book.list_base[0], 1e-9))[first + 2] == pytest.approx(0.00025, rel=1e-2)
