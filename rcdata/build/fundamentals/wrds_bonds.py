"""``wrds/bonds``: the daily prices and yields of our companies' bonds, from TRACE through WRDS (#3456, avo 31 Dec 2026).

**The prices** are FINRA's own end-of-day summary, ``trace_standard.trade_summary`` (by WRDS's catalog 31.4 m rows from
6 February 2012) and ``trade_summary_btds144a`` (5.1 m from 30 June 2014, the bonds sold under Rule 144A): one row a bond
and day with the high, low and closing price and yield. Not the trades themselves (328 m and 469 m rows), which would
need our own handling of cancelled and corrected ones. So **there is no volume**, and the source runs one to two months
behind: a history, never a live quote. Corporate bonds only (``CORP``); equity-linked notes are left out.

**What is asked.** One query a table and year, and three small tables whole: the bonds' terms
(``trace_standard.camasterfile``), WRDS's link of a bond to a share (``wrdsapps_link_crsp_bond.bondcrsp_link``, to 31
December 2025) and the CUSIPs of each share (``crsp_a_stock.stocknames_v2``). A year is asked again, a month after the
last time, up to and including the first time that is ``SETTLE_DAYS`` after its end; then its partition stands. The
first pull is by hand, ``python -m revenuechaser.rcdata.build backfill wrds/bonds``: it types each year as it comes,
so a pull that stopped goes on from the first missing year. The monthly run asks the open years and the three small
tables, never the past.

**A bond's company** (:func:`name_bonds`; ``name_source`` on the row). In this order, and none is a guess:

1. ``wrds_link``: the bond's newest link is to a share still listed at the link table's end, whose CUSIPs are one
   company's in the spine. A bond whose newest link is to a share that left the market gets no company here: whoever
   bought the issuer is not guessed. Two shares of two companies that tie for the newest link name nobody.
2. ``issuer_number``: the bond's first six CUSIP characters are those of one company's shares. Asked of every bond rule
   1 left, one with a link to a gone share too: the number is the issuer's own.
3. ``issuer_link``: the bond has no link at all (it came after the table's end) and rule 1 named every linked bond of the
   same issuer number, all of them one company's.

shortcut: a bond carries the company of today on all its days. Upgrade when a reader needs the owner as of a past day.

**Rows as served.** A row without a closing price is left out. A yield of 0 is no yield (the source writes 0 where it has
none; read from two sample rows, a guess), and a yield whose direction is ``-`` is below zero.

Raw: ``raw/wrds/bonds/<as-of>/<table>[-<year>].jsonl.gz`` with a ``.meta.json`` sidecar. Parquet:
``parquet/wrds/bonds/year=<year>/<table>.parquet`` keeps every day; ``snapshot=<as-of>/<table>.parquet`` the small tables.
Served (``tables.py``): ``bond``, and ``bond_day`` for the newest ``SERVED_SESSIONS`` trading days. A build on the live copy
writes only the days of bonds that got another company or ticker, or all of them after a new pull.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from ... import serving
from .. import base
from .. import dirty as dirty_set
from ..spine import wrds as wrds_session
from . import KIND, common
from .wrds_fund import PROVENANCE, SNAPSHOT_DAYS

NAME = "wrds/bonds"
PRODUCT = "CORP"
#: How long after its end a year is still asked again: the source ran two months behind on 20 November 2026.
SETTLE_DAYS = 120
#: Two years of trading days: what a board draws. A backtest reads the Parquet.
SERVED_SESSIONS = 504
#: The calendar years the served window is read from. Four, because three can hold fewer sessions than the window in the
#: first days of a year (250 + 251 + 1), and a window shorter than the live one is refused (``serving``).
WINDOW_YEARS = 4
#: A new answer for a year or a small table with fewer rows than this share of the ones held is a cut answer: the old one
#: stays.
MIN_ROWS_KEPT = 0.95

DAY = [("trans_dt", "DATE"), ("cusip_id", "TEXT"), ("wis_fl", "TEXT"), ("action", "TEXT"),
       ("high_pr", "DOUBLE"), ("low_pr", "DOUBLE"), ("close_pr", "DOUBLE"),
       ("high_yld", "DOUBLE"), ("high_yld_sign_cd", "TEXT"), ("low_yld", "DOUBLE"), ("low_yld_sign_cd", "TEXT"),
       ("close_yld", "DOUBLE"), ("close_yld_sign_cd", "TEXT")]
#: The yearly tables, in the order that wins where both hold a bond's day -> the first year of each.
YEARLY = {"trade_summary": 2012, "trade_summary_btds144a": 2014}
YEARLY_LIBRARY = "trace_standard"

TERMS, LINK, SHARES = "camasterfile", "bondcrsp_link", "stocknames_v2"
#: The small tables -> library, columns, filter, the key a snapshot keeps one row of, and which row that is.
SNAPSHOTS: dict[str, dict] = {
    TERMS: {"library": "trace_standard",
            "schema": [("cusip_id", "TEXT"), ("company_symbol", "TEXT"), ("issuer_nm", "TEXT"), ("scrty_ds", "TEXT"),
                       ("debt_type_cd", "TEXT"), ("cpn_rt", "DOUBLE"), ("cpn_type_cd", "TEXT"), ("mtrty_dt", "DATE"),
                       ("ind_144a", "TEXT"), ("cnvrb_fl", "TEXT"), ("grade", "TEXT"), ("stdt", "DATE"),
                       ("enddt", "DATE")],
            "where": f"sub_prdct_type = '{PRODUCT}' AND cusip_id IS NOT NULL",
            # A bond has a row per span of its terms: the newest is the one that stands.
            "key": ["cusip_id"], "newest": "enddt DESC NULLS FIRST, stdt DESC NULLS LAST"},
    LINK: {"library": "wrdsapps_link_crsp_bond",
           "schema": [("cusip", "TEXT"), ("permno", "INTEGER"), ("trace_startdt", "DATE"), ("trace_enddt", "DATE"),
                      ("crsp_startdt", "DATE"), ("crsp_enddt", "DATE"), ("link_startdt", "DATE"),
                      ("link_enddt", "DATE")],
           "where": None, "key": ["cusip", "permno", "link_startdt"], "newest": "link_enddt DESC NULLS FIRST"},
    SHARES: {"library": "crsp_a_stock",
             "schema": [("permno", "INTEGER"), ("namedt", "DATE"), ("nameenddt", "DATE"), ("cusip", "TEXT"),
                        ("hdrcusip", "TEXT")],
             "where": None, "key": ["permno", "namedt"], "newest": "nameenddt DESC NULLS LAST"},
}
STAGING = {TERMS: "stg_wrds_bond_terms", LINK: "stg_wrds_bond_link", SHARES: "stg_wrds_bond_shares"}

BOND = [("cusip", "TEXT NOT NULL"), ("cik", "TEXT NOT NULL"), ("ticker", "TEXT NOT NULL"), ("issuer", "TEXT"),
        ("description", "TEXT"), ("coupon", "DOUBLE"), ("coupon_type", "TEXT"), ("maturity", "DATE"),
        ("debt_type", "TEXT"), ("convertible", "BOOLEAN"), ("rule_144a", "BOOLEAN"), ("grade", "TEXT"),
        ("last_listed", "DATE"), ("name_source", "TEXT NOT NULL"), ("source", "TEXT NOT NULL"),
        ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
BOND_DAY = [("trade_date", "DATE NOT NULL"), ("cusip", "TEXT NOT NULL"), ("cik", "TEXT NOT NULL"),
            ("ticker", "TEXT NOT NULL"), ("price_high", "DOUBLE"), ("price_low", "DOUBLE"),
            ("price_close", "DOUBLE NOT NULL"), ("yield_high", "DOUBLE"), ("yield_low", "DOUBLE"),
            ("yield_close", "DOUBLE"), ("source", "TEXT NOT NULL"), ("source_as_of", "DATE"),
            ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
NAMED = "_bond_named"
#: The date TRACE writes for a bond that never matures.
PERPETUAL = date(9999, 12, 31)


# ── Files ─────────────────────────────────────────────────────────────────────────────────────────────────────

def raw_path(as_of: date, table: str, year: int | None = None) -> Path:
    name = table if year is None else f"{table}-{year}"
    return common.raw_dir(NAME) / as_of.isoformat() / f"{name}{wrds_session.RAW_SUFFIX}"


def partition_path(table: str, year: int) -> Path:
    return common.parquet_dir(NAME) / f"year={year}" / f"{table}.parquet"


def snapshot_path(table: str, as_of: str) -> Path:
    return common.parquet_dir(NAME) / f"snapshot={as_of}" / f"{table}.parquet"


def _where(raw: Path) -> tuple[str, int | None]:
    """``(table, year)`` a raw file holds, from its name."""
    name = raw.name[: -len(wrds_session.RAW_SUFFIX)]
    table, sep, year = name.rpartition("-")
    return (table, int(year)) if sep else (name, None)


def snapshots() -> list[str]:
    """The days of the snapshots that hold all three small tables, oldest first."""
    folder = common.parquet_dir(NAME)
    if not folder.is_dir():
        return []
    days = [d.name.split("=", 1)[1] for d in folder.iterdir() if d.name.startswith("snapshot=")]
    return sorted(d for d in days if all(snapshot_path(t, d).is_file() for t in SNAPSHOTS))


def day_files() -> list[Path]:
    """The Parquet files the served window is read from: the newest :data:`WINDOW_YEARS` years that hold a day."""
    folder = common.parquet_dir(NAME)
    held: dict[int, list[Path]] = {}
    for path in sorted(folder.glob("year=*/*.parquet")) if folder.is_dir() else []:
        held.setdefault(int(path.parent.name.split("=", 1)[1]), []).append(path)
    return [p for year in sorted(held)[-WINDOW_YEARS:] for p in held[year]]


def settled_on(year: int) -> date:
    """The first day on which an answer for ``year`` is its last."""
    return date(year, 12, 31) + timedelta(days=SETTLE_DAYS)


def _rows_and_day(path: Path) -> tuple[int, date | None]:
    """The rows of a year's partition and the day it was asked."""
    con = base.scratch_con()
    try:
        n, day = con.execute(f"SELECT count(*), max(source_as_of) FROM read_parquet({base.sql_path(path)})").fetchone()
    finally:
        con.close()
    return int(n), day


