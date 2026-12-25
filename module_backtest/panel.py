"""The Backtest board's price file (#2325), built once by hand from the Parquet tree. It fetches nothing.

One Parquet file a year, one row a company and session: is it on that day's list, what did it return, and the inputs of
the conditions a rule may use, each made from rows up to that day. Beside them ``ids`` (company numbers), ``sessions``
and ``endings`` (companies whose closes stop).

**The years.** History from :data:`FIRST_YEAR`, rules from 1998, nothing after :data:`LAST_YEAR`: our own tests keep the
years from 2017 on closed, so no later year file is opened.

**The list of a day** (avo, 23 Dec 2026: the list of that day, companies that left later included, no floor): common
shares (Compustat type 0, no unit or when-issued line, no blank-check company) on NYSE, NYSE American or Nasdaq that
day, in dollars, with a close; of two share classes the one that trades more. **CRSP's day file is the witness**: it
prices a share only while it stands on an exchange. ``comp.sec_idhist`` is not one before about 2004 (seen on 25 Dec
2026): it gives many companies that were dropped later their OTC code for the days before too. Its dated periods decide
only for a company CRSP does not know, and say which rows are NYSE Arca or Cboe BZX.

**Prices** are Compustat's, the main source (decision F7), and CRSP's, the backup, where Compustat's file has none: our
``secd`` pull asks only for securities with a dated period on an exchange, so many companies dropped before 2004 are not
in it. CRSP's rows go in before a company's first Compustat close and after its last, never between.

**Returns.** A year file keeps the split basis of the day it was asked, so a ratio across two files is made from the
raw closes and the real split (``_RETURNS``). A step of :data:`STEP` times or more that the share count mirrors is a
split Compustat did not mark and is taken out. Where two unmirrored steps undo each other within :data:`STEP_ROWS` rows
the closes between them are taken for a wrong print. A lone unmirrored rise of that size counts as no move; a lone fall
stays, because companies do lose two thirds in a day. ``idx_raw`` keeps every unmirrored step.

**A company that leaves** goes on with its own OTC closes, which ``comp.secd`` keeps. Only where closes stop for good is
there an ending: CRSP's delisting return when a delisting row stands on the last close or up to :data:`NEAR_DAYS` days
after it; :data:`GOES_ON` when CRSP prices the same share on, as another Compustat line; else none is known. A row from
before the last close is no ending: the later closes already hold that fall.

    python -m revenuechaser.module_backtest.panel build  --prices DIR --spine DIR --out DIR --tmp DIR
    python -m revenuechaser.module_backtest.panel counts --out DIR --tmp DIR

``--prices`` holds ``secd/year=*``, ``--spine`` holds ``sec_idhist/snapshot=*``. ``counts`` prints the data gate of the
plan (claude-coordinator, ``repos/revenuechaser/board_backtest/plans/``) and no return of any rule or company.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import duckdb

VERSION = 3                               # 2: CRSP linked by every CUSIP a security carried; 3: its share count where Compustat has none
FIRST_YEAR, FIRST_RULE_YEAR, HALF_YEAR, LAST_YEAR = 1996, 1998, 2007, 2016
EXCHANGES = (11, 12, 14)                  # NYSE, NYSE American, Nasdaq
OTHERS = (17, 21)                         # NYSE Arca, Cboe BZX: CRSP prices them too
GOES_ON = "GOES ON"
BLANK_CHECK = ("6770", "9995")            # today's industry code: the day's own is not held
MIN_NAMES = 1000                          # a session is a day with this many common shares priced
STEP, MIRROR, STEP_ROWS = 3.0, 0.10, 20
NEAR_DAYS = 15                            # 10 sessions
CHUNKS = 8
AVERAGES, RETURNS = (20, 50, 100, 200), (5, 20, 60, 120, 250)
#: On the log of a ratio of two ``ajexdi``: the store keeps 8 decimals, so a tiny factor is coarse.
_EPS = "(1e-4 + 1e-8 / ajexdi + 1e-8 / pa)"
_OWN = "PARTITION BY sid ORDER BY d"
_DIV = "coalesce(div, coalesce(divd, 0) + coalesce(divsp, 0))"


class PanelError(RuntimeError):
    """The files on disk cannot be read as the plan says."""


def _lit(files) -> str:
    return "[" + ", ".join("'" + str(f).replace("'", "''") + "'" for f in files) + "]"


def _years(root: Path, table: str, first: int) -> list[Path]:
    """The year files of ``table`` from ``first`` to :data:`LAST_YEAR`: a later one is never opened."""
    found = {int(p.parent.name.split("=")[1]): p for p in (root / table).glob("year=*/part-0.parquet")}
    return [found[y] for y in sorted(found) if first <= y <= LAST_YEAR]


def _newest(root: Path, table: str) -> list[Path]:
    snaps = sorted((root / table).glob("snapshot=*/part-0.parquet"))
    return snaps[-1:]


def _identity(root: Path, table: str) -> list[Path]:
    """The newest snapshot of an identity table and the deltas after it."""
    folder = root / "sec_idhist"
    snaps = sorted(folder.glob(f"snapshot=*/{table}.parquet"))
    if not snaps:
        raise PanelError(f"no snapshot of {table} under {folder}")
    day = snaps[-1].parent.name.split("=")[1]
    return [snaps[-1], *(p for p in sorted(folder.glob(f"delta=*/{table}.parquet")) if p.parent.name.split("=")[1] >= day)]


def sources(prices: Path, spine: Path) -> dict[str, list[Path]]:
    out = {"secd": _years(prices, "secd", FIRST_YEAR), "divid": _years(prices, "sec_divid", FIRST_YEAR),
           "dsf": _years(prices, "dsf", FIRST_YEAR), "split": _newest(prices, "sec_split"),
           "delist": _newest(prices, "stkdelists"),
           **{t: _identity(spine, t) for t in ("security", "company", "sec_idhist")}}
    years = [int(p.parent.name.split("=")[1]) for p in out["secd"]]
    if missing := sorted(set(range(FIRST_YEAR, LAST_YEAR + 1)) - set(years)):
        raise PanelError(f"no secd file under {prices} for {missing}")
    for table in ("split", "delist", "dsf"):
        if not out[table]:
            raise PanelError(f"no {table} file under {prices}")
    return out


def _scan(files) -> str:
    return f"read_parquet({_lit(files)}, union_by_name = true, hive_partitioning = false)"


def _latest(files, key: str) -> str:
    """An identity table's rows, the newest answer of each key."""
    return (f"SELECT * FROM {_scan(files)} QUALIFY row_number() OVER (PARTITION BY {key} "
            "ORDER BY source_as_of DESC, fetched_at DESC) = 1")


