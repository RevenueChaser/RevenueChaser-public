"""``wrds/prices``: the price history from WRDS, Compustat's ``comp.secd`` and CRSP's ``crsp.dsf_v2`` from 1993 (CRSP
to 2025), with Compustat's splits (``comp.sec_split``) and dividends (``comp.sec_divid``).

**Compustat is the history** (master plan of 2 Nov 2026, items 1-3; avo, 3 Nov 2026: the whole history and what
comes after from Compustat): ``comp.secd`` from its earliest priced day, 1983-12-30; CRSP (1925-12-31..2025-12-31 on
WRDS) is a narrow fallback, and Alpaca a tester (``prices/serving``). The CRSP column names were read from WRDS's ``information_schema`` on homesrv (1 Nov
2026); Compustat's are as documented. A column the store needs that comes back empty for a whole answer is a
``wrds_column_empty`` run issue.

**No CCM link.** Homesrv's subscription refuses ``crsp_a_ccm`` (run of 30 Oct 2026), so CRSP's rows reach a
security through ``PERMNO_LINK`` at serving time, from columns every ``dsf_v2`` row carries (``hdrcusip``,
``cusip``, ``ticker``); see there for the rule and its measured coverage.

**Attended**, like the spine's WRDS datasets (``spine/wrds.py``): never due, run only from the CLI on the server
(``python -m revenuechaser.rcdata.build backfill wrds/prices``), on the one WRDS worker of the process (one login,
one Duo push). Every query counts as one ``wrds`` call; WRDS publishes no quota, so ``rcdata/caps.py`` gives it no
day cap. A backfill that reaches a cap anyway stops, keeps and serves the years it has, and the next backfill goes on from the first missing one.

**What is asked.** One query per table and calendar year (``year_sql``): ``comp.secd`` on ``COMPUSTAT_EXCHG``
(11, 12, 14: NYSE, NYSE American, Nasdaq; 17 and 21: the Arca listings) and ``comp.sec_divid`` from ``START_YEAR``
(the year of ``COMPUSTAT_START``, 1983-12-30, Compustat's earliest priced day), ``crsp.dsf_v2`` (every share type,
ETFs included) from ``START_YEAR`` to ``CRSP_LAST_YEAR``; ``comp.sec_split`` whole. A
**backfill** asks the snapshot first (the splits the years need), then the years newest first and,
within a year, the three tables; **a partition that exists is skipped** with no query, and a raw file that exists
is typed again rather than asked again (a run killed between the two). The **monthly run** (``fetch``) asks the
last ``REFRESH_YEARS`` years of each table again, and the snapshots when the newest is ``SNAPSHOT_DAYS`` old.

**The chunk and cap math** (measured 1 Nov 2026): ``dsf_v2`` holds 1.69M-2.54M rows a year from 1993 to 2025 (66M in
all, the most in 2025, 11,397 PERMNOs); a year of ``comp.secd`` (2024: 38 MB gzip) took about five minutes to ask on
30 Oct, and WRDS's ``statement_timeout`` is two days, so a year is the chunk. (The 30 Oct "Query interrupted", 31.5
minutes in, came after the run's last raw file: DuckDB's interrupt in the serving build, which the ASOF factor join
fixed, not WRDS.) A backfill from 1993 to 2025 is 33 years of three tables, 99 calls, plus the columns query once a
run and the split snapshot when due. WRDS publishes no call limit, so ``caps.py`` gives it none and a backfill is
not spread over days; a run that is interrupted goes on from the first missing partition.

**Raw**: ``raw/wrds/prices/<table>/year=<Y>/<as_of>.jsonl.gz`` (a snapshot: ``raw/wrds/prices/<table>/
<as_of>.jsonl.gz``), each with the worker's ``.meta.json`` sidecar. **Parquet**: ``parquet/wrds/prices/<table>/
year=<Y>/part-0.parquet`` (a snapshot: ``.../snapshot=<as_of>/part-0.parquet``); a refresh replaces the year whole,
and first keeps every bar value it replaces or drops (``secd`` and ``dsf``: open, high, low, close, volume) in
``parquet/wrds/prices/revisions/<table>/year=<Y>/part-<run_id>.parquet`` (``price_revision`` in the served file).

**Without CRSP.** A subscription that holds Compustat but not CRSP answers a CRSP query with PostgreSQL's
``InsufficientPrivilege`` (``spine/wrds.PermissionRefused``). The run then skips CRSP: the refusal is a
``wrds_no_access`` issue keyed by the schema and a run note, every later CRSP query of the run is skipped unasked,
and the history is Compustat's (``secd`` bars with ``cshoc`` shares, so the caps; ``sec_divid``; ``sec_split``). No
file is left for the refused query, so the next backfill asks it once again and a subscription that gains CRSP is
picked up. The CRSP rows of ``wrds_price_diff`` then count no session. A refused Compustat table, and every other
error, still fails the run.

**The columns first.** The first query of a run that asks anything is ``information_schema.columns`` for the four
tables (``fundamentals/wrds_fund.catalog``, the columns this login can read; one ``wrds`` call, the same login, so no
second Duo): a Compustat table the login cannot read, or a column a query names that WRDS lacks (``ASKED_COLUMNS``,
``exchg`` among them), fails the run before any data is asked; a CRSP table missing from it, or a CRSP column it
lacks, is skipped as above.

**Served** by ``prices/serving``: the bars (``COMP_BARS`` only -- a ``CRSP_BARS`` row is staged for the cross-check
and never served, avo 4 Nov 2026), the actions (``ACTIONS_SQL``; an Alpaca action of the same kind and day
winning, and one of the same kind within ``SPLIT_SAME_DAYS`` days for a split, #268), the revisions, and the
difference report ``wrds_price_diff`` (``COMPARISONS``). Compustat's own adjusted
return is ``COMP_RETURN``: ``prccd / ajexdi * trfd`` over the previous session's; its splits are ``comp.sec_split``'s
and, where that has none, a change of ``ajexdi`` (``AJEXDI_SPLITS``).

**Adjustment.** A served bar is nominal and the factors are applied on read from ``corporate_action``. Before
Alpaca's action window the only actions are Compustat's, keyed ``gvkey:iid`` or a security's ``GVKEY_ALIAS`` (an ETF
the spine names by FIGI whose CUSIP Compustat holds). A CRSP close is read ``abs(dlyprc)`` (a negative price is
CRSP's bid/ask midpoint) for the difference report; ``dlycumfacpr`` is the split cross-check and ``dlyorddivamt``
the dividend behind ``dlyret``.
"""
from __future__ import annotations

import tempfile
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from ... import caps, retried_issues, serving
from .. import base, secd
from ..fundamentals import wrds_fund
from ..spine import wrds
from . import KIND, incremental, stage, universe