def sql(table: str, year: int | None = None) -> str:
    if year is None:
        spec = SNAPSHOTS[table]
        where = f" WHERE {spec['where']}" if spec["where"] else ""
        return f"SELECT {', '.join(c for c, _ in spec['schema'])} FROM {spec['library']}.{table}{where}"
    return (f"SELECT {', '.join(c for c, _ in DAY)} FROM {YEARLY_LIBRARY}.{table} WHERE sub_prd_type = '{PRODUCT}' "
            f"AND trans_dt >= DATE '{year}-01-01' AND trans_dt < DATE '{year + 1}-01-01'")


# ── A bond's company ──────────────────────────────────────────────────────────────────────────────────────────

def _spine_cusips() -> list[tuple[str, str]]:
    """``(first eight characters, cik)``: every CUSIP, today's and earlier, of every company of the spine; [] with no spine file."""
    try:
        con = serving.open_read("spine")
    except serving.ServingFileMissing:
        return []
    try:
        rows = con.execute("""
            SELECT DISTINCT upper(left(trim(cusip), 8)), cik FROM security WHERE length(trim(cusip)) >= 8 AND cik IS NOT NULL
            UNION
            SELECT DISTINCT upper(left(trim(value), 8)), cik FROM security_history
            WHERE field = 'cusip' AND length(trim(value)) >= 8 AND cik IS NOT NULL""").fetchall()
    finally:
        con.close()
    return [(c, k) for c, cik in rows if (k := common.norm_cik(cik))]