def _stage_names(con, src) -> None:
    # every security of any type, for the CRSP link: its last close, and each CUSIP it carried. ``secd`` writes today's
    # CUSIP on every past day; a company dropped to OTC often changes it there, after CRSP's last row, so the newest one
    # alone loses dropped companies more often than merged ones.
    con.execute(f"""CREATE TABLE lives AS SELECT gvkey, iid, left(arg_max(cusip, datadate), 8) AS c8, max(datadate) AS last
                    FROM {_scan(src['secd'])} WHERE prccd > 0 GROUP BY ALL""")
    con.execute(f"CREATE TABLE sec AS {_latest(src['security'], 'gvkey, iid')}")
    con.execute(f"CREATE TABLE co AS {_latest(src['company'], 'gvkey')}")
    con.execute(f"""CREATE TABLE cusips AS SELECT gvkey, iid, c8 FROM lives WHERE c8 IS NOT NULL
        UNION SELECT gvkey, iid, left(upper(trim(cusip)), 8) FROM sec WHERE length(trim(cusip)) >= 8
        UNION SELECT gvkey, iid, left(upper(trim(itemvalue)), 8) FROM ({_latest(src['sec_idhist'], 'gvkey, iid, item, efffrom')})
              WHERE upper(item) = 'CUSIP' AND length(trim(itemvalue)) >= 8""")
    con.execute(f"""CREATE TABLE permno_cusip AS SELECT DISTINCT permno, unnest([left(hdrcusip, 8), left(cusip, 8)]) AS c8, last
                    FROM (SELECT permno, hdrcusip, cusip, max(until) OVER (PARTITION BY permno) AS last
                          FROM (SELECT permno, hdrcusip, cusip, max(dlycaldt) AS until FROM {_scan(src['dsf'])} GROUP BY ALL))""")
    con.execute(f"""CREATE TABLE ids AS
        SELECT (row_number() OVER (ORDER BY gvkey, iid) - 1)::INTEGER AS sid, gvkey, iid FROM sec LEFT JOIN co USING (gvkey)
        LEFT JOIN (SELECT gvkey, iid, max(last) AS last FROM (SELECT gvkey, iid, last FROM lives UNION ALL
                   SELECT gvkey, iid, last FROM cusips JOIN permno_cusip USING (c8)) GROUP BY ALL) seen USING (gvkey, iid)
        WHERE seen.last >= DATE '{FIRST_RULE_YEAR}-01-01' AND trim(sec.tpci) = '0' AND NOT regexp_matches(iid, '[CW]$')
          AND coalesce(co.sic, '') NOT IN ({', '.join(repr(s) for s in BLANK_CHECK)})""")
    con.execute("CREATE TABLE link AS SELECT DISTINCT permno, sid FROM permno_cusip JOIN cusips USING (c8) JOIN ids USING (gvkey, iid)")
    con.execute(f"""CREATE TABLE ex AS
        SELECT sid, efffrom, coalesce(effthru, DATE '9999-12-31') AS effthru,
               try_cast(try_cast(itemvalue AS DOUBLE) AS INTEGER) AS exchg
        FROM ({_latest(src['sec_idhist'], 'gvkey, iid, item, efffrom')}) JOIN ids USING (gvkey, iid)
        WHERE upper(item) = 'EXCHG' AND efffrom IS NOT NULL""")


#: Each priced row with its return. ``k``: at a turn between two pulls, the step in ``ajexdi`` left after the real
#: split ``f``; ``bad``: a step that splits made between the two pull days do not explain. The pull is dated by the day
#: asked for, a few days before it (WRDS runs behind) or the day fetched, as measured in claude-coordinator's
#: ``store_prices/backtesting/secd-index``.
_RETURNS = f"""
    WITH s AS (SELECT r.sid, r.d, exp(sum(ln(x.split))) AS f
               FROM r JOIN sp x ON x.sid = r.sid AND x.datadate > r.pd AND x.datadate <= r.d GROUP BY ALL),
         t AS (SELECT r.*, coalesce(f, 1) AS f, CASE WHEN pr <> run_id THEN pa / (ajexdi * coalesce(f, 1)) END AS k,
                      {_EPS} AS eps FROM r LEFT JOIN s USING (sid, d)),
         step AS (SELECT sid, d AS dd, pa / ajexdi AS split, 'files' AS src FROM r
                  WHERE pr = run_id AND abs(ln(pa / ajexdi)) > {_EPS}
                  UNION ALL SELECT sid, datadate, split, 'sec_split' FROM sp),
         g AS (SELECT DISTINCT sid, d FROM (
                 SELECT t.sid, t.d, any_value(ln(k)) AS lk, any_value(eps) AS eps, sum(ln(split)) AS lg
                 FROM t JOIN step x USING (sid), (VALUES (0), (1), (2)) a(lo), (VALUES (0), (1)) b(hi)
                 WHERE abs(ln(k)) > eps AND x.dd > CASE lo WHEN 0 THEN pad WHEN 1 THEN pad - 5 ELSE pfd END
                   AND x.dd <= CASE hi WHEN 0 THEN ad ELSE fd END
                 GROUP BY t.sid, t.d, src, lo, hi) WHERE abs(lk + lg) <= 2 * eps)
    SELECT t.sid, t.d, close, high, low, volume, shares, pd,
           pd IS NOT NULL AND k IS NOT NULL AND abs(ln(k)) > eps AND g.d IS NULL AS bad,
           CASE WHEN pd IS NULL THEN 0.0
                WHEN pr <> run_id THEN CASE WHEN abs(ln(k)) > eps AND g.d IS NULL THEN 0.0
                                            ELSE (close + dv) * f / pp - 1 END
                WHEN pt > 0 AND trfd > 0 THEN (close / ajexdi * trfd) / (pp / pa * pt) - 1
                ELSE ((close + dv) / ajexdi) / (pp / pa) - 1 END AS ret
    FROM t LEFT JOIN g ON g.sid = t.sid AND g.d = t.d"""


