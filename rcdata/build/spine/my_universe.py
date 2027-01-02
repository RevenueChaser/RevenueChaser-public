"""``my_universe``: the names RevenueChaser itself keeps, and ``my_universe_changes``, who entered or left.

The spine stays unfiltered: ``security`` and ``etf`` keep every row they hold today. This module is the one place
that says which of those rows **we** work on, so a later store can be built from the list instead of from a tier
and a type filter of its own (avo, 4 Nov 2026: "bizim sectigimiz ticker ve EFTler icin ayri bir liste ... duckdb
sadece bizim istedigimiz olur").

**The rule** is avo's, and it lives in :data:`RULES_FILE` (``my_universe_rules.json``), not in this code, so that
the list can be swapped by editing one file:

- a **stock** is a ``security`` row of Tier A or D whose ``security_type`` is common, ADR, REIT or MLP. A royalty
  trust, a BDC and a non-SEC bank are operating types the identity master knows and avo left out; an untyped name
  stays out until it is typed (321 of them on 4 Nov 2026), and Tier B and C never enter whatever the type says;
- an **ETF** is an ``etf`` row that is no ETN and no CEF, with an ``aum`` at or over 100 million (since spine 9
  the fund's own shares times close, else N-CEN's series figure: ``etf.aum_source``, #357), **or** an
  ``adv_usd_20d`` (the 20-session average daily dollar volume of Compustat's own ``comp.secd``,
  ``etf.adv_usd_20d``, not of the live prices store: #357) at or over 10 million. Either number is enough (avo,
  18 Nov 2026, "Kalsın: hacim de yeter": ZSL, KOLD and TSLQ hold under 100 M$ and trade far over 10 M$ a day);
  until then a known AUM under the floor was the answer whatever the volume. A fund the list already holds on one of
  those two rules leaves only when its present numbers are under both **exit floors**, 80 million and 8 million
  (avo, 22 Nov 2026, SP6: the churn buffer); it stays with its live rule and the reason "held above the exit
  floor", and a NULL number is the hold rules' case below, never read as under the floor. A fund
  with neither number is **undecided**: it does not enter, and all of them together are **one**
  ``my_universe_etf_undecided`` issue that names them -- one row per fund would be thousands of rows in
  ``ops.sqlite`` for a single input gap. The issue names only the funds :data:`MANUAL_FILE` says nothing about,
  because it is built after the manual lines (#444): one avo removed is gone on purpose and one he added is in the
  list by hand. Before N-CEN has answered at all (no ``aum`` anywhere) nothing is reported: that is the missing
  source's story, not the funds';
- a stock that **does not trade** is no member (#3320, avo 29 Dec 2026): no trade in 60 sessions, or in 5 when a Form 25
  is filed, until it trades again (:func:`_untraded_stocks`; the numbers stand beside :data:`DEAD_DAYS`);
- a **delisted** name never enters, and neither source holds one: ``security`` is the SEC's current ticker and
  exchange file, ``etf`` Alpha Vantage's *active* rows, N-CEN's series and the spine's own ``etp`` rows;
- :data:`MANUAL_FILE` (``my_universe_manual.json``) adds and removes names by hand, with a reason each. A remove
  wins over an add of the same ticker; a line naming a ticker neither table holds is a
  ``my_universe_manual_unknown`` issue, never invented as a row. A name a remove takes out of the live list says
  so in ``my_universe_changes``, with avo's own reason, rather than "the rules no longer hold": his line is the one
  case where the rules were not applied at all;
- **a fund on a list the jobs read is a universe name** (rule E, avo, 18 Nov 2026 01:08: "eger bunlar my universe
  de yok ise ekleyelim"): :func:`listed_etfs` reads the Sector Rotation map list and the industry-group list, and
  a fund on one that the AUM and volume rules left out enters with ``rule = 'job_list'``. The rule only ever adds
  (avo, 18 Nov 07:54): a fund taken off a list stays, carried from the live row, until a remove line in
  :data:`MANUAL_FILE` takes it out. A listed ticker the ``etf`` table does not hold is named in one
  ``my_universe_list_unknown`` issue. An unreadable list fails the build (``read.JobListUnreadable``).

**A trust** (avo, 23 Nov 2026, "Bence trust lazım"): an ETF-rule name whose ``etf`` row is a 1933-Act grantor trust
or commodity pool (``etf.TRUST_SQL``: GLD, SLV, IBIT, ETHA) is kept with ``kind = 'trust'``, on the same rules and
floors as an ETF. Every reader that means "a fund" reads :data:`FUNDS`. A name that only changes kind (``etf`` to
``trust``) writes no ``my_universe_changes`` row: the diff is by ticker, as for any kind change.

**One fund, one row** (avo's 2A, 24 Nov 2026). Two ``etf`` rows can carry one ``series_id`` (RPSA and RSPA: one
fund under two tickers; ``etf`` reports them as ``etf_series_id_shared``); the list keeps one of them
(:func:`_one_per_series`), and the other, if the live list held it, leaves as "the same fund as" the kept one. A fund
whose live series is today on a ticker the live list does not hold was **renamed** (:func:`_renamed`, against the
live ``etf`` table's series, because ``my_universe`` holds none): the new ticker keeps the live ``entered_on`` and
the exit floor, the old one leaves as "renamed to" the new one, and the new one enters as "renamed from" the old.

**Both kinds at once.** A ticker the stock rule and the ETF rule both claim is kept once, as the stock, and
reported as ``my_universe_both_kinds``. It does not happen in a normal build (an ``etf`` row of the SEC equity
file is typed ``etp``, so it is Tier B and no stock), which is why it is worth saying out loud when it does.

**An input outage is not a rule change,** and it is per fund. ``my_universe`` is exempt from the swap guard's
shrink limit (``serving.SHRINKS_BY_CHOICE``), so a fund that lost its dollar volume would otherwise be dropped,
accepted, and written as a ``left`` row no later build can take back. ``etf.adv_usd_20d`` is NULL for *unknown*,
never for zero, so a fund that entered on its volume and has no ``adv_usd_20d`` today is held, whatever its ``aum`` says: :func:`_hold_lost_volume` carries its live row
forward and :func:`_held_issue` names the held funds the manual file did not then remove in one
``my_universe_etf_volume_lost`` issue (avo's decision B, #424, and the review findings of #431). A volume that is
**present** and under the floor is the rule's answer, so such a fund leaves as it always did. When no
``etf`` row has a volume at all the source itself is gone, and :func:`_no_volume_source` fails the build rather
than holding the whole list on yesterday's numbers.

**A fund the ``etf`` table holds no row for at all** is held the same way, per fund, and for the same reason
(avo's decision A, #432): ``etf`` is the union of three sources (Alpha Vantage's listing, N-CEN's ``IS_ETF``
series, the spine's ``etp`` rows), and a fund only one of them carries -- GLD, SLV, USO and the bitcoin trusts
are 1933-Act trusts that file no N-CEN -- is missing from the whole table when that one source comes back short.
:func:`_hold_vanished_row` carries its live row forward and :func:`_vanished_issue` names the held funds the
manual file did not then remove in one ``my_universe_etf_row_gone`` issue. The check is against the **whole**
``etf`` table, so a fund whose row is there and is today flagged an ETN or a CEF is the rule's answer and leaves.
An ``etf_adv`` name is always held; an ``etf_aum`` one only while Compustat still prices its ticker (#2757): a fund
that closed stops being priced and leaves.

**The changes table** is append-only across builds: the live file's rows are carried forward and today's diff
against the live ``my_universe`` is appended, so the Data settings board can show what entered and left without
keeping its own history. ``entered_on`` of a name the live list already held is the live row's, not today.

**The stock filter flag** (UV02, RC-public #2191; avo 13 Dec 2026 12:04-14:26 Amsterdam, rule "A", buffer "Ok",
home "B"): every ``stock`` row carries ``stock_filter_pass``, whether it clears the floor in :data:`RULES_FILE`
``stocks.filter`` (market cap at or over 50M USD **or** 20-session average dollar volume at or over 1M USD), with the
two numbers it was judged on. It is a **flag, not a membership rule**: the row stays in the list either way, and only
a board whose own Settings switch is on hides a stock that fails (``core/universe``). The numbers are the boards' own,
read from the live prices file at build start (:func:`stock_numbers`); a missing number counts as 0. A stock that
passed in the live list keeps passing until both numbers are under the exit floors (40M and 0.8M, 20 % under). With
no readable prices file every stock keeps its live flag (none on a first build): an input outage is not a filter
answer, and a NULL flag means "not measured", which no board hides.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import rotation_reference
from .. import base, secd
from . import etf as etf_mod, stage
from .wrds import norm_cik

logger = logging.getLogger(__name__)

TABLE = "my_universe"
CHANGES = "my_universe_changes"

#: avo's rules and his hand-written adds and removes. Owned by him; changed only by a pull request.
RULES_FILE = Path(__file__).with_name("my_universe_rules.json")
MANUAL_FILE = Path(__file__).with_name("my_universe_manual.json")

#: ``kind`` is what the name is to us (``stock``, ``etf`` or ``trust``), ``security_type`` the spine's own word for
#: it (``etf`` for every ETF row).
#: ``rule`` is what let it in: ``stock``, ``etf_aum``, ``etf_adv``, ``job_list`` or ``manual``; ``reason`` carries the number or
#: avo's words behind that rule. ``source`` names the spine table the row came from, or ``manual``.
SCHEMA = [("ticker", "TEXT PRIMARY KEY"), ("kind", "TEXT"), ("security_type", "TEXT"), ("name", "TEXT"),
          ("exchange", "TEXT"), ("tier", "TEXT"), ("rule", "TEXT"), ("reason", "TEXT"),
          ("aum", "DOUBLE"), ("aum_as_of", "DATE"), ("adv_usd_20d", "DOUBLE"), ("entered_on", "DATE"),
          ("source", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT"),
          ("stock_filter_pass", "BOOLEAN"), ("stock_cap", "DOUBLE"), ("stock_adv_usd_20d", "DOUBLE"),
          ("stock_filter_as_of", "DATE")]
#: The stock filter's columns: NULL on every fund row, and on a stock nobody has measured yet.
FILTER_COLUMNS = ("stock_filter_pass", "stock_cap", "stock_adv_usd_20d", "stock_filter_as_of")
CHANGES_SCHEMA = [("ticker", "TEXT"), ("kind", "TEXT"), ("change", "TEXT"), ("reason", "TEXT"), ("as_of", "DATE"),
                  ("run_id", "TEXT")]

STOCK, ETF, TRUST = "stock", "etf", "trust"
#: The kinds that are funds: a reader that means "a fund" reads both (a trust is no 40-Act fund, still a fund).
FUNDS = (ETF, TRUST)
ENTERED, LEFT = "entered", "left"
#: How many tickers an issue's detail names before it says "and N more".
MANY = 20
#: The issue kinds this module finds; ``security.ISSUE_KINDS`` holds their wording for ``ops.sqlite``.
ISSUES = ("my_universe_etf_undecided", "my_universe_etf_volume_lost", "my_universe_etf_row_gone",
          "my_universe_manual_unknown", "my_universe_both_kinds", "my_universe_list_unknown",
          "my_universe_etf_dead", "my_universe_stock_unpriced")
#: How recent a bar must be for a fund whose AUM is N-CEN's only to count as trading (avo, 2 Dec 2026: "Olu fonlar icin
#: de kural ekle"): N-CEN is annual, so a fund that matured or closed keeps its last filing's AUM for up to a year.
DEAD_DAYS = 45
#: A stock with no trade in this many of Compustat's newest sessions is no member, nor one with a Form 25 and no trade in
#: the few (avo, 29 Dec 2026, #3320). Of the members that trade, 12 were silent for 60 sessions or more since 2025.
UNTRADED_SESSIONS, DELISTED_SESSIONS = 60, 5
#: How many days before those 60 sessions a Form 25 still counts: BRAG traded for nine days after its own.
FORM_25_BEFORE = 30
#: More members than this leaving at once are a short price file, not halted companies (8 on 29 Dec 2026): none of them
#: leaves (the outside read of #3108). Not counted: one without a trade in the 60 sessions that Compustat still prices.
MAX_UNPRICED = 20
#: Calendar days Yahoo's newest bar may stand behind Alpaca's before its folder counts as stopped (a long weekend).
YAHOO_LAG = 4
#: How the ``reason`` of a stock that left by this rule begins; the change row is read back (:func:`_untraded_stocks`).
NO_TRADE, FORM_25 = "no trade", "Form 25 filed"
#: The ``rule`` of a fund that entered because it is on a list the jobs read (rule E).
JOB_LIST = "job_list"


def listed_etfs() -> dict[str, str]:
    """``{ticker: which list}`` of the funds on avo's Sector Rotation map list and industry-group list, read
    strictly at call time (``rotation_reference``): an unreadable list raises, it is never "no funds"."""
    # shortcut: the option and stock-picks lists are not read here (their funds are large and enter on AUM),
    # add them when one of their ETFs is measured outside my_universe
    out = {t: "on the industry-group list" for *_x, etfs in rotation_reference.industry_groups() for t in etfs}
    out.update({t: "on the Sector Rotation map list" for t, info in rotation_reference.rotation_etfs().items()
                if info["group"] not in rotation_reference.MACRO_GROUPS})
    return out


@dataclass(frozen=True)
class Rules:
    """:data:`RULES_FILE` read and checked: the tiers and types a stock may have, and the ETF thresholds."""
    stock_tiers: tuple[str, ...]
    stock_types: tuple[str, ...]
    etf_aum_floor: float
    etf_adv_floor: float
    etf_aum_exit_floor: float
    etf_adv_exit_floor: float
    exclude_etn: bool
    exclude_cef: bool


@dataclass(frozen=True)
class StockFilter:
    """:data:`RULES_FILE` ``stocks.filter``: the floors of the stock filter flag (UV02) and their exit floors. Read
    apart from :class:`Rules`, because none of them decides who is in the list."""
    cap_floor: float
    adv_floor: float
    cap_exit_floor: float
    adv_exit_floor: float


def _need(mapping: dict, key: str, where: str):
    if key not in mapping:
        raise ValueError(f"{where}: {key} is missing; the universe rule is never defaulted here")
    return mapping[key]


def load_rules(path: Path | None = None) -> Rules:
    """:data:`RULES_FILE` (or ``path``) as :class:`Rules`. A missing rule raises: a silently defaulted threshold
    would change the list without a pull request, which is the one thing this file exists to prevent."""
    path = Path(path) if path is not None else RULES_FILE
    doc = json.loads(path.read_text(encoding="utf-8"))
    stocks = _need(doc, "stocks", str(path))
    tiers = tuple(str(t).strip().upper() for t in _need(stocks, "tiers", "stocks"))
    types = tuple(sorted(str(t).strip().lower() for t in _need(stocks, "types", "stocks")))
    etfs = _need(doc, "etfs", str(path))
    return Rules(stock_tiers=tiers, stock_types=types,
                 etf_aum_floor=float(_need(etfs, "aum_floor_usd", "etfs")),
                 etf_adv_floor=float(_need(etfs, "adv_usd_20d_floor", "etfs")),
                 etf_aum_exit_floor=float(_need(etfs, "aum_exit_floor_usd", "etfs")),
                 etf_adv_exit_floor=float(_need(etfs, "adv_usd_20d_exit_floor", "etfs")),
                 exclude_etn=bool(_need(etfs, "exclude_etn", "etfs")),
                 exclude_cef=bool(_need(etfs, "exclude_cef", "etfs")))


def load_stock_filter(path: Path | None = None) -> StockFilter:
    """:data:`RULES_FILE` (or ``path``) ``stocks.filter`` as :class:`StockFilter`; a missing floor raises, as in
    :func:`load_rules`."""
    path = Path(path) if path is not None else RULES_FILE
    doc = json.loads(path.read_text(encoding="utf-8"))
    f = _need(_need(doc, "stocks", str(path)), "filter", "stocks")
    return StockFilter(cap_floor=float(_need(f, "cap_floor_usd", "stocks.filter")),
                       adv_floor=float(_need(f, "adv_usd_20d_floor", "stocks.filter")),
                       cap_exit_floor=float(_need(f, "cap_exit_floor_usd", "stocks.filter")),
                       adv_exit_floor=float(_need(f, "adv_usd_20d_exit_floor", "stocks.filter")))


#: The sessions of the filter's average dollar volume, and how old the newest bar or cap may be against the prices
#: file's newest session (the boards' own ``read.LATEST_WITHIN_DAYS``).
FILTER_SESSIONS = 20
FILTER_WITHIN_DAYS = 14


def stock_numbers(tickers: list[str]) -> tuple[dict[str, tuple[float | None, float | None]], date] | None:
    """``({ticker: (market cap, 20-session dollar volume)}, newest session)`` from the **live** prices file, or None
    when there is no such file or it lacks a table this reads (an outage: :func:`rows` then keeps the live flags).

    The numbers are the ones boards show: the security of the ticker's current symbol (``valid_to`` NULL; the one
    with the newer bar on a tie), its newest ``issuer_market_cap``, and the mean of nominal ``close * volume`` over
    its newest :data:`FILTER_SESSIONS` bars (Compustat else Yahoo, as served). A cap or a newest bar more than
    :data:`FILTER_WITHIN_DAYS` before the file's newest stock session (the index rows left out, as boards do), or
    fewer bars with a close and a volume, is no number (None). A cap row counts when its ``issuer_market_cap`` is
    there, so a class whose own cap is NULL still takes its issuer's (a little wider than ``read.latest_market``).
    Attached read-only, as ownership reads it (``build/ownership/serve._splits``); a file DuckDB cannot read or bind
    is an outage too (None), never a failed spine build.
    """
    from ... import serving
    path = serving.live_path("prices")
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    if not path.exists():
        return None
    con = base.scratch_con()
    try:
        return _stock_numbers(con, path, wanted)
    except duckdb.Error:
        return None
    finally:
        con.close()


def _stock_numbers(con: duckdb.DuckDBPyConnection, path: Path, wanted: list[str]):
    """:func:`stock_numbers` on an open scratch connection."""
    con.execute(f"ATTACH {base.sql_path(path)} AS prices_src (READ_ONLY)")
    have = {r[0] for r in con.execute(
        "SELECT table_name FROM duckdb_tables() WHERE database_name = 'prices_src'").fetchall()}
    if not {"security_symbol", "price_bar_daily", "market_cap_daily"} <= have:
        return None
    newest = con.execute("SELECT max(session_date) FROM prices_src.price_bar_daily "
                         "WHERE security_id NOT LIKE 'index:%'").fetchone()[0]
    if newest is None or not wanted:
        return None if newest is None else ({}, newest)
    got = con.execute(f"""
        WITH since AS (SELECT DATE '{newest.isoformat()}' - INTERVAL {FILTER_WITHIN_DAYS} DAY AS d),
        sym AS (SELECT s.symbol AS ticker, s.security_id FROM prices_src.security_symbol s
                WHERE s.valid_to IS NULL AND s.symbol IN (SELECT unnest(?))),
        pick AS (SELECT sym.ticker, sym.security_id, max(b.session_date) AS last_bar
                 FROM sym JOIN prices_src.price_bar_daily b USING (security_id) GROUP BY 1, 2
                 QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY last_bar DESC, security_id) = 1),
        bars AS (SELECT pick.ticker, b.session_date, b.close * b.volume AS dollars
                 FROM pick JOIN prices_src.price_bar_daily b USING (security_id)
                 QUALIFY row_number() OVER (PARTITION BY pick.ticker ORDER BY b.session_date DESC)
                         <= {FILTER_SESSIONS}),
        adv AS (SELECT ticker, avg(dollars) AS adv, count(dollars) AS n, max(session_date) AS last_bar
                FROM bars GROUP BY 1),
        cap AS (SELECT pick.ticker, m.issuer_market_cap AS cap, m.session_date
                FROM pick JOIN prices_src.market_cap_daily m USING (security_id)
                WHERE m.issuer_market_cap IS NOT NULL AND m.session_date >= (SELECT d FROM since)
                QUALIFY row_number() OVER (PARTITION BY pick.ticker ORDER BY m.session_date DESC) = 1)
        SELECT pick.ticker,
               cap.cap,
               CASE WHEN adv.n = {FILTER_SESSIONS} AND adv.last_bar >= (SELECT d FROM since) THEN adv.adv END
        FROM pick LEFT JOIN cap USING (ticker) LEFT JOIN adv USING (ticker)""", [wanted]).fetchall()
    return {str(t): (c, a) for t, c, a in got}, newest


def _flag(kept: dict[str, dict], live: list[dict] | None, flt: StockFilter,
          numbers: tuple[dict[str, tuple[float | None, float | None]], date] | None) -> None:
    """Set :data:`FILTER_COLUMNS` on every ``stock`` row of ``kept`` (UV02). ``numbers`` None (no readable prices
    file): each stock keeps its live row's flag and numbers, NULL where the live list had none. Otherwise a missing
    number counts as 0; a stock passes on either floor, and one that passed in the live list stays while either
    number is at or over its exit floor."""
    before = {r["ticker"]: r for r in live or []}
    for t, r in kept.items():
        if r["kind"] != STOCK:
            continue
        was = before.get(t) or {}
        if numbers is None:
            r.update({c: was.get(c) for c in FILTER_COLUMNS})
            continue
        cap, adv = numbers[0].get(t, (None, None))
        c, a = cap or 0.0, adv or 0.0
        passes = c >= flt.cap_floor or a >= flt.adv_floor or (
            was.get("stock_filter_pass") is True and (c >= flt.cap_exit_floor or a >= flt.adv_exit_floor))
        r.update(stock_filter_pass=passes, stock_cap=cap, stock_adv_usd_20d=adv, stock_filter_as_of=numbers[1])


def load_manual(path: Path | None = None) -> tuple[list[dict], list[dict]]:
    """``(adds, removes)`` of :data:`MANUAL_FILE` (or ``path``), each ``{"ticker", "reason"}`` with the ticker
    upper-cased. A line with no ticker is dropped here: it names nothing to add or remove."""
    path = Path(path) if path is not None else MANUAL_FILE
    doc = json.loads(path.read_text(encoding="utf-8"))

    def lines(key: str) -> list[dict]:
        out = []
        for row in doc.get(key) or []:
            ticker = str(row.get("ticker") or "").strip().upper()
            if ticker:
                out.append({"ticker": ticker, "reason": str(row.get("reason") or "").strip()})
        return out

    return lines("add"), lines("remove")


def _stocks(con: duckdb.DuckDBPyConnection, rules: Rules) -> list[dict]:
    tiers = ", ".join(repr(t) for t in rules.stock_tiers)
    types = ", ".join(repr(t) for t in rules.stock_types)
    return _rows(con, "SELECT ticker, security_type, name, exchange, tier, source, source_as_of, fetched_at, gvkey, "
                      f"iid, cik FROM security WHERE tier IN ({tiers}) AND security_type IN ({types}) ORDER BY ticker")


def _etfs(con: duckdb.DuckDBPyConnection, rules: Rules) -> list[dict]:
    out = ["TRUE"]
    if rules.exclude_etn:
        out.append("NOT coalesce(is_etn, FALSE)")
    if rules.exclude_cef:
        out.append("NOT coalesce(is_cef, FALSE)")
    return _rows(con, "SELECT ticker, name, aum, aum_as_of, aum_source, adv_usd_20d, source, source_as_of, "
                      f"fetched_at, series_id, gvkey FROM {etf_mod.TABLE} WHERE {' AND '.join(out)} ORDER BY ticker")


def priced_since(tickers: list[str], since: date, traded: bool = False) -> tuple[set[str], set[str]]:
    """``(priced, unknown)``: the ``tickers`` with a bar on or after ``since`` in the raw Alpaca or Yahoo bar Parquet
    (``traded``: a bar with a volume), and those no source can speak for, because a source that stopped is no evidence
    that a name did. All of them while Alpaca, which answers on every session, has no bar since then
    (without Alpaca files, Yahoo); and while Yahoo, which is asked for the few names Compustat does not price, stands
    more than :data:`YAHOO_LAG` days behind Alpaca, the ones it holds a file of."""
    root = base.parquet_root()
    stored = list((root / "alpaca" / "bars").glob("date=*/part-0.parquet"))
    alpaca = [f for f in stored if f.parent.name[5:] >= since.isoformat()]
    yahoo = sorted((root / "yfinance" / "bars").glob("ticker=*/part-0.parquet"))
    wanted = {str(t).strip().upper() for t in tickers if str(t or "").strip()}
    files_of = {name: files for name, files in (("alpaca", alpaca), ("yahoo", yahoo)) if files}
    seen: list[tuple[str, str, bool, date]] = []
    if files_of:
        bars = " UNION ALL ".join(
            f"SELECT '{name}' AS source, ticker, session_date, {'volume > 0' if traded else 'TRUE'} AS counts "
            f"FROM read_parquet([{', '.join(base.sql_path(f) for f in files)}], union_by_name = true) "
            f"WHERE session_date >= DATE '{since.isoformat()}'" for name, files in files_of.items())
        con = base.scratch_con()
        try:
            seen = con.execute("SELECT source, ticker, coalesce(bool_or(counts), FALSE), max(session_date) "
                               f"FROM ({bars}) GROUP BY 1, 2").fetchall()
        finally:
            con.close()
    newest: dict[str, date] = {}
    for source, _, _, day in seen:
        newest[source] = max(day, newest.get(source, day))
    priced = {t for _, t, counts, _ in seen if counts and t in wanted}
    if "alpaca" not in newest and (stored or "yahoo" not in newest):
        unknown = wanted
    elif "yahoo" in newest and newest["yahoo"] >= newest.get("alpaca", since) - timedelta(days=YAHOO_LAG):
        unknown = set()
    else:
        unknown = {f.parent.name[7:].upper() for f in yahoo} & wanted
    return priced, unknown - priced


def _dead_funds(etfs: list[dict], live: list[dict] | None, as_of: date) -> set[str]:
    """The funds that are no members because they no longer trade (avo, 2 Dec 2026): AUM from N-CEN only
    (``aum_source`` ``ncen_series``), no 20-session Compustat volume, and no Alpaca or Yahoo bar in :data:`DEAD_DAYS`.
    Measured on 2 Dec 2026: the 2025 BulletShares and iBonds funds, the Putnam ETFs that stopped in June, AEMS, ERNZ,
    RSHO and PCGG. A fund priced by Compustat has a volume and is never asked here. While a bar source is out
    (``unknown`` of :func:`priced_since`), a member stays and a fund that is no member does not come in."""
    cand = [e["ticker"] for e in etfs if e.get("aum_source") == "ncen_series" and e["adv_usd_20d"] is None]
    if not cand:
        return set()
    priced, unknown = priced_since(cand, as_of - timedelta(days=DEAD_DAYS))
    members = None if live is None else {r["ticker"] for r in live}
    return set(cand) - priced - (unknown if members is None else unknown & members)


def _form_25(ciks: dict[str, str | None], since: date, as_of: date) -> set[str]:
    """The tickers of ``{ticker: cik}`` whose company's stored filing list holds a Form 25 (the notice that takes a
    security off an exchange) filed from ``since`` to ``as_of``. No list, or one that cannot be read, is none."""
    out = set()
    con = base.scratch_con()
    try:
        for ticker, cik in ciks.items():
            path = base.parquet_root() / "sec" / "filings" / f"cik={norm_cik(cik)}" / "filings.parquet"
            if not path.exists():
                continue
            try:
                if con.execute(f"SELECT count(*) FROM read_parquet({base.sql_path(path)}) WHERE form IN ('25', '25-NSE') "
                               "AND filing_date BETWEEN ? AND ?", [since, as_of]).fetchone()[0]:
                    out.add(ticker)
            except duckdb.Error as exc:         # one broken list is "no stored list", never a failed spine build
                logger.warning("filing list of CIK %s unread: %s", cik, exc)
    finally:
        con.close()
    return out


def _first_listed(con: duckdb.DuckDBPyConnection) -> dict[str, date]:
    """``{ticker: day}`` of the first stored SEC list that holds the ticker under the company that has it now."""
    return dict(con.execute("SELECT s.ticker, min(h.source_as_of) FROM security s JOIN stg_sec_all h "
                            "ON h.ticker = s.ticker AND h.cik = s.cik "
                            "WHERE h.source_as_of IS NOT NULL GROUP BY 1").fetchall())


def _untraded_stocks(stocks: list[dict], live: list[dict] | None, as_of: date,
                     first_listed: dict[str, date]) -> tuple[dict[str, str], set[str]]:
    """``({ticker: why}, shown)`` of the stocks that are no members because they do not trade (#3320, avo 29 Dec 2026):
    no trade in Compustat's newest :data:`UNTRADED_SESSIONS` sessions, or in its newest
    :data:`DELISTED_SESSIONS` when a Form 25 is filed. A trade is a day with a volume, in Compustat (by the security or
    its ticker), Alpaca or Yahoo: Compustat and Yahoo go on pricing a halted stock without one (SVA, halted since
    February 2019, had a Yahoo day in November 2026).

    A Form 25 alone says little: it may be for a warrant, a note or another exchange (59 of the 66 members with one in
    60 days traded on). A stock that first entered less than :data:`DEAD_DAYS` days ago is not asked: it may not trade
    yet (#3009: RZRA, TRCX), nor one whose company is that new on the ticker (``first_listed``). The first day comes
    from the changes table too. A stock that left by this rule stays out until its first trade, in Compustat, which
    prices members and others alike, or in Alpaca or Yahoo. A session is a day with at least half of Compustat's usual
    number of trades, so a day that is only half loaded is none. No member is dropped with fewer sessions than that in
    Compustat's files, nor while Alpaca or Yahoo is out and could speak for it (:func:`priced_since`).

    ``shown`` are the ones with no trade in the :data:`UNTRADED_SESSIONS` that Compustat still prices in the newest:
    the stock is silent, not the file. Not one that leaves by its Form 25: five days without volumes may be the
    file's. Of the others, when more than :data:`MAX_UNPRICED` members would leave at once, none does (``rows``).

    shortcut: Yahoo and Alpaca are asked for members and the watch list only, so a dropped stock off that list comes
    back by Compustat's trade or a manual add; one that trades only where the Compustat pull does not look (never on a
    big exchange) needs the add."""
    members = {r["ticker"] for r in live or []}
    came = [(r["ticker"], r["entered_on"]) for r in live or []]
    left: dict[str, tuple[date, str]] = {}                      # left by this rule and not back since -> when and why
    for r in sorted(stage.live_rows(CHANGES, ["ticker", "change", "reason", "as_of"]) or [],
                    key=lambda r: (r["as_of"] or date.min, r["change"] == LEFT)):
        t, why = r["ticker"], str(r["reason"] or "")
        if r["change"] == ENTERED:
            came.append((t, r["as_of"]))
            left.pop(t, None)
        elif r["as_of"] is not None and t not in members and why.startswith((NO_TRADE, FORM_25)):
            left[t] = (r["as_of"], why)
    long_ago = as_of - timedelta(days=DEAD_DAYS)
    old = {t for t, day in came if day is not None and day <= long_ago and first_listed.get(t, date.min) <= long_ago}
    files = etf_mod.secd_files(as_of)
    cand = [s for s in stocks if s["ticker"] in old]
    still_out = {s["ticker"]: left[s["ticker"]][1] for s in cand if s["ticker"] in left}
    if not cand or not files:
        return still_out, set()
    priced = (f"FROM read_parquet([{', '.join(base.sql_path(f) for f in files)}], union_by_name = true) "
              f"WHERE {secd.PRICED} AND datadate <= DATE '{as_of.isoformat()}'")
    keys_sql = "gvkey || ':' || iid, replace(upper(tic), '.', '-')"
    con = base.scratch_con()
    try:
        days = [d for (d,) in con.execute(
            f"SELECT datadate FROM (SELECT datadate, count(*) AS n {priced} AND cshtrd > 0 GROUP BY 1) "
            f"QUALIFY n >= median(n) OVER () / 2 ORDER BY 1 DESC LIMIT {UNTRADED_SESSIONS}").fetchall()]
        if len(days) < UNTRADED_SESSIONS:
            return still_out, set()
        last: dict[str, date] = {}                              # a security and a ticker -> its last trade
        for *keys, day in con.execute(
                f"SELECT {keys_sql}, max(datadate) {priced} AND cshtrd > 0 GROUP BY 1, 2").fetchall():
            last.update({k: max(day, last.get(k, day)) for k in keys if k})
        seen = {k for row in con.execute(f"SELECT DISTINCT {keys_sql} {priced} AND datadate >= ?",
                                         [days[DELISTED_SESSIONS - 1]]).fetchall() for k in row if k}
    finally:
        con.close()

    def keys_of(s: dict) -> tuple[str, str]:
        return s["ticker"], f"{s['gvkey']}:{s['iid']}"

    def quiet(since: date) -> list[dict]:
        return [s for s in cand if all(last.get(k, date.min) < since for k in keys_of(s))]

    long, short = quiet(days[-1]), quiet(days[DELISTED_SESSIONS - 1])
    # A name may trade on for weeks after its Form 25, so the form is looked for that much before the sessions.
    filed = _form_25({s["ticker"]: s["cik"] for s in short}, days[-1] - timedelta(days=FORM_25_BEFORE), as_of)
    # A Form 25 is looked for in a window that moves on, so a stock that left by one stays out by the change row itself.
    # Its last trade then was more than DELISTED_SESSIONS days before it left; a later one brings it back.
    out = {}
    for s in cand:
        t = s["ticker"]
        if t in left:
            back = left[t][0] - timedelta(days=DELISTED_SESSIONS)
            if all(last.get(k, date.min) < back for k in keys_of(s)):
                out[t] = left[t][1]
    # One that is still asked (the watch list) may trade where Compustat does not look. A trade older than the sessions
    # has brought it back in its own time, so the many that left long ago are one question.
    asked_since = {t: max(left[t][0], days[-1]) for t in out}
    for day in sorted(set(asked_since.values())):
        for t in priced_since(sorted(t for t in asked_since if asked_since[t] == day), day, traded=True)[0]:
            del out[t]
    for tickers, since, why in (
            (sorted(filed), days[DELISTED_SESSIONS - 1], f"{FORM_25}, no trade in {DELISTED_SESSIONS} sessions"),
            ([s["ticker"] for s in long], days[-1], f"{NO_TRADE} in {UNTRADED_SESSIONS} sessions")):
        traded, unknown = priced_since(tickers, since, traded=True) if tickers else (set(), set())
        out.update({t: why for t in tickers if t not in traded and not (t in unknown and t in members)})
    return out, {s["ticker"] for s in cand if out.get(s["ticker"], "").startswith(NO_TRADE)
                 and any(k in seen for k in keys_of(s))}


def _rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[dict]:
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _normalise(manual: tuple[list[dict], list[dict]]) -> tuple[list[dict], list[dict]]:
    """The manual lines with their tickers upper-cased and the blank ones dropped, whoever handed them over: a
    caller that read the file itself, or a test that wrote the lines in place."""
    return tuple([{**r, "ticker": str(r.get("ticker") or "").strip().upper()}
                  for r in side if str(r.get("ticker") or "").strip()] for side in manual)


def _money(value: float) -> str:
    return f"{value / 1e6:,.1f}M USD"


def rows(ctx: base.RunContext, con: duckdb.DuckDBPyConnection, rules: Rules | None = None,
         manual: tuple[list[dict], list[dict]] | None = None, listed: dict[str, str] | None = None,
         stock_filter: StockFilter | None = None,
         numbers: tuple[dict[str, tuple[float | None, float | None]], date] | None | str = "live",
         ) -> tuple[list[dict], list[dict], list[tuple[str, str, str]]]:
    """``(my_universe rows, my_universe_changes rows, issues)`` from the ``security`` and ``etf`` tables of ``con``.

    ``rules`` and ``manual`` default to the two files and ``listed`` to :func:`listed_etfs`; a test passes its
    own; ``stock_filter`` defaults to :func:`load_stock_filter` and ``numbers`` (``"live"``) to
    :func:`stock_numbers` of the kept stocks. The changes are the live file's rows
    carried forward plus today's diff against the live ``my_universe`` (every name entered when there is none).
    """
    rules = rules if rules is not None else load_rules()
    adds, removes = _normalise(manual if manual is not None else load_manual())
    as_of = ctx.as_of or date.today()
    live = stage.live_rows(TABLE, [c for c, _ in SCHEMA])
    issues: list[tuple[str, str, str]] = []
    kept: dict[str, dict] = {}
    undecided: list[str] = []

    def row(src: dict, kind: str, rule: str, reason: str) -> dict:
        return {"ticker": src["ticker"], "kind": kind, "security_type": src.get("security_type") or ETF,
                "name": src.get("name"), "exchange": src.get("exchange"), "tier": src.get("tier"),
                "rule": rule, "reason": reason, "aum": src.get("aum"), "aum_as_of": src.get("aum_as_of"),
                "adv_usd_20d": src.get("adv_usd_20d"), "entered_on": as_of, "source": src.get("source"),
                "source_as_of": src.get("source_as_of"), "fetched_at": src.get("fetched_at"),
                "run_id": ctx.run_id, **dict.fromkeys(FILTER_COLUMNS)}

    stocks = _stocks(con, rules)
    untraded, shown = _untraded_stocks(stocks, live, as_of, _first_listed(con))
    leaving = untraded.keys() & {r["ticker"] for r in live or []} - shown
    if len(leaving) > MAX_UNPRICED:                 # one that left before stays out: it needs a trade to come back
        issues.append(("my_universe_stock_unpriced", "short_file",
                       f"{len(leaving)} members without a trade would leave at once: a price file is short, "
                       "so none of them leaves until it is looked at"))
        untraded = {t: why for t, why in untraded.items() if t not in leaving}
    if untraded:
        issues.append(("my_universe_stock_unpriced", STOCK,
                       f"{len(untraded)} stocks that do not trade are no members: "
                       + ", ".join(f"{t} ({why})" for t, why in sorted(untraded.items())[:MANY])
                       + (f" and {len(untraded) - MANY} more" if len(untraded) > MANY else "")))
    for s in stocks:
        if s["ticker"] in untraded:
            continue
        kept[s["ticker"]] = row(s, STOCK, "stock", f"tier {s['tier']}, {s['security_type']}")
    etfs = _etfs(con, rules)
    dead = _dead_funds(etfs, live, as_of)
    etfs = [e for e in etfs if e["ticker"] not in dead]
    if dead:
        issues.append(("my_universe_etf_dead", ETF,
                       f"{len(dead)} ETFs whose AUM is N-CEN's only and that no price source has a bar of in "
                       f"{DEAD_DAYS} days are no members: " + ", ".join(sorted(dead)[:MANY])
                       + (f" and {len(dead) - MANY} more" if len(dead) > MANY else "")))
    renamed = _renamed(live, etfs)
    for e in etfs:
        aum, adv = e["aum"], e["adv_usd_20d"]
        if aum is not None and aum >= rules.etf_aum_floor:
            rule, reason = "etf_aum", f"AUM {_money(aum)}"
        elif adv is not None and adv >= rules.etf_adv_floor:
            rule = "etf_adv"
            reason = ("no AUM" if aum is None else f"AUM {_money(aum)}") + f"; 20-session dollar volume {_money(adv)}"
        elif aum is None and adv is None:
            undecided.append(e["ticker"])
            continue
        else:
            continue
        if e["ticker"] in kept:
            issues.append(("my_universe_both_kinds", e["ticker"],
                           f"the stock rule and {rule} both claim it; kept as the stock"))
            continue
        kept[e["ticker"]] = row(e, ETF, rule, reason)
    # The exit floors (SP6): a fund the numeric rules let in stays until a present number is under both exit floors.
    was = {r["ticker"]: r["rule"] for r in live or [] if r.get("rule") in ("etf_aum", "etf_adv")}
    was.update({new: was[old] for new, old in renamed.items() if old in was})     # a rename keeps its floor
    for e in etfs:
        aum, adv = e["aum"], e["adv_usd_20d"]
        if e["ticker"] in was and e["ticker"] not in kept and (
                (aum is not None and aum >= rules.etf_aum_exit_floor)
                or (adv is not None and adv >= rules.etf_adv_exit_floor)):
            kept[e["ticker"]] = row(e, ETF, was[e["ticker"]], "held above the exit floor: "
                                    + ("no AUM" if aum is None else f"AUM {_money(aum)}")
                                    + ("" if adv is None else f"; 20-session dollar volume {_money(adv)}"))

    _no_volume_source(con, live)
    held = _hold_lost_volume(live, etfs, kept, undecided)

    known = {r["ticker"]: r for r in _rows(con, "SELECT ticker, security_type, name, exchange, tier, source, "
                                                "source_as_of, fetched_at FROM security")}
    known_etf = {r["ticker"]: r for r in _rows(con, "SELECT ticker, name, aum, aum_as_of, adv_usd_20d, source, "
                                                    f"source_as_of, fetched_at, series_id, gvkey "
                                                    f"FROM {etf_mod.TABLE}")}
    vanished = _hold_vanished_row(live, known_etf, kept, set(renamed.values()), set(known), as_of)
    removed = {r["ticker"] for r in removes}
    listed = listed if listed is not None else listed_etfs()
    # rule E only ever adds: a fund that entered on a list and has since left it stays, on its live reason
    was_listed = {r["ticker"]: r["reason"] for r in live or [] if r.get("rule") == JOB_LIST}
    for ticker in sorted({**was_listed, **listed}):
        if ticker not in kept and ticker in known_etf:
            kept[ticker] = row(known_etf[ticker], ETF, JOB_LIST, listed.get(ticker) or was_listed[ticker])
    unknown = sorted(t for t in listed if t not in kept and t not in known_etf and t not in removed)
    if unknown:
        issues.append(("my_universe_list_unknown", ETF,
                       f"{len(unknown)} funds on a list the jobs read are not in the etf table: "
                       + ", ".join(unknown[:MANY])
                       + (f" and {len(unknown) - MANY} more" if len(unknown) > MANY else "")))
    for line in adds:
        ticker = line["ticker"]
        if ticker in removed:
            continue                                            # a remove of the same ticker wins; reported below
        if ticker in kept:
            continue                                            # the rules already let it in: their row stands
        sec_row, etf_row = known.get(ticker), known_etf.get(ticker)
        # ``security`` holds every ETF of the SEC equity file as an ``etp`` Tier B row (SPY, GLD), so resolving a
        # manual add there first would write a fund as a stock with no AUM. The stock row wins only when its type
        # is one the stock rule itself accepts; an untyped name with no ``etf`` row is still a stock.
        as_stock = sec_row is not None and (etf_row is None
                                            or (sec_row.get("security_type") or "") in rules.stock_types)
        if as_stock:
            kept[ticker] = row(sec_row, STOCK, "manual", line["reason"])
        elif etf_row is not None:
            kept[ticker] = row(etf_row, ETF, "manual", line["reason"])
        else:
            issues.append(("my_universe_manual_unknown", ticker,
                           "a manual add naming a ticker neither security nor etf holds"))
    for line in removes:
        ticker = line["ticker"]
        if ticker in kept:
            kept.pop(ticker)
        elif ticker not in known and ticker not in known_etf:
            issues.append(("my_universe_manual_unknown", ticker,
                           "a manual remove naming a ticker neither security nor etf holds"))

    _one_per_series(con, kept, known_etf)
    # A trust is an ETF-rule name by its etf row today, whichever path kept it (rule, exit floor, list, hand, hold).
    trusts = {t for (t,) in con.execute(f"SELECT ticker FROM {etf_mod.TABLE} WHERE {etf_mod.TRUST_SQL}").fetchall()}
    for r in kept.values():
        if r["kind"] == ETF and r["ticker"] in trusts:
            r["kind"] = TRUST
    stock_filter = stock_filter if stock_filter is not None else load_stock_filter()
    if numbers == "live":
        numbers = stock_numbers([t for t, r in kept.items() if r["kind"] == STOCK])
        if numbers is None:
            ctx.notes.append("stock filter: no readable prices file or table, every stock keeps its live flag")
    _flag(kept, live, stock_filter, numbers)
    by_hand = {r["ticker"]: r["reason"] for r in removes if r["ticker"] in removed}
    issues.extend(_undecided_issue(con, undecided, kept, removed))
    issues.extend(_held_issue(held, kept))
    issues.extend(_vanished_issue(vanished, kept))
    out = [kept[t] for t in sorted(kept)]
    same_fund = _same_fund(live, out, known_etf, renamed)
    return out, _changes(out, live, as_of, ctx.run_id, by_hand, renamed, same_fund, untraded), issues


def _live_series() -> dict[str, str]:
    """``{ticker: series_id}`` of the live ``etf`` table: the series a live ``my_universe`` fund had yesterday
    (``my_universe`` itself holds no series, and a schema change was not wanted for it)."""
    return {r["ticker"]: r["series_id"] for r in stage.live_rows(etf_mod.TABLE, ["ticker", "series_id"]) or []
            if r["series_id"]}


def _renamed(live: list[dict] | None, etfs: list[dict]) -> dict[str, str]:
    """``{new ticker: live ticker}`` of each live fund whose series is today on another ticker, and no longer on
    its own (avo's 2A, 24 Nov 2026: SPLG -> SPYM). The new ticker takes the live one's ``entered_on`` and exit
    floor, and the live one leaves as "renamed to" it. A new ticker the live list already holds is no rename."""
    if not live:
        return {}
    series = _live_series()
    now = {e["ticker"]: e["series_id"] for e in etfs if e["series_id"]}
    on = {}
    for t, s in sorted(now.items()):
        on.setdefault(s, t)
    held = {r["ticker"] for r in live}
    return {on[series[r["ticker"]]]: r["ticker"] for r in sorted(live, key=lambda r: r["ticker"])
            if r.get("kind") in FUNDS and series.get(r["ticker"]) in on and now.get(r["ticker"]) != series[r["ticker"]]
            and on[series[r["ticker"]]] not in held}


def _fund_file_etfs(con: duckdb.DuckDBPyConnection) -> set[str]:
    """The SEC fund file's ETF tickers, where the build has staged it (``stg_sec_mf``); empty where it has not."""
    if not con.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'stg_sec_mf'").fetchone()[0]:
        return set()
    return {t for (t,) in con.execute("SELECT ticker FROM stg_sec_mf WHERE is_etf").fetchall()}


def _one_per_series(con: duckdb.DuckDBPyConnection, kept: dict[str, dict], known_etf: dict[str, dict]) -> None:
    """One ``my_universe`` row per ``series_id`` among the kept funds (avo's 2A, 24 Nov 2026: RPSA and RSPA, one
    fund under two etf rows; ``etf_series_id_shared`` names them). The row kept is a hand-added one, else the one
    with a Compustat series (``gvkey``), else the SEC fund file's ticker, else the first ticker."""
    filed = _fund_file_etfs(con)
    by_series: dict[str, list[str]] = {}
    for t, r in kept.items():
        s = (known_etf.get(t) or {}).get("series_id")
        if r["kind"] == ETF and s:
            by_series.setdefault(s, []).append(t)
    for ts in by_series.values():
        first = min(ts, key=lambda t: (kept[t]["rule"] != "manual", not known_etf[t].get("gvkey"), t not in filed, t))
        for t in ts:
            if t != first:
                kept.pop(t)


def _same_fund(live: list[dict] | None, out: list[dict], known_etf: dict[str, dict],
               renamed: dict[str, str]) -> dict[str, str]:
    """``{live ticker: kept ticker}`` of each live fund that left while a kept row carries its series under another
    ticker, a rename aside: the same fund, kept once (:func:`_one_per_series`)."""
    if not live:
        return {}
    series = _live_series()
    now = {known_etf[r["ticker"]]["series_id"]: r["ticker"] for r in out
           if r["ticker"] in known_etf and known_etf[r["ticker"]].get("series_id")}
    kept, gone_by_rename = {r["ticker"] for r in out}, set(renamed.values())
    return {r["ticker"]: now[series[r["ticker"]]] for r in live
            if r["ticker"] not in kept and r["ticker"] not in gone_by_rename and series.get(r["ticker"]) in now}


def _no_volume_source(con: duckdb.DuckDBPyConnection, live: list[dict] | None) -> None:
    """Refuse the build when the live list holds ``etf_adv`` names and **no** ``etf`` row has a dollar volume.

    ``my_universe`` is in ``serving.SHRINKS_BY_CHOICE``, so a shrink does not refuse the swap. Without this check a
    missing or unreadable Compustat ``secd`` Parquet (:func:`etf.adv_usd_20d` then answers nothing) would drop every
    fund that entered on its volume, accept the swap, and write a ``left`` row that no later build can take back. An
    input outage is not a change of the rules, so the build fails and the live file stands.
    """
    if not live or not any(r["rule"] == "etf_adv" for r in live):
        return
    rows_with, rows_total = con.execute(
        f"SELECT count(*) FILTER (WHERE adv_usd_20d IS NOT NULL), count(*) FROM {etf_mod.TABLE}").fetchone()
    if rows_total and not rows_with:
        raise ValueError(
            f"{sum(1 for r in live if r['rule'] == 'etf_adv')} names of the live {TABLE} entered on their "
            f"20-session dollar volume and not one of the {rows_total} etf rows has one now: Compustat's secd "
            f"Parquet gave no volume at all (missing, unreadable or empty). Refusing to drop them; fix the source "
            f"and build "
            f"again, or take them out of {MANUAL_FILE.name} on purpose.")


def _hold_lost_volume(live: list[dict] | None, etfs: list[dict], kept: dict[str, dict],
                      undecided: list[str]) -> list[str]:
    """Carry forward, in ``kept``, every live ``etf_adv`` fund the volume rule can no longer measure, and return
    their tickers; :func:`_held_issue` turns them into the one issue that names them (avo's decision B, #424).

    :func:`_no_volume_source` only sees a source that gave **nothing**, so one fund with a volume used to mask the
    loss of every other: IBIT is on Nasdaq and GLD, SLV, SPY and DIA are not, so an outage of the Arca partitions
    alone passed that check and dropped the Arca funds as if the rules no longer held. ``adv_usd_20d`` is NULL for
    unknown and never for zero (:func:`etf.adv_usd_20d`), so a NULL where the live row had a number is a missing
    measurement, not a fund below the floor, whatever its ``aum`` says (either number lets a fund in since #357).
    A held fund keeps its live row --
    its own numbers, its ``entered_on`` and the ``run_id`` of the build that measured them -- and no ``left`` row is
    written. A volume that is present and under the floor leaves as before, and so does an ``etf_aum`` name: that is
    the AUM's story, not the volume's.

    A ticker the ``etf`` table does not hold at all today is not this guard's case -- there is no row to read a
    NULL volume from -- and :func:`_hold_vanished_row` holds it instead.
    """
    if not live:
        return []
    now = {e["ticker"]: (e["aum"], e["adv_usd_20d"]) for e in etfs}
    held = sorted(r["ticker"] for r in live
                  if r.get("rule") == "etf_adv" and r["ticker"] not in kept
                  and r["ticker"] in now and now[r["ticker"]][1] is None)
    by_ticker = {r["ticker"]: r for r in live}
    for ticker in held:
        kept[ticker] = {c: by_ticker[ticker].get(c) for c, _ in SCHEMA}
        if ticker in undecided:
            undecided.remove(ticker)
    return held


def _hold_vanished_row(live: list[dict] | None, known_etf: dict[str, dict], kept: dict[str, dict],
                       renamed: set[str], known: set[str], as_of: date) -> list[str]:
    """Carry forward, in ``kept``, every live fund the ``etf`` table holds no row for at all today, and return their
    tickers; :func:`_vanished_issue` turns them into the one issue that names them (avo's decision A, #432).

    ``etf`` is the union of Alpha Vantage's listing, N-CEN's ``IS_ETF`` series and the spine's ``etp`` rows, so a
    fund one source alone carries is missing from the table when that source comes back short. ``my_universe`` is in
    ``serving.SHRINKS_BY_CHOICE``, so the swap guard accepts the shrink and the fund gets a ``left`` row in the
    append-only ``my_universe_changes`` that no later build can take back. An input outage is not a change of the
    rules, so the fund is held on its live row -- its own numbers but the AUM below, its ``entered_on`` and the ``run_id`` of the build
    that measured them -- and no ``left`` row is written.

    ``known_etf`` is the **whole** ``etf`` table, not the rule's filtered rows: a fund whose row is there and is
    today flagged an ETN or a CEF is answered by the rule and leaves as it always did. An ``etf_adv`` name is always
    held, as in :func:`_hold_lost_volume`; an ``etf_aum`` one only while Compustat still prices its ticker
    (:func:`etf.etf_series`) and ``security`` (``known``) types it nothing else: QQQ left on 22 Dec 2026 because Alpha
    Vantage's list dropped it for four days (#2757), and a fund that closed stops being priced.
    That fund's AUM is measured again from its shares and close (:func:`etf.shares_x_close`), so the size shown is not
    the one of the day it vanished (#2788); it stays under the floor too (avo, 23 Dec 2026: "fiyatı geldikçe kalsın").
    A ticker in ``renamed`` is no outage: its fund is on its new ticker.
    """
    if not live:
        return []
    out = {r["ticker"]: r.get("rule") for r in live if r["ticker"] not in kept and r["ticker"] not in known_etf
           and r["ticker"] not in renamed}
    priced = etf_mod.etf_series([t for t, rule in out.items() if rule == "etf_aum" and t not in known], as_of)
    gone = sorted(t for t, rule in out.items() if rule == "etf_adv" or t in priced)
    by_ticker = {r["ticker"]: r for r in live}
    for ticker in gone:
        kept[ticker] = {c: by_ticker[ticker].get(c) for c, _ in SCHEMA}
    for ticker, (aum, day) in etf_mod.shares_x_close([t for t in gone if out[t] == "etf_aum"], as_of).items():
        kept[ticker].update(aum=aum, aum_as_of=day, reason=f"AUM {_money(aum)}")
    return gone


def _undecided_issue(con: duckdb.DuckDBPyConnection, undecided: list[str], kept: dict[str, dict],
                     removed: set[str]) -> list[tuple[str, str, str]]:
    """The one issue naming the ETFs the rule cannot judge -- no ``aum`` and no ``adv_usd_20d`` -- and that the
    manual file says nothing about.

    Built here, after the manual adds and removes, and not where ``undecided`` is collected (#444): a fund avo
    removed by hand is gone on purpose and a fund he added is in the list by hand, so in neither case is the rule's
    silence news. Before this the issue was built first and named both, the same asymmetry :func:`_held_issue` was
    moved for.

    **Before N-CEN has answered at all** (no ``aum`` anywhere) nothing is reported, whatever the funds look like:
    with no AUM in the table every fund is trivially undecided, and saying so -- per fund, or even once -- would
    report a missing source as a property of the funds. That is the source's own story, and the plan's rule for a
    source that has never run is one ``source_never_run`` issue instead of thousands of per-name ones.
    """
    named = [t for t in undecided if t not in kept and t not in removed]
    aum_known = int(con.execute(f"SELECT count(*) FROM {etf_mod.TABLE} WHERE aum IS NOT NULL").fetchone()[0])
    if not named or not aum_known:
        return []
    shown = ", ".join(named[:MANY])
    return [("my_universe_etf_undecided", ETF,
             f"{len(named)} ETFs have no AUM in N-CEN and no 20-session dollar volume yet: {shown}"
             + (f" and {len(named) - MANY} more" if len(named) > MANY else ""))]


def _held_issue(held: list[str], kept: dict[str, dict]) -> list[tuple[str, str, str]]:
    """The one issue naming the funds :func:`_hold_lost_volume` held and the manual file did not then remove: a
    fund avo took out by hand is gone on purpose, so the issue does not report it as held."""
    named = [t for t in held if t in kept]
    if not named:
        return []
    shown = ", ".join(named[:MANY])
    return [("my_universe_etf_volume_lost", ETF,
             f"{len(named)} ETFs of the live {TABLE} entered on their 20-session dollar volume and Compustat gives "
             f"them none now, so they are held on their live numbers instead of being dropped: {shown}"
             + (f" and {len(named) - MANY} more" if len(named) > MANY else ""))]


def _vanished_issue(gone: list[str], kept: dict[str, dict]) -> list[tuple[str, str, str]]:
    """The one issue naming the funds :func:`_hold_vanished_row` held and the manual file did not then remove: a
    fund avo took out by hand is gone on purpose, so the issue does not report it as held."""
    named = [t for t in gone if t in kept]
    if not named:
        return []
    shown = ", ".join(named[:MANY])
    return [("my_universe_etf_row_gone", ETF,
             f"{len(named)} ETFs of the live {TABLE} entered on their size or 20-session dollar volume and the etf "
             f"table holds no row for them at all today, so they are held on their live numbers instead of being "
             f"dropped: {shown}"
             + (f" and {len(named) - MANY} more" if len(named) > MANY else ""))]


def _left_reason(ticker: str, was: dict, by_hand: dict[str, str], renamed_to: dict[str, str] | None = None,
                 same_fund: dict[str, str] | None = None, untraded: dict[str, str] | None = None) -> str:
    """Why a name left: the manual file took it out (with avo's own reason, when he wrote one), its fund was renamed
    or is kept once under another ticker (its live series, :func:`_renamed` and :func:`_same_fund`), it does not trade
    (:func:`_untraded_stocks`), or the rules it held under no longer hold."""
    if ticker in by_hand:
        reason = (by_hand[ticker] or "").strip()
        return f"taken out by hand in {MANUAL_FILE.name}" + (f": {reason}" if reason else "")
    if ticker in (renamed_to or {}):
        return f"renamed to {renamed_to[ticker]}"
    if ticker in (same_fund or {}):
        return f"the same fund as {same_fund[ticker]}, kept once under it"
    if ticker in (untraded or {}):
        return untraded[ticker]
    return f"the rules no longer hold (was {was['rule']})"


def _changes(out: list[dict], live: list[dict] | None, as_of: date, run_id: str,
             by_hand: dict[str, str], renamed: dict[str, str] | None = None,
             same_fund: dict[str, str] | None = None, untraded: dict[str, str] | None = None) -> list[dict]:
    """The live file's ``my_universe_changes`` rows, then today's entered and left; ``entered_on`` of a name the
    live list already held is set back to the live row's, in ``out`` itself.

    A name ``by_hand`` holds left because :data:`MANUAL_FILE` removed it, which is the one case where the rules were
    not applied at all, so it says that and carries avo's reason instead of "the rules no longer hold" (#444).
    A rename (``renamed``, new ticker to live one) carries the live ``entered_on`` to the new ticker, and its two
    rows say "renamed to" and "renamed from".
    """
    if live is None:
        return [{"ticker": r["ticker"], "kind": r["kind"], "change": ENTERED, "reason": r["reason"],
                 "as_of": as_of, "run_id": run_id} for r in out]
    before = {r["ticker"]: r for r in live}
    carried = stage.live_rows(CHANGES, [c for c, _ in CHANGES_SCHEMA]) or []
    now = {r["ticker"]: r for r in out}
    renamed = {new: old for new, old in (renamed or {}).items() if new in now and old not in now}
    for r in out:
        was = before.get(r["ticker"]) or before.get(renamed.get(r["ticker"]))
        if was is not None and was["entered_on"] is not None:
            r["entered_on"] = was["entered_on"]
    renamed_to = {old: new for new, old in renamed.items()}
    gone = [{"ticker": t, "kind": b["kind"], "change": LEFT,
             "reason": _left_reason(t, b, by_hand, renamed_to, same_fund, untraded), "as_of": as_of, "run_id": run_id}
            for t, b in sorted(before.items()) if t not in now]
    came = [{"ticker": r["ticker"], "kind": r["kind"], "change": ENTERED,
             "reason": (f"renamed from {renamed[r['ticker']]}; " if r["ticker"] in renamed else "") + r["reason"],
             "as_of": as_of, "run_id": run_id} for r in out if r["ticker"] not in before]
    return list(carried) + gone + came