def name_bonds(con: duckdb.DuckDBPyConnection, company_ticker: str) -> None:
    """Write TEMP :data:`NAMED`: every bond of the terms table with the company each rule gives it (``by_link``,
    ``by_number``, ``by_sibling``), the one that stands (``cik``, ``name_source``) and our ``ticker``, NULL where the
    company is not on our list. ``company_ticker``: the table ``(cik, ticker)`` of our companies.

    The rules are asked of the whole spine and cut to our list after: a bond of a company we do not list stays without
    a ticker, it does not fall to the next rule."""
    held = _spine_cusips()
    con.execute("CREATE OR REPLACE TEMP TABLE _bond_spine AS SELECT unnest(?::VARCHAR[]) AS cusip8, "
                "unnest(?::VARCHAR[]) AS cik", ([c for c, _ in held], [k for _, k in held]))
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE {NAMED} AS
        WITH share AS (SELECT cusip8, any_value(cik) AS cik FROM _bond_spine
                       GROUP BY cusip8 HAVING count(DISTINCT cik) = 1),
        issuer AS (SELECT left(cusip8, 6) AS number, any_value(cik) AS cik FROM _bond_spine
                   GROUP BY ALL HAVING count(DISTINCT cik) = 1),
        -- A share's company: by the CUSIP it carries now, else by the ones it had, where they are one company's.
        permno AS (
            SELECT permno, coalesce(CASE WHEN count(DISTINCT now.cik) = 1 THEN any_value(now.cik) END,
                                    CASE WHEN count(DISTINCT now.cik) = 0 AND count(DISTINCT was.cik) = 1
                                         THEN any_value(was.cik) END) AS cik
            FROM {STAGING[SHARES]} s LEFT JOIN share now ON now.cusip8 = upper(left(trim(s.hdrcusip), 8))
                                     LEFT JOIN share was ON was.cusip8 = upper(left(trim(s.cusip), 8))
            GROUP BY permno),
        -- A bond's newest link (one with no end is still open); more than one where they tie (two share classes, or two
        -- companies).
        newest AS (
            SELECT upper(trim(cusip)) AS cusip, permno,
                   coalesce(crsp_enddt = (SELECT max(crsp_enddt) FROM {STAGING[LINK]}), false) AS listed
            FROM {STAGING[LINK]} WHERE cusip IS NOT NULL
            QUALIFY rank() OVER (PARTITION BY upper(trim(cusip))
                                 ORDER BY link_enddt DESC NULLS FIRST, link_startdt DESC NULLS LAST) = 1),
        -- The company of the listed ones, where all of them are named and the name is one.
        link AS (
            SELECT l.cusip, CASE WHEN count(DISTINCT p.cik) = 1 AND count(p.cik) = count(*) FILTER (WHERE l.listed)
                                 THEN any_value(p.cik) END AS cik
            FROM newest l LEFT JOIN permno p ON p.permno = l.permno AND l.listed
            GROUP BY l.cusip),
        ruled AS (
            SELECT upper(trim(t.cusip_id)) AS cusip, l.cusip IS NOT NULL AS linked, l.cik AS by_link, i.cik AS by_number
            FROM {STAGING[TERMS]} t LEFT JOIN link l ON l.cusip = upper(trim(t.cusip_id))
                                    LEFT JOIN issuer i ON i.number = left(upper(trim(t.cusip_id)), 6)),
        sibling AS (SELECT left(cusip, 6) AS number, any_value(by_link) AS cik FROM ruled WHERE linked
                    GROUP BY ALL HAVING count(DISTINCT by_link) = 1 AND count(by_link) = count(*)),
        named AS (
            SELECT r.cusip, r.linked, r.by_link, r.by_number, CASE WHEN NOT r.linked THEN s.cik END AS by_sibling
            FROM ruled r LEFT JOIN sibling s ON s.number = left(r.cusip, 6))
        SELECT n.*, coalesce(by_link, by_number, by_sibling) AS cik,
               CASE WHEN by_link IS NOT NULL THEN 'wrds_link' WHEN by_number IS NOT NULL THEN 'issuer_number'
                    WHEN by_sibling IS NOT NULL THEN 'issuer_link' END AS name_source, c.ticker
        FROM named n LEFT JOIN {company_ticker} c ON c.cik = coalesce(by_link, by_number, by_sibling)
        QUALIFY row_number() OVER (PARTITION BY n.cusip ORDER BY n.linked DESC) = 1""")


def bond_sql() -> str:
    """``bond``'s rows: the terms of every bond with a company of ours."""
    return f"""
        SELECT n.cusip, n.cik, n.ticker, t.issuer_nm, t.scrty_ds, t.cpn_rt, t.cpn_type_cd,
               CASE WHEN t.mtrty_dt < DATE '{PERPETUAL}' THEN t.mtrty_dt END, t.debt_type_cd,
               CASE upper(trim(t.cnvrb_fl)) WHEN 'Y' THEN true WHEN 'N' THEN false END,
               CASE upper(trim(t.ind_144a)) WHEN 'Y' THEN true WHEN 'N' THEN false END,
               t.grade, t.enddt, n.name_source, '{NAME}', t.source_as_of, t.fetched_at, t.run_id
        FROM {NAMED} n JOIN {STAGING[TERMS]} t ON upper(trim(t.cusip_id)) = n.cusip
        WHERE n.ticker IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY n.cusip ORDER BY t.enddt DESC NULLS FIRST, t.cusip_id) = 1"""