def _stage_prices(con, src) -> None:
    con.execute(f"""CREATE TABLE sp AS SELECT sid, datadate, split FROM {_scan(src['split'])} JOIN ids USING (gvkey, iid)
                    WHERE split > 0 AND split <> 1""")
    con.execute("CREATE TABLE dv (sid INTEGER, datadate DATE, amount DOUBLE)")
    if src["divid"]:
        con.execute(f"""INSERT INTO dv SELECT sid, datadate, sum({_DIV}) FROM {_scan(src['divid'])} JOIN ids USING (gvkey, iid)
                        GROUP BY ALL""")
    con.execute("""CREATE TABLE px (sid INTEGER, d DATE, close DOUBLE, high DOUBLE, low DOUBLE, volume DOUBLE,
                                    shares DOUBLE, pd DATE, bad BOOLEAN, ret DOUBLE, backup BOOLEAN)""")
    for part in range(CHUNKS):
        con.execute(f"""CREATE OR REPLACE TEMP TABLE r AS
            SELECT sid, datadate AS d, prccd AS close, prchd AS high, prcld AS low, cshtrd AS volume, cshoc AS shares,
                   ajexdi, trfd,
                   CASE WHEN {_DIV} > 0 THEN {_DIV} ELSE coalesce(amount, 0) END AS dv, run_id, source_as_of AS ad,
                   to_timestamp(fetched_at)::DATE AS fd, lag(datadate) OVER w AS pd, lag(prccd) OVER w AS pp,
                   lag(ajexdi) OVER w AS pa, lag(trfd) OVER w AS pt, lag(run_id) OVER w AS pr,
                   lag(source_as_of) OVER w AS pad, lag(to_timestamp(fetched_at)::DATE) OVER w AS pfd
            FROM {_scan(src['secd'])} JOIN ids USING (gvkey, iid) LEFT JOIN dv USING (sid, datadate)
            WHERE sid % {CHUNKS} = {part} AND prccd > 0 AND ajexdi > 0 AND coalesce(upper(curcdd), 'USD') = 'USD'
            WINDOW w AS (PARTITION BY sid ORDER BY datadate)""")
        con.execute(f"INSERT INTO px SELECT *, false FROM ({_RETURNS})")
    con.execute("DROP TABLE r")


def _stage_crsp(con, src) -> None:
    """``crsp``: CRSP's priced days up to the delisting day (the row after it holds the delisting return, which is the
    ending's), one PERMNO and one company a day: where CUSIPs tie several, the pair whose two closes agree best, then the
    company whose own closes are nearest in time. Its rows go into ``px`` before a company's first own close and after its
    last. Where the two sources meet, the return is CRSP's; where they do not touch, that of the two closes if they are at
    most :data:`NEAR_DAYS` apart, else the day is ``bad``, as is a CRSP day whose return CRSP does not know."""
    con.execute("CREATE TABLE span AS SELECT sid, min(d) AS a, max(d) AS b FROM px GROUP BY sid")
    con.execute("""CREATE TABLE crsp (sid INTEGER, d DATE, permno TEXT, mine BOOLEAN, close DOUBLE, high DOUBLE, low DOUBLE,
                                      volume DOUBLE, shares DOUBLE, ret DOUBLE)""")
    for file in src["dsf"]:                                   # a year at a time, so that ``px`` is cut as well
        year = int(file.parent.name.split("=")[1])
        con.execute(f"""INSERT INTO crsp
            WITH c AS (SELECT l.sid, f.dlycaldt AS d, f.permno, x.sid IS NOT NULL AS mine, abs(dlyprc) AS close, dlyhigh, dlylow, dlyvol,
                              shrout * 1000 AS shares, dlyret, coalesce(round(abs(ln(abs(dlyprc) / x.close)), 3), 99) AS off,
                              CASE WHEN f.dlycaldt < a THEN a - f.dlycaldt WHEN f.dlycaldt > b THEN f.dlycaldt - b WHEN a IS NULL THEN 99999 ELSE 0 END AS far
                       FROM {_scan([file])} f JOIN link l USING (permno) LEFT JOIN span USING (sid)
                       LEFT JOIN (SELECT sid, d, close FROM px WHERE year(d) = {year}) x ON x.sid = l.sid AND x.d = f.dlycaldt
                       LEFT JOIN (SELECT permno, max(delistingdt) AS gone FROM delist GROUP BY 1) g USING (permno)
                       WHERE dlyprc <> 0 AND f.dlycaldt <= coalesce(gone, f.dlycaldt)),
                 one AS (SELECT * FROM c QUALIFY row_number() OVER (PARTITION BY permno, d ORDER BY off, far, sid) = 1)
            SELECT * EXCLUDE (off, far) FROM one QUALIFY row_number() OVER (PARTITION BY sid, d ORDER BY off, permno) = 1""")
    con.execute(f"""CREATE TABLE seam AS SELECT p.sid, p.d, CASE WHEN c.d = p.d THEN coalesce(c.ret, 0) WHEN p.d - before.d <= {NEAR_DAYS} THEN p.close / before.close - 1 ELSE 0 END AS ret,
               CASE WHEN c.d = p.d THEN c.ret IS NULL ELSE p.d - before.d > {NEAR_DAYS} END AS bad
        FROM px p JOIN span ON span.sid = p.sid AND span.a = p.d LEFT JOIN crsp c ON c.sid = p.sid AND c.d = p.d
        JOIN (SELECT sid, max(d) AS d, arg_max(close, d) AS close FROM crsp JOIN span USING (sid) WHERE d < a GROUP BY 1) before ON before.sid = p.sid""")
    con.execute("UPDATE px SET ret = seam.ret, bad = seam.bad FROM seam WHERE px.sid = seam.sid AND px.d = seam.d")
    con.execute("""INSERT INTO px SELECT sid, d, close, high, low, volume, shares, NULL,
               ret IS NULL AND (coalesce(d > b, false) OR row_number() OVER (PARTITION BY sid ORDER BY d) > 1), coalesce(ret, 0), true
        FROM crsp LEFT JOIN span USING (sid) WHERE NOT mine AND (a IS NULL OR d < a OR d > b)""")