NAME = "wrds/prices"
COLUMN_EMPTY = "wrds_column_empty"                       # closed when a later answer has the column (#3485)
COMPUSTAT, CRSP = "wrds/compustat", "wrds/crsp"          # the bar sources in ``price_bar_daily``
# Compustat is the one primary source (master plan of 2 Nov 2026, item 1): the history starts on the earliest
# priced ``comp.secd`` day, measured on homesrv (priced rows 1983-12-30..2026-10-30), and every yearly table from
# that year, so CRSP's fallback rows (``serving``) reach as far back.
COMPUSTAT_START = date(1983, 12, 30)
START_YEAR = COMPUSTAT_START.year
# ``comp.secd``'s exchanges: NYSE, NYSE American, Nasdaq (11, 12, 14, the spine's ``US_EXCHG``), NYSE Arca (17) and
# BATS BZX (21), where the ETFs the old filter dropped are filed (comp_na_daily_all.r_ex_codes, master plan item 1).
COMPUSTAT_EXCHG = (11, 12, 14, 17, 21)
# The exchanges whose days are served (``SECD_LISTED``): the asked ones and 24, read as NYSE Texas. Measured on
# homesrv, 24 Nov 2026: DDS, ET, SUN, USAC, CECO, IBOC, OBK, TXCP, SUNC and CFR (Texas companies, Tier A) moved to
# 24 on 5-19 Oct 2026 and had no served bar since (review of the prices day, 24 Nov 2026). Compustat's code list is
# not stored here, so 24's name is a reading of those ten, not a lookup.
# shortcut: the pull still asks only COMPUSTAT_EXCHG (a change of it re-asks every secd year): a name listed only
# on 24, with no earlier history on a listed exchange, is not fetched; add 24 there with the next monthly refresh.
SERVED_EXCHG = COMPUSTAT_EXCHG + (24,)
# The added exchanges' secd rows over every year (the coordinator's WRDS access inventory, 3 Nov 2026, from
# comp_na_daily_all.r_ex_codes and a count): the dry run prints them beside its own estimate.
ARCA_BATS = {17: ("NYSE Arca", 7_500_000), 21: ("BATS BZX", 1_700_000)}
# The dry run reports the years through this one apart (the history before the store's 2010-2025 partitions).
EARLY_LAST_YEAR = 2009
CRSP_LAST_YEAR = 2025                                    # the CRSP subscription's last year
REFRESH_YEARS = 2
# #1413 P-B: the daily refresh asked the last two years whole every day (median 31.5 minutes; 18 minutes on 5 Dec
# 2026). A year before the current one is asked again only once its partition is this many days old, and always in
# January, when the last sessions of December are still arriving into that year's partition.
OLDER_YEAR_REFRESH_DAYS = 28
SNAPSHOT_DAYS = 30
# CRSP's ``shrout`` is in thousands of shares (CRSP's documentation; not read from WRDS here).
CRSP_SHARES_UNIT = 1000
RAW_SUFFIX = ".jsonl.gz"
# The Parquet step's own DuckDB cap. It needs one of its own because the step **materialises a whole year**
# (``CREATE TABLE new AS ...``, and ``_revisions``' ``old`` beside it), and an in-memory DuckDB cannot spill a
# table it holds: only an operator's intermediates go to ``temp_directory``, so the table stays resident whatever
# ``memory_limit`` says. Measured on homesrv 27 Nov 2026, converting two ``secd`` partitions in the in-memory
# connection: 1.98 GiB of **anon** memory in one process against 0.20 GiB of page cache, a sawtooth climbing to
# ~1.9 GB per partition, and no spill even with the limit at 1278MB. The step is file-backed here instead, so the
# year lives on the scratch disk and the cap governs buffers that can actually be evicted. 1GB follows ``nport``,
# the other step that types millions of rows into a throwaway database (#1100).
CONVERSION_MEMORY_LIMIT = "1GB"
#: The scratch folder's prefix, so a killed run's leftovers are recognisable.
CONVERSION_SCRATCH = "wrds-prices-convert-"
PROVENANCE = [("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]

SECD = [("gvkey", "TEXT"), ("iid", "TEXT"), ("datadate", "DATE"), ("tic", "TEXT"), ("cusip", "TEXT"),
        ("curcdd", "TEXT"), ("prccd", "DOUBLE"), ("prcod", "DOUBLE"), ("prchd", "DOUBLE"), ("prcld", "DOUBLE"),
        ("cshtrd", "DOUBLE"), ("cshoc", "DOUBLE"), ("ajexdi", "DOUBLE"), ("trfd", "DOUBLE"), ("exchg", "INTEGER"),
        # The day's distributions, on the secd row itself (the coordinator's WRDS column list, master plan Part C): one
        # Compustat source for the dividends, ``comp.sec_divid`` only their fallback. divrc, cheqv and capgn are kept,
        # not served on their own: ``div = divd + divsp + capgn`` (so capgn reaches the store inside ``div``), ``divrc``
        # repeats ``divsp`` (10,721 of 10,755 rows), and ``cheqv`` is set mostly where ``div`` is NULL, so it is not served.
        ("curcddv", "TEXT"), ("div", "DOUBLE"), ("divd", "DOUBLE"), ("divsp", "DOUBLE"), ("divrc", "DOUBLE"),
        ("cheqv", "DOUBLE"), ("capgn", "DOUBLE")]
# The secd columns a partition asked before them lacks: read as NULL until the year is asked again (``_current``).
SECD_ADDED = ("curcddv", "div", "divd", "divsp", "divrc", "cheqv", "capgn")
# ``hdrcusip`` (8 characters, the PERMNO's newest CUSIP), ``cusip`` (the date's) and ``ticker`` (the date's) feed
# ``PERMNO_LINK``; ``dlycumfacpr`` / ``dlycumfacshr`` (CRSP's cumulative price and share factors) and
# ``dlyorddivamt`` (the ordinary dividend going ex that day) are kept, not served yet: they let CRSP's own splits
# and dividends be read later without asking 33 years again.
DSF = [("permno", "TEXT"), ("dlycaldt", "DATE"), ("dlyprc", "DOUBLE"), ("dlyopen", "DOUBLE"), ("dlyhigh", "DOUBLE"),
       ("dlylow", "DOUBLE"), ("dlyvol", "DOUBLE"), ("dlyret", "DOUBLE"), ("shrout", "DOUBLE"), ("hdrcusip", "TEXT"),
       ("cusip", "TEXT"), ("ticker", "TEXT"), ("dlycumfacpr", "DOUBLE"), ("dlycumfacshr", "DOUBLE"),
       ("dlyorddivamt", "DOUBLE")]
DIVID = [("gvkey", "TEXT"), ("iid", "TEXT"), ("datadate", "DATE"), ("div", "DOUBLE"), ("divd", "DOUBLE"),
         ("divsp", "DOUBLE"), ("curcddv", "TEXT"), ("paydate", "DATE"), ("recorddate", "DATE")]
SPLIT = [("gvkey", "TEXT"), ("iid", "TEXT"), ("datadate", "DATE"), ("split", "DOUBLE")]
# CRSP's delisting table (CIZ; measured on homesrv 22 Nov 2026, #1293: 29,833 rows, one per PERMNO, 1926-02-24 to
# 2025-12-30), asked whole: the delisting day, its price and return, the reason it stopped trading, and what the
# name became. The legacy dsedelist ends 2024-12-31 and is not asked.
#
# The type codes *are* documented, which is why they are asked now (#1293 measured it): CRSP ships its own code book
# in the same schema -- ``crsp_a_stock.metaflagtype`` (62 flag types) and ``crsp_a_stock.metaflaginfo`` (774 values,
# ``flagtype``, ``flagvalue``, ``flagdesc``), and the columns carry CRSP's names as Postgres comments. The flag types
# here: ``delactiontype`` = CD (MER merger, GDR dropped, GLI liquidation, GEX exchange, LOS lost source),
# ``delreasontype`` = DR (the finer reason: BKPY bankruptcy, LP low price, INSC insufficient capital, MVOT moved to
# OTC, ...), ``delstatustype`` = CS (FPAY/VCL final, the N* codes pending or none, so a return that is not final yet),
# ``delpaymenttype`` = PT, ``delretmisstype`` = RM, ``deldistype`` = CI, ``deldtprcflg`` / ``delnextprcflg`` = PC.
# Every one of the 79 values the table holds is in the code book. ``N/A`` is a real value there, not a NULL (and RM
# spells it ``NA``), so the codes are kept as text exactly as they come; a plain-words label is derived in serving,
# never here (coordinator, 21 Nov 2026: the raw code stays the single source).
DELIST = [("permno", "TEXT"), ("delistingdt", "DATE"), ("deldtprc", "DOUBLE"), ("deldtprcflg", "TEXT"),
          ("delactiontype", "TEXT"), ("delstatustype", "TEXT"), ("delreasontype", "TEXT"),
          ("delpaymenttype", "TEXT"), ("delpermno", "TEXT"), ("delpermco", "TEXT"), ("delret", "DOUBLE"),
          ("delretmisstype", "TEXT"), ("delnextdt", "DATE"), ("delnextprc", "DOUBLE"), ("delnextprcflg", "TEXT"),
          ("delamtdt", "DATE"), ("deldivamt", "DOUBLE"), ("deldistype", "TEXT"), ("deldlydt", "DATE")]
# The columns the 4-column snapshots on disk lack: read as NULL, with a warning, until the snapshot is asked again
# (``SNAPSHOT_DAYS``). ``stkdelists`` is one query, so that is the next monthly run, not a backfill.
DELIST_ADDED = tuple(c for c, _ in DELIST if c not in ("permno", "delistingdt", "deldtprc", "delret"))
REVISION = [("source", "TEXT"), ("security_key", "TEXT"), ("session_date", "DATE"), ("symbol", "TEXT"),
            ("open", "DOUBLE"), ("high", "DOUBLE"), ("low", "DOUBLE"), ("close", "DOUBLE"), ("volume", "DOUBLE"),
            ("fetched_at", "DOUBLE"), ("run_id", "TEXT"), ("revised_at", "DOUBLE"), ("revised_by", "TEXT")]

_EXCHG = ", ".join(str(e) for e in COMPUSTAT_EXCHG)
_SERVED = ", ".join(str(e) for e in SERVED_EXCHG)
# table -> its spec. ``date``: the column a year's query ranges over (None: asked whole, as a snapshot).
# ``needed``: the columns the store's numbers come from (an answer with rows and none of them is a run issue).
# ``bar``: the source label and the (security key, symbol, open, high, low, close, volume) columns of a bar
# table, for the revisions.
TABLES: dict[str, dict] = {
    "secd": {"wrds": "comp.secd", "schema": SECD, "key": ["gvkey", "iid", "datadate"], "date": "datadate",
             "last_year": None, "needed": ("prccd", "ajexdi", "trfd", "cshoc"),
             # secd.exchg is today's code (homesrv, 3 Nov 2026): a security listed once on one of the exchanges
             # (comp.sec_idhist EXCHG) is asked whatever its code now; ``SECD_LISTED`` keeps its listed days.
             "sql": ("SELECT " + ", ".join(c for c, _ in SECD) + " FROM comp.secd WHERE {range} "
                     "AND (exchg IN (" + _EXCHG + ") OR (gvkey, iid) IN (SELECT gvkey, iid FROM comp.sec_idhist "
                     "WHERE item = 'EXCHG' AND itemvalue IN (" + ", ".join(f"'{e}'" for e in COMPUSTAT_EXCHG)
                     + ")))"),
             "bar": (COMPUSTAT, "gvkey || ':' || iid", universe.norm("tic"), "prcod", "prchd", "prcld",
                     "prccd", "cshtrd")},
    "dsf": {"wrds": "crsp.dsf_v2", "schema": DSF, "key": ["permno", "dlycaldt"], "date": "dlycaldt",
            "last_year": CRSP_LAST_YEAR, "needed": ("dlyprc", "dlyret", "shrout", "hdrcusip", "ticker"),
            "sql": ("SELECT " + ", ".join(c for c, _ in DSF) + " FROM crsp.dsf_v2 WHERE {range}"),
            "bar": (CRSP, "permno", "CAST(NULL AS TEXT)", "dlyopen", "dlyhigh", "dlylow", "abs(dlyprc)", "dlyvol")},
    # Every query names its columns (never ``SELECT *``): the schema's, checked against WRDS's catalog first.
    "sec_divid": {"wrds": "comp.sec_divid", "schema": DIVID, "key": ["gvkey", "iid", "datadate"], "date": "datadate",
                  "last_year": None, "needed": ("divd",),
                  "sql": "SELECT " + ", ".join(c for c, _ in DIVID) + " FROM comp.sec_divid WHERE {range}"},
    "sec_split": {"wrds": "comp.sec_split", "schema": SPLIT, "key": ["gvkey", "iid", "datadate"], "date": None,
                  "needed": ("split",), "sql": "SELECT " + ", ".join(c for c, _ in SPLIT) + " FROM comp.sec_split"},
    "stkdelists": {"wrds": "crsp_a_stock.stkdelists", "schema": DELIST, "key": ["permno", "delistingdt"],
                   "date": None, "needed": ("delistingdt",),
                   "sql": "SELECT " + ", ".join(c for c, _ in DELIST) + " FROM crsp_a_stock.stkdelists"},
}
YEARLY = ("secd", "dsf", "sec_divid")
SNAPSHOTS = ("sec_split", "stkdelists")
# CRSP's table: a subscription without CRSP answers it with a permission refusal, and the history is then
# Compustat's alone (``_skip_crsp``).
CRSP_TABLES = ("dsf", "stkdelists")
# The WRDS columns each query names (its SELECT list and filters), checked against ``information_schema.columns``
# before any data is asked (``_check_columns``): a name WRDS does not have fails the run on that one query, not on a
# data query after the Duo push.
ASKED_COLUMNS = {"secd": [c for c, _ in SECD], "dsf": [c for c, _ in DSF],
                 "sec_divid": [c for c, _ in DIVID], "sec_split": [c for c, _ in SPLIT],
                 "stkdelists": [c for c, _ in DELIST]}
STAGING = {"secd": "stg_wrds_secd", "dsf": "stg_wrds_dsf", "sec_divid": "stg_wrds_divid",
           "sec_split": "stg_wrds_split", "stkdelists": "stg_wrds_delist"}

# Compustat's adjusted price and its day return (WRDS: total return = (prccd / ajexdi * trfd) over the previous
# day's, minus 1), over a window ``w`` of one security by date. Measured on homesrv against CRSP's ``dlyret`` on
# dividend days: p95 difference 0.000055 %, where the price-only return misses by 1.5 % (p95). Two rows of different
# answers (``run_id``) are not compared: a year partition keeps the ``ajexdi`` basis of the day it was asked, and the
# monthly refresh re-asks only the newest years, so a split since shows as a step at the partition boundary.
COMP_ADJ = "prccd / ajexdi * trfd"
# An empty ``trfd`` means no distribution that day, not missing data (coordinator's homesrv measurement, 3 Nov 2026,
# 0 WRDS queries: the price-only return matches CRSP's ``dlyret`` within 0.01 % on 97.69 % of 4,069,937 matched
# non-ex-dividend days with ``trfd`` empty, as the formula does on its rows, 97.66 %; 6,437 of 17,058 securities have
# no ``trfd`` on any day, the non-payers). So a day without ``trfd`` on either side is read as ``trfd`` = 1, and the
# day's own cash distribution (``COMP_DIV``, the secd row's) is added to the numerator, in the day's share basis.
# The day's distribution total: Compustat's ``div`` is it; ``divd`` and ``divsp`` are its parts, and
# ``div = divd + divsp + capgn`` explains 14,039 of the 16,097 rows where ``div`` is not ``divd + divsp``
# (``divrc`` repeats ``divsp``). Measured over all years, by class (div only 4,303 rows; div + divsp with
# ``divd`` NULL 12,883; div + divd 820,888; all three 14,390): ``trfd`` steps by ``div`` in 3,662 of 3,707,
# 10,651 of 10,695, 811,420 of 811,700 and 14,190 of 14,197 rows with a step, and by the old
# ``coalesce(divd, div) + divsp`` sum in only 3,662, 10, 803,311 and 11,802 of them. ``div`` is never NULL
# beside ``divd`` or ``divsp`` (0 of 852,464 secd and 1,193,486 sec_divid rows), so the fallbacks change no
# real row; they keep a row from a source without the total (and the fixtures, which set ``divd`` alone).
# ``div``, ``divd`` and ``divsp`` carry at most 4 decimals; ``DIV_REGULAR`` rounds to 6 because without it
# 1,774 live amounts would move in their last bits (``0.3 - 0.1``).
DIV_TOTAL = "coalesce({t}div, coalesce({t}divd, 0) + coalesce({t}divsp, 0))"
# One row of 852,464 has ``divsp`` above ``div`` (RRX 2021-09-30: div 0.33 = divd, divsp 6.99, the real 6.99 a
# few days later; ``trfd`` steps by 0.33): there the day is ``divd`` and the special row is left out (``DIV_SPECIAL``).
# The same ``ELSE divd`` serves a row without ``div`` (no real row; the fixtures).
DIV_REGULAR = ("round(CASE WHEN {t}div >= coalesce({t}divsp, 0) THEN {t}div - coalesce({t}divsp, 0) "
               "ELSE {t}divd END, 6)")
DIV_SPECIAL = "{t}divsp > 0 AND NOT coalesce({t}divsp > {t}div, false)"
SECD_DIV = DIV_TOTAL.format(t="")
# One Compustat dividend on two datadates (#2556; CPIX 178097:01: 1.5 on 23 Jul and on 3 Aug 2026, one record date
# in comp.sec_divid; JBIO 038987:01: 2.4 on 25 Apr 2025 before its 1-for-35 and 84.0 on 29 Apr after it, one record
# date): two secd rows of one security and kind whose sec_divid rows share the record date, at most DIV_COPY_DAYS
# apart, the same amount on one share basis (amount / ajexdi), are one distribution, and the later row is kept.
# Measured on the Dell, 20 Dec 2026 (#2556 comments M1, M1b): 35 such pairs, none of three rows; where exactly one
# day's close shows a dividend of 0.5 or more, the later row is that day in 9 of 10 (061392:01, 2010, is the miss).
# A dedupe by record date, not a test of what the close did (avo 20 Dec 2026 12:19: no close rule). The sec_divid-only
# rows are left as they are (none applied). On a build on the live copy a pair across the staged window's start stays
# until the next whole build, as the Alpaca twins do.
DIV_COPY_DAYS = 14


def _div_copy(amount: str, kind: str) -> str:
    """Whether secd row ``d`` is the earlier copy of one distribution (above); ``amount`` and ``kind`` over ``{t}``."""
    mine, other = amount.format(t="d."), amount.format(t="o.")
    return f"""EXISTS (SELECT 1 FROM stg_wrds_divid v
        JOIN stg_wrds_divid v2 ON v2.gvkey = v.gvkey AND v2.iid = v.iid AND v2.recorddate = v.recorddate
             AND v2.datadate > v.datadate AND date_diff('day', v.datadate, v2.datadate) <= {DIV_COPY_DAYS}
        JOIN stg_wrds_secd o ON o.gvkey = v2.gvkey AND o.iid = v2.iid AND o.datadate = v2.datadate
        WHERE v.gvkey = d.gvkey AND v.iid = d.iid AND v.datadate = d.datadate AND {kind.format(t="o.")}
          AND d.ajexdi > 0 AND o.ajexdi > 0
          AND abs({mine} / d.ajexdi - {other} / o.ajexdi) <= 1e-3 * ({mine} / d.ajexdi))"""


COMP_DIV = "div_day"
_TRFD_BOTH = "trfd IS NOT NULL AND lag(trfd) OVER w IS NOT NULL"
COMP_RETURN = (f"CASE WHEN lag(run_id) OVER w = run_id THEN CASE WHEN {_TRFD_BOTH} "
               f"THEN ({COMP_ADJ}) / lag({COMP_ADJ}) OVER w - 1 "
               f"ELSE ((prccd + {COMP_DIV}) / ajexdi) / lag(prccd / ajexdi) OVER w - 1 END END")
# Which rule made the row's return: ``trfd``, ``price_dividend`` (no trfd, a distribution added) or ``price_only``.
# shortcut: a dividend day without trfd is flagged, not checked; avo is deciding whether to fill the trfd gap otherwise
# (the hook is ``COMP_DIV``).
# A row with no return (the first of a security or of an answer) has no basis (review SHOULD 4 of #382).
COMP_RETURN_BASIS = (f"CASE WHEN lag(run_id) OVER w = run_id THEN CASE WHEN {_TRFD_BOTH} THEN 'trfd' "
                     f"WHEN {COMP_DIV} > 0 THEN 'price_dividend' ELSE 'price_only' END END")

# The rows of the difference report (``wrds_price_diff``), one per comparison and build. ``crsp_delisting_returns``
# went with the delisted names (avo, 4 Nov 2026): the store holds no delisting day to check ``delret`` against.
COMPARISONS = ("crsp_vs_compustat", "compustat_vs_alpaca", "crsp_vs_alpaca", "compustat_returns", "crsp_returns")


def years(table: str, as_of: date, first: int | None = None) -> list[int]:
    """The years a backfill of ``table`` as of ``as_of`` asks, oldest first."""
    spec = TABLES[table]
    last = min(as_of.year, spec["last_year"] or as_of.year)
    return list(range(first if first is not None else START_YEAR, last + 1))


def year_sql(table: str, year: int) -> str:
    spec = TABLES[table]
    return spec["sql"].format(range=f"{spec['date']} BETWEEN '{year}-01-01' AND '{year}-12-31'")


def raw_dir(table: str, year: int | None = None) -> Path:
    folder = base.raw_root() / "wrds" / "prices" / table
    return folder / f"year={year}" if year is not None else folder


def partition_path(table: str, year: int) -> Path:
    return base.parquet_root() / "wrds" / "prices" / table / f"year={year}" / "part-0.parquet"


def _older_year_due(table: str, year: int, as_of: date) -> bool:
    """A year before ``as_of``'s is refreshed in January, when its partition is missing, or once the partition is
    ``OLDER_YEAR_REFRESH_DAYS`` old (#1413 P-B): monthly, not daily, for a year that no longer gains sessions."""
    if as_of.month == 1:
        return True
    path = partition_path(table, year)
    if not path.is_file():
        return True
    return (as_of - date.fromtimestamp(path.stat().st_mtime)).days >= OLDER_YEAR_REFRESH_DAYS


def snapshot_path(table: str, as_of: date) -> Path:
    return base.parquet_root() / "wrds" / "prices" / table / f"snapshot={as_of.isoformat()}" / "part-0.parquet"


def revision_path(table: str, year: int, run_id: str) -> Path:
    return base.parquet_root() / "wrds" / "prices" / "revisions" / table / f"year={year}" / f"part-{run_id}.parquet"


def _snapshots(table: str) -> list[tuple[str, Path]]:
    return stage.partitions(base.parquet_root() / "wrds" / "prices" / table, "snapshot")


_meta = base.meta_path


def _cast(column: str, kind: str) -> str:
    if kind in ("DATE", "DOUBLE"):
        return f'TRY_CAST("{column}" AS {kind})'
    if kind == "INTEGER":
        return f'TRY_CAST(TRY_CAST("{column}" AS DOUBLE) AS INTEGER)'
    return f'"{column}"'


def typed_rows(raw: Path, schema: list[tuple[str, str]]) -> str:
    """A SELECT of the raw file's rows typed to ``schema`` (every value arrives as text or null; a value that does
    not type is null, a column the answer lacks is null)."""
    cols = "{" + ", ".join(f"'{c}': 'VARCHAR'" for c, _ in schema) + "}"
    typed = ", ".join(f'{_cast(c, t)} AS "{c}"' for c, t in schema)
    return f"SELECT {typed} FROM read_json({base.sql_path(raw)}, format = 'newline_delimited', columns = {cols})"


def _current(table: str, year: int, raw: Path) -> bool:
    """Whether ``raw`` answers today's query of a year: a ``comp.secd`` year asked with another query (the exchange
    filter before ``COMPUSTAT_EXCHG``, or the columns before ``SECD_ADDED``) is not, so the backfill asks it again
    (step 5 of the 2 Nov 2026 plan). A raw file without a sidecar, and every other table, counts as current."""
    meta = _meta(raw)
    asked = base.read_raw_json(meta).get("query") if meta.is_file() else None
    return table != "secd" or asked is None or asked == year_sql(table, year)


def _stale(table: str, year: int) -> bool:
    """A partition that exists from a raw answer that is not ``_current``, or a ``comp.secd`` partition whose own
    columns lack one of today's query (written before ``SECD_ADDED``): a partition copied without its raw file, or
    whose raw file is gone, says its format itself (coordinator B's dry run on homesrv, 3 Nov 2026)."""
    part = partition_path(table, year)
    if not part.is_file():
        return False
    if table == "secd" and not {c for c, _ in SECD} <= _columns(part):
        return True
    raws = sorted(raw_dir(table, year).glob(f"*{RAW_SUFFIX}"))
    return bool(raws) and not _current(table, year, raws[-1])


def _columns(path: Path) -> set[str]:
    con = base.scratch_con()
    try:
        return {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({base.sql_path(path)})").fetchall()}
    finally:
        con.close()


def _rows(path: Path) -> int:
    con = base.scratch_con()
    try:
        return con.execute(f"SELECT count(*) FROM read_parquet({base.sql_path(path)})").fetchone()[0]
    finally:
        con.close()


def _where(raw: Path) -> tuple[str, int | None]:
    """``(table, year)`` of a raw file (``year`` None for a snapshot)."""
    if raw.parent.name.startswith("year="):
        return raw.parent.parent.name, int(raw.parent.name.split("=", 1)[1])
    return raw.parent.name, None


class WrdsPrices:
    name = NAME
    kind = KIND
    providers = (wrds.PROVIDER,)
    tables = ("price_bar_daily", "corporate_action", "price_revision", "wrds_price_diff")
    # The served history: its bars carry the symbols and the caps, its actions the factors.
    feeds = ("adj_factor", "security_symbol", "market_cap_daily")
    # Daily since Compustat is the one served source (avo, 3 Nov 2026 ~11:20 Amsterdam, decision 1: "1 evet"): the
    # refresh of the last two years, five queries a day (seven with the snapshots). The hourly builder runs it on
    # its cadence, not before EARLIEST_NY_HOUR in New York (#1361: WRDS asks this login for no Duo push).
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def _ask(self, ctx: base.RunContext, table: str, year: int | None, as_of: date) -> Path:
        sql = year_sql(table, year) if year is not None else TABLES[table]["sql"]
        return wrds._ask(ctx, raw_dir(table, year) / f"{as_of.isoformat()}{RAW_SUFFIX}", sql, as_of)

    @staticmethod
    def _held_snapshot(table: str, as_of: date) -> Path | None:
        """The newest raw snapshot of ``table`` asked within ``SNAPSHOT_DAYS`` before ``as_of`` and not typed yet: a
        held answer is typed again rather than asked again (#503; ``wrds._ask`` writes a raw file whole or not at
        all, so one that exists with its sidecar is a whole answer)."""
        typed = {day for day, _ in _snapshots(table)}
        for raw in sorted(raw_dir(table).glob(f"*{RAW_SUFFIX}"), reverse=True):
            day = raw.name[: -len(RAW_SUFFIX)]
            try:
                age = (as_of - date.fromisoformat(day)).days
            except ValueError:
                continue
            if 0 <= age < SNAPSHOT_DAYS and day not in typed and _meta(raw).exists():
                return raw
        return None

    def _snapshot_due(self, table: str, as_of: date) -> bool:
        snaps = _snapshots(table)
        return not snaps or (as_of - date.fromisoformat(snaps[-1][0])) >= timedelta(days=SNAPSHOT_DAYS)

    @staticmethod
    def _plan(as_of: date, first: int | None, refresh: bool) -> list[tuple[str, int]]:
        """The (table, year) pairs to ask, newest year first, the three tables within a year."""
        lo = {t: years(t, as_of, first) for t in YEARLY}
        if refresh:
            # A table past its last year (CRSP, annual) is final until the next release: its refresh asks a year only
            # while its partition is missing (delta review SHOULD 1 of #382: two needless dsf queries a day).
            frozen = {t for t in lo if TABLES[t]["last_year"] and TABLES[t]["last_year"] < as_of.year}
            lo = {t: [y for y in ys[-REFRESH_YEARS:] if t not in frozen or not partition_path(t, y).is_file()]
                  for t, ys in lo.items()}
            lo = {t: [y for y in ys if y >= as_of.year or _older_year_due(t, y, as_of)] for t, ys in lo.items()}
        every = sorted({y for ys in lo.values() for y in ys}, reverse=True)
        return [(t, y) for y in every for t in YEARLY if y in lo[t]]

    def _ask_or_skip(self, ctx: base.RunContext, table: str, year: int | None, as_of: date,
                     run: dict) -> Path | None:
        """``_ask``, except that a CRSP table the subscription refuses is skipped: once refused, every later CRSP
        query of the run is skipped unasked (``run["refused"]`` holds the schema), so a run never asks it year by
        year. A refusal of a Compustat table, and any other error, fails the run as before. The first query of a
        run is ``_check_columns``'s."""
        if not run["checked"]:
            self._check_columns(ctx, as_of, run)
            run["checked"] = True
        refused = run["refused"]
        if table in CRSP_TABLES and refused:
            return None
        try:
            return self._ask(ctx, table, year, as_of)
        except wrds.PermissionRefused as e:
            if table not in CRSP_TABLES:
                raise
            self._skip_crsp(ctx, table, e, refused, e.schema)
            return None

    @staticmethod
    def _skip_crsp(ctx: base.RunContext, table: str, e: Exception, refused: list[str], schema: str | None) -> None:
        schema = schema or TABLES[table]["wrds"]
        refused.append(schema)
        ctx.issue("wrds_no_access", schema,
                  f"{TABLES[table]['wrds']}: the WRDS subscription refuses it ({e}); CRSP skipped, the history "
                  "is Compustat's alone")
        ctx.notes.append(f"{TABLES[table]['wrds']}: permission denied for {schema}; CRSP skipped, Compustat only")

    def _check_columns(self, ctx: base.RunContext, as_of: date, run: dict) -> None:
        """One ``information_schema.columns`` query (``wrds_fund.catalog``, the columns this login can read) before
        any data is asked: a Compustat table the login cannot read, or a column a query names that WRDS lacks,
        fails the run here; a CRSP library the login cannot read, or a CRSP column it lacks, is skipped as a refusal
        (``wrds_no_access``)."""
        found = wrds_fund.catalog(ctx, NAME, as_of, sorted({TABLES[t]["wrds"].split(".")[1] for t in TABLES}))
        for table in (*SNAPSHOTS, *YEARLY):
            library, name = TABLES[table]["wrds"].split(".")
            columns = found.get((library, name))
            if not columns:
                if table in CRSP_TABLES:
                    if not run["refused"]:
                        self._skip_crsp(ctx, table, base.SourceError(f"{library}.{name} is not in "
                                                                     "information_schema for this login"),
                                        run["refused"], library)
                    continue
                elsewhere = sorted(lib for lib, t in found if t == name)
                raise base.SourceError(f"wrds {library}.{name} is not readable by this login; WRDS has {name} in "
                                       f"{', '.join(elsewhere) or 'no library this login can read'}")
            missing = [c for c in ASKED_COLUMNS[table] if c not in columns]
            if missing and table in CRSP_TABLES:
                # A CRSP column WRDS lacks degrades like a CRSP library it lacks: CRSP skipped, Compustat goes on.
                if not run["refused"]:
                    self._skip_crsp(ctx, table, base.SourceError(f"{library}.{name} has no {', '.join(missing)}, "
                                                                 "which the query names"), run["refused"], library)
                continue
            if missing:
                raise base.SourceError(f"wrds {library}.{name} has no {', '.join(missing)}, which the query names "
                                       f"(it has {', '.join(sorted(columns))}); nothing was asked")

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        """The daily run: the snapshots when due, then the current year of each table again, and the year before it
        when ``_older_year_due`` says so (``REFRESH_YEARS``)."""
        run = {"refused": [], "checked": False}
        out = [self._held_snapshot(t, as_of) or self._ask_or_skip(ctx, t, None, as_of, run)
               for t in SNAPSHOTS if self._snapshot_due(t, as_of)]
        out += [self._ask_or_skip(ctx, t, y, as_of, run) for t, y in self._plan(as_of, None, refresh=True)]
        out = [p for p in out if p is not None]
        if not any(partition_path("secd", y).is_file() for y in years("secd", as_of)[:-REFRESH_YEARS]):
            ctx.notes.append("no history before the refreshed years: run the backfill (attended)")
        return out

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """Every missing snapshot and year partition up to ``end``; a partition that exists is never asked."""
        asked = 0
        run = {"refused": [], "checked": False}
        try:
            for table in SNAPSHOTS:
                if not _snapshots(table):
                    raw = self._held_snapshot(table, end) or self._ask_or_skip(ctx, table, None, end, run)
                    if raw is not None:
                        self.to_parquet_all(ctx, [raw])
                        asked += 1
            for table, year in self._plan(end, start.year if start else None, refresh=False):
                if partition_path(table, year).is_file() and not _stale(table, year):
                    continue
                have = [r for r in sorted(raw_dir(table, year).glob(f"*{RAW_SUFFIX}")) if _current(table, year, r)]
                same_day = raw_dir(table, year) / f"{end.isoformat()}{RAW_SUFFIX}"
                if not have and same_day.exists():
                    # ``wrds._ask`` takes a file of the day as answered: an old filter's is kept aside, not reused,
                    # under this run's id, so a second re-ask the same day never overwrites the first one kept.
                    for f in (same_day, _meta(same_day)):
                        f.rename(f.with_name(f"{f.name}.superseded-{ctx.run_id}"))
                raw = have[-1] if have else self._ask_or_skip(ctx, table, year, end, run)
                if raw is None:
                    continue
                self.to_parquet_all(ctx, [raw])
                asked += 1
        except base.CapReached as e:
            ctx.notes.append(f"stopped at the WRDS day cap ({e}) after {asked} partition(s); the next backfill "
                             "goes on from the first missing year")

    def dry_run(self, start: date | None, end: date) -> list[str]:
        """What ``backfill`` would ask, without a login: one line per query and a total of queries, of the ``wrds``
        day cap's days (when there is one), and of the expected rows. A missing year is expected to hold its table's mean of the years
        present; a year asked again holds at least its rows now (the new exchanges add to it)."""
        plan = [(t, None, "missing") for t in SNAPSHOTS if not _snapshots(t)]
        for table, year in self._plan(end, start.year if start else None, refresh=False):
            if _stale(table, year):
                plan.append((table, year, "asked with an older query (exchange filter or columns)"))
            elif not partition_path(table, year).is_file() and not any(
                    _current(table, year, r) for r in raw_dir(table, year).glob(f"*{RAW_SUFFIX}")):
                plan.append((table, year, "missing"))
        mean = {}
        for table in YEARLY:
            have = [_rows(p) for _, p in stage.partitions(base.parquet_root() / "wrds" / "prices" / table, "year")]
            mean[table] = sum(have) // len(have) if have else None
        lines, total, unknown, early = [], 0, 0, [0, 0]
        for table, year, why in plan:
            est = (_rows(partition_path(table, year)) if why != "missing" else mean.get(table)) if year else None
            total, unknown = total + (est or 0), unknown + (est is None)
            if year and year <= EARLY_LAST_YEAR:
                early = [early[0] + 1, early[1] + (est or 0)]
            lines.append(f"{TABLES[table]['wrds']} {year or 'snapshot'}: {why}, expected rows "
                         f"{'unknown' if est is None else ('>= ' if why != 'missing' else '~') + format(est, ',')}")
        queries = len(plan) + (1 if plan else 0)          # the columns query first
        cap = caps.cap_for(wrds.PROVIDER)                  # None since #380: WRDS publishes no query quota
        days = f"{-(-queries // cap)} day(s) of the {cap}-call wrds cap" if cap else "no wrds day cap"
        lines.append(f"{NAME} dry run: {queries} queries ({days}), "
                     f"expected rows ~{total:,}" + (f" plus {unknown} partition(s) with no estimate" if unknown else ""))
        lines.append(f"  of which {COMPUSTAT_START.isoformat()} through {EARLY_LAST_YEAR}-12-31: {early[0]} queries, "
                     f"expected rows ~{early[1]:,}")
        lines.append("  exchg " + " and ".join(f"{e} ({n}) {r:,}" for e, (n, r) in ARCA_BATS.items())
                     + " secd rows in all years (homesrv), inside the comp.secd queries above; comp.secd asks "
                     f"{len(SECD_ADDED)} dividend columns more than before ({', '.join(SECD_ADDED)})")
        return lines

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in raws:
            table, year = _where(raw)
            meta = base.read_raw_json(_meta(raw))
            as_of = date.fromisoformat(meta["as_of"])
            final = partition_path(table, year) if year is not None else snapshot_path(table, as_of)
            out.append(self._write(ctx, table, year, raw, meta, final))
        retried_issues.resolve(ctx, NAME, (COLUMN_EMPTY,))
        return out

    def _write(self, ctx: base.RunContext, table: str, year: int | None, raw: Path, meta: dict, final: Path) -> Path:
        with tempfile.TemporaryDirectory(dir=serving.scratch_dir("wrds-prices", raw.parent),
                                         prefix=CONVERSION_SCRATCH) as tmp:
            return self._convert(ctx, table, year, raw, meta, final, Path(tmp))

    @staticmethod
    def _conversion_con(scratch: Path) -> duckdb.DuckDBPyConnection:
        """The Parquet step's connection: a throwaway DuckDB **file** under ``scratch``, capped at
        :data:`CONVERSION_MEMORY_LIMIT`. Not ``base.scratch_con``: see that constant for the measurement."""
        return serving.connect_scratch_file(scratch / "convert.duckdb", CONVERSION_MEMORY_LIMIT)

    def _convert(self, ctx: base.RunContext, table: str, year: int | None, raw: Path, meta: dict, final: Path,
                 scratch: Path) -> Path:
        spec = TABLES[table]
        con = self._conversion_con(scratch)
        try:
            keys = ", ".join(spec["key"])
            every = ", ".join(f'"{c}" NULLS LAST' for c, _ in spec["schema"])
            con.execute(f"CREATE TABLE new AS SELECT *, DATE '{meta['as_of']}' AS source_as_of, "
                        f"CAST({float(meta['fetched_at'])} AS DOUBLE) AS fetched_at, '{meta['run_id']}' AS run_id "
                        f"FROM ({typed_rows(raw, spec['schema'])}) "
                        f"QUALIFY row_number() OVER (PARTITION BY {keys} ORDER BY {every}) = 1")
            rows = stage.count(con, "new")
            # Before a year's first session has ended its answer holds only rows written ahead of their day (#3485).
            asked = date.fromisoformat(meta["as_of"])
            begun = year != asked.year or calendar.next_trading_day(date(year - 1, 12, 31)) < asked
            for col in spec["needed"] if rows and begun else ():
                key = f"{table}.{col}"
                retried_issues.tried(ctx, key)          # a row from before #3485, without the year in its key
                key += f" {year or 'snapshot'}"
                retried_issues.tried(ctx, key)
                if not stage.count(con, "new", f'"{col}" IS NOT NULL'):
                    retried_issues.issue(ctx, COLUMN_EMPTY, key, f"{spec['wrds']} answered {rows} row(s) and no {col}")
            if spec.get("bar") and final.is_file():
                self._revisions(ctx, con, table, year, final, meta)
            ctx.notes.append(f"{spec['wrds']} {year or 'snapshot'}: {rows} rows")
            return base.write_parquet(con, f"SELECT * FROM new ORDER BY {keys}", final)
        finally:
            con.close()

    @staticmethod
    def _revisions(ctx: base.RunContext, con: duckdb.DuckDBPyConnection, table: str, year: int, final: Path,
                   meta: dict) -> None:
        """The bar values of the partition being replaced that the new answer changes or drops. Only a row that had a
        price: a row without one was never a bar (Compustat writes rows ahead of their day with no price, homesrv
        5 Nov 2026: 1,128 rows over 929 tickers, dated 2026-11-03..2026-12-31), so its real session arriving, or
        the row going, revises nothing."""
        source, key, symbol, *ohlcv = TABLES[table]["bar"]
        keys = TABLES[table]["key"]
        on = " AND ".join(f'n."{k}" = o."{k}"' for k in keys)
        cols = ("open", "high", "low", "close", "volume")
        changed = " OR ".join(f"n.{c} IS DISTINCT FROM o.{c}" for c in cols)
        con.execute(f"CREATE TABLE old AS SELECT * FROM read_parquet({base.sql_path(final)})")
        shape = (f"SELECT {', '.join(keys)}, {key} AS security_key, {symbol} AS symbol, "
                 + ", ".join(f"{expr} AS {c}" for expr, c in zip(ohlcv, cols)) + ", fetched_at, run_id FROM {t}")
        con.execute(f"""CREATE TABLE rev AS
            SELECT '{source}' AS source, o.security_key, o.{TABLES[table]['date']} AS session_date, o.symbol,
                   o.open, o.high, o.low, o.close, o.volume, o.fetched_at, o.run_id,
                   CAST({float(meta['fetched_at'])} AS DOUBLE) AS revised_at, '{ctx.run_id}' AS revised_by
            FROM ({shape.format(t='old')}) o LEFT JOIN ({shape.format(t='new')}) n ON {on}
            WHERE o.close > 0 AND (n.security_key IS NULL OR {changed})""")
        n = stage.count(con, "rev")
        if n:
            base.write_parquet(con, "SELECT * FROM rev ORDER BY security_key, session_date",
                               revision_path(table, year, ctx.run_id))
            ctx.notes.append(f"{TABLES[table]['wrds']} {year}: {n} replaced value row(s) kept as revisions")

    #: The spine's exchange history (``stg_wrds_exchg``) and Compustat's issue types (``stg_wrds_tpci``) are read
    #: here: a change to them is seen (``dirty.read_dirs``).
    parquet_reads = ("wrds/sec_idhist",)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        live = getattr(ctx, "incremental", None) is not None
        for table in YEARLY:
            files = [f for _, f in stage.partitions(base.parquet_root() / "wrds" / "prices" / table, "year")]
            later = SECD_ADDED if table == "secd" else ()
            if live or stage.chunks() > 1:
                # A build on the live copy reads the years whole only through a view (the identity) and stages the
                # slice it rebuilds itself (``incremental.restrict``); a chunked whole build stages one chunk of
                # securities at a time (``serving``, #654).
                stage.view(con, STAGING[table] + incremental.WHOLE, TABLES[table]["schema"] + PROVENANCE, files,
                           added_later=later)
                con.execute(f"CREATE OR REPLACE TEMP VIEW {STAGING[table]} AS "
                            f"SELECT * FROM {STAGING[table]}{incremental.WHOLE}")
            else:
                stage.create(con, STAGING[table], TABLES[table]["schema"] + PROVENANCE, files, added_later=later)
        # The EXCHG periods of the spine's newest sec_idhist snapshot and its deltas, one row per period (the newest).
        stage.create(con, "stg_wrds_exchg", EXCHG_STAGE, wrds.parquet_files("wrds/sec_idhist", "sec_idhist"),
                     select="SELECT gvkey, iid, TRY_CAST(TRY_CAST(itemvalue AS DOUBLE) AS INTEGER) AS exchg, efffrom, "
                            "effthru FROM {src} WHERE item = 'EXCHG' AND efffrom IS NOT NULL QUALIFY row_number() "
                            "OVER (PARTITION BY gvkey, iid, efffrom ORDER BY fetched_at DESC) = 1")
        # Compustat's issue type of every security, delisted ones too (``serving.COMMON_CLASS_SQL``, #2987).
        stage.create(con, "stg_wrds_tpci", [("gvkey", "TEXT"), ("iid", "TEXT"), ("tpci", "TEXT")],
                     wrds.parquet_files("wrds/sec_idhist", "security"),
                     select="SELECT gvkey, iid, trim(tpci) AS tpci FROM {src} QUALIFY row_number() "
                            "OVER (PARTITION BY gvkey, iid ORDER BY fetched_at DESC) = 1")
        for table in SNAPSHOTS:
            snaps = _snapshots(table)
            stage.create(con, STAGING[table], TABLES[table]["schema"] + PROVENANCE, [snaps[-1][1]] if snaps else [],
                         added_later=DELIST_ADDED if table == "stkdelists" else ())
        revisions = sorted((base.parquet_root() / "wrds" / "prices" / "revisions").glob("*/year=*/part-*.parquet"))
        stage.create(con, "stg_wrds_revisions", REVISION, revisions)
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        # The served rows this dataset feeds against the live file: its bars, its actions and the revisions.
        mine = f"source IN ('{COMPUSTAT}', '{CRSP}')"
        bars_where, acts_where = mine, f"source = '{NAME}'"
        if incremental.active(ctx):
            # On the live copy only the rebuilt rows can differ from the live file's (``incremental.where``).
            bars_where += " AND " + incremental.where("session_date")
            acts_where += " AND " + incremental.where("ex_date")
        added = removed = 0
        for table, cols, where in (
                ("price_bar_daily", ["security_id", "session_date", "open", "high", "low", "close", "volume",
                                     "source"], bars_where),
                ("corporate_action", ["security_id", "ex_date", "action", "ratio", "amount", "source_id"],
                 acts_where),
                ("price_revision", ["security_id", "session_date", "close", "source", "revised_by"], mine)):
            a, r = stage.compare_live(con, table, cols, where)
            added, removed = added + a, removed + r
        # The newest priced session staged, not the newest fetch day: the freshness label reads this as the data's age.
        # Only a row with a close: Compustat writes rows for days to come without one (``secd``, #423, #3051).
        newest = max((con.execute(f"SELECT max({TABLES[t]['date']}) FROM {STAGING[t]} WHERE {TABLES[t]['bar'][6]} > 0")
                      .fetchone()[0]
                      for t in ("secd", "dsf")), default=None, key=lambda d: d or date.min)
        rows = sum(stage.count(con, STAGING[t]) for t in ("secd", "dsf"))
        for t in ("secd", "dsf"):
            span = con.execute(f"SELECT min(year({TABLES[t]['date']})), max(year({TABLES[t]['date']})), count(*) "
                               f"FROM {STAGING[t]}").fetchone()
            if span[2]:
                ctx.notes.append(f"{TABLES[t]['wrds']} {span[0]}-{span[1]}: {span[2]} rows staged")
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (newest or ctx.as_of or self.default_as_of()).isoformat(), "rows": rows,
                "added": added, "removed": removed, "coverage": None}


# ── The served history (read by ``prices/serving``, over the staging tables above) ───────────────────────────

# A security's Compustat predecessor (IN1-D3 of #2335, avo 20 Dec 2026, option "A"): another ``gvkey:iid`` whose
# listed days up to ``last_day`` are served as the security's own, so a name that changed its listed line keeps its
# history. ``ratio`` is the predecessor's units per security unit on ``last_day``; a day before it takes
# ``ratio * ajexdi(last_day) / ajexdi(day)`` (``_PRED_UNITS``), because the predecessor's own ``ajexdi`` steps are
# changes of that ratio, not splits of the security: prices are multiplied by it, volume divided, cash dividends
# multiplied, and its splits are not carried over. Shares outstanding (``cshoc``) is the company's count on both lines.
# The predecessor stays served under its own id as well; nothing is moved or deleted.
#   AstraZeneca: the Nasdaq ADS 028272:90 (2 ADS = 1 ordinary share, AstraZeneca's release of 20 Jan 2026) traded
#   to 2026-01-30; the ordinary share 028272:01 is listed on the NYSE from 2026-02-02 (OTC, not served, before).
#   Measured on homesrv 20 Dec 2026 (raw secd Parquet): ADS 92.77 x 2 = 185.54 on 30 Jan against 188.41 on 2 Feb;
#   ajexdi 2 before 2015-07-27 (the ADS ratio change, sec_split 2.0), ADS 73.37 against the share's 73.75 on
#   2014-06-02, so 1 ADS = 1 share then, as the rule gives.
PREDECESSORS = (("028272:01", "028272:90", date(2026, 1, 30), 2.0),)
PREDECESSOR = ("(SELECT * FROM (VALUES "
               + ", ".join(f"('{sid}', '{gid}', DATE '{last.isoformat()}', CAST({ratio} AS DOUBLE))"
                           for sid, gid, last, ratio in PREDECESSORS)
               + ") v(security_id, gid, last_day, ratio))")
# The predecessor's units per security unit on a ``comp.secd`` row's day (over a row of the predecessor, ``p`` joined).
_PRED_UNITS = "(p.ratio * arg_max(ajexdi, datadate) OVER (PARTITION BY gvkey, iid) / ajexdi)"

# The security of each CRSP PERMNO, without CCM (``serving`` makes it the temp table ``_permno_link``, over
# ``stg_wrds_dsf``, the spine's ``stg_spine`` and ``stg_wrds_secd``). A PERMNO is one security for its whole life,
# so the whole PERMNO links to one security, by the first rule that matches:
#   1. ``hdrcusip``: its header CUSIP (8 characters) is the first 8 of a spine security's 9-character CUSIP;
#   2. ``cusip``: any CUSIP it carried on a staged day is (a CUSIP changed since);
#   3. ``ticker``: its ticker on its newest staged row (NULL if that row has none) is a spine ticker, when that row is on
#      CRSP's newest staged day (still listed: a delisted PERMNO's old ticker is often someone else's today) and no other
#      PERMNO had that ticker that day (CRSP names both Berkshire classes ``BRK``); and the spine row existed then: it
#      has no CUSIP to contradict, or Compustat holds its ``gvkey:iid`` on that day, and an ETF's ``etf.inception`` is
#      on or before it (review M1 of #353: a 2026 listing that took a delisted name's ticker gets none of its history).
#      This is how ETFs link: the spine holds no CUSIP for them;
#   4. ``compustat``: as 2 against a Compustat security's CUSIP in ``comp.secd`` (a delisted name, off the spine).
# Then one PERMNO per security (the best rule, then the newest PERMNO), so two never fill one security's day.
# An unlinked PERMNO keeps ``permno:<PERMNO>``; it links at the next build once the spine holds it (no new query).
# Measured 1 Nov 2026 (homesrv spine, CRSP's 2025-12-31): Tier A 5,006 of 5,655 linked (88.5 %; common 93.3 %, the
# rest mostly listed after 2025, which CRSP does not hold yet), 4,572 by CUSIP and 434 by ticker; Tier B 567 of 2,015
# (ETPs 113 of 206, all by ticker, the rest ETNs CRSP does not carry or 2026 listings; CEFs 98 %; preferreds, units
# and warrants are not in CRSP). Of the 6,702 PERMNOs trading on 2010-12-31: 2,499 link to today's spine (2,448 of
# the 3,159 still listed at 2025's end; 610 of the rest are ETFs the spine does not hold), and at least 2,339 of the
# 3,543 since delisted have a Compustat CUSIP on a US exchange.
# shortcut: one security per PERMNO and the reverse; a security that changed PERMNO keeps only its newest one's
# history, measure ``permno:`` rows with a spine ticker once the full history is built.
PERMNO_LINK = f"""
    WITH p AS (SELECT permno, max(dlycaldt) AS last, arg_max_null(ticker, dlycaldt) AS ticker,
                      left(arg_max_null(hdrcusip, dlycaldt), 8) AS hdrcusip FROM stg_wrds_dsf GROUP BY permno),
    c AS (SELECT DISTINCT permno, left(cusip, 8) AS cusip FROM stg_wrds_dsf WHERE cusip IS NOT NULL),
    newest AS (SELECT * FROM p WHERE last = (SELECT max(last) FROM p)),
    alone AS (SELECT ticker FROM newest GROUP BY ticker HAVING count(*) = 1),
    s AS (SELECT security_id, ticker, left(cusip, 8) AS c8, coalesce(is_etf, false) AS is_etf, inception
          FROM stg_spine),
    comp AS (SELECT DISTINCT gvkey || ':' || iid AS security_id, left(cusip, 8) AS c8 FROM stg_wrds_secd
             WHERE cusip IS NOT NULL),
    cand AS (
        SELECT p.permno, s.security_id, 1 AS rule, 'hdrcusip' AS how FROM p JOIN s ON s.c8 = p.hdrcusip
        UNION ALL SELECT c.permno, s.security_id, 2, 'cusip' FROM c JOIN s ON s.c8 = c.cusip
        UNION ALL SELECT n.permno, s.security_id, 3, 'ticker' FROM newest n JOIN alone USING (ticker)
                  JOIN s ON s.ticker = n.ticker
                  WHERE (s.c8 IS NULL OR EXISTS (SELECT 1 FROM stg_wrds_secd d WHERE d.datadate = n.last
                                                 AND d.gvkey || ':' || d.iid = s.security_id))
                    AND (NOT s.is_etf OR coalesce(s.inception <= n.last, false))   -- no inception day: no link
                    -- a security with a predecessor took over its ticker (AZN, #2335): the old line's PERMNO is the
                    -- predecessor's, found by its CUSIP (rule 4), never the successor's by ticker
                    AND s.security_id NOT IN (SELECT security_id FROM {PREDECESSOR})
        UNION ALL SELECT c.permno, m.security_id, 4, 'compustat' FROM c JOIN comp m ON m.c8 = c.cusip),
    best AS (SELECT cand.*, p.last FROM cand JOIN p USING (permno)
             QUALIFY row_number() OVER (PARTITION BY permno ORDER BY rule, security_id) = 1)
    SELECT permno, security_id, how FROM best
    QUALIFY row_number() OVER (PARTITION BY security_id ORDER BY rule, last DESC, permno) = 1"""

# ── CRSP, the cross-check only (avo, 4 Nov 2026) ───────────────────────────────────────
# **No CRSP row is ever served.** avo, 4 Nov 2026 (PR 382): the store holds today's universe only
# (``prices.universe``), so nothing delisted is in it, and the earlier narrow fallback -- a delisted security's final
# days, its ``stkdelists`` delisting bar, and the whole history of a security Compustat never priced -- has no name
# left to serve. CRSP stays what the switch plan calls the cross-check: every CRSP bar is in ``_hist_all`` for
# ``wrds_price_diff`` (``COMPARISONS``), and ``CRSP_SPLITS`` is the cross-check of Compustat's splits
# (``serving``'s ``split_only_crsp`` issue), and the one CRSP row that is served is a split of that cross-check the
# served close jumps ``serving.GAP_FACTOR`` or more across (avo, 21 Nov 2026 on #661). Compustat is the one source of a served bar.
# A PERMNO linked by ticker alone is still named as an issue (``serving._link_note``), because a ticker link decides
# which security a difference is reported against.
LINKED_BY_ID = "l.how <> 'ticker'"

# The splits CRSP's cumulative price factor carries (Order 4 of the 2 Nov 2026 master plan: on homesrv 1,167 open
# ``price_gap_no_action`` issues sat on a split ``dlycumfacpr`` records and ``corporate_action`` lacked, 22 of them
# Tier A). A day whose ``dlycumfacpr`` differs from the previous row's of the same answer is a split of ratio previous
# / today's (new over old shares; the fixture's convention, the factor of the older days the larger, as ``ajexdi``),
# keyed on the PERMNO's security when an identifier links it. The cross-check only (the WRDS access inventory of
# 3 Nov 2026 prefers Compustat's daily splits, ``comp.sec_split`` and ``ajexdi``): one
# no Compustat or Alpaca split is within ``serving.SPLIT_SAME_DAYS`` of is a ``split_only_crsp`` issue, and the gap
# it explains is not a ``price_gap_no_action``; ``prices/serving`` applies such a split only where the served close
# jumps ``serving.GAP_FACTOR`` or more across it (#661, avo 21 Nov 2026), as source ``CRSP``. In ``_act``'s shape (``serving`` reads it after ``_permno_link``).
# The direction is checked on WRDS (homesrv, 3 Nov 2026): AAPL's dlycumfacpr is 4.0 on 2020-08-28 and 1.0 on
# 2020-08-31, as its ajexdi.
# Every CRSP split, keyed on its PERMNO's security (``permno:<PERMNO>`` unlinked); ``CRSP_SPLITS``, the
# identifier-linked ones, is the cross-check; only one with a served close jump is applied (#661).
_CRSP_SPLIT_ROWS = f"""
    SELECT coalesce(l.security_id, 'permno:' || x.permno) AS security_id, 'wrds:crspsplit:' || x.permno || ':' || CAST(x.dlycaldt AS TEXT) AS action_id,
           CASE WHEN ratio < 1 THEN 'reverse_split' ELSE 'forward_split' END AS action_type, x.dlycaldt AS ex_date,
           x.dlycaldt AS eff, 1.0 AS old_rate, ratio AS new_rate, CAST(NULL AS DOUBLE) AS rate, false AS special,
           CAST(NULL AS TEXT) AS currency, CAST(NULL AS DATE) AS record_date, CAST(NULL AS DATE) AS payable_date,
           '{NAME}' AS source, x.source_as_of, x.fetched_at, x.run_id
    FROM (SELECT permno, dlycaldt, source_as_of, fetched_at, run_id, lag(dlycumfacpr) OVER w / dlycumfacpr AS ratio,
                 lag(run_id) OVER w AS prev_run
          FROM stg_wrds_dsf WHERE dlycumfacpr > 0
            AND permno IN (SELECT permno FROM stg_wrds_dsf WHERE dlycumfacpr > 0 GROUP BY permno
                           HAVING min(dlycumfacpr) <> max(dlycumfacpr))
          WINDOW w AS (PARTITION BY permno ORDER BY dlycaldt)) x
    LEFT JOIN _permno_link l USING (permno)
    WHERE x.prev_run = x.run_id AND abs(ln(ratio)) > 1e-6"""
CRSP_SPLITS = f"{_CRSP_SPLIT_ROWS} AND {LINKED_BY_ID}"

# Compustat's ``gvkey:iid`` of a PERMNO whose own link is a security the spine names otherwise (``figi:``, ``cik:``,
# ``sym:``: the ETFs), when the PERMNO's CUSIP matches it and the spine holds no such ``gvkey:iid``. Its Compustat bars,
# actions and revisions are served as that security's, so one fund is one security (review S2 of #353; ``serving``
# makes it the temp table ``_gvkey_alias`` after ``_permno_link``). One security per ``gvkey:iid``. Only a security the
# store keeps takes a series: SLTE, CSTE and LVWR lost their spine ``gvkey`` and left ``my_universe`` on 25 Dec 2026, so
# their bars went to a ``figi:`` id no build stores, and the stored ``gvkey:iid`` got no new bar and lost its 2026.
GVKEY_ALIAS = """
    WITH c AS (SELECT DISTINCT permno, left(cusip, 8) AS c8 FROM stg_wrds_dsf WHERE cusip IS NOT NULL),
    comp AS (SELECT DISTINCT gvkey || ':' || iid AS gid, left(cusip, 8) AS c8 FROM stg_wrds_secd WHERE cusip IS NOT NULL)
    SELECT m.gid, l.security_id FROM _permno_link l JOIN c USING (permno) JOIN comp m USING (c8)
    WHERE (l.security_id LIKE 'figi:%' OR l.security_id LIKE 'cik:%' OR l.security_id LIKE 'sym:%')
      AND l.security_id IN (SELECT security_id FROM _universe)
      AND m.gid NOT IN (SELECT security_id FROM stg_spine WHERE security_id IS NOT NULL)
      AND m.gid NOT IN (SELECT security_id FROM _permno_link)        -- another PERMNO's own rule-4 security
    QUALIFY row_number() OVER (PARTITION BY m.gid ORDER BY l.security_id) = 1"""

# Every history bar of both sources (``PRICE_BAR``'s columns, then the source's own day return and the serving
# priority, and the series a row comes from, which breaks a tie between two series of one security, an aliased fund's,
# the same way in every build): ``prices/serving`` serves one per session (Compustat first, priority 1) and compares
# them all.
# The Compustat security of a ``comp.secd`` row, as ``COMP_BARS`` keys it (the alias when a fund's gvkey is one).
_COMP_BAR_ID = ("coalesce((SELECT a.security_id FROM _gvkey_alias a WHERE a.gid = gvkey || ':' || iid), "
                "gvkey || ':' || iid)")
CRSP_BARS = f"""
    SELECT coalesce(l.security_id, 'permno:' || d.permno) AS security_id, dlycaldt AS session_date,
           CAST(NULL AS TEXT) AS symbol, CAST(NULL AS TEXT) AS cik, dlyopen AS open, dlyhigh AS high, dlylow AS low,
           abs(dlyprc) AS close, dlyvol AS volume, CAST(NULL AS DOUBLE) AS vwap, CAST(NULL AS BIGINT) AS trade_count,
           shrout * {CRSP_SHARES_UNIT} AS shares_outstanding, '{CRSP}' AS source, source_as_of, fetched_at, run_id,
           dlyret AS own_return, 'dlyret' AS return_basis, 2 AS priority, 'permno:' || d.permno AS series
    FROM stg_wrds_dsf d LEFT JOIN _permno_link l USING (permno)
    WHERE dlyprc IS NOT NULL AND dlyprc <> 0
      AND coalesce(l.security_id, 'permno:' || d.permno) IN (SELECT security_id FROM _universe)"""
COMP_BARS = f"""
    SELECT coalesce((SELECT a.security_id FROM _gvkey_alias a WHERE a.gid = gvkey || ':' || iid), gvkey || ':' || iid)
               AS security_id, datadate AS session_date, {universe.norm('tic')} AS symbol,
           CAST(NULL AS TEXT) AS cik, prcod AS open, prchd AS high, prcld AS low, prccd AS close, cshtrd AS volume,
           CAST(NULL AS DOUBLE) AS vwap, CAST(NULL AS BIGINT) AS trade_count, cshoc AS shares_outstanding,
           '{COMPUSTAT}' AS source, source_as_of, fetched_at, run_id, {COMP_RETURN} AS own_return,
           {COMP_RETURN_BASIS} AS return_basis, 1 AS priority, gvkey || ':' || iid AS series
    -- secd holds rows of events to come (to 2027): a bar is a priced day up to the build's date only (``serving`` sets
    -- ``rc_build_date``; unset, as in a test of this SQL alone, nothing is cut).
    FROM _secd_listed WHERE listed AND {secd.PRICED_USD}
      AND datadate <= coalesce(getvariable('rc_build_date'), DATE '9999-12-31')
      AND {_COMP_BAR_ID} IN (SELECT security_id FROM _universe)
    WINDOW w AS (PARTITION BY gvkey, iid ORDER BY datadate)"""
# The predecessor's listed bars as its security's (``PREDECESSOR``): no symbol (the security's own is its symbol), the
# series still the predecessor's. Its own day return is unchanged by the units, which cancel in it.
_PRED_BARS = f"""
    SELECT p.security_id, datadate AS session_date, CAST(NULL AS TEXT) AS symbol, CAST(NULL AS TEXT) AS cik,
           prcod * {_PRED_UNITS} AS open, prchd * {_PRED_UNITS} AS high, prcld * {_PRED_UNITS} AS low,
           prccd * {_PRED_UNITS} AS close, cshtrd / {_PRED_UNITS} AS volume, CAST(NULL AS DOUBLE) AS vwap,
           CAST(NULL AS BIGINT) AS trade_count, cshoc AS shares_outstanding, '{COMPUSTAT}' AS source, source_as_of,
           fetched_at, run_id, {COMP_RETURN} AS own_return, {COMP_RETURN_BASIS} AS return_basis, 1 AS priority,
           gvkey || ':' || iid AS series
    FROM _secd_listed JOIN {PREDECESSOR} p ON p.gid = gvkey || ':' || iid
    WHERE listed AND {secd.PRICED_USD} AND ajexdi > 0 AND datadate <= p.last_day
      AND datadate <= coalesce(getvariable('rc_build_date'), DATE '9999-12-31')
      AND p.security_id IN (SELECT security_id FROM _universe)
    WINDOW w AS (PARTITION BY gvkey, iid ORDER BY datadate)"""
COMP_BARS = f"SELECT * FROM ({COMP_BARS}) UNION ALL BY NAME SELECT * FROM ({_PRED_BARS})"
# The priced days, with their close, of the stored securities that the exchange history calls not listed:
# ``serving._refuse_shrink`` keeps the bars the live file already holds of them. The close says that the live bar is this
# series' own, not a predecessor's or another series' of one fund.
UNLISTED_DAYS = f"""
    SELECT {_COMP_BAR_ID} AS security_id, datadate AS session_date, prccd AS close FROM _secd_listed
    WHERE NOT listed AND {secd.PRICED_USD} AND {_COMP_BAR_ID} IN (SELECT security_id FROM _universe)"""

# Each ``comp.secd`` row with ``listed``: whether the security was on one of ``SERVED_EXCHG`` that day
# (``serving`` makes it the temp table ``_secd_listed``; ``COMP_BARS`` serves the listed rows). homesrv, 3 Nov 2026:
# ``secd.exchg`` is the security's current code, so the day's exchange comes from ``comp.sec_idhist``'s EXCHG
# periods (``stg_wrds_exchg``, the spine's ``wrds/sec_idhist`` snapshot, from 1998; avo, 3 Nov 2026: "Evet kurali
# uygula"):
#   1. the period holding the day, ``efffrom`` <= day <= ``effthru`` (open-ended when ``effthru`` is NULL), or a day
#      in a gap between two periods: the previous period's exchange (it has not been reported as changed yet);
#   2. a day before the security's first period (1983-1997, before sec_idhist starts): its first known exchange;
#   3. else (no history, or a day after its last period ended): today's code.
# shortcut: a name that moved exchange before 1998 and ended before 1998 has no sec_idhist row, so today's code (its
# last exchange) decides its whole history; a pre-1998 move of a name that lived on is read as its 1998 exchange.
SECD_LISTED = f"""
    SELECT s.*, coalesce(CASE WHEN s.datadate <= coalesce(e.effthru, DATE '9999-12-31')
                                OR s.datadate < f.last_from THEN e.exchg END,
                         CASE WHEN e.efffrom IS NULL THEN f.first_exchg END, s.exchg)
                IN ({_SERVED}) AS listed,
           s.exchg IN ({_SERVED}) AS listed_today,
           -- the day's cash distribution: the row's own, else comp.sec_divid's (review SHOULD 4 of #382)
           CASE WHEN {SECD_DIV} > 0 THEN {SECD_DIV} ELSE coalesce(v.amount, 0) END AS div_day
    FROM stg_wrds_secd s
    LEFT JOIN (SELECT gvkey, iid, datadate, sum({SECD_DIV}) AS amount
               FROM stg_wrds_divid GROUP BY ALL) v ON v.gvkey = s.gvkey AND v.iid = s.iid AND v.datadate = s.datadate
    ASOF LEFT JOIN stg_wrds_exchg e ON e.gvkey = s.gvkey AND e.iid = s.iid AND s.datadate >= e.efffrom
    LEFT JOIN (SELECT gvkey, iid, arg_min(exchg, efffrom) AS first_exchg, max(efffrom) AS last_from
               FROM stg_wrds_exchg GROUP BY ALL) f
        ON f.gvkey = s.gvkey AND f.iid = s.iid"""
EXCHG_STAGE = [("gvkey", "TEXT"), ("iid", "TEXT"), ("exchg", "INTEGER"), ("efffrom", "DATE"), ("effthru", "DATE")]

# The splits ``ajexdi`` (Compustat's cumulative adjustment factor, adjusted price = ``prccd / ajexdi``) carries:
# a day whose ``ajexdi`` differs from the previous row's of the same answer is a split of ratio previous / today's
# (new over old shares), unless ``comp.sec_split`` holds one in between. In ``_act``'s shape.
# shortcut: a split on the first session of a year partition asked by another run than the year before it is not
# seen here (``COMP_RETURN``'s rule); ``comp.sec_split`` and the gap issue still catch it.
AJEXDI_SPLITS = f"""
    SELECT gvkey || ':' || iid AS security_id,
           'wrds:ajexdi:' || gvkey || ':' || iid || ':' || CAST(datadate AS TEXT) AS action_id,
           CASE WHEN ratio < 1 THEN 'reverse_split' ELSE 'forward_split' END AS action_type, datadate AS ex_date,
           datadate AS eff, 1.0 AS old_rate, ratio AS new_rate, CAST(NULL AS DOUBLE) AS rate, false AS special,
           CAST(NULL AS TEXT) AS currency, CAST(NULL AS DATE) AS record_date, CAST(NULL AS DATE) AS payable_date,
           '{NAME}' AS source, source_as_of, fetched_at, run_id
    FROM (SELECT *, lag(ajexdi) OVER w / ajexdi AS ratio, lag(run_id) OVER w AS prev_run,
                 lag(datadate) OVER w AS prev_day
          FROM stg_wrds_secd WHERE ajexdi > 0 AND {secd.PRICED_USD}
            -- the window only over the securities whose ajexdi changes at all (a hash aggregate, not a sort)
            AND (gvkey, iid) IN (SELECT (gvkey, iid) FROM stg_wrds_secd WHERE ajexdi > 0 GROUP BY gvkey, iid
                                 HAVING min(ajexdi) <> max(ajexdi))
          WINDOW w AS (PARTITION BY gvkey, iid ORDER BY datadate)) x
    WHERE prev_run = run_id AND abs(ln(ratio)) > 1e-6
      AND NOT EXISTS (SELECT 1 FROM stg_wrds_split s WHERE s.gvkey = x.gvkey AND s.iid = x.iid AND s.split > 0
                      AND s.split <> 1 AND s.datadate > x.prev_day AND s.datadate <= x.datadate)"""

# Compustat's splits (``comp.sec_split``, then ``AJEXDI_SPLITS``) and dividends in the shape of ``_act`` (the Alpaca
# actions' columns, by name).
_ACTIONS = f"""
    SELECT gvkey || ':' || iid AS security_id, 'wrds:split:' || gvkey || ':' || iid || ':' || CAST(datadate AS TEXT) AS action_id,
           CASE WHEN split < 1 THEN 'reverse_split' ELSE 'forward_split' END AS action_type, datadate AS ex_date,
           datadate AS eff, 1.0 AS old_rate, split AS new_rate, CAST(NULL AS DOUBLE) AS rate, false AS special,
           CAST(NULL AS TEXT) AS currency, CAST(NULL AS DATE) AS record_date, CAST(NULL AS DATE) AS payable_date,
           '{NAME}' AS source, source_as_of, fetched_at, run_id
    FROM stg_wrds_split WHERE split > 0 AND split <> 1
    UNION ALL
    SELECT gvkey || ':' || iid, 'wrds:secddiv:' || gvkey || ':' || iid || ':' || CAST(datadate AS TEXT), 'cash_dividend',
           datadate, datadate, NULL, NULL, {DIV_REGULAR.format(t="")}, false, coalesce(curcddv, 'USD'), NULL, NULL, '{NAME}',
           source_as_of, fetched_at, run_id
    FROM stg_wrds_secd d WHERE {DIV_REGULAR.format(t="d.")} > 0
      AND NOT {_div_copy(DIV_REGULAR, DIV_REGULAR + " > 0")}
    UNION ALL
    SELECT gvkey || ':' || iid, 'wrds:secddivsp:' || gvkey || ':' || iid || ':' || CAST(datadate AS TEXT),
           'cash_dividend', datadate, datadate, NULL, NULL, divsp, true, coalesce(curcddv, 'USD'), NULL, NULL, '{NAME}',
           source_as_of, fetched_at, run_id
    FROM stg_wrds_secd d WHERE {DIV_SPECIAL.format(t="d.")} AND NOT {_div_copy("{t}divsp", DIV_SPECIAL)}
    -- comp.sec_divid only where the secd row of that security and day carries no distribution of the kind
    UNION ALL
    SELECT gvkey || ':' || iid, 'wrds:div:' || gvkey || ':' || iid || ':' || CAST(datadate AS TEXT), 'cash_dividend', datadate,
           datadate, NULL, NULL, {DIV_REGULAR.format(t="")}, false, coalesce(curcddv, 'USD'), recorddate, paydate, '{NAME}',
           source_as_of, fetched_at, run_id
    FROM stg_wrds_divid v WHERE {DIV_REGULAR.format(t="")} > 0 AND NOT EXISTS (SELECT 1 FROM stg_wrds_secd s
        WHERE s.gvkey = v.gvkey AND s.iid = v.iid AND s.datadate = v.datadate AND {DIV_REGULAR.format(t="s.")} > 0)
    UNION ALL
    SELECT gvkey || ':' || iid, 'wrds:divsp:' || gvkey || ':' || iid || ':' || CAST(datadate AS TEXT), 'cash_dividend', datadate,
           datadate, NULL, NULL, divsp, true, coalesce(curcddv, 'USD'), recorddate, paydate, '{NAME}', source_as_of,
           fetched_at, run_id
    FROM stg_wrds_divid v WHERE {DIV_SPECIAL.format(t="v.")} AND NOT EXISTS (SELECT 1 FROM stg_wrds_secd s
        WHERE s.gvkey = v.gvkey AND s.iid = v.iid AND s.datadate = v.datadate AND {DIV_SPECIAL.format(t="s.")})
    UNION ALL SELECT * FROM ({AJEXDI_SPLITS})"""
# The predecessor's cash dividends as its security's (``PREDECESSOR``), in the security's units on the ex-day; its
# splits are ratio changes and are not carried. The id is the predecessor's own one prefixed ``pred:``, so the two
# rows of one dividend never share a ``(source, action_id)``.
# shortcut: a ``comp.sec_divid`` dividend on a day with no ``comp.secd`` row of the predecessor has no ``ajexdi`` and
# is left out; add an ASOF join if a predecessor ever shows one.
_PRED_ACTIONS = f"""
    SELECT p.security_id, 'pred:' || w.action_id AS action_id, w.* EXCLUDE (security_id, action_id, rate),
           w.rate * p.ratio * (SELECT arg_max(s.ajexdi, s.datadate) FROM stg_wrds_secd s
                               WHERE s.gvkey || ':' || s.iid = p.gid AND s.datadate <= p.last_day AND s.ajexdi > 0)
               / d.ajexdi AS rate
    FROM ({_ACTIONS}) w JOIN {PREDECESSOR} p ON p.gid = w.security_id
    JOIN stg_wrds_secd d ON d.gvkey || ':' || d.iid = w.security_id AND d.datadate = w.ex_date AND d.ajexdi > 0
    WHERE w.action_type = 'cash_dividend' AND w.ex_date <= p.last_day"""
# The actions served: a ``gvkey:iid`` that ``_gvkey_alias`` names is its security's (review S2 of #353), and a
# predecessor's dividends are its successor's (``_PRED_ACTIONS``).
ACTIONS_SQL = f"""
    SELECT coalesce(a.security_id, w.security_id) AS security_id, w.* EXCLUDE (security_id)
    FROM ({_ACTIONS}) w LEFT JOIN _gvkey_alias a ON a.gid = w.security_id
    -- a successor's own actions up to its predecessor's last day are its unserved line's (AZN's 2002 OTC dividends,
    -- the ADS's own the same days): the predecessor's stand in for them
    WHERE NOT EXISTS (SELECT 1 FROM {PREDECESSOR} p WHERE p.security_id = w.security_id
                      AND w.ex_date <= p.last_day)
    UNION ALL BY NAME {_PRED_ACTIONS}"""

# The revisions of the history bars, keyed on their security (a CRSP one through ``_permno_link``).
REVISIONS_SQL = f"""
    SELECT CASE WHEN r.source = '{CRSP}' THEN coalesce(
               (SELECT l.security_id FROM _permno_link l WHERE l.permno = r.security_key), 'permno:' || r.security_key)
           ELSE coalesce((SELECT a.security_id FROM _gvkey_alias a WHERE a.gid = r.security_key), r.security_key)
           END AS security_id, r.session_date, r.symbol, r.open, r.high, r.low, r.close, r.volume,
           r.source, r.fetched_at, r.run_id, r.revised_at, r.revised_by
    FROM stg_wrds_revisions r"""


DATASET = WrdsPrices()