def _yield(column: str) -> str:
    """A yield as a signed number: the source gives its size and its direction apart, and 0 where it has none."""
    return (f"CASE WHEN d.{column} = 0 THEN NULL WHEN trim(d.{column}_sign_cd) = '-' THEN -abs(d.{column}) "
            f"ELSE d.{column} END")


def _day_source(files: list[Path]) -> str:
    return f"read_parquet([{', '.join(base.sql_path(p) for p in files)}], union_by_name = true)"


def window(con: duckdb.DuckDBPyConnection, files: list[Path]) -> tuple[date, date, float] | None:
    """``(first day, last day, newest fetch)`` of the newest :data:`SERVED_SESSIONS` days in ``files`` on which a bond of
    the served ``bond`` has a price. Days of other companies' bonds alone do not count: the served table would hold fewer
    days than the live one, and the swap of the whole kind is refused then (``serving``)."""
    if not files:
        return None
    first, last, fetched = con.execute(f"""
        SELECT min(day), max(day), max(fetched) FROM (
            SELECT d.trans_dt AS day, max(d.fetched_at) AS fetched
            FROM {_day_source(files)} d JOIN bond b ON b.cusip = upper(trim(d.cusip_id))
            WHERE d.close_pr > 0 AND d.trans_dt IS NOT NULL GROUP BY 1 ORDER BY 1 DESC LIMIT {SERVED_SESSIONS})""").fetchone()
    return None if first is None else (first, last, fetched)