def _stage_steps(con) -> None:
    """``steps``: the days a close moves by :data:`STEP` times or more, with ``move``, what the main index takes for them,
    and ``raw``, what the other one does; ``kind`` says why. The only place where a later row is read, at most
    :data:`STEP_ROWS` of them: a holder knew on the day whether a jump was a split or a wrong print, Compustat's share
    count and its next close say it a few days behind. CRSP's returns already know the splits, so its own rows are taken as they are."""
    big = f"(ret >= {STEP} - 1 OR ret <= 1 / {STEP} - 1)"
    con.execute(f"""CREATE TABLE steps AS
        WITH n AS (SELECT sid, d, ret, shares, backup, row_number() OVER (PARTITION BY sid ORDER BY d) AS i FROM px
                   WHERE sid IN (SELECT sid FROM px WHERE {big} AND NOT backup)),
             s AS (SELECT * EXCLUDE (backup) FROM n WHERE {big} AND NOT backup),
             pair AS (SELECT s.sid, s.d, s.ret, a.shares / b.shares AS ratio FROM s
                      JOIN n a ON a.sid = s.sid AND a.i BETWEEN s.i AND s.i + {STEP_ROWS} AND a.shares > 0
                      JOIN n b ON b.sid = s.sid AND b.i BETWEEN s.i - {STEP_ROWS} AND s.i - 1 AND b.shares > 0),
             mirrored AS (SELECT sid, d, arg_min(ratio, abs((1 + ret) * ratio - 1)) AS ratio FROM pair
                       WHERE abs((1 + ret) * ratio - 1) <= {MIRROR} GROUP BY ALL),
             odd AS (SELECT s.*, lead(s.i) OVER w - s.i AS rows_to, (1 + s.ret) * (1 + lead(s.ret) OVER w) - 1 AS after_two
                     FROM s LEFT JOIN mirrored m USING (sid, d) WHERE m.ratio IS NULL WINDOW w AS (PARTITION BY s.sid ORDER BY s.i)),
             opens AS (SELECT *, coalesce(rows_to <= {STEP_ROWS} AND abs(after_two) <= {MIRROR}, false) AS undone FROM odd),
             prints AS (SELECT *, lag(undone) OVER w AS undoes, lag(after_two) OVER w AS rest FROM opens
                        WINDOW w AS (PARTITION BY sid ORDER BY i))
        SELECT sid, d, ret, CASE WHEN ratio IS NOT NULL THEN (1 + s.ret) * ratio - 1 WHEN p.undoes THEN p.rest WHEN p.undone THEN 0.0
                                 WHEN s.ret > 0 THEN 0.0 ELSE s.ret END AS move,
               CASE WHEN ratio IS NOT NULL THEN (1 + s.ret) * ratio - 1 ELSE s.ret END AS raw,
               CASE WHEN ratio IS NOT NULL THEN 'split' WHEN p.undoes OR p.undone THEN 'wrong print' WHEN s.ret > 0 THEN 'rise' ELSE 'fall' END AS kind
        FROM s LEFT JOIN mirrored USING (sid, d) LEFT JOIN (SELECT sid, d, undone, undoes, rest FROM prints) p USING (sid, d)""")


def _stage_calendar(con, min_names: int) -> None:
    con.execute(f"""CREATE TABLE sessions AS SELECT (row_number() OVER (ORDER BY d) - 1)::INTEGER AS pos, d
        FROM (SELECT d FROM px GROUP BY d HAVING count(*) >= {min_names})""")