def day_sql(files: list[Path], first: date, only: str | None = None) -> str:
    """``bond_day``'s rows from ``first`` on, for the bonds of the served ``bond`` (or the CUSIPs of table ``only``). One
    row a bond and day: a regular trade before a when-issued one, the public table before the 144A one."""
    cut = f" AND b.cusip IN (SELECT cusip FROM {only})" if only else ""
    values = ", ".join(f'd."{c}" NULLS LAST' for c, _ in DAY[4:])
    return f"""
        SELECT d.trans_dt AS trade_date, b.cusip, b.cik, b.ticker, d.high_pr, d.low_pr, d.close_pr,
               {_yield('high_yld')}, {_yield('low_yld')}, {_yield('close_yld')}, '{NAME}', d.source_as_of, d.fetched_at,
               d.run_id
        FROM {_day_source(files)} d JOIN bond b ON b.cusip = upper(trim(d.cusip_id))
        WHERE d.trans_dt >= DATE '{first}' AND d.close_pr > 0{cut}
        QUALIFY row_number() OVER (PARTITION BY b.cusip, d.trans_dt
                                   ORDER BY coalesce(d.wis_fl, 'N') = 'Y', d.part, {values}) = 1
        ORDER BY b.ticker, b.cusip, d.trans_dt"""


# ── The dataset ───────────────────────────────────────────────────────────────────────────────────────────────

class WrdsBonds:
    """TRACE's daily bond prices by year, and a monthly snapshot of what names and describes the bonds."""

    name = NAME
    kind = KIND
    providers = (wrds_session.PROVIDER,)
    tables: tuple[str, ...] = ()
    feeds = ("bond", "bond_day")
    cadence = "monthly"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    # ── fetch ──
    @staticmethod
    def _answers(as_of: date, typed: date | None) -> list[date]:
        """The days of the last ``SNAPSHOT_DAYS`` whose raw folder is newer than what is typed, newest first."""
        root, days = common.raw_dir(NAME), []
        for folder in root.iterdir() if root.is_dir() else []:
            try:
                day = date.fromisoformat(folder.name)
            except ValueError:
                continue
            if 0 <= (as_of - day).days < SNAPSHOT_DAYS and (typed is None or day > typed):
                days.append(day)
        return sorted(days, reverse=True)

    @staticmethod
    def _rows(raw: Path) -> int:
        """The rows a raw answer says it holds; 0 for one that is not there or was cut off before it was counted."""
        meta = common.meta_path(raw)
        return int(base.read_raw_json(meta)["rows"] or 0) if raw.exists() and meta.exists() else 0

    def _ask_year(self, ctx: base.RunContext, as_of: date, table: str, year: int) -> Path:
        """A year's answer: one a stopped pull left untyped, else WRDS's. An answer typing would refuse (none, or a cut
        one) is not taken up again: the year is asked anew on the next day."""
        path = partition_path(table, year)
        rows, typed = _rows_and_day(path) if path.is_file() else (0, None)
        for day in self._answers(as_of, typed):
            raw = raw_path(day, table, year)
            if (n := self._rows(raw)) and n >= rows * MIN_ROWS_KEPT:
                return raw
        return wrds_session._ask(ctx, raw_path(as_of, table, year), sql(table, year), as_of)

    def _small_held(self, day: date, table: str) -> int:
        """The rows of ``table``'s answer in the newest whole snapshot before ``day`` (0: there is none)."""
        before = [d for d in snapshots() if d < day.isoformat()]
        return self._rows(raw_path(date.fromisoformat(before[-1]), table)) if before else 0

    def _ask_small(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        """The three small tables, always of one day (a snapshot is whole or it does not count): the set a stopped pull
        left untyped, else all three from WRDS."""
        typed = max((date.fromisoformat(d) for d in snapshots()), default=None)
        for day in self._answers(as_of, typed):
            if all((n := self._rows(raw_path(day, t))) and n >= self._small_held(day, t) * MIN_ROWS_KEPT for t in SNAPSHOTS):
                return [raw_path(day, t) for t in SNAPSHOTS]
        return [wrds_session._ask(ctx, raw_path(as_of, t), sql(t), as_of) for t in SNAPSHOTS]

    @staticmethod
    def _years(as_of: date, start: date | None = None) -> list[tuple[str, int]]:
        """Every (table, year) up to ``as_of``, the newest year first."""
        first = start.year if start else 0
        return [(t, y) for y in range(as_of.year, min(YEARLY.values()) - 1, -1) for t in YEARLY
                if y >= max(YEARLY[t], first)]

    @staticmethod
    def _open(table: str, year: int, as_of: date) -> bool:
        """Whether ``year`` is asked on ``as_of``: it has no partition, or one asked before the year had settled and not
        today."""
        path = partition_path(table, year)
        if not path.is_file():
            return True
        asked = _rows_and_day(path)[1]
        return asked is None or (asked < settled_on(year) and asked < as_of)

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        """The monthly run: the years still open and the three small tables. The past is the backfill's."""
        held = snapshots()
        if held and (as_of - date.fromisoformat(held[-1])).days < SNAPSHOT_DAYS:
            ctx.notes.append(f"pull of {held[-1]} is current (asked again after {SNAPSHOT_DAYS} days)")
            return []
        years = [(t, y) for t, y in self._years(as_of) if self._open(t, y, as_of)]
        # A year that is held is asked once more after it settled; one never asked by then is the backfill's.
        past = [y for t, y in years if as_of >= settled_on(y) and not partition_path(t, y).is_file()]
        if past:
            ctx.notes.append(f"{len(past)} past year(s) missing ({min(past)} to {max(past)}): run the backfill")
        # The snapshot is typed last: it is what says that a pull is whole.
        return ([self._ask_year(ctx, as_of, t, y) for t, y in years
                 if as_of < settled_on(y) or partition_path(t, y).is_file()] + self._ask_small(ctx, as_of))

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """The small tables first, because a refusal shows there in a minute, then every open year, typed as it comes."""
        small = self._ask_small(ctx, end)
        for table, year in self._years(end, start):
            if self._open(table, year, end):
                self.to_parquet_all(ctx, [self._ask_year(ctx, end, table, year)])
        self.to_parquet_all(ctx, small)

    # ── type ──
    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in raws:
            table, year = _where(raw)
            meta = base.read_raw_json(common.meta_path(raw))
            done = self._type_snapshot(ctx, raw, meta, table) if year is None else \
                self._type_year(ctx, raw, meta, table, year)
            if done is not None:
                out.append(done)
                ctx.pending.setdefault(NAME, []).append(meta["as_of"])
        return out

    @staticmethod
    def _provenance(meta: dict) -> str:
        return (f"DATE '{meta['as_of']}' AS source_as_of, CAST({float(meta['fetched_at'])} AS DOUBLE) AS fetched_at, "
                f"'{meta['run_id']}' AS run_id")

    @staticmethod
    def _untyped(ctx: base.RunContext, con: duckdb.DuckDBPyConnection, raw: Path, schema: list, label: str) -> None:
        for col, n in wrds_session.untyped(con, raw, schema).items():
            ctx.issue("value_untyped", f"{label}.{col}", f"{n} row(s) nulled (as {dict(schema)[col]})")

    def _type_year(self, ctx: base.RunContext, raw: Path, meta: dict, table: str, year: int) -> Path | None:
        """A year's partition. An answer with far fewer rows than the partition holds is refused; one with none is no
        partition while the year is open (January, before the source has got there), and an error after it."""
        final, rows = partition_path(table, year), int(meta["rows"] or 0)
        held = _rows_and_day(final)[0] if final.is_file() else 0
        if rows < held * MIN_ROWS_KEPT:
            ctx.issue("wrds_fewer_rows", f"{table}:{year}", f"{rows} rows against {held} held: the old ones stay")
            return None
        if not rows:
            if date.fromisoformat(meta["as_of"]) >= settled_on(year):
                raise base.SourceError(f"wrds {table}: {year} came back empty")
            ctx.notes.append(f"{table} {year}: no rows yet")
            return None
        con = base.scratch_con()
        try:
            self._untyped(ctx, con, raw, DAY, f"{table}-{year}")
            return base.write_parquet(con, f"SELECT *, '{table}' AS part, {self._provenance(meta)} "
                                           f"FROM ({wrds_session.raw_rows(raw, DAY)}) ORDER BY trans_dt, cusip_id", final)
        finally:
            con.close()

    def _type_snapshot(self, ctx: base.RunContext, raw: Path, meta: dict, table: str) -> Path | None:
        """A small table's part of a snapshot. A cut answer gets none, so its snapshot is not whole and the one before it
        stays (:func:`snapshots`); all three are asked anew on the next day."""
        spec, rows = SNAPSHOTS[table], int(meta["rows"] or 0)
        if not rows:
            raise base.SourceError(f"wrds {table}: the snapshot came back empty")
        if rows < (held := self._small_held(date.fromisoformat(meta["as_of"]), table)) * MIN_ROWS_KEPT:
            ctx.issue("wrds_fewer_rows", table, f"{rows} rows against {held} held: the old snapshot stays")
            return None
        keys, every = ", ".join(spec["key"]), ", ".join(f'"{c}" NULLS LAST' for c, _ in spec["schema"])
        con = base.scratch_con()
        try:
            self._untyped(ctx, con, raw, spec["schema"], table)
            return base.write_parquet(
                con, f"SELECT *, {self._provenance(meta)} FROM ({wrds_session.raw_rows(raw, spec['schema'])}) "
                     f"QUALIFY row_number() OVER (PARTITION BY {keys} ORDER BY {spec['newest']}, {every}) = 1 "
                     f"ORDER BY {keys}", snapshot_path(table, meta["as_of"]))
        finally:
            con.close()

    # ── stage, check ──
    def dirty(self, ctx: base.RunContext):
        """Read whole by every build; ``tables._bonds`` says which days it writes again."""
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        """The three small tables. The days are read from their files where they are served: 36 million rows."""
        held = snapshots()
        for table, spec in SNAPSHOTS.items():
            common.stage_glob(con, STAGING[table], spec["schema"] + PROVENANCE, common.parquet_dir(NAME),
                              f"snapshot={held[-1]}/{table}.parquet" if held else "snapshot=none/none")
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["cusip", "cik", "ticker", "name_source"]
        added, removed = common.compare_live(con, f"SELECT {', '.join(cols)} FROM bond", "bond", cols)
        as_of = con.execute(f"SELECT max(source_as_of) FROM {STAGING[TERMS]}").fetchone()[0]
        ctx.notes.append(self.note(con))
        return {"dataset": NAME, "result": "changed" if (ctx.pending.get(NAME) or added or removed) else "unchanged",
                "source_as_of": (as_of or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": common.count(con, "bond_day"), "added": added, "removed": removed}

    def note(self, con: duckdb.DuckDBPyConnection) -> str:
        """How the bonds got their names, how often the two independent rules agree, and the served days."""
        total, ours, link, number, sibling, both, agree = con.execute(f"""
            SELECT count(*), count(ticker), count(*) FILTER (WHERE ticker IS NOT NULL AND name_source = 'wrds_link'),
                   count(*) FILTER (WHERE ticker IS NOT NULL AND name_source = 'issuer_number'),
                   count(*) FILTER (WHERE ticker IS NOT NULL AND name_source = 'issuer_link'),
                   count(*) FILTER (WHERE by_link IS NOT NULL AND by_number IS NOT NULL),
                   count(*) FILTER (WHERE by_link = by_number) FROM {NAMED}""").fetchone()
        if not total:
            return "WRDS bonds: no pull yet"
        rows, bonds, first, last, blank = con.execute("""
            SELECT count(*), count(DISTINCT cusip), min(trade_date), max(trade_date),
                   count(*) FILTER (WHERE yield_close IS NULL) FROM bond_day""").fetchone()
        return (f"WRDS bonds: {ours} of {total} bonds are of our companies ({link} by WRDS's link, {number} by the "
                f"issuer number, {sibling} by the issuer's other bonds); link and issuer number agree on {agree} of "
                f"{both}; {rows} days of {bonds} bonds, {first} to {last}, {blank} with no closing yield")


DATASET = WrdsBonds()