def _stage_rows(con) -> None:
    """``panel``: every row that falls on a session, with the inputs of the conditions. A window counts the company's own
    rows, today's included, and a company with too few has NULL."""
    avg = ", ".join(f"CASE WHEN n >= {k} THEN idx / avg(idx) OVER ({_OWN} ROWS {k - 1} PRECEDING) - 1 END AS over{k}" for k in AVERAGES)
    back = ", ".join(f"idx / lag(idx, {k}) OVER ({_OWN}) - 1 AS r{k}" for k in RETURNS)
    con.execute("""CREATE TABLE panel (pos INTEGER, sid INTEGER, listed BOOLEAN, on_exchange BOOLEAN, traded BOOLEAN, close DOUBLE, cap DOUBLE,
        adv20 DOUBLE, idx DOUBLE, idx_raw DOUBLE, bad INTEGER, r1 DOUBLE, """ + ", ".join(f"over{k} DOUBLE" for k in AVERAGES)
                + ", " + ", ".join(f"r{k} DOUBLE" for k in RETURNS) + ", high252 DOUBLE, volx DOUBLE)")
    codes = lambda some: f"coalesce(e.exchg IN ({', '.join(map(str, some))}) AND f.d <= e.effthru, false)"  # noqa: E731
    on = f"CASE WHEN k.sid IS NULL THEN {codes(EXCHANGES)} ELSE w.sid IS NOT NULL AND NOT {codes(OTHERS)} END"
    for part in range(CHUNKS):
        con.execute(f"""INSERT INTO panel
            WITH clean AS (SELECT px.*, coalesce(s.move, px.ret) AS move, coalesce(s.raw, px.ret) AS move_raw
                           FROM px LEFT JOIN steps s USING (sid, d) WHERE sid % {CHUNKS} = {part}),
                 i AS (SELECT *, exp(sum(ln(1 + move)) OVER o) AS idx, exp(sum(ln(1 + move_raw)) OVER o) AS idx_raw,
                              sum(bad::INTEGER) OVER o AS bads, row_number() OVER o AS n, close * coalesce(volume, 0) AS usd_volume
                       FROM clean WINDOW o AS (PARTITION BY sid ORDER BY d ROWS UNBOUNDED PRECEDING)),
                 f AS (SELECT *, {avg}, {back},
                              CASE WHEN n >= 252 THEN idx / max(idx) OVER ({_OWN} ROWS 251 PRECEDING) - 1 END AS high252,
                              avg(usd_volume) OVER ({_OWN} ROWS 19 PRECEDING) AS adv20,
                              CASE WHEN n > 20 THEN usd_volume / nullif(avg(usd_volume) OVER ({_OWN} ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING), 0) END AS volx
                       FROM i)
            SELECT c.pos, f.sid,
                   {on}, {on},
                   coalesce(volume > 0, false), close, close * coalesce(f.shares, w.shares), adv20, idx, idx_raw, bads, move,
                   {', '.join(f'over{k}' for k in AVERAGES)}, {', '.join(f'r{k}' for k in RETURNS)}, high252, volx
            FROM f JOIN sessions c ON c.d = f.d LEFT JOIN (SELECT DISTINCT sid FROM link) k ON k.sid = f.sid
            LEFT JOIN (SELECT sid, d, shares FROM crsp WHERE sid % {CHUNKS} = {part}) w ON w.sid = f.sid AND w.d = f.d ASOF LEFT JOIN ex e ON e.sid = f.sid AND f.d >= e.efffrom""")
    # of two share classes on the list the one that trades more, known on the day
    con.execute("""UPDATE panel SET listed = false FROM (
            SELECT pos, sid FROM panel JOIN ids USING (sid) WHERE listed
            QUALIFY row_number() OVER (PARTITION BY pos, gvkey ORDER BY adv20 DESC, sid) > 1) x
        WHERE panel.pos = x.pos AND panel.sid = x.sid""")


def _stage_delist(con, src) -> None:
    have = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {_scan(src['delist'])}").fetchall()}
    code = lambda c: c if c in have else f"CAST(NULL AS TEXT) AS {c}"  # noqa: E731
    con.execute(f"""CREATE TABLE delist AS SELECT permno, delistingdt, delret, {code('delactiontype')}, {code('delreasontype')}
                    FROM {_scan(src['delist'])} WHERE delistingdt <= DATE '{LAST_YEAR}-12-30'""")


def _stage_endings(con) -> None:
    """``endings``: companies whose closes stop for good more than 10 sessions before the end of the file, with CRSP's
    return and reason where a delisting row stands on the last close or soon after. A row from the day before the last close is none: that close
    already holds a part of CRSP's delisting return. The link is the 8-character CUSIP, any the security carried against any the PERMNO carried; the
    nearest row in time decides, not the newest."""
    con.execute(f"""CREATE TABLE endings AS
        WITH stop AS (SELECT sid, max(pos) AS pos, arg_max(on_exchange, pos) AS on_exchange FROM panel GROUP BY sid),
             ended AS (SELECT stop.*, s.d FROM stop JOIN sessions s USING (pos)
                       WHERE pos < (SELECT max(pos) FROM sessions) - 10),
             row_near AS (SELECT e.sid, x.delret, x.delactiontype, x.delreasontype FROM ended e JOIN link USING (sid) JOIN delist x USING (permno)
                      WHERE date_diff('day', e.d, x.delistingdt) BETWEEN 0 AND {NEAR_DAYS}
                      QUALIFY row_number() OVER (PARTITION BY e.sid ORDER BY abs(date_diff('day', e.d, x.delistingdt)), x.permno) = 1),
             goes_on AS (SELECT DISTINCT e.sid FROM ended e JOIN link USING (sid) JOIN crsp c USING (permno)
                      WHERE c.sid <> e.sid AND date_diff('day', e.d, c.d) BETWEEN 1 AND {NEAR_DAYS})
        SELECT e.sid, e.pos, e.on_exchange, k.delret, CASE WHEN k.sid IS NULL AND g.sid IS NOT NULL THEN '{GOES_ON}' ELSE k.delactiontype END AS delactiontype,
               k.delreasontype, k.sid IS NOT NULL AS linked
        FROM ended e LEFT JOIN row_near k USING (sid) LEFT JOIN goes_on g USING (sid)""")


def stage(con, src, min_names: int = MIN_NAMES) -> None:
    """Every table of the panel, in ``con``."""
    _stage_names(con, src)
    _stage_prices(con, src)
    _stage_delist(con, src)
    _stage_crsp(con, src)
    _stage_steps(con)
    _stage_calendar(con, min_names)
    _stage_rows(con)
    _stage_endings(con)


def connect(tmp: Path, name: str) -> duckdb.DuckDBPyConnection:
    tmp.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(tmp / name))
    con.execute(f"SET memory_limit = '3GB'; SET threads = 3; SET temp_directory = '{tmp}'; SET preserve_insertion_order = false")
    return con


def _digest(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(con, src, out: Path) -> dict:
    """The panel's files under ``out`` and its ``panel.json``, which is written last: a folder without it is no panel."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "panel.json").unlink(missing_ok=True)
    floats = "* EXCLUDE (on_exchange) REPLACE (" + ", ".join(f"{c}::FLOAT AS {c}" for c in ("close", "adv20", "r1", "high252", "volx",
                                       *(f"over{k}" for k in AVERAGES), *(f"r{k}" for k in RETURNS))) + ")"
    for year in range(FIRST_RULE_YEAR, LAST_YEAR + 1):
        con.execute(f"""COPY (SELECT {floats} FROM panel WHERE pos IN (SELECT pos FROM sessions WHERE year(d) = {year})
                              ORDER BY pos, sid) TO '{out / f"year={year}.parquet"}' (FORMAT parquet, COMPRESSION zstd)""")
    for table in ("ids", "sessions", "endings"):
        con.execute(f"COPY (SELECT * FROM {table} ORDER BY ALL) TO '{out / f'{table}.parquet'}' (FORMAT parquet, COMPRESSION zstd)")
    first, last, rows = con.execute("SELECT min(d), max(d), (SELECT count(*) FROM panel) FROM sessions").fetchone()
    if last.year > LAST_YEAR:
        raise PanelError(f"a session of {last} reached the panel")
    facts = {"version": VERSION, "first": str(first), "last": str(last), "rows": rows,
             "files": {str(p): [p.stat().st_size, _digest(p)] for ps in src.values() for p in ps}}
    facts["panel"] = hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[:12]
    facts["built_at"] = time.time()
    (out / "panel.json").write_text(json.dumps(facts, indent=1), encoding="utf-8")
    return facts


# ---- the data gate: counts only --------------------------------------------------------------------------------

_HALF = f"CASE WHEN {{}} < {HALF_YEAR} THEN '{FIRST_RULE_YEAR}-{HALF_YEAR - 1}' ELSE '{HALF_YEAR}-{LAST_YEAR}' END"

#: Corwin and Schultz (2012): the spread as a share of the price, from the highs and lows of two days in a row, the
#: second day moved by the night's gap; a negative estimate counts as 0. Means over a company's month, then per group.
_SPREAD = f"""
    WITH l AS (SELECT p.sid, s.d, x.high, x.low, x.close, p.cap, lag(x.high) OVER w AS h1, lag(x.low) OVER w AS l1,
                      lag(x.close) OVER w AS c1, lag(p.pos) OVER w = p.pos - 1 AND abs(p.r1) < 0.5 AS next
               FROM panel p JOIN sessions s USING (pos) JOIN px x ON x.sid = p.sid AND x.d = s.d
               WHERE p.listed AND x.volume > 0 AND x.high > x.low AND x.low > 0 WINDOW w AS (PARTITION BY p.sid ORDER BY p.pos)),
         a AS (SELECT *, CASE WHEN low > c1 THEN low - c1 WHEN high < c1 THEN high - c1 ELSE 0 END AS night FROM l WHERE next),
         b AS (SELECT sid, d, cap, power(ln(h1 / l1), 2) + power(ln((high - night) / (low - night)), 2) AS beta,
                      power(ln(greatest(h1, high - night) / least(l1, low - night)), 2) AS gamma FROM a WHERE low - night > 0),
         c AS (SELECT *, (sqrt(2 * beta) - sqrt(beta)) / (3 - 2 * sqrt(2)) - sqrt(gamma / (3 - 2 * sqrt(2))) AS alpha FROM b),
         m AS (SELECT sid, date_trunc('month', d) AS month, avg(cap) AS cap,
                      avg(greatest(0, 2 * (exp(alpha) - 1) / (1 + exp(alpha)))) AS spread FROM c GROUP BY ALL HAVING count(*) >= 12)
    SELECT {_HALF.format('year(month)')} AS half, CASE WHEN cap < 50e6 THEN '1 under 50M' WHEN cap < 300e6 THEN '2 50-300M'
           WHEN cap < 2e9 THEN '3 300M-2B' WHEN cap >= 2e9 THEN '4 over 2B' ELSE '5 no size' END AS size, count(*) AS company_months,
           round(100 * avg(spread), 2) AS mean_pct, round(100 * median(spread), 2) AS median_pct
    FROM m GROUP BY ALL ORDER BY 1, 2"""


def gate(con) -> dict:
    """The two bars of the plan. ``found``: of CRSP's delistings with their action, of any share type, the share whose
    company has a close near that day or later, in Compustat's files or, from CRSP, in this one (so where CRSP fills, the bar
    tests the link and no longer the source; :data:`COUNTS` prints Compustat's part alone), dropped (``GDR``) against merged (``MER``). ``unknown``: of the companies that left the
    exchanges, the share with neither a later close elsewhere nor a CRSP return or reason."""
    found = {(h, a): (n, pct) for h, a, n, pct in con.execute(f"""
        WITH x AS (SELECT DISTINCT permno, delistingdt, delactiontype AS a FROM delist
                   WHERE delactiontype IN ('GDR', 'MER') AND year(delistingdt) >= {FIRST_RULE_YEAR}),
             hit AS (SELECT DISTINCT x.permno, x.delistingdt FROM x JOIN permno_cusip USING (permno) JOIN cusips USING (c8) JOIN lives USING (gvkey, iid)
                     WHERE lives.last >= x.delistingdt - {NEAR_DAYS}
                     UNION SELECT DISTINCT x.permno, x.delistingdt FROM x JOIN link USING (permno) JOIN (SELECT sid, max(d) AS last FROM px GROUP BY 1) o USING (sid)
                     WHERE o.last >= x.delistingdt - {NEAR_DAYS})
        SELECT {_HALF.format('year(delistingdt)')}, a, count(*), 100 * avg((hit.permno IS NOT NULL)::INTEGER)
        FROM x LEFT JOIN hit USING (permno, delistingdt) GROUP BY ALL""").fetchall()}
    unknown = {h: (n, pct) for h, n, pct in con.execute(f"""
        SELECT {_HALF.format('year(d)')}, count(*),
               100 * avg((e.sid IS NOT NULL AND e.on_exchange AND delret IS NULL AND delactiontype IS NULL)::INTEGER)
        FROM (SELECT sid, max(pos) AS pos FROM panel WHERE on_exchange GROUP BY sid) l JOIN sessions s ON s.pos = l.pos
        LEFT JOIN endings e ON e.sid = l.sid WHERE l.pos < (SELECT max(pos) FROM sessions) - 10 GROUP BY ALL""").fetchall()}
    halves = (f"{FIRST_RULE_YEAR}-{HALF_YEAR - 1}", f"{HALF_YEAR}-{LAST_YEAR}")
    ok_found = all((h, a) in found for h in halves for a in ("GDR", "MER")) and all(
        found[h, "GDR"][1] >= found[h, "MER"][1] - 5 for h in halves)
    return {"found": found, "unknown": unknown, "found_ok": ok_found,
            "unknown_ok": all(h in unknown and unknown[h][1] <= 5 for h in halves)}


#: What else the plan asks to be counted. Each a title and a query over the staged tables.
COUNTS = (
    ("the list: companies a session, distinct companies, sessions", """
        SELECT year(d) AS y, count(DISTINCT pos) AS sessions, round(count(*) FILTER (WHERE listed) / count(DISTINCT pos)) AS on_list,
               count(DISTINCT sid) FILTER (WHERE listed) AS companies, round(100.0 * avg((NOT traded)::INTEGER) FILTER (WHERE listed), 2) AS no_volume_pct,
               round(100.0 * avg((cap IS NULL)::INTEGER) FILTER (WHERE listed), 2) AS no_size_pct
        FROM panel JOIN sessions USING (pos) GROUP BY 1 ORDER BY 1"""),
    ("CRSP's common shares of a day against the list, companies a session", f"""
        SELECT y, round(crsp / n) AS crsp, round(on_exchange / n) AS on_exchange_here, round(no_permno / n, 1) AS of_them_no_permno, round(filled / n) AS with_crsps_price
        FROM (SELECT year(s.d) AS y, count(DISTINCT p.pos) AS n, count(*) FILTER (WHERE p.on_exchange) AS on_exchange,
                     count(*) FILTER (WHERE p.on_exchange AND w.sid IS NULL) AS no_permno, count(*) FILTER (WHERE p.on_exchange AND NOT w.mine) AS filled
              FROM panel p JOIN sessions s USING (pos) LEFT JOIN crsp w ON w.sid = p.sid AND w.d = s.d GROUP BY 1)
        JOIN (SELECT year(d) AS y, count(*) AS crsp FROM crsp JOIN sessions USING (d) GROUP BY 1) USING (y) WHERE y >= {FIRST_RULE_YEAR} ORDER BY 1"""),
    ("linked companies kept off the list because CRSP has no price that day, though a dated period holds it, companies a session", f"""
        SELECT year(s.d) AS y, round(count(*) / count(DISTINCT s.pos), 1) AS n, count(DISTINCT p.sid) AS companies, count(DISTINCT p.sid) FILTER (WHERE s.d > l.last) AS after_crsps_last_day
        FROM panel p JOIN sessions s USING (pos) JOIN (SELECT sid, max(d) AS last FROM crsp GROUP BY 1) l USING (sid) LEFT JOIN crsp w ON w.sid = p.sid AND w.d = s.d
        ASOF LEFT JOIN ex e ON e.sid = p.sid AND s.d >= e.efffrom
        WHERE NOT p.on_exchange AND w.sid IS NULL AND e.exchg IN ({', '.join(map(str, EXCHANGES))}) AND s.d <= e.effthru AND year(s.d) >= {FIRST_RULE_YEAR} GROUP BY 1 ORDER BY 1"""),
    ("day returns of the two sources on the list, by the number of PERMNOs a company has", f"""
        SELECT year(x.d) AS y, k.n > 1 AS several, count(*) AS days, round(100 * avg((abs(x.ret - w.ret) <= 0.0005)::INTEGER), 2) AS within_5bp,
               round(100 * avg((abs(x.ret - w.ret) <= 0.01)::INTEGER), 2) AS within_1pct, count(*) FILTER (WHERE abs(x.ret - w.ret) > 0.2) AS over_20pct,
               count(*) FILTER (WHERE abs(x.ret - w.ret) > 0.2 AND x.close < 1) AS of_them_under_1_dollar, count(*) FILTER (WHERE abs(x.close / w.close - 1) > 0.01) AS closes_1pct_apart
        FROM px x JOIN crsp w ON w.sid = x.sid AND w.d = x.d JOIN (SELECT sid, count(*) AS n FROM link GROUP BY 1) k ON k.sid = x.sid
        WHERE w.mine AND x.pd IS NOT NULL AND w.ret IS NOT NULL AND year(x.d) >= {FIRST_RULE_YEAR} GROUP BY ALL ORDER BY 2, 1"""),
    ("where CRSP's rows meet Compustat's first close", "SELECT ret <> 0 AS moved, bad, count(*) AS n FROM seam GROUP BY ALL ORDER BY 1, 2"),
    ("CRSP's delistings by what Compustat calls the share, and the share with a Compustat close near the day, %", f"""
        SELECT {_HALF.format('year(delistingdt)')} AS half, delactiontype, count(*) AS n, count(l.permno) AS on_our_side, count(c.permno) - count(l.permno) AS another_type_or_older,
               count(*) - count(c.permno) AS not_in_compustat,
               round(100.0 * count(*) FILTER (WHERE o.last >= delistingdt - {NEAR_DAYS}) / count(*), 1) AS near_the_day FROM delist
        LEFT JOIN (SELECT permno, max(lives.last) AS last FROM permno_cusip JOIN cusips USING (c8) JOIN lives USING (gvkey, iid) GROUP BY 1) o USING (permno) LEFT JOIN (SELECT DISTINCT permno FROM link) l USING (permno)
        LEFT JOIN (SELECT DISTINCT permno FROM permno_cusip JOIN cusips USING (c8)) c USING (permno)
        WHERE year(delistingdt) >= {FIRST_RULE_YEAR} AND delactiontype IN ('GDR', 'MER') GROUP BY ALL ORDER BY 1, 2"""),
    ("closes that stop: on the exchange or later on OTC, CRSP row near, return held", f"""
        SELECT {_HALF.format('year(d)')} AS half, on_exchange, count(*) AS n, count(*) FILTER (WHERE linked) AS crsp_row,
               count(delret) AS with_return, count(*) FILTER (WHERE delactiontype = 'MER') AS merged, count(*) FILTER (WHERE delactiontype = 'GDR') AS dropped,
               count(*) FILTER (WHERE delactiontype = '{GOES_ON}') AS goes_on, count(*) FILTER (WHERE delactiontype = 'GDR' AND delret IS NULL) AS dropped_without_return,
               count(*) FILTER (WHERE delactiontype = 'GDR' AND delret IS NULL AND sid NOT IN (SELECT sid FROM span)) AS of_them_crsp_only
        FROM endings JOIN sessions USING (pos) WHERE year(d) >= {FIRST_RULE_YEAR} GROUP BY ALL ORDER BY 1, 2"""),
    ("steps of 3 times or more on the list, by what they are taken for", f"""
        SELECT {_HALF.format('year(t.d)')} AS half, t.kind, t.ret > 0 AS up, count(*) AS n
        FROM steps t JOIN sessions s USING (d) JOIN panel p ON p.pos = s.pos AND p.sid = t.sid WHERE p.listed GROUP BY ALL ORDER BY 1, 2, 3"""),
    ("turns between two year files that no split explains", "SELECT year(d) AS y, count(*) AS turns, count(*) FILTER (WHERE bad) AS unexplained FROM px WHERE year(pd) < year(d) GROUP BY 1 ORDER BY 1"),
    ("rows on the list with a high and a low, %", f"""
        SELECT {_HALF.format('year(s.d)')} AS half, round(100.0 * avg((x.high > 0 AND x.low > 0)::INTEGER), 2) AS both_pct,
               round(100.0 * avg((x.high > x.low)::INTEGER), 2) AS a_range_pct
        FROM panel p JOIN sessions s USING (pos) JOIN px x ON x.sid = p.sid AND x.d = s.d WHERE p.listed GROUP BY 1 ORDER BY 1"""),
    ("spread estimate from highs and lows, by company value", _SPREAD),
    # The unit is seen from the whole list, not from one company: with share counts read in thousands or millions of
    # millions the middle company would be worth thousands of dollars or trillions.
    ("share-count unit: the middle company of the list, 31 Dec 2012, is worth between 100 million and 2 billion dollars", """
        SELECT median(p.cap) BETWEEN 1e8 AND 2e9 AS unit_ok FROM panel p JOIN sessions s USING (pos)
        WHERE p.listed AND s.d = DATE '2012-12-31'"""),
)


def counts(con, show=print) -> dict:
    for title, sql in COUNTS:
        cur = con.execute(sql)
        show(f"\n## {title}\n   {[c[0] for c in cur.description]}")
        for row in cur.fetchall():
            show("  ", row)
    bars = gate(con)
    show("\n## GATE")
    for (half, action), (n, pct) in sorted(bars["found"].items()):
        show(f"   {half} {action}: {n} delistings, {pct:.1f} % with a close near the day in Compustat's files or this one")
    for half, (n, pct) in sorted(bars["unknown"].items()):
        show(f"   {half}: {n} companies left the exchanges, {pct:.1f} % with no known ending")
    show(f"   dropped against merged (at most 5 points under): {'OK' if bars['found_ok'] else 'MISS'}")
    show(f"   endings unknown (at most 5 %): {'OK' if bars['unknown_ok'] else 'MISS'}")
    return bars


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="module_backtest.panel")
    ap.add_argument("what", choices=("build", "counts"))
    ap.add_argument("--prices", type=Path)
    ap.add_argument("--spine", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--tmp", type=Path, required=True)
    a = ap.parse_args(argv)
    work = a.tmp / "panel-work.duckdb"
    if a.what == "build":
        if not (a.prices and a.spine):
            ap.error("build needs --prices and --spine")
        if work.exists():
            ap.error(f"{work} is there from an earlier build; move it away first")
        src, began = sources(a.prices, a.spine), time.time()
        con = connect(a.tmp, work.name)
        stage(con, src)
        facts = write(con, src, a.out)
        size = sum(p.stat().st_size for p in a.out.glob("*.parquet"))
        print(f"panel {facts['panel']}: {facts['first']} to {facts['last']}, {facts['rows']} rows, {size / 1e6:.0f} MB, "
              f"{(time.time() - began) / 60:.1f} minutes")
        return 0
    if not work.exists():
        ap.error(f"no {work}: run build first, with the same --tmp")
    bars = counts(connect(a.tmp, work.name))
    return 0 if bars["found_ok"] and bars["unknown_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
