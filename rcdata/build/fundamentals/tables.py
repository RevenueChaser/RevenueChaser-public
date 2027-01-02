"""``fundamentals/tables``: no fetch; the served tables and views of ``fundamentals.duckdb`` from the sources' staging
tables, and the build-issue rules (``ISSUE_KINDS``), whose rows go to ``ops.sqlite`` once the new file is live.

``build_kind`` builds every dataset of the kind in ``DATASETS`` order, so the sources' staging tables exist when this
one builds; it is registered last. A source not in the registry (a test's) gets empty staging tables here.
"""
from __future__ import annotations

import itertools
from datetime import date

import duckdb

from ....core import calendar
from ... import ops, serving
from .. import base
from .. import dirty as dirty_set
from .. import ticker_history
from ..spine import iso3166
from . import (KIND, av_earnings, av_estimates, cik_moves, common, companyfacts, differences, earnings, estimates, facts, filings,
               finnhub_earnings, fsds, fx_rates, partial_cost, recommendation, sec_releases, segment_split,
               transcripts, uw_frozen, wrds_bonds, wrds_fund, yf_earnings, yf_upgrades)

NAME = "fundamentals/tables"
#: ``ctx.pending`` key: the tickers this build serves no annual figure (for ``annual_figures_lost``).
EMPTY = "fundamentals/without_annual"

COMPANY = [
    ("ticker", "TEXT PRIMARY KEY"), ("cik", "TEXT NOT NULL"), ("gvkey", "TEXT"), ("name", "TEXT"),
    ("exchange", "TEXT"), ("gsector", "TEXT"), ("ggroup", "TEXT"), ("gind", "TEXT"), ("gsubind", "TEXT"),
    ("sector", "TEXT"), ("industry", "TEXT"), ("spine_as_of", "DATE"),
    # From the SEC facts: the filer's name and kind, the newest re-read, and its newest statement (filed, period).
    ("entity_name", "TEXT"), ("is_us", "BOOLEAN"), ("non_usd_units", "TEXT"), ("us_gaap", "BOOLEAN"),
    ("facts_as_of", "DATE"), ("facts_fetched_at", "DOUBLE"), ("newest_filed", "DATE"), ("newest_period_end", "DATE"),
    # The day the company's SEC filing list was last read: "no 8-K event" means something only after it (F2).
    ("submissions_as_of", "DATE"),
    # The filing list's company header (``filings.HEADER``, #645 G2; fundamentals 3): SEC SIC, state of
    # incorporation (EDGAR's code), and the business address's state and ISO country.
    *[(c, t) for c, t in filings.HEADER if c not in ("cik", "source_as_of", "fetched_at", "run_id")],
    ("source", "TEXT"), ("run_id", "TEXT"),
]
HEADER_COLS = [c for c, _ in filings.HEADER if c not in ("cik", "source_as_of", "fetched_at", "run_id")]
FACT = [(c, "TEXT NOT NULL" if c in ("cik", "field", "period_type", "source") else
         "DATE NOT NULL" if c == "period_end" else "DOUBLE NOT NULL" if c == "value" else
         "BOOLEAN NOT NULL" if c in ("derived", "preliminary") else t) for c, t in facts.FACT]

# One row per filing and 8-K item (``kind`` ``item``; a filing without items has one row with ``item`` NULL), and
# one per document text (``kind`` ``document``: ``item`` ``business`` or ``proxy``, with ``text`` and ``quality``).
# ``accepted_at``: when EDGAR accepted the filing, in UTC (#2825); NULL where the list was typed before version 12.
FILING_ITEM = [("cik", "TEXT NOT NULL"), ("accession", "TEXT NOT NULL"), ("form", "TEXT"), ("filing_date", "DATE"),
               ("report_date", "DATE"), ("primary_document", "TEXT"), ("kind", "TEXT NOT NULL"), ("item", "TEXT"),
               ("text", "TEXT"), ("chars", "INTEGER"), ("quality", "TEXT"), ("source", "TEXT NOT NULL"),
               ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT"), ("accepted_at", "TIMESTAMP")]

# One row per report: a coming one from a calendar (``confirmed`` false), or one that happened (an 8-K with item 2.02,
# ``confirmed`` true, its accession kept).
EARNINGS_EVENT = [("cik", "TEXT NOT NULL"), ("ticker", "TEXT"), ("report_date", "DATE NOT NULL"),
                  ("report_time", "TEXT"), ("fiscal_period_end", "DATE"), ("eps_estimate", "DOUBLE"),
                  ("currency", "TEXT"), ("confirmed", "BOOLEAN NOT NULL"), ("accession", "TEXT"),
                  ("source", "TEXT NOT NULL"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]

# One row per company and reported quarter: the EPS the company itself reported, as its source serves it (Alpha
# Vantage, then Yahoo, then the frozen Unusual Whales rows of ``uw_frozen``), with that source's consensus and
# surprise of the quarter. **Not** a ``fundamental_fact`` row: it has
# no filing behind it, and ``fundamental_fact`` is the SEC's values with the filing each came from. Its basis is
# usually the company's adjusted (non-GAAP) figure, so it is never comparable with ``eps_diluted`` without saying so
# -- which is why ``source`` is on the row (avo, 5 Nov 2026).
EARNINGS_REPORTED = [("cik", "TEXT NOT NULL"), ("ticker", "TEXT"), ("period_end", "DATE NOT NULL"),
                     ("report_date", "DATE"), ("eps_reported", "DOUBLE NOT NULL"), ("eps_estimate", "DOUBLE"),
                     ("surprise_pct", "DOUBLE"), ("source", "TEXT NOT NULL"), ("source_as_of", "DATE"),
                     ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]

# One row per company and fiscal quarter: the day the quarter's results were first made public. Compustat's ``rdq``
# (``wrds/fundq``) wherever it has one (F3, and avo's "WRDS'e gecelim tamamen" of 20 Nov 2026); the frozen UW report day
# (``uw_frozen``, never fetched again since 5 Dec 2026) for a quarter no other source dates within
# ``wrds_fund.PERIOD_DAYS`` of the same period end.
# ``source`` says which on every row, and ``gvkey`` is the Compustat company the date came from (NULL on a UW row).
# Measured on homesrv, 20 Nov 2026 (#1181): the two agree to the day on 92.5% of 128,710 matched quarters, and
# ``rdq`` is empty on 9.12% of the linked companies' quarters.
# ``fiscal_year`` and ``fiscal_quarter`` are Compustat's ``fyearq`` and ``fqtr``: the company's own label for the
# quarter, NULL on a UW row (UW serves period ends, not fiscal labels). They are here because Alpha Vantage asks
# for an earnings call **by fiscal quarter** (``YYYYQn``, measured 21 Nov 2026, #1214) and no date arithmetic can
# produce that label for a company whose fiscal year does not end in December.
EARNINGS_REPORT_HISTORY = [("cik", "TEXT NOT NULL"), ("period_end", "DATE NOT NULL"),
                           ("report_date", "DATE NOT NULL"), ("gvkey", "TEXT"), ("source", "TEXT NOT NULL"),
                           ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT"),
                           ("fiscal_year", "INTEGER"), ("fiscal_quarter", "INTEGER")]

# One row per turn of an earnings call, in the order spoken (``alphavantage/earnings_transcripts``, #1214). The
# provider sends no prepared-remarks / Q&A field, so the halves are not stored apart: the first analyst turn is
# the boundary and the reader's caller splits there
# (``module_earnings_radar/rules/transcript_split.py``). ``provider_sentiment`` is the provider's own per-turn
# number, kept as it came and read by nothing: R8 measures Loughran-McDonald rates over our own tokenizer.
# One row per company: Alpha Vantage's fiscal year end month and its newest reported quarter with Alpha Vantage's own
# ``YYYYQn`` label, read off the free ``EARNINGS`` answer (``av_earnings.fiscal``; #1870). What ``OVERVIEW``'s
# ``FiscalYearEnd`` and ``LatestQuarter`` would say, which is premium on our keys.
FISCAL_CALENDAR = [("cik", "TEXT"), ("ticker", "TEXT NOT NULL"), ("fiscal_year_end_month", "INTEGER"),
                   ("latest_period_end", "DATE"), ("latest_report_date", "DATE"), ("latest_label", "TEXT"),
                   ("previous_label", "TEXT"), ("source", "TEXT NOT NULL"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]

EARNINGS_TRANSCRIPT = [("ticker", "TEXT NOT NULL"), ("quarter", "TEXT NOT NULL"), ("seq", "INTEGER NOT NULL"),
                       ("speaker", "TEXT"), ("title", "TEXT"), ("content", "TEXT"),
                       ("provider_sentiment", "DOUBLE"), ("source", "TEXT NOT NULL"), ("source_as_of", "DATE"),
                       ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]

# One row per event Audit Analytics recorded for a company of ours (``wrds/audit``, #1181 step C): a financial
# restatement, a late-filing notice (the NT forms), a director's or officer's change, or an auditor's opinion
# (``audit_opinion``, #3457: one with no flag is an opinion without a going-concern warning). ``kind`` says which,
# ``event_key`` is the feed's own key (an officer change names one person per row: ``person_key``, an opaque number,
# never a name). ``flags`` holds the labels of the feed's 0/1 columns that are 1 (``wrds_fund.AUDIT.SERVED``; empty
# for a late filing), ``action`` the officer feed's own word (Appointed, Resigned, ...). ``period_start`` and
# ``period_end`` are the restated span, the period a late filing is late for, or the fiscal year an opinion is on (signed
# on ``effective_date``). **A history, not a fresh flag:**
# the feeds are renewed once a quarter (``wrds_fund.WrdsAudit``), so the newest events of a
# company are in ``filing_item`` (the 8-K's own item) first.
AUDIT_FLAG = [("cik", "TEXT NOT NULL"), ("kind", "TEXT NOT NULL"), ("event_key", "TEXT NOT NULL"),
              ("person_key", "TEXT"), ("file_date", "DATE NOT NULL"), ("form", "TEXT"), ("effective_date", "DATE"),
              ("period_start", "DATE"), ("period_end", "DATE"), ("action", "TEXT"), ("flags", "VARCHAR[]"),
              ("source", "TEXT NOT NULL"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]

# One row per Compustat value that changed between two monthly snapshots, for a period both held (``wrds_fund``);
# ``cik`` NULL when the gvkey is no longer a Tier A company's.
REVISION = [("cik", "TEXT"), ("gvkey", "TEXT NOT NULL"), ("source", "TEXT NOT NULL"), ("datadate", "DATE NOT NULL"),
            ("item", "TEXT NOT NULL"), ("old_value", "DOUBLE"), ("new_value", "DOUBLE"), ("old_as_of", "DATE NOT NULL"),
            ("new_as_of", "DATE NOT NULL"), ("run_id", "TEXT")]

# Revenue by segment, product or country: the annual report's inline XBRL (``sec/filings``, its newest year) and
# Compustat's segments (``wrds/segments``). ``document_date`` is the date of the document a value came from (the
# SEC filing date; Compustat's ``srcdate``). ``report_tables`` (fundamentals 4): the tables of the filing, as role ids
# of its definition linkbase, in which the row's member stands on the row's axis (``linkbase.py``); NULL for
# Compustat's rows and for a filing with no linkbase stored. ``revenue_split`` (fundamentals 10, #2208): on the annual
# report's product rows, whether the row is a ``part`` of the set that adds up to the company's revenue, an ``overlap``
# with it, or stands in a list that adds up to more (``over``) or less (``under``); NULL on every other row, and where
# there is no revenue of that period to compare with (``segment_split.py``).
SEGMENT_REVENUE = [("cik", "TEXT NOT NULL"), ("period_end", "DATE NOT NULL"), ("period_start", "DATE"),
                   ("axis", "TEXT NOT NULL"), ("segment", "TEXT"), ("member", "TEXT"), ("concept", "TEXT"),
                   ("value", "DOUBLE NOT NULL"), ("unit", "TEXT"), ("accession", "TEXT"), ("form", "TEXT"),
                   ("document_date", "DATE"), ("source", "TEXT NOT NULL"), ("source_as_of", "DATE"),
                   ("fetched_at", "DOUBLE"), ("run_id", "TEXT"), ("report_tables", "VARCHAR[]"),
                   ("revenue_split", "TEXT")]
# A major customer's share: the annual report's ConcentrationRiskPercentage1, or Compustat's customer sales over the
# SEC's revenue of that year (``share`` NULL when there is none to divide by, or the ratio is above 1).
CUSTOMER_SHARE = [("cik", "TEXT NOT NULL"), ("period_end", "DATE NOT NULL"), ("customer", "TEXT"),
                  ("member", "TEXT"), ("benchmark", "TEXT"), ("share", "DOUBLE"), ("sales", "DOUBLE"),
                  ("customer_type", "TEXT"), ("accession", "TEXT"), ("form", "TEXT"), ("document_date", "DATE"),
                  ("source", "TEXT NOT NULL"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]

# The analyst rating counts per company and month (``recommendation.py``, #1856): the newest valid answer of each
# month, so the months this store has asked for accumulate past the source's four.
RECOMMENDATION = ([("cik", "TEXT NOT NULL"), ("ticker", "TEXT NOT NULL"), ("period", "DATE NOT NULL")]
                  + [(c, "INTEGER NOT NULL") for c in recommendation.COUNTS.values()]
                  + [("source", "TEXT NOT NULL"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"),
                     ("run_id", "TEXT")])

# One row per dated analyst action of a company (``yf_upgrades.py``, #3449): the firm, the grade before and after and the
# price target before and after. ``source_as_of`` is the day this store first saw the row as it stands, not a day of Yahoo's.
# ``graded_at`` is UTC, ``graded_on`` its day in New York.
# ``ticker`` is NULL for a company that left our list and whose ticker is another company's now.
ANALYST_ACTION = ([("cik", "TEXT NOT NULL"), ("ticker", "TEXT"), ("graded_at", "TIMESTAMP NOT NULL"),
                   ("graded_on", "DATE NOT NULL")]
                  + [(c, "TEXT") for c in yf_upgrades.TEXTS] + [(c, "DOUBLE") for c in yf_upgrades.TARGETS]
                  + [("source", "TEXT NOT NULL"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")])

# One row per 8-K or 8-K/A with item 2.02 of any company the SEC ever had (``sec_releases.py``, #3449): the day and the
# second its results were public on EDGAR, in UTC and in New York. ``ticker`` is NULL for a company not on our list; one
# that left the market is found by its CIK (``delisted_security.cik``).
EARNINGS_RELEASE = [("cik", "TEXT NOT NULL"), ("company_name", "TEXT"), ("ticker", "TEXT"),
                    ("accession", "TEXT NOT NULL"), ("form", "TEXT"), ("filing_date", "DATE"), ("report_date", "DATE"),
                    ("accepted_at", "TIMESTAMP"), ("accepted_ny", "TIMESTAMP"), ("source", "TEXT NOT NULL"),
                    ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]

# The newest analyst estimates per company, ticker and period (``av_estimates.py``, else ``estimates.py``; the snapshots stay in Parquet).
ESTIMATE = [(c, "TEXT NOT NULL" if c in ("cik", "ticker", "period") else t) for c, t in estimates.schema()] + [
    ("source", "TEXT NOT NULL")]

# Each company's ``PEER_K`` nearest companies on the GICS ladder (``PEER_LEVELS``, narrowest first), the closest
# newest annual revenue first within a rung (a company without one last); ``level`` the narrowest level they share.
PEER_GROUP = [("cik", "TEXT NOT NULL"), ("ticker", "TEXT NOT NULL"), ("peer_cik", "TEXT NOT NULL"),
              ("peer_ticker", "TEXT NOT NULL"), ("rank", "INTEGER NOT NULL"), ("level", "TEXT NOT NULL"),
              ("revenue", "DOUBLE"), ("peer_revenue", "DOUBLE"), ("run_id", "TEXT")]
PEER_K = 10
PEER_LEVELS = ("gsubind", "gind", "ggroup", "gsector")

SCHEMAS: dict[str, list[tuple[str, str]]] = {
    "fundamental_company": COMPANY,
    "fundamental_fact": FACT,
    "filing_item": FILING_ITEM,
    "earnings_event": EARNINGS_EVENT,
    "earnings_reported": EARNINGS_REPORTED,
    "earnings_report_history": EARNINGS_REPORT_HISTORY,
    "earnings_transcript": EARNINGS_TRANSCRIPT,
    "fiscal_calendar": FISCAL_CALENDAR,
    "audit_flag": AUDIT_FLAG,
    "fundamental_revision": REVISION,
    "segment_revenue": SEGMENT_REVENUE,
    "customer_share": CUSTOMER_SHARE,
    "estimate_latest": ESTIMATE,
    "recommendation_trend": RECOMMENDATION,
    "analyst_action": ANALYST_ACTION,
    "earnings_release": EARNINGS_RELEASE,
    # The bonds of our companies and their daily prices, the newest 504 trading days (``wrds_bonds.py``, #3456).
    "bond": wrds_bonds.BOND,
    "bond_day": wrds_bonds.BOND_DAY,
    "peer_group": PEER_GROUP,
    "source_difference": differences.SCHEMA,
}
TABLE_CHECKS: dict[str, list[str]] = {
    # Every row is annual, quarterly, one of the two under the standard the company left (``facts.OLD_ANNUAL``) or a
    # filer's year to date (``facts.YTD``), and a non-preliminary row carries its accession and filed date.
    "fundamental_fact": [f"CHECK (period_type IN {facts.PERIOD_TYPES})",
                         "CHECK (preliminary OR (accn IS NOT NULL AND filed IS NOT NULL))"],
    # Only ``item`` rows since #858: this layer cuts no document any more, so the ``document`` rows and the CHECK
    # that refused ``ok`` at the Value Chain board's cap went with the cut. The ``kind`` column stays, because the
    # readers filter on it and a served table keeps its shape. The text is ``filing_section`` (``sec/forms``).
    "filing_item": ["CHECK (kind = 'item')"],
    "segment_revenue": ["CHECK (axis IN ('business', 'product', 'geographic'))",
                        "CHECK (revenue_split IN ('part', 'overlap', 'over', 'under'))"],
    "audit_flag": [f"CHECK (kind IN {wrds_fund.AUDIT.KINDS})"],
    "source_difference": [differences.CHECK],
    "customer_share": ["CHECK (share IS NULL OR (share >= 0 AND share <= 1))"],
}
TABLES = tuple(SCHEMAS)
# #1414 G-12: the key each of these tables means to hold one row for. Not a constraint (the live file holds repeats:
# measured 1 Dec 2026, filing_item 3,024, earnings_event 657, customer_share 15,240 extra rows, estimate_latest 0), so
# a build names a table with repeats after it is built (``duplicate_key``) and drops nothing.
TABLE_KEYS: dict[str, tuple[str, ...]] = {
    "filing_item": ("cik", "accession", "item"),
    "earnings_event": ("cik", "report_date", "source"),
    "customer_share": ("cik", "period_end", "customer", "source"),
    "source_difference": ("cik", "source", "field", "period_type", "period_end"),
    "estimate_latest": ("cik", "ticker", "period"),
    "recommendation_trend": ("cik", "period", "source"),
    "analyst_action": ("cik", "graded_at", "firm"),
    "earnings_release": ("cik", "accession"),
    "bond": ("cusip",),
    "bond_day": ("cusip", "trade_date"),
}
VIEWS = ("fundamental_quarter", "edgar_financials", "sec_submissions", "earnings_calendar", "estimate_snapshots")

# The sources' staging tables, created empty here when a source is not registered (a test's registry).
STAGED: dict[str, list[tuple[str, str]]] = {
    companyfacts.STAGING["facts"]: facts.FACT,
    companyfacts.STAGING["company"]: facts.COMPANY,
    filings.STAGING["filings"]: filings.FILING,
    earnings.STAGING: earnings.SCHEMA,
    finnhub_earnings.STAGING: finnhub_earnings.SCHEMA,
    transcripts.STAGING: transcripts.SCHEMA,
    **{d.revision_staging: wrds_fund.REVISION for d in wrds_fund.DATASETS if d.revisions},
    **{d.staging: d.schema + wrds_fund.PROVENANCE for d in (wrds_fund.FUNDQ, wrds_fund.FUNDA)},
    uw_frozen.STAGING: uw_frozen.SCHEMA,
    av_earnings.STAGING: av_earnings.SCHEMA,
    av_earnings.FISCAL_STAGING: av_earnings.FISCAL_SCHEMA,
    yf_earnings.STAGING: yf_earnings.SCHEMA,
    estimates.STAGING: estimates.schema(),
    av_estimates.STAGING: av_estimates.SCHEMA,
    recommendation.STAGING: recommendation.SCHEMA,
    yf_upgrades.STAGING: yf_upgrades.SCHEMA,
    sec_releases.STAGING: sec_releases.SCHEMA,
    fsds.STAGING: fsds.SCHEMA,
    filings.STAGING["segments"]: filings.SEGMENT,
    filings.STAGING["customers"]: filings.CUSTOMER,
    filings.STAGING["header"]: filings.HEADER,
    **{wrds_fund.SEGMENTS.STAGING[p]: schema + wrds_fund.PROVENANCE
       for p, (schema, _, _, _) in wrds_fund.SEGMENTS.PARTS.items()},
    **{wrds_fund.AUDIT.STAGING[p]: schema + wrds_fund.PROVENANCE
       for p, (_, schema, _) in wrds_fund.AUDIT.PARTS.items()},
    **{wrds_bonds.STAGING[t]: spec["schema"] + wrds_fund.PROVENANCE for t, spec in wrds_bonds.SNAPSHOTS.items()},
}

# #1333 draft G-5: the two build checks over ``fundamental_fact``. A scale fact (a currency amount of the whole
# company) this many times its neighbouring fiscal year's, either way, is a unit or a tag error and not growth:
# measured on the live file 21 Nov 2026, 24 annual revenue rows jump 100x year on year (KIDZ 2024 1.07 bn -> 3.7 m,
# GSUN 2022 and 2023, UPC 2023 40 m -> 32.3 bn, CPT 2017, AIT 2011 and 2017, MWA 2011 and 2014, ANDE 2016,
# TIPT 2023, NBIS 2022). A real year-on-year 100x does happen to a company whose first year is a stub, so the rule
# names the row and drops nothing. Only annual rows are compared, and only to the fiscal year next to them.
FACT_JUMP_FACTOR = 100.0
FACT_JUMP_FIELDS = ("revenue", "total_assets")
# ... and an EPS over this many dollars a share is not a per-share figure: the filer tagged a share count or a dollar
# total under an EPS concept, with the correct ``USD/shares`` unit (#1414 G-5, the EDGAR read of 26 Nov 2026).
# Berkshire's A share earns some 20,000 dollars a share, so the bound is well above any real one and this kind is a
# flag, never a drop.
FACT_EPS_MAX = 1000.0
# The named problems, one kind each; ``key`` is the CIK unless the kind says otherwise.
ISSUE_KINDS: dict[str, str] = {
    "source_never_run": "a source this build needs has no data yet (key: the dataset)",
    **cik_moves.ISSUE_KINDS,
    "annual_figures_lost": ("a company had annual figures in the file before this build and has none in this one; open "
                            "until it has some again (key: the ticker, #2950)"),
    "statement_older_than_120_days": ("a Tier A quarterly filer whose newest statement was filed more than 120 days "
                                      "before the build's as-of"),
    "annual_statement_older_than_400_days": ("a Tier A annual-only filer (20-F, 40-F) whose newest statement was "
                                             "filed more than 400 days before the build's as-of; also a filer that "
                                             "moved to IFRS, whose last us-gaap statement is years old (TM: 2020)"),
    "no_statement": "a Tier A company with no SEC statement fact (not read yet, or no XBRL facts at the SEC)",
    "no_us_gaap_facts": "a Tier A company whose statements are not read from us-gaap (an IFRS filer or mover, read from ifrs-full)",
    "fact_jumps_100x": ("an annual scale fact (``FACT_JUMP_FIELDS``) at least FACT_JUMP_FACTOR times its own "
                        "neighbouring fiscal year's, either way: a unit or tag error in the source, not a company "
                        "that grew (key: cik:field:fiscal_year; #1333 draft G-5, KIDZ 2024 1.07 bn -> 3.7 m, "
                        "UPC 2023 40 m -> 32.3 bn)"),
    "eps_over_1000": ("an EPS fact over FACT_EPS_MAX dollars a share, either way: a figure that is not a per-share "
                      "amount, usually a share count or a dollar total, tagged by the filer under an EPS concept with "
                      "the correct USD/shares unit; named, not dropped (key: cik:field:fiscal_year; #1414 G-5: "
                      "10-Q/A 0000093556-22-000006 tags six share counts as diluted EPS beside four real ones)"),
    "duplicate_key": ("a served table holds more than one row for its ``TABLE_KEYS`` key (key: the table; #1414 "
                      "G-12): named, not dropped"),
}


def create(con: duckdb.DuckDBPyConnection, table: str) -> None:
    cols = [f'"{c}" {t}' for c, t in SCHEMAS[table]] + TABLE_CHECKS.get(table, [])
    con.execute(f"CREATE TABLE {table} ({', '.join(cols)})")


def _plain(table: str) -> list[tuple[str, str]]:
    return [(c, t.replace(" PRIMARY KEY", "").replace(" NOT NULL", "")) for c, t in SCHEMAS[table]]


def load(con: duckdb.DuckDBPyConnection, table: str, rows: list[dict]) -> int:
    """Create served ``table`` and insert Python ``rows`` into it (typed through ``base.rows_table``)."""
    create(con, table)
    if rows:
        base.rows_table(con, f"_load_{table}", _plain(table), rows)
        con.execute(f"INSERT INTO {table} SELECT * FROM _load_{table}")
        con.execute(f"DROP TABLE _load_{table}")
    return common.count(con, table)


# ── #446: a build on the live copy ───────────────────────────────────────────────────────────────────────────
# The served tables are then already there, with every company's rows. A company of ``common.DIRTY_TABLE`` has its
# rows deleted and reloaded from its staged partitions (the keyed sources stage only those companies); a part of a
# table that comes from a whole-reloaded source (Alpha Vantage, UW earnings, WRDS, Yahoo) is deleted and reloaded
# whole; a table made from the other served tables (companies, peers) and the views are made again.

DIRTY = f"(SELECT cik FROM {common.DIRTY_TABLE})"


def _clear(con: duckdb.DuckDBPyConnection, table: str, ciks, *parts: str) -> None:
    """Make ``table`` ready to take this build's rows: created empty on a whole build (``ciks`` None); on the live
    copy, each of ``parts`` deleted (a SQL condition; ``"dirty"`` the dirty companies' rows, any source)."""
    if ciks is None:
        create(con, table)
        return
    for part in parts:
        con.execute(f"DELETE FROM {table} WHERE " + (f"cik IN {DIRTY}" if part == "dirty" else part))


def _names(table: str) -> str:
    return ", ".join(f'"{c}"' for c, _ in SCHEMAS[table])


def _ensure_staging(con: duckdb.DuckDBPyConnection) -> None:
    for name, schema in STAGED.items():
        cols = ", ".join(f'"{c}" {t}' for c, t in schema)
        con.execute(f"CREATE TEMP TABLE IF NOT EXISTS {name} ({cols})")


# ── The served tables ─────────────────────────────────────────────────────────────────────────────────────────

def _facts(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``fundamental_fact``: the SEC facts, one row per (company, field, period type, period end), and the periods
    a company's predecessor CIK filed (#749).

    The ``preliminary`` column and its CHECK stay: they are the fact table's shape, and changing it would bump the
    serving version and rebuild every file. Nothing writes a preliminary row since ``uw/financials`` went (#659)."""
    _clear(con, "fundamental_fact", ciks, "dirty")
    names = _names("fundamental_fact")
    con.execute(f"""INSERT INTO fundamental_fact SELECT {names} FROM {companyfacts.STAGING['facts']}
                    QUALIFY row_number() OVER (PARTITION BY cik, field, period_type, period_end
                                               ORDER BY filed DESC, accn DESC) = 1""")
    _predecessor_facts(con, ciks)
    return common.count(con, "fundamental_fact")


def _predecessor_facts(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """The periods a company filed under an older CIK, served under the company's own CIK (#749); how many rows.

    A reorganisation or a redomicile gives the new registrant a new CIK, and the SEC serves everything filed before
    it only under the old one (Exxon Mobil: 20 annual years under CIK 34088, none under the successor). The
    predecessor's file is fetched as a company of its own (``common.with_predecessors``) and its rows stay
    under its own CIK as well; this adds a copy under the successor.

    **The guard is per field and period type**: only a period that ends *before* the successor's earliest period of
    that field and period type is taken, and every period of a field the successor never filed. So a restatement
    never replaces what the company itself reported, and the two never give one period two rows. The copied row
    keeps the predecessor's own ``accn``, ``form`` and ``filed``, which say which registrant filed it.

    **A hole between the successor's own periods** is filled as well (#2950): its first 10-Q repeats the quarter of a
    year ago, which put that quarter before the two its predecessor had filed since (Expro: Q4 2025 and Q1 2026 were
    missing). Only from what the predecessor filed before the successor filed any figure at all, so a predecessor
    that goes on reporting as a subsidiary adds nothing, and only where the successor has no period within
    ``wrds_fund.PERIOD_DAYS``.

    **A cost of revenue is no hole** where the successor has the period's revenue: ``partial_cost`` took it, and the gross
    profit derived from it, off as one part of the cost (#3186: Summit Midstream got four such rows of 2024 back). It is
    one where the successor's own gross profit is that revenue less this cost (#3388: Bunge's quarters of 2022).

    **A period of the standard the company left** (``facts.OLD_ANNUAL``, #3141) is copied only where it ends before every
    period, a year or a quarter, the successor tells a revenue, net income or total assets of: no year then stands there
    under two standards. Where the standard changed with the CIK, every period of the predecessor is one of these.

    A dirty build reaches here only for a dirty successor, because a changed predecessor partition marks its
    successor dirty (``common.dirty_ciks``), whose rows were just cleared and rebuilt above; and a dirty successor
    marks its predecessors dirty (#2126), so their rows are in the staging this reads.
    """
    pairs = common.predecessor_ciks()
    if ciks is not None:
        pairs = {c: p for c, p in pairs.items() if c in ciks}
    rows = [{"predecessor_cik": pre, "cik": cik} for cik, pres in pairs.items() for pre in pres]
    if not rows:
        return 0
    base.rows_table(con, "_predecessor", [("predecessor_cik", "TEXT"), ("cik", "TEXT")], rows)
    cols = ", ".join(f'f."{c}"' for c, _ in SCHEMAS["fundamental_fact"] if c != "cik")
    before = common.count(con, "fundamental_fact")
    old = (facts.OLD_ANNUAL, facts.OLD_QUARTERLY)
    staged, company = companyfacts.STAGING["facts"], companyfacts.STAGING["company"]
    con.execute(f"""
        INSERT INTO fundamental_fact
        WITH moved AS (          -- the pairs whose two companies report under different standards
            SELECT m.* FROM _predecessor m JOIN {company} p ON p.cik = m.predecessor_cik JOIN {company} n ON n.cik = m.cik
            WHERE p.us_gaap <> n.us_gaap AND m.cik IN (SELECT cik FROM {staged}))
        SELECT m.cik, {cols}
        FROM (SELECT f.* REPLACE (f.period_type || CASE WHEN moved.cik IS NULL THEN '' ELSE '{facts.OLD_STANDARD}' END
                                  AS period_type)
              FROM {staged} f LEFT JOIN moved ON moved.predecessor_cik = f.cik
              WHERE f.period_type <> '{facts.YTD}' AND (moved.cik IS NULL OR f.period_type NOT IN {old})
              QUALIFY row_number() OVER (PARTITION BY f.cik, f.field, f.period_type, f.period_end
                                         ORDER BY f.filed DESC, f.accn DESC) = 1) f
        JOIN _predecessor m ON m.predecessor_cik = f.cik
        LEFT JOIN (SELECT cik, field, period_type, min(period_end) AS earliest FROM fundamental_fact
                   GROUP BY cik, field, period_type) s
               ON s.cik = m.cik AND s.field = f.field AND s.period_type = f.period_type
        LEFT JOIN (SELECT cik, min(coalesce(first_filed, filed)) AS first_filed FROM {staged}
                   GROUP BY cik) w ON w.cik = m.cik
        WHERE (s.earliest IS NULL OR f.period_end < s.earliest OR f.filed < w.first_filed)
          AND NOT EXISTS (SELECT 1 FROM fundamental_fact o
                          WHERE o.cik = m.cik AND o.field = f.field AND o.period_type = f.period_type
                            AND abs(date_diff('day', o.period_end, f.period_end)) <= {wrds_fund.PERIOD_DAYS})
          AND NOT (f.period_type IN {old} AND EXISTS (
                   SELECT 1 FROM fundamental_fact o
                   WHERE o.cik = m.cik AND o.field IN {tuple(sorted(facts.STATEMENT_LINES))} AND o.period_type NOT IN {old}
                     AND date_diff('day', o.period_end, f.period_end) >= -{wrds_fund.PERIOD_DAYS}))
          AND NOT ((f.field IN {partial_cost.COST_FIELDS} OR f.field = 'gross_profit' AND f.derived) AND EXISTS (
                   SELECT 1 FROM fundamental_fact o
                   WHERE o.cik = m.cik AND o.field = 'revenue' AND o.period_type = f.period_type
                     AND abs(date_diff('day', o.period_end, f.period_end)) <= {wrds_fund.PERIOD_DAYS}
                     AND NOT (f.field IN {partial_cost.COST_FIELDS} AND EXISTS (
                         SELECT 1 FROM fundamental_fact g
                         WHERE g.cik = m.cik AND g.field = 'gross_profit' AND g.period_type = o.period_type
                           AND g.period_end = o.period_end
                           AND abs(o.value - f.value - g.value) <= 0.001 * abs(o.value)))))""")
    con.execute("DROP TABLE _predecessor")
    return common.count(con, "fundamental_fact") - before


def _filing_items(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``filing_item``: every listed filing and 8-K item. The document texts went with the cut (#858): they are
    ``filing_section`` of ``sec/forms``, the one cutter."""
    _clear(con, "filing_item", ciks, "dirty")
    con.execute(f"""
        INSERT INTO filing_item
        SELECT cik, accession, form, filing_date, report_date, primary_document, 'item', item, NULL, NULL, NULL,
               '{filings.NAME}', source_as_of, fetched_at, run_id, accepted_at FROM {filings.STAGING['filings']}""")
    _predecessor_filings(con, ciks)
    return common.count(con, "filing_item")


def _predecessor_filings(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """A predecessor's filings, listed under its successor's CIK too (#749); how many rows.

    A filing up to the day the successor took over (``common.moved_on``); where that day is not known, one older than
    the successor's first filing of its own. A known day is the only limit (#3135): a new holding company files for
    months before it takes over, and the old one's reports of those months were on nobody's list (27 Dec 2026, #3099:
    SYY's of August and November, 22 reports of 12 companies). What the old company files after that day is a
    subsidiary's, also where the successor's own first filing is later still. A filing both numbers, or two old ones,
    are on is listed once, and the predecessor's rows stay under its own CIK as well. A dirty build reaches here only
    for a dirty successor (``common.dirty_ciks``), whose rows were just cleared.
    """
    pairs = common.predecessor_ciks()
    if ciks is not None:
        pairs = {c: p for c, p in pairs.items() if c in ciks}
    days = common.moved_on() if pairs else {}
    rows = [{"predecessor_cik": pre, "cik": cik, "moved_on": days.get(pre)}
            for cik, pres in pairs.items() for pre in pres]
    if not rows:
        return 0
    base.rows_table(con, "_predecessor", [("predecessor_cik", "TEXT"), ("cik", "TEXT"), ("moved_on", "DATE")], rows)
    cols = ", ".join(f'f."{c}"' for c, _ in SCHEMAS["filing_item"] if c != "cik")
    before = common.count(con, "filing_item")
    con.execute(f"""
        INSERT INTO filing_item
        SELECT m.cik, {cols}
        FROM (SELECT * FROM filing_item WHERE cik IN (SELECT predecessor_cik FROM _predecessor)) f
        JOIN _predecessor m ON m.predecessor_cik = f.cik
        LEFT JOIN (SELECT cik, min(filing_date) AS earliest FROM filing_item GROUP BY cik) s ON s.cik = m.cik
        WHERE CASE WHEN m.moved_on IS NULL THEN s.earliest IS NULL OR f.filing_date < s.earliest
                   ELSE f.filing_date <= m.moved_on END
          AND NOT EXISTS (SELECT 1 FROM filing_item o WHERE o.cik = m.cik AND o.accession = f.accession)
        QUALIFY dense_rank() OVER (PARTITION BY m.cik, f.accession ORDER BY m.predecessor_cik) = 1""")
    con.execute("DROP TABLE _predecessor")
    return common.count(con, "filing_item") - before


EARNINGS_8K_ITEM = "2.02"


def _earnings(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``earnings_event``: Finnhub's and Alpha Vantage's coming reports of the Tier A tickers (each its own
    ``source``; the readers prefer Finnhub, #1860), and the 8-K item 2.02 reports. Those come from ``filing_item``,
    which lists a predecessor's filings under its successor too (#2950: XOM had 3 of its 26 past report days)."""
    dirty = f"AND f.cik IN {DIRTY}" if ciks is not None else ""
    _clear(con, "earnings_event", ciks, f"source = '{earnings.NAME}'", f"source = '{finnhub_earnings.NAME}'",
           f"source = '{filings.NAME}' AND cik IN {DIRTY}")
    con.execute(f"""
        INSERT INTO earnings_event
        SELECT c.cik, a.symbol, a.report_date, a.time_of_day, a.fiscal_date_ending, a.estimate, a.currency, false,
               NULL, '{earnings.NAME}', a.source_as_of, a.fetched_at, a.run_id
        FROM {earnings.STAGING} a JOIN (SELECT DISTINCT ticker, cik FROM fundamental_company) c ON c.ticker = a.symbol
        UNION ALL
        SELECT c.cik, h.symbol, h.report_date, h.time_of_day, NULL, h.estimate, NULL, false, NULL,
               '{finnhub_earnings.NAME}', h.source_as_of, h.fetched_at, h.run_id
        FROM {finnhub_earnings.STAGING} h JOIN (SELECT DISTINCT ticker, cik FROM fundamental_company) c
          ON c.ticker = h.symbol
        UNION ALL
        SELECT DISTINCT f.cik, NULL, f.filing_date, NULL, NULL, NULL, NULL, true, f.accession, '{filings.NAME}',
               f.source_as_of, f.fetched_at, f.run_id
        FROM filing_item f
        WHERE f.form = '8-K' AND f.item = '{EARNINGS_8K_ITEM}' AND f.filing_date IS NOT NULL {dirty}""")
    return common.count(con, "earnings_event")


#: A reported EPS beyond this many dollars a share, either way, is not served in ``earnings_reported``: no company
#: reports one (Berkshire's A share is some 20,000). Measured on the 5 Dec 2026 build: Yahoo's EPS for a name with
#: large reverse splits comes scaled by the split product (TOPS 4.65e14, ASTI -5.8e12, NUWE, WHLR), and UW wrote a
#: placeholder of +-999,999.9999 (205 rows, 18 companies). The quarter falls to the next source, or stays empty.
EPS_REPORTED_MAX = 100_000.0


def _earnings_reported(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``earnings_reported``: the reported EPS per company and quarter, its consensus and its surprise as the source
    serves them (#1643, UW exit): Alpha Vantage's (``alphavantage/earnings``) first, then Yahoo's
    (``yfinance/earnings``, its report day matched to ``earnings_report_history``'s within
    ``yf_earnings.MATCH_DAYS``, which gives it its quarter), then the frozen UW rows (``uw_frozen``, source
    ``uw/earnings``, never fetched again since 5 Dec 2026) for a quarter neither has within ``wrds_fund.PERIOD_DAYS``.
    ``source`` says which on every row.

    Named by :func:`_company_ticker`'s ticker and not by the symbol a source wrote (#1545). Built after
    ``earnings_report_history``, whose quarters Yahoo's rows need."""
    _clear(con, "earnings_reported", ciks, "true")
    _company_ticker(con)
    cols = "cik, ticker, period_end, report_date, eps_reported, eps_estimate, surprise_pct, source, source_as_of, " \
           "fetched_at, run_id"
    near = f"abs(date_diff('day', h.period_end, x.period_end)) <= {wrds_fund.PERIOD_DAYS}"
    sane = f"eps_reported IS NOT NULL AND abs(eps_reported) <= {EPS_REPORTED_MAX}"
    after = "report_date > period_end"   # a day on or before its own quarter's end is a placeholder, not a report
    con.execute(f"""
        INSERT INTO earnings_reported
        WITH a AS (SELECT {cols} FROM {av_earnings.STAGING} WHERE {sane} AND {after}),
        y AS (SELECT y.cik, y.ticker, h.period_end, y.report_date, y.eps_reported, y.eps_estimate, y.surprise_pct,
                     '{yf_earnings.NAME}' AS source, y.source_as_of, y.fetched_at, y.run_id
              FROM {yf_earnings.STAGING} y JOIN earnings_report_history h ON h.cik = y.cik
                   AND abs(date_diff('day', h.report_date, y.report_date)) <= {yf_earnings.MATCH_DAYS}
              WHERE y.{sane} AND y.report_date > h.period_end
              QUALIFY row_number() OVER (PARTITION BY y.cik, h.period_end
                                         ORDER BY abs(date_diff('day', h.report_date, y.report_date)),
                                                  y.report_date) = 1),
        y1 AS (SELECT * FROM y   -- one Yahoo release dates one quarter: the latest that ended before it
               QUALIFY row_number() OVER (PARTITION BY cik, report_date ORDER BY period_end DESC) = 1),
        -- one release is one row (#2273 item 12): a Yahoo row on Alpha Vantage's report day is that release, even
        -- when the two date it to quarter ends more than PERIOD_DAYS apart (ZUMZ, TLYS, BBW: a January year end)
        y2 AS (SELECT * FROM y1 x WHERE NOT EXISTS (SELECT 1 FROM a h WHERE h.cik = x.cik
                                                    AND ({near} OR h.report_date = x.report_date))),
        u AS (SELECT {cols} FROM {uw_frozen.STAGING} x WHERE {sane} AND {after}
              AND NOT EXISTS (SELECT 1 FROM a h WHERE h.cik = x.cik AND ({near} OR h.report_date = x.report_date))
              AND NOT EXISTS (SELECT 1 FROM y2 h WHERE h.cik = x.cik AND ({near} OR h.report_date = x.report_date))),
        allrows AS (SELECT * FROM a UNION ALL SELECT * FROM y2 UNION ALL SELECT * FROM u)
        SELECT r.cik, coalesce(t.ticker, r.ticker), r.period_end, r.report_date, r.eps_reported, r.eps_estimate,
               r.surprise_pct, r.source, r.source_as_of, r.fetched_at, r.run_id
        FROM allrows r LEFT JOIN {COMPANY_TICKER} t ON t.cik = r.cik
        WHERE r.cik IN (SELECT cik FROM fundamental_company)""")
    return common.count(con, "earnings_reported")


#: An 8-K item 2.02 dates a quarter when its release day falls within this many days after the quarter's end (avo
#: 1 Dec 2026, "UW den cikmak icin bir yol daha"). shortcut: a day window, not a match of the release to its quarter;
#: a release more than 120 days late is missed. The same bound marks a Compustat ``rdq`` as not a release day: an
#: ``rdq`` past it is the 10-K's filing day (#1414 G-7, measured 4 Dec 2026: 839 such pairs, 62 % of them Q4).
SEC_REPORT_DAYS = 120
#: With no usable ``rdq``, a first release within ``EARLY_DAYS`` after the quarter's end is an announcement ahead of the
#: report when another stands within ``REPORT_FILING_DAYS`` before the quarter's own 10-Q or 10-K (#3080: CTVA 1 Oct
#: 2025, reported 4 Nov; RICK 13 Jan 2026, reported 7 May). A later first release is the report, whatever follows it.
EARLY_DAYS, REPORT_FILING_DAYS = 15, 10
#: What shows that an Alpha Vantage quarter without a reported EPS is out (#3308): results in an 8-K or any 6-K this many
#: days from its report day, or a periodic report of a quarter that ends this many days from its own end.
SHOWN_DAYS, SHOWN_END_DAYS = 5, 15
PERIODIC = "('10-Q', '10-K', '10-QT', '10-KT', '20-F', '40-F')"


def _shown(quarters: str) -> str:
    """SQL: the ``(cik, period_end)`` of ``quarters`` (``cik, period_end, report_date``) whose report a stored filing shows.

    Alpha Vantage keeps the day it expected a report on when that day passes without one (YCBD, 18 Dec 2026). On 29 Dec
    2026 46 served days had no reported EPS; for 28 a filing showed the report."""
    return f"""SELECT DISTINCT x.cik, x.period_end FROM ({quarters}) x JOIN filing_item f ON f.cik = x.cik
        AND f.filing_date > x.period_end AND (
            f.item = '{EARNINGS_8K_ITEM}' AND f.form LIKE '8-K%'
              AND abs(date_diff('day', coalesce(f.report_date, f.filing_date), x.report_date)) <= {SHOWN_DAYS}
            OR f.form LIKE '6-K%' AND abs(date_diff('day', f.filing_date, x.report_date)) <= {SHOWN_DAYS}
            OR f.form IN {PERIODIC}
              AND abs(date_diff('day', f.report_date, x.period_end)) <= {SHOWN_END_DAYS})"""


def _report_history(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``earnings_report_history``: the day each past quarter was reported (#1414 G-7, measured 4 Dec 2026).

    **The 8-K item 2.02 release day is the truth for a past quarter**: its event day (``filing_item.report_date``),
    not its filing day, which lags it in 18 % of the 155k item 2.02 rows. Per Compustat quarter (``wrds/fundq``):
    the 2.02 release within ``SEC_REPORT_DAYS`` after the quarter's end that lies nearest Compustat's ``rdq`` is served
    as ``sec/filings``; one on the ``rdq`` of another quarter (a day off counts, however late it is) is that quarter's
    and does not date this one, unless its own ``rdq`` is there too (#3418: a year's results in April, then a 10-Q
    without a release). Where that one is the nearest, ``rdq`` is served, not a release further off.
    With no usable ``rdq`` it is the first release; but one within ``EARLY_DAYS`` after the quarter's end gives way to
    the first within ``REPORT_FILING_DAYS`` before the quarter's own 10-Q or 10-K, however late that was filed, unless
    Compustat dates another quarter there (a day off counts; #3080), or the next quarter has ended by then and no
    later release came by its own report: the release is then that quarter's (PIII, 14 Oct 2022). That later release
    may be the one of the quarter after next: asking for one more changed 1 of 307,838 days, and wrongly (Barnes &
    Noble Education filed two late 10-Qs with one release on 20 Jan 2026). A release so given to a late quarter dates
    no other, the earlier quarter first (#3210). With no such release, ``rdq`` is served as ``wrds/fundq``, unless it
    is more than ``SEC_REPORT_DAYS`` after the quarter's end (then it is the 10-K's day, not the release's, and the
    quarter is left to the fills below). Where the release and ``rdq`` name the same day
    the row stays Compustat's (94 % of pairs).

    Two Compustat companies of one CIK that hold the same quarter: the earlier usable ``rdq`` is kept (the day the
    results were first public), then the lower gvkey. An Alpha Vantage quarter (``alphavantage/earnings``) is a
    fill only when no Compustat-dated row ends within ``wrds_fund.PERIOD_DAYS`` of it (#1649) and, without a
    reported EPS, only when a filing shows the report (:func:`_shown`), and a frozen UW
    quarter (``uw_frozen``) only when none of those does, and **never with a day on or before its own quarter's
    end** (10,112 of UW's 276,517 rows: a placeholder, not a report day), because the sources write a 52/53-week
    year's end differently. Every source is reloaded whole by every build, so the table is too."""
    _clear(con, "earnings_report_history", ciks, "true")
    con.execute(f"""
        INSERT INTO earnings_report_history
        WITH k AS (
            SELECT cik, coalesce(report_date, filing_date) AS day, any_value(source_as_of) AS source_as_of,
                   any_value(fetched_at) AS fetched_at, any_value(run_id) AS run_id
            FROM filing_item WHERE item = '{EARNINGS_8K_ITEM}' AND form LIKE '8-K%'
              AND coalesce(report_date, filing_date) IS NOT NULL
            GROUP BY cik, coalesce(report_date, filing_date)),
        q AS (
            SELECT c.cik, s.datadate AS period_end, s.gvkey, s.source_as_of, s.fetched_at, s.run_id,
                   s.fyearq AS fiscal_year, s.fqtr AS fiscal_quarter,
                   CASE WHEN s.rdq <= s.datadate + INTERVAL {SEC_REPORT_DAYS} DAY THEN s.rdq END AS rdq,
                   s.rdq AS stated      -- however late
            FROM {wrds_fund.FUNDQ.staging} s JOIN {wrds_fund._links()} c ON c.gvkey = s.gvkey
            WHERE s.datadate IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY c.cik, s.datadate ORDER BY rdq NULLS LAST, s.gvkey) = 1),
        qn AS (SELECT *, lead(period_end) OVER (PARTITION BY cik ORDER BY period_end) AS next_end FROM q),
        own AS (    -- the days its own report and the next quarter's were filed, where Compustat has no usable day
            SELECT q.cik, q.period_end, q.next_end,
                   min(i.filing_date) FILTER (WHERE abs(date_diff('day', i.report_date, q.period_end))
                                                    <= {wrds_fund.PERIOD_DAYS}) AS filed,
                   min(i.filing_date) FILTER (WHERE abs(date_diff('day', i.report_date, q.next_end))
                                                    <= {wrds_fund.PERIOD_DAYS}) AS next_filed
            FROM qn q JOIN filing_item i ON i.cik = q.cik AND i.form IN ('10-Q', '10-K') AND i.filing_date > q.period_end
            WHERE q.rdq IS NULL GROUP BY q.cik, q.period_end, q.next_end),
        beside AS (
            SELECT o.cik, o.period_end, k.day FROM own o JOIN k ON k.cik = o.cik AND k.day > o.period_end
                   AND k.day BETWEEN o.filed - INTERVAL {REPORT_FILING_DAYS} DAY AND o.filed
            WHERE NOT EXISTS (SELECT 1 FROM q x WHERE x.cik = o.cik AND abs(date_diff('day', x.rdq, k.day)) <= 1)
              AND EXISTS (SELECT 1 FROM k e WHERE e.cik = o.cik AND e.day > o.period_end
                          AND e.day <= o.period_end + INTERVAL {EARLY_DAYS} DAY)
              AND (o.next_end IS NULL OR k.day <= o.next_end    -- past it, only when the next quarter has its own
                   OR EXISTS (SELECT 1 FROM k n WHERE n.cik = o.cik AND n.day > k.day AND n.day <= o.next_filed))),
        dated AS (      -- the quarters Compustat dates on a release's day, a day off counts
            SELECT k.cik, k.day, q.period_end FROM k JOIN q ON q.cik = k.cik
                   AND q.stated BETWEEN k.day - INTERVAL 1 DAY AND k.day + INTERVAL 1 DAY),
        near AS (   -- an inner join: DuckDB hashes no left join that carries an OR, and compares every pair of rows
            SELECT q.cik, q.period_end, k.day, k.source_as_of AS k_as_of, k.fetched_at AS k_fetched, k.run_id AS k_run,
                   -- another quarter's report, unless Compustat dates this one there too (#3418)
                   NOT coalesce(abs(date_diff('day', q.stated, k.day)) <= 1, false) AND EXISTS (
                       SELECT 1 FROM dated d WHERE d.cik = q.cik AND d.day = k.day
                       AND abs(date_diff('day', d.period_end, q.period_end)) > {wrds_fund.PERIOD_DAYS}) AS others
            FROM qn q JOIN (SELECT k.*, b.period_end AS reports FROM k LEFT JOIN
                           (SELECT cik, day, min(period_end) AS period_end FROM beside GROUP BY ALL) b USING (cik, day)) k
                 ON k.cik = q.cik AND k.day > q.period_end
                    AND (k.reports = q.period_end     -- a release that dates another late quarter is not this one's (#3210)
                         OR k.reports IS NULL AND k.day <= q.period_end + INTERVAL {SEC_REPORT_DAYS} DAY
                            AND (q.next_end IS NULL OR k.day <= q.next_end))     -- else a later quarter owns it
            QUALIFY NOT others AND row_number() OVER (     -- the nearest is another quarter's: ``rdq`` if there is one
                PARTITION BY q.cik, q.period_end
                ORDER BY others AND q.rdq IS NULL, coalesce(k.reports = q.period_end, false) DESC,
                         abs(date_diff('day', coalesce(q.rdq, q.period_end::DATE), k.day)), k.day) = 1),
        r AS (SELECT * FROM q LEFT JOIN near USING (cik, period_end)),
        we AS (
            SELECT cik, period_end, coalesce(day, rdq) AS report_date,
                   CASE WHEN day IS NULL OR day = rdq THEN gvkey END AS gvkey,
                   CASE WHEN day IS NULL OR day = rdq THEN '{wrds_fund.FUNDQ.name}' ELSE '{filings.NAME}' END AS source,
                   CASE WHEN day IS NULL OR day = rdq THEN source_as_of ELSE k_as_of END AS source_as_of,
                   CASE WHEN day IS NULL OR day = rdq THEN fetched_at ELSE k_fetched END AS fetched_at,
                   CASE WHEN day IS NULL OR day = rdq THEN run_id ELSE k_run END AS run_id,
                   fiscal_year, fiscal_quarter, rdq
            FROM r WHERE coalesce(day, rdq) IS NOT NULL),
        w AS (
            SELECT * EXCLUDE (rdq) FROM we x
            WHERE x.rdq IS NOT NULL OR x.source = '{filings.NAME}' AND NOT EXISTS (
                SELECT 1 FROM we y WHERE y.cik = x.cik AND y.rdq IS NOT NULL AND y.period_end <> x.period_end
                AND abs(date_diff('day', y.period_end, x.period_end)) <= {wrds_fund.PERIOD_DAYS})),
        shown AS ({_shown(f"SELECT * FROM {av_earnings.STAGING} WHERE eps_reported IS NULL")}),
        a AS (
            SELECT x.cik, x.period_end, x.report_date, NULL AS gvkey, '{av_earnings.NAME}' AS source,
                   x.source_as_of, x.fetched_at, x.run_id, NULL::INTEGER AS fiscal_year,
                   NULL::INTEGER AS fiscal_quarter
            FROM {av_earnings.STAGING} x
            WHERE x.cik IN (SELECT cik FROM fundamental_company) AND x.report_date IS NOT NULL
              AND x.period_end IS NOT NULL AND x.report_date > x.period_end
              AND (x.eps_reported IS NOT NULL OR (x.cik, x.period_end) IN (SELECT (cik, period_end) FROM shown))
              AND NOT EXISTS (SELECT 1 FROM w k WHERE k.cik = x.cik
                              AND (abs(date_diff('day', k.period_end, x.period_end)) <= {wrds_fund.PERIOD_DAYS}
                                   OR k.report_date = x.report_date))),
        known AS (SELECT cik, period_end, report_date FROM w UNION ALL SELECT cik, period_end, report_date FROM a)
        SELECT * FROM w
        UNION ALL
        SELECT * FROM a
        UNION ALL
        SELECT u.cik, u.period_end, u.report_date, NULL, u.source, u.source_as_of, u.fetched_at, u.run_id,
               NULL::INTEGER, NULL::INTEGER
        FROM {uw_frozen.STAGING} u
        WHERE u.cik IN (SELECT cik FROM fundamental_company) AND u.report_date IS NOT NULL
          AND u.period_end IS NOT NULL AND u.report_date > u.period_end
          AND NOT EXISTS (SELECT 1 FROM known k WHERE k.cik = u.cik
                          AND (abs(date_diff('day', k.period_end, u.period_end)) <= {wrds_fund.PERIOD_DAYS}
                               OR k.report_date = u.report_date))""")
    return common.count(con, "earnings_report_history")


def _transcripts(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``earnings_transcript``: every stored earnings-call turn, in the order spoken.

    Keyed by ticker and quarter rather than by company, so this one is not cleared per dirty CIK: ``"true"``
    empties it on the live copy and the staging, which holds every call on disk, fills it again whole. One
    (ticker, quarter) answered twice -- a re-fetch of a call the provider revised -- keeps the newer fetch, turn
    by turn.

    ``_clear`` and not a bare ``DELETE``: on a whole build (``ciks`` None) the build file is **fresh and has no
    tables at all**, so the table is created here, as every other served table of this kind is.
    """
    _clear(con, "earnings_transcript", ciks, "true")
    con.execute(f"""
        INSERT INTO earnings_transcript
        SELECT ticker, quarter, seq, speaker, title, content, provider_sentiment,
               '{transcripts.NAME}' AS source, source_as_of, fetched_at, run_id
        FROM {transcripts.STAGING}
        WHERE ticker IS NOT NULL AND quarter IS NOT NULL AND seq IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY ticker, quarter, seq ORDER BY fetched_at DESC) = 1""")
    return common.count(con, "earnings_transcript")


def _fiscal_calendar(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``fiscal_calendar``: one row per company, from its newest ``EARNINGS`` answer (#1870). Keyed by ticker, so
    it is made again whole from the staging, as ``earnings_transcript`` is. An answer stored under a predecessor's CIK
    is served under its successor's; not under whatever CIK the ticker has now, which may be another company's.

    The answer's newest quarter can be one whose expected day passed without a report (#3308): it has no EPS, no filing
    that shows it (:func:`_shown`) and no day in ``earnings_report_history``, which is built before this table. The
    company's newest reported quarter stands then, whatever its source: that table, an Alpha Vantage quarter with an EPS,
    a periodic filing. A company without one has no row."""
    _clear(con, "fiscal_calendar", ciks, "true")
    base.rows_table(con, "_heir", [("old", "TEXT"), ("new", "TEXT")],
                    [{"old": pre, "new": cik} for cik, pres in common.predecessor_ciks().items() for pre in pres])
    con.execute(f"""
        INSERT INTO fiscal_calendar
        SELECT coalesce((SELECT h.new FROM _heir h WHERE h.old = a.cik), a.cik), ticker, fiscal_year_end_month,
               latest_period_end, latest_report_date, latest_label, previous_label, '{av_earnings.NAME}' AS source, source_as_of, fetched_at, run_id
        FROM {av_earnings.FISCAL_STAGING} a
        WHERE ticker IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY source_as_of DESC, fetched_at DESC) = 1""")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _quarter AS
        SELECT c.ticker, c.cik, c.fiscal_year_end_month AS month, s.period_end, max(s.eps_reported) AS eps,
               first(s.report_date ORDER BY s.eps_reported IS NULL) AS report_date
        FROM {av_earnings.STAGING} s LEFT JOIN _heir h ON h.old = s.cik
        JOIN fiscal_calendar c ON c.cik = coalesce(h.new, s.cik)
        WHERE s.report_date IS NOT NULL GROUP BY ALL""")
    con.execute("DROP TABLE _heir")
    con.execute("""
        CREATE OR REPLACE TEMP TABLE _doubt AS SELECT q.* FROM _quarter q JOIN fiscal_calendar c USING (ticker)
        WHERE q.period_end = c.latest_period_end AND q.eps IS NULL""")
    late = con.execute(f"""
        SELECT ticker, cik, month FROM _doubt d ANTI JOIN ({_shown("SELECT * FROM _doubt")}) USING (cik, period_end)
        WHERE NOT EXISTS (SELECT 1 FROM earnings_report_history h WHERE h.cik = d.cik
              AND abs(date_diff('day', h.period_end, d.period_end)) <= {wrds_fund.PERIOD_DAYS})
        """).fetchall() if common.count(con, "_doubt") else []
    for ticker, cik, month in late:
        quarters: dict[str, tuple] = {}          # by label, from the best source: two of them can name another day as its end
        for end, day in con.execute(f"""
                SELECT period_end, report_date FROM (
                    SELECT 1 AS source, period_end, report_date FROM earnings_report_history WHERE cik = $cik
                    UNION ALL SELECT 2, period_end, report_date FROM _quarter WHERE ticker = $ticker AND eps IS NOT NULL
                    UNION ALL SELECT 3, report_date, min(filing_date) FROM filing_item
                              WHERE cik = $cik AND form IN {PERIODIC} GROUP BY report_date)
                WHERE report_date > period_end ORDER BY source, period_end DESC""", {"cik": cik, "ticker": ticker}).fetchall():
            if label := av_earnings.label_of(end, month):
                quarters.setdefault(label, (end, day))
        if not quarters:
            con.execute("DELETE FROM fiscal_calendar WHERE ticker = ?", [ticker])
            continue
        label, previous, *_ = *sorted(quarters, reverse=True), None                                 # YYYYQn sorts by time
        con.execute("UPDATE fiscal_calendar SET latest_period_end = ?, latest_report_date = ?, latest_label = ?, "
                    "previous_label = ? WHERE ticker = ?", [*quarters[label], label, previous, ticker])
    con.execute("DROP TABLE _doubt")
    con.execute("DROP TABLE _quarter")
    return common.count(con, "fiscal_calendar")


def _audit_flags(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``audit_flag``: the Audit Analytics feeds' rows of our companies, one row per event. The newest
    snapshot is reloaded whole by every build, so the table is made again whole too."""
    _clear(con, "audit_flag", ciks, "true")
    con.execute("INSERT INTO audit_flag " + " UNION ALL ".join(
        wrds_fund.AUDIT.served_sql(part) for part in wrds_fund.AUDIT.SERVED))
    return common.count(con, "audit_flag")


def _revisions(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``fundamental_revision``: the Compustat revisions of ``fundq`` and ``funda``, with the company's CIK."""
    _clear(con, "fundamental_revision", ciks, "true")
    union = " UNION ALL ".join(f"SELECT * FROM {d.revision_staging}" for d in wrds_fund.DATASETS if d.revisions)
    con.execute(f"""
        INSERT INTO fundamental_revision
        SELECT c.cik, r.gvkey, r.source, r.datadate, r.item, r.old_value, r.new_value, r.old_as_of, r.new_as_of,
               r.run_id
        FROM ({union}) r LEFT JOIN {_links()} c ON c.gvkey = r.gvkey""")
    return common.count(con, "fundamental_revision")


#: #1351: the member a Compustat geographic segment is served under when ``seg_geo`` gives it exactly one area. An
#: ISO area (alpha-3, ``USA``) becomes the annual report's own country member, ``country:US``, so the two sources
#: pair on ``member``; a Compustat region code (``REG``, ``EUROPE``) becomes ``region:EUROPE``, kept for the region
#: mapping that is still avo's decision. A segment that spans several areas, or has none, keeps ``GEOSEG <sid>``:
#: its sales cannot be split between its areas.
ISO_PREFIX, REGION_PREFIX = "country:", "region:"


def _geo_members(con: duckdb.DuckDBPyConnection) -> str:
    """The TEMP table ``(gvkey, datadate, sid, member)`` of the single-area geographic segments (:data:`ISO_PREFIX`)."""
    seg = wrds_fund.SEGMENTS
    # A TEMP table, so nothing of it lands in the served file; the codes are a published list of letters only.
    pairs = ", ".join(f"('{a3}', '{a2}')" for a3, a2 in sorted(iso3166.codes().items())
                      if a3.isalpha() and a2.isalpha())
    con.execute(f"CREATE OR REPLACE TEMP TABLE _seg_iso AS SELECT * FROM (VALUES {pairs}) t(a3, a2)")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _seg_geo_member AS
        SELECT g.gvkey, g.datadate, g.sid,
               CASE WHEN any_value(g.gareat) = 'ISO' AND any_value(i.a2) IS NOT NULL
                    THEN '{ISO_PREFIX}' || any_value(i.a2)
                    WHEN any_value(g.gareat) = 'REG' THEN '{REGION_PREFIX}' || upper(trim(any_value(g.gareag))) END
               AS member
        FROM {seg.STAGING['seg_geo']} g LEFT JOIN _seg_iso i ON i.a3 = upper(trim(g.gareag))
        WHERE g.stype = 'GEOSEG' AND g.gareag IS NOT NULL AND trim(g.gareag) <> ''
        GROUP BY g.gvkey, g.datadate, g.sid
        HAVING count(DISTINCT upper(trim(g.gareag))) = 1""")
    return "_seg_geo_member"


def _differences(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``source_difference``: made whole from this build's facts, reported EPS and Compustat snapshots (#2207)."""
    _clear(con, "source_difference", ciks, "true")
    differences.load(con)
    return common.count(con, "source_difference")


def _segments(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``segment_revenue``: the annual report's segments and Compustat's (business and geographic). A Compustat
    geographic segment with one area is served under that area's member (:data:`ISO_PREFIX`, #1351)."""
    seg = wrds_fund.SEGMENTS
    _clear(con, "segment_revenue", ciks, f"source = '{filings.NAME}' AND cik IN {DIRTY}", f"source <> '{filings.NAME}'")
    axis = " ".join(f"WHEN '{t}' THEN '{a}'" for t, a in sorted(wrds_fund.SEGMENT_TYPES.items()))
    geo = _geo_members(con)
    con.execute(f"""
        INSERT INTO segment_revenue
        SELECT cik, period_end, period_start, axis, segment, member, concept, value, unit, accession, form,
               filing_date, '{filings.NAME}', source_as_of, fetched_at, run_id, report_tables, NULL
        FROM {filings.STAGING['segments']} WHERE period_end IS NOT NULL AND value IS NOT NULL
        UNION ALL
        SELECT c.cik, w.datadate, NULL, CASE w.stype {axis} END, w.snms,
               coalesce(CASE WHEN w.stype = 'GEOSEG' THEN a.member END, w.stype || ' ' || w.sid), 'sales',
               w.sales * {wrds_fund.MILLION}, 'USD', NULL, NULL, w.srcdate, '{seg.name}', w.source_as_of,
               w.fetched_at, w.run_id, NULL, NULL
        FROM {seg.STAGING['wrds_segmerged']} w JOIN {_links()} c ON c.gvkey = w.gvkey
        LEFT JOIN {geo} a ON a.gvkey = w.gvkey AND a.datadate = w.datadate AND a.sid = w.sid
        WHERE w.datadate IS NOT NULL AND w.sales IS NOT NULL AND w.stype IN
              ({", ".join(f"'{t}'" for t in sorted(wrds_fund.SEGMENT_TYPES))})""")
    _split_products(con, ciks)
    return common.count(con, "segment_revenue")


def _split_products(con: duckdb.DuckDBPyConnection, ciks=None) -> None:
    """``segment_revenue.revenue_split`` of the annual reports' product rows (#2208), the dirty companies' on a live
    copy. The served revenue is in USD (``facts._in_usd``) and a row in its filing's currency, so the revenue is turned
    back with the rate of its own span; a currency with no rate stays unlabelled. The rates are today's and the revenue
    was converted when it was typed. shortcut: after a late rate a list near the tolerance can gain or lose its ``part``
    until its company is typed again (no drift in 138 companies on 22 Dec 2026); keep the reported value on the fact if
    labels ever move. A filing tagged in two currencies is two lists, each against the whole revenue (none that day)."""
    rows = con.execute(f"""
        SELECT s.cik, s.period_end, s.accession, s.member, s.value, s.report_tables, s.unit,
               coalesce(r.period_start, s.period_start), r.period_end,
               r.value AS revenue, r.unit AS revenue_unit
        FROM segment_revenue s JOIN fundamental_fact r
          ON r.cik = s.cik AND r.field = 'revenue' AND r.period_type = '{facts.ANNUAL}' AND NOT r.preliminary
             AND abs(date_diff('day', r.period_end, s.period_end)) <= {wrds_fund.PERIOD_DAYS}
        WHERE s.source = '{filings.NAME}' AND s.axis = 'product' {"" if ciks is None else f"AND s.cik IN {DIRTY}"}
        QUALIFY row_number() OVER (PARTITION BY s.cik, s.period_end, s.accession, s.member
                                   ORDER BY abs(date_diff('day', r.period_end, s.period_end)), r.period_end) = 1
        ORDER BY s.cik, s.period_end, s.accession, s.unit, s.member""").fetchall()
    fx = fx_rates.held_rates() if any(r[6] != r[10] for r in rows) else {}
    found = []
    for (cik, end, accession, unit), group in itertools.groupby(rows, key=lambda r: (*r[:3], r[6])):
        group = list(group)
        start, to, revenue, revenue_unit = group[0][7:]
        rate = 1.0 if unit == revenue_unit else None
        if rate is None and revenue_unit == fx_rates.USD and unit in fx:
            rate = facts._rate(fx, unit, start and str(start), str(to))
        # by member, not by label: two members of one filing can read the same (``us-gaap:`` and the filer's own)
        labels = segment_split.split([{"axis": "product", "segment": r[3], "value": r[4], "report_tables": r[5]}
                                      for r in group], revenue / rate if rate else None)
        found += [(cik, end, accession, r[3], label) for r, label in zip(group, labels) if label]
    if found:
        con.execute("CREATE OR REPLACE TEMP TABLE _split (cik TEXT, period_end DATE, accession TEXT, member TEXT, "
                    "label TEXT)")
        con.execute("INSERT INTO _split SELECT unnest(?), unnest(?), unnest(?), unnest(?), unnest(?)",
                    [list(column) for column in zip(*found)])
        con.execute(f"""
            UPDATE segment_revenue s SET revenue_split = x.label FROM _split x
            WHERE s.source = '{filings.NAME}' AND s.axis = 'product' AND s.cik = x.cik
              AND s.period_end = x.period_end AND s.accession = x.accession AND s.member = x.member""")
        con.execute("DROP TABLE _split")


def _customers(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``customer_share``: the annual report's major customers, and Compustat's customers over the SEC's revenue."""
    seg = wrds_fund.SEGMENTS
    _clear(con, "customer_share", ciks, f"source = '{filings.NAME}' AND cik IN {DIRTY}", f"source <> '{filings.NAME}'")
    con.execute(f"""
        INSERT INTO customer_share
        SELECT cik, period_end, customer, member, benchmark, share, NULL, NULL, accession, form, filing_date,
               '{filings.NAME}', source_as_of, fetched_at, run_id
        FROM {filings.STAGING['customers']} WHERE period_end IS NOT NULL
        UNION ALL
        SELECT c.cik, w.datadate, w.cnms, NULL, 'revenue',
               CASE WHEN r.value > 0 AND w.salecs * {wrds_fund.MILLION} / r.value BETWEEN 0 AND 1
                    THEN w.salecs * {wrds_fund.MILLION} / r.value END,
               w.salecs * {wrds_fund.MILLION}, w.ctype, NULL, NULL, w.srcdate, '{seg.name}', w.source_as_of,
               w.fetched_at, w.run_id
        FROM {seg.STAGING['seg_customer']} w JOIN {_links()} c ON c.gvkey = w.gvkey
        LEFT JOIN (SELECT cik, period_end, value FROM fundamental_fact
                   WHERE field = 'revenue' AND period_type = '{facts.ANNUAL}' AND NOT preliminary) r
          ON r.cik = c.cik AND abs(date_diff('day', r.period_end, w.datadate)) <= {wrds_fund.PERIOD_DAYS}
        WHERE w.datadate IS NOT NULL""")
    return common.count(con, "customer_share")


def _drop_former_ciks(con: duckdb.DuckDBPyConnection, table: str) -> None:
    """Leave one company's row per ticker and period in ``table`` (#3117): after a new SEC number the staging still
    holds what was asked under the old one. It stays only where the ticker's current company has no row for that
    period, whichever of its tickers that company is named by."""
    con.execute(f"""DELETE FROM {table} WHERE cik NOT IN (SELECT cik FROM fundamental_company)
                    AND (ticker, period) IN (SELECT (c.ticker, n.period) FROM {table} n
                                             JOIN fundamental_company c ON c.cik = n.cik)""")


def _estimates(con: duckdb.DuckDBPyConnection, ciks=None, on: date | None = None) -> int:
    """``estimate_latest``: each company and period's newest estimates, named by :func:`_company_ticker`'s ticker.

    Alpha Vantage's where they are usable on day ``on`` (default today), else Yahoo's, never both in one company:
    ``av_estimates.serve`` holds the rule, ``source`` says which on every row (#3271).

    One row per company and period, not per symbol the provider wrote (#1545): a two-class company's two symbols
    carry the same company's estimates, and a board that reads the company's period got both."""
    _clear(con, "estimate_latest", ciks, "true")
    _company_ticker(con)
    av_estimates.serve(con, "_av_estimate", on or calendar.today_ny())
    # #2160: an avg outside its own [low, high], or low > high, is not served; NULLs leave the value as is.
    def _col(c: str) -> str:
        if c == "ticker":
            return "coalesce(t.ticker, e.ticker)"
        for p in ("eps_est", "rev_est"):
            if c in (f"{p}_avg", f"{p}_low", f"{p}_high"):
                return (f'CASE WHEN e."{p}_low" > e."{p}_high" OR e."{p}_avg" < e."{p}_low" '
                        f'OR e."{p}_avg" > e."{p}_high" THEN NULL ELSE e."{c}" END')
        return f'e."{c}"'
    names = ", ".join(_col(c) for c, _ in estimates.schema())
    cols = ", ".join(f'"{c}"' for c, _ in estimates.schema())
    con.execute(f"""
        INSERT INTO estimate_latest
        SELECT {names}, e.source
        FROM (SELECT {cols}, '{estimates.NAME}' AS source FROM {estimates.STAGING}
              WHERE cik NOT IN (SELECT cik FROM _av_estimate)      -- nor what was asked under its old SEC number (#3117)
              AND NOT (cik NOT IN (SELECT cik FROM fundamental_company WHERE cik IS NOT NULL)
                       AND ticker IN (SELECT ticker FROM fundamental_company WHERE cik IN (SELECT cik FROM _av_estimate)))
              UNION ALL SELECT {cols}, '{av_estimates.FOLDER}' FROM _av_estimate) e LEFT JOIN {COMPANY_TICKER} t ON t.cik = e.cik
        WHERE e.cik IS NOT NULL AND e.ticker IS NOT NULL AND e.period IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY e.cik, e.period
                                   ORDER BY e.source_as_of DESC, e.fetched_at DESC) = 1""")
    _drop_former_ciks(con, "estimate_latest")
    return common.count(con, "estimate_latest")


def _recommendations(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``recommendation_trend``: each company and month's newest **valid** answer (all five counts whole numbers),
    named by :func:`_company_ticker`'s ticker. A later answer with a bad count, or an empty one, replaces nothing."""
    _clear(con, "recommendation_trend", ciks, "true")
    _company_ticker(con)
    counts = ", ".join(f'e."{c}"' for c in recommendation.COUNTS.values())
    con.execute(f"""
        INSERT INTO recommendation_trend
        SELECT e.cik, coalesce(t.ticker, e.ticker), e.period, {counts}, '{recommendation.NAME}', e.source_as_of,
               e.fetched_at, e.run_id
        FROM {recommendation.STAGING} e LEFT JOIN {COMPANY_TICKER} t ON t.cik = e.cik
        WHERE e.cik IS NOT NULL AND e.ticker IS NOT NULL AND e.period IS NOT NULL AND e.valid
        QUALIFY row_number() OVER (PARTITION BY e.cik, e.period
                                   ORDER BY e.fetched_at DESC, e.source_as_of DESC, {counts}) = 1""")
    _drop_former_ciks(con, "recommendation_trend")
    return common.count(con, "recommendation_trend")


def _new_york(column: str) -> str:
    """The New York clock time of a UTC ``TIMESTAMP`` column."""
    return f"(({column} AT TIME ZONE 'UTC') AT TIME ZONE 'America/New_York')"


def _analyst_actions(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``analyst_action``: each company's dated analyst actions, named by :func:`_company_ticker`'s ticker. Where Yahoo
    later sent a firm's action of the same second with other values, the newest it sent. A company that moved to a new
    SEC number keeps under the old one only what was not answered under the new one."""
    _clear(con, "analyst_action", ciks, "true")
    _company_ticker(con)
    values = ", ".join(f'e."{c}"' for c in yf_upgrades.TEXTS + yf_upgrades.TARGETS)
    con.execute(f"""
        INSERT INTO analyst_action
        SELECT e.cik, coalesce(t.ticker, e.ticker) AS ticker, e.graded_at,
               CAST({_new_york('e.graded_at')} AS DATE), {values}, '{yf_upgrades.NAME}',
               e.source_as_of, e.fetched_at, e.run_id
        FROM {yf_upgrades.STAGING} e LEFT JOIN {COMPANY_TICKER} t ON t.cik = e.cik
        WHERE e.cik IS NOT NULL AND e.graded_at IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY e.cik, e.graded_at, e.firm
                                   ORDER BY e.source_as_of DESC, e.fetched_at DESC, {values}) = 1""")
    con.execute("""DELETE FROM analyst_action WHERE cik NOT IN (SELECT cik FROM fundamental_company)
                   AND (ticker, graded_at, coalesce(firm, '')) IN (
                       SELECT (c.ticker, n.graded_at, coalesce(n.firm, '')) FROM analyst_action n
                       JOIN fundamental_company c ON c.cik = n.cik)""")
    # What is left under a number not on our list and a ticker of our list: the company's own older number, or another
    # company that had the ticker before, which must not be read as this one's.
    ours = sorted({pre for pres in common.predecessor_ciks().values() for pre in pres})
    con.execute("""UPDATE analyst_action SET ticker = NULL WHERE cik NOT IN (SELECT cik FROM fundamental_company)
                   AND ticker IN (SELECT ticker FROM fundamental_company) AND NOT list_contains(?::VARCHAR[], cik)""", [ours])
    return common.count(con, "analyst_action")


def _earnings_releases(con: duckdb.DuckDBPyConnection, ciks=None) -> int:
    """``earnings_release``: the SEC's own list of every filer, and what ``filing_item`` has that it has not: the
    releases since that list was read, and a predecessor's under its successor's CIK (:func:`_predecessor_filings`)."""
    _clear(con, "earnings_release", ciks, "true")
    _company_ticker(con)
    forms = ", ".join(f"'{f}'" for f in sec_releases.FORMS)
    con.execute(f"""
        INSERT INTO earnings_release
        WITH r AS (
            SELECT cik, accession, form, filing_date, report_date, accepted_at, '{sec_releases.NAME}' AS source,
                   source_as_of, fetched_at, run_id FROM {sec_releases.STAGING}
            UNION ALL
            SELECT cik, accession, form, filing_date, report_date, accepted_at, source, source_as_of, fetched_at, run_id
            FROM filing_item f
            WHERE item = '{EARNINGS_8K_ITEM}' AND form IN ({forms})
              AND NOT EXISTS (SELECT 1 FROM {sec_releases.STAGING} b WHERE b.cik = f.cik AND b.accession = f.accession)
            QUALIFY row_number() OVER (PARTITION BY cik, accession ORDER BY source_as_of DESC, fetched_at DESC) = 1),
        names AS (SELECT cik, max(name) AS name FROM (
            SELECT cik, company_name AS name FROM {sec_releases.STAGING}
            UNION ALL SELECT cik, coalesce(entity_name, name) FROM fundamental_company
            WHERE cik NOT IN (SELECT cik FROM {sec_releases.STAGING})) GROUP BY cik)
        SELECT r.cik, n.name, t.ticker, r.accession, r.form, r.filing_date, r.report_date, r.accepted_at,
               {_new_york('r.accepted_at')}, r.source, r.source_as_of,
               r.fetched_at, r.run_id
        FROM r LEFT JOIN names n ON n.cik = r.cik LEFT JOIN {COMPANY_TICKER} t ON t.cik = r.cik""")
    return common.count(con, "earnings_release")


def _bonds(ctx: base.RunContext, con: duckdb.DuckDBPyConnection, ciks=None) -> dict[str, int]:
    """``bond`` and ``bond_day``. ``bond`` is made again by every build. On the live copy ``bond_day`` (some 3 million
    rows) keeps the rows of every bond with the same company and ticker, unless the days themselves are of a newer pull,
    the window moved or this code changed."""
    _company_ticker(con)
    wrds_bonds.name_bonds(con, COMPANY_TICKER)
    if ciks is not None:
        con.execute("CREATE OR REPLACE TEMP TABLE _bond_before AS SELECT cusip, cik, ticker FROM bond")
    _clear(con, "bond", ciks, "true")
    con.execute(f"INSERT INTO bond {wrds_bonds.bond_sql()}")
    files = wrds_bonds.day_files()
    held = wrds_bonds.window(con, files)
    only = None
    recoded = set(getattr(getattr(ctx, "incremental", None), "recoded", ()) or ())
    if ciks is not None and held and not recoded & {NAME, wrds_bonds.NAME} and con.execute(
            "SELECT min(trade_date), max(trade_date), max(fetched_at) FROM bond_day").fetchone() == held:
        only = "_bond_changed"
        now = "SELECT cusip, cik, ticker FROM bond"
        con.execute(f"""CREATE OR REPLACE TEMP TABLE {only} AS SELECT DISTINCT cusip FROM (
                            (SELECT * FROM _bond_before EXCEPT {now}) UNION ALL ({now} EXCEPT SELECT * FROM _bond_before))""")
    _clear(con, "bond_day", ciks, f"cusip IN (SELECT cusip FROM {only})" if only else "true")
    if held:
        con.execute(f"INSERT INTO bond_day {wrds_bonds.day_sql(files, held[0], only)}")
        serving.declare_window(con, "bond_day", "trade_date", held[0])
    return {t: common.count(con, t) for t in ("bond", "bond_day")}


def _estimate_view(con: duckdb.DuckDBPyConnection) -> None:
    # The old ``estimate_snapshots`` shape (Earnings Radar's D14), one row per ticker and period: the newest.
    values = ", ".join(f'"{c}"' for c in estimates.value_columns())
    con.execute(f"""
        CREATE OR REPLACE VIEW estimate_snapshots AS
        SELECT ticker, source_as_of AS session_date, period, {values}, CAST(payload AS JSON) AS payload,
               split_part(source, '/', 1) AS source, fetched_at, run_id, NULL::DOUBLE AS run_at
        FROM estimate_latest""")


def _peers(con: duckdb.DuckDBPyConnection, k: int = PEER_K, run_id: str | None = None, ciks=None) -> int:
    """``peer_group`` from ``fundamental_company`` (GICS, one ticker per company: :func:`_company_ticker`'s) and
    the newest annual SEC revenue in ``fundamental_fact``."""
    _clear(con, "peer_group", ciks, "true")
    _company_ticker(con)
    level = " ".join(f"WHEN a.{c} = b.{c} THEN {i}" for i, c in enumerate(PEER_LEVELS))
    names = "CASE r.lvl " + " ".join(f"WHEN {i} THEN '{c}'" for i, c in enumerate(PEER_LEVELS)) + " END"
    con.execute(f"""
        WITH co AS (SELECT t.cik, t.ticker,
                           any_value(c.gsector) AS gsector, any_value(c.ggroup) AS ggroup,
                           any_value(c.gind) AS gind, any_value(c.gsubind) AS gsubind
                    FROM {COMPANY_TICKER} t JOIN fundamental_company c ON c.cik = t.cik
                    WHERE c.gsector IS NOT NULL GROUP BY t.cik, t.ticker),
             rev AS (SELECT cik, value FROM fundamental_fact
                     WHERE field = 'revenue' AND period_type = '{facts.ANNUAL}' AND NOT preliminary
                     QUALIFY row_number() OVER (PARTITION BY cik ORDER BY fiscal_year DESC, period_end DESC) = 1),
             c AS (SELECT co.*, rev.value AS revenue FROM co LEFT JOIN rev ON rev.cik = co.cik),
             pairs AS (SELECT a.cik, a.ticker, b.cik AS peer_cik, b.ticker AS peer_ticker, a.revenue,
                              b.revenue AS peer_revenue, CASE {level} END AS lvl,
                              CASE WHEN a.revenue > 0 AND b.revenue > 0 THEN abs(ln(b.revenue / a.revenue)) END AS dist
                       FROM c a JOIN c b ON a.gsector = b.gsector AND a.cik <> b.cik),
             r AS (SELECT *, row_number() OVER (PARTITION BY cik ORDER BY lvl, dist NULLS LAST, peer_ticker) AS rank
                   FROM pairs)
        INSERT INTO peer_group
        SELECT cik, ticker, peer_cik, peer_ticker, rank, {names}, revenue, peer_revenue, ?
        FROM r WHERE rank <= {int(k)}""", [run_id])
    return common.count(con, "peer_group")


def _links() -> str:
    return "(SELECT DISTINCT gvkey, cik FROM fundamental_company WHERE gvkey IS NOT NULL)"


#: The build connection's TEMP table naming each company by one ticker, written by :func:`_company_ticker`.
COMPANY_TICKER = "_company_ticker"


def _company_ticker(con: duckdb.DuckDBPyConnection) -> None:
    """Write :data:`COMPANY_TICKER`, ``(cik, ticker)``: the one ticker a table keyed by company is named by.

    A company can hold several of the universe's tickers (two share classes, or a rename the spine has not
    dropped yet), and a table with one row per company and period then holds one per ticker, each named by
    whichever symbol its source wrote (#1545). The ticker is picked the way ``peer_group`` picked it before this
    table existed - the shortest - after the symbols ``ticker_history`` holds a closed period for (the company's
    old names, BK before BNY) are set aside. A company all of whose tickers are old keeps the shortest of them,
    because a name beats none; with no spine file ``ticker_history.periods()`` is empty and the rule is the
    shortest alone.

    Written by each table that needs it rather than once by :meth:`Tables.build`, so no caller has to order the
    two and a test that builds one table on its own gets the same rule. It costs one spine read each time."""
    old = sorted({p.symbol for p in ticker_history.periods()})
    con.execute("CREATE OR REPLACE TEMP TABLE _old_symbol (symbol TEXT PRIMARY KEY)")
    if old:
        con.execute("INSERT INTO _old_symbol SELECT unnest(?)", (old,))
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE {COMPANY_TICKER} AS
        WITH t AS (SELECT c.cik, c.ticker,
                          c.ticker IN (SELECT symbol FROM _old_symbol) AS renamed
                   FROM fundamental_company c WHERE c.ticker IS NOT NULL)
        SELECT cik, list(ticker ORDER BY renamed, length(ticker), ticker)[1] AS ticker FROM t GROUP BY cik""")


def _companies(ctx: base.RunContext, con: duckdb.DuckDBPyConnection, rows: list[dict], ciks=None) -> int:
    """``fundamental_company``: the universe's tickers, each with its company's SEC columns.

    Made again whole every build (the universe and the spine's columns can change for any company). On the live
    copy, a clean company's SEC columns (read from the staging on a whole build) are its live row's own: its
    partitions did not change, so they are what a whole build would read."""
    sec_co = f"SELECT * FROM {companyfacts.STAGING['company']}"
    listed = f"SELECT cik, source_as_of FROM {filings.STAGING['filings']}"
    head = ", ".join(HEADER_COLS)
    headers = f"SELECT cik, source_as_of, {head} FROM {filings.STAGING['header']}"
    if ciks is not None:
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _prev_company AS
                        SELECT cik, any_value(entity_name) AS entity_name, any_value(is_us) AS is_us,
                               any_value(non_usd_units) AS non_usd_units, any_value(us_gaap) AS us_gaap,
                               any_value(facts_as_of) AS facts_as_of, any_value(facts_fetched_at) AS fetched_at,
                               any_value(submissions_as_of) AS submissions_as_of,
                               {", ".join(f"any_value({c}) AS {c}" for c in HEADER_COLS)}
                        FROM fundamental_company WHERE cik NOT IN {DIRTY} GROUP BY cik""")
        cols = ", ".join(c for c, _ in facts.COMPANY)
        # A staged company row always carries ``facts_as_of`` (``companyfacts.to_parquet_all`` sets it from the raw
        # file's meta), so a clean company's live columns join exactly when its staged row would have.
        sec_co = (f"SELECT {cols} FROM {companyfacts.STAGING['company']} UNION ALL "
                  f"SELECT {cols.replace('run_id', 'NULL AS run_id')} FROM _prev_company WHERE facts_as_of IS NOT NULL "
                  "OR entity_name IS NOT NULL")
        listed += " UNION ALL SELECT cik, submissions_as_of FROM _prev_company WHERE submissions_as_of IS NOT NULL"
        headers += f" UNION ALL SELECT cik, submissions_as_of, {head} FROM _prev_company"
        con.execute("DROP TABLE fundamental_company")
    spine = [{"ticker": r["ticker"], "cik": common.norm_cik(r["cik"]), "gvkey": r.get("gvkey"), "name": r.get("name"),
              "exchange": r.get("exchange"), "gsector": r.get("gsector"), "ggroup": r.get("ggroup"),
              "gind": r.get("gind"), "gsubind": r.get("gsubind"), "sector": r.get("sector"),
              "industry": r.get("industry"), "spine_as_of": r.get("source_as_of")} for r in rows]
    base.rows_table(con, "_spine", [(c, t) for c, t in _plain("fundamental_company")][:12], spine)
    create(con, "fundamental_company")
    con.execute(f"""
        INSERT INTO fundamental_company
        SELECT s.*, c.entity_name, c.is_us, c.non_usd_units, c.us_gaap, c.facts_as_of, c.fetched_at,
               n.newest_filed, n.newest_period_end, l.submissions_as_of, {", ".join(f"h.{c}" for c in HEADER_COLS)},
               'spine/security', '{ctx.run_id}'
        FROM _spine s
        LEFT JOIN (SELECT * FROM ({sec_co})
                   QUALIFY row_number() OVER (PARTITION BY cik ORDER BY facts_as_of DESC) = 1) c ON c.cik = s.cik
        LEFT JOIN (SELECT cik, max(filed) AS newest_filed, max(period_end) AS newest_period_end
                   FROM fundamental_fact WHERE NOT preliminary GROUP BY cik) n ON n.cik = s.cik
        LEFT JOIN (SELECT cik, max(source_as_of) AS submissions_as_of FROM ({listed})
                   GROUP BY cik) l ON l.cik = s.cik
        LEFT JOIN (SELECT * FROM ({headers})
                   QUALIFY row_number() OVER (PARTITION BY cik ORDER BY source_as_of DESC NULLS LAST) = 1) h
               ON h.cik = s.cik""")
    con.execute("DROP TABLE _spine")
    con.execute("DROP TABLE IF EXISTS _prev_company")
    return common.count(con, "fundamental_company")


# ── The views (the old ``raw.duckdb`` shapes, D4) ─────────────────────────────────────────────────────────────

def _views(con: duckdb.DuckDBPyConnection) -> None:
    pivot = ", ".join(f"max(value) FILTER (WHERE field = '{f}') AS \"{f}\"" for f in facts.FIELDS)
    # One row per company and quarter, a column per field; ``filed`` the newest filing a value came from.
    con.execute(f"""
        CREATE OR REPLACE VIEW fundamental_quarter AS
        SELECT cik, period_end, min(period_start) AS period_start, {pivot},
               max(filed) AS filed, bool_or(preliminary) AS preliminary,
               string_agg(DISTINCT source, ',' ORDER BY source) AS source
        FROM fundamental_fact WHERE period_type = 'quarterly' GROUP BY cik, period_end""")
    # The old ``edgar_financials`` row per ticker: ``annual`` / ``quarterly`` as JSON lists of records (oldest
    # first) shaped as sec_edgar.extract_* writes them (a key per field, ``period_ends`` / ``filed`` / ``accn``
    # maps; ``fiscal_year`` or ``period``), and ``meta``. A field with no value has no key (the old rows held
    # None); ``total_debt`` is ``facts``'s sum of the filer's debt lines. The SEC's rows only: a preliminary row has no accession.
    def records(period_type: str, key: str, key_json: str) -> str:
        return f"""
            SELECT cik, {key} AS k, json_merge_patch(
                json_object({key_json}), json_group_object(field, value),
                json_object('period_ends', json_group_object(field, CAST(period_end AS VARCHAR)),
                            'filed', json_group_object(field, CAST(filed AS VARCHAR)),
                            'accn', json_group_object(field, accn))) AS rec
            FROM fundamental_fact WHERE period_type = '{period_type}' AND NOT preliminary GROUP BY cik, {key}"""
    con.execute(f"""
        CREATE OR REPLACE VIEW edgar_financials AS
        WITH a AS ({records('annual', 'fiscal_year', "'fiscal_year', CAST(fiscal_year AS VARCHAR)")}),
             q AS ({records('quarterly', 'period_end', "'period', CAST(period_end AS VARCHAR)")}),
             al AS (SELECT cik, to_json(list(rec ORDER BY k)) AS annual FROM a GROUP BY cik),
             ql AS (SELECT cik, to_json(list(rec ORDER BY k)) AS quarterly FROM q GROUP BY cik)
        SELECT c.ticker, coalesce(al.annual, '[]'::JSON) AS annual, coalesce(ql.quarterly, '[]'::JSON) AS quarterly,
               json_object('source', 'sec_edgar', 'entity_name', coalesce(c.entity_name, c.name, ''),
                           'is_us', coalesce(c.is_us, true), 'available', al.cik IS NOT NULL OR ql.cik IS NOT NULL,
                           'extract_version', {_extract_version()},
                           'non_usd_units', coalesce(string_split(c.non_usd_units, ','), [])) AS meta,
               c.facts_fetched_at AS fetched_at
        FROM fundamental_company c LEFT JOIN al ON al.cik = c.cik LEFT JOIN ql ON ql.cik = c.cik""")


def _submission_view(con: duckdb.DuckDBPyConnection) -> None:
    # The old ``sec_submissions`` row per filing: its 8-K items as one comma-separated text, as the SEC lists them.
    con.execute(f"""
        CREATE OR REPLACE VIEW sec_submissions AS
        SELECT cik, accession, any_value(form) AS form, any_value(filing_date) AS filing_date,
               any_value(primary_document) AS primary_document,
               string_agg(item, ',' ORDER BY item) AS items, '{filings.NAME}' AS source,
               max(fetched_at) AS fetched_at, any_value(run_id) AS run_id, NULL::DOUBLE AS run_at
        FROM filing_item WHERE kind = 'item' GROUP BY cik, accession""")


def _calendar_view(con: duckdb.DuckDBPyConnection) -> None:
    # The old ``earnings_calendar`` shape, one row per ticker and report; what this layer does not have is NULL.
    con.execute("""
        CREATE OR REPLACE VIEW earnings_calendar AS
        SELECT e.source_as_of AS session_date, e.report_date AS earnings_date, c.ticker,
               CASE lower(e.report_time) WHEN 'pre-market' THEN 'premarket' WHEN 'post-market' THEN 'afterhours'
                    ELSE e.report_time END AS report_session,
               c.sector, c.name AS full_name, NULL::DOUBLE AS marketcap, NULL::DOUBLE AS expected_move_perc,
               e.eps_estimate AS street_mean_est, NULL::DOUBLE AS pre_earnings_close,
               NULL::DOUBLE AS post_earnings_close, e.report_time, NULL::JSON AS item, e.source, e.fetched_at,
               e.run_id, NULL::DOUBLE AS run_at, e.confirmed, e.accession, e.fiscal_period_end
        FROM earnings_event e JOIN fundamental_company c ON c.cik = e.cik
        WHERE e.ticker IS NULL OR e.ticker = c.ticker""")


def _extract_version() -> int:
    from ....core.providers import sec_edgar
    return int(sec_edgar.EXTRACT_VERSION)


# ── Build issues ──────────────────────────────────────────────────────────────────────────────────────────────

def _issues(con: duckdb.DuckDBPyConnection, as_of: date) -> list[tuple[str, str, str]]:
    found = []
    for cik, newest, quarterly, us_gaap, read in con.execute("""
            SELECT c.cik, max(f.filed), bool_or(f.period_type = 'quarterly'), any_value(c.us_gaap),
                   any_value(c.facts_as_of)
            FROM (SELECT DISTINCT cik, us_gaap, facts_as_of FROM fundamental_company) c
            LEFT JOIN fundamental_fact f ON f.cik = c.cik AND NOT f.preliminary
            GROUP BY c.cik ORDER BY c.cik""").fetchall():
        if newest is None:
            if us_gaap is False:
                found.append(("no_us_gaap_facts", cik, f"facts read {read}: no us-gaap taxonomy"))
            else:
                found.append(("no_statement", cik, "no facts read yet" if read is None else f"facts read {read}"))
        elif quarterly and (as_of - newest).days > companyfacts.STALE_DAYS:
            found.append(("statement_older_than_120_days", cik,
                          f"newest statement filed {newest} ({(as_of - newest).days} days before {as_of})"))
        elif not quarterly and (as_of - newest).days > companyfacts.ANNUAL_STALE_DAYS:
            found.append(("annual_statement_older_than_400_days", cik,
                          f"newest statement filed {newest} ({(as_of - newest).days} days before {as_of}); "
                          "an annual-only filer"))
    found += _fact_value_issues(con)
    found += _duplicate_key_issues(con)
    return found


#: The tickers of a ``fundamentals`` file whose company has no annual figure, and those whose company has some.
_ANNUAL_TICKERS = ("SELECT ticker, cik FROM {db}fundamental_company WHERE cik {has} "
                   "(SELECT cik FROM {db}fundamental_fact WHERE period_type = 'annual')")


def _without_annual(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """``{ticker: cik}`` of the companies this build serves no annual figure."""
    return dict(con.execute(_ANNUAL_TICKERS.format(db="", has="NOT IN")).fetchall())


def _lost_annual(con: duckdb.DuckDBPyConnection, empty: dict[str, str]) -> list[tuple[str, str, str]]:
    """``annual_figures_lost``: the tickers of ``empty`` whose company had annual figures in the live file (#2950: SYY
    was served empty for a day and nothing said so). It names them and stops nothing."""
    live = serving.live_path(KIND)
    if not empty or not live.exists():
        return []
    con.execute(f"ATTACH {base.sql_path(live)} AS live_lost (READ_ONLY)")
    try:
        had = dict(con.execute(_ANNUAL_TICKERS.format(db="live_lost.", has="IN")).fetchall())
    except duckdb.CatalogException:                     # a live file from before one of the two tables
        return []
    finally:
        con.execute("DETACH live_lost")
    return [("annual_figures_lost", t, f"{t} (CIK {cik}) had annual figures under CIK {had[t]} and has none now")
            for t, cik in sorted(empty.items()) if t in had]


def _duplicate_key_issues(con: duckdb.DuckDBPyConnection) -> list[tuple[str, str, str]]:
    """``duplicate_key``: one finding per table of ``TABLE_KEYS`` whose rows repeat a key (#1414 G-12)."""
    found = []
    for table, key in TABLE_KEYS.items():
        cols = ", ".join(f'"{c}"' for c in key)
        extra, groups, sample = con.execute(f"""
            SELECT coalesce(sum(n - 1), 0), count(*), min(k) FROM (
                SELECT count(*) AS n, concat_ws(':', {cols}) AS k FROM {table} GROUP BY {cols} HAVING count(*) > 1)
            """).fetchone()
        if extra:
            found.append(("duplicate_key", table, f"{extra:,} extra rows over {groups:,} repeated keys "
                                                  f"({', '.join(key)}), e.g. {sample}: named, not dropped"))
    return found


def _fact_value_issues(con: duckdb.DuckDBPyConnection) -> list[tuple[str, str, str]]:
    """``fact_jumps_100x`` and ``eps_over_1000`` over the served ``fundamental_fact`` (#1333 draft G-5).

    Both read the served table and write nothing: a row they name stays exactly as the source tagged it, because
    which of the two years is the wrong one is a question for EDGAR and not for this build.
    """
    fields = ", ".join(f"'{f}'" for f in FACT_JUMP_FIELDS)
    found = [("fact_jumps_100x", f"{cik}:{field}:{year}",
              f"{field} {value:,.0f} for {year} against {other:,.0f} for {other_year} "
              f"(x{value / other:,.1f}): a unit or tag error, named not dropped")
             for cik, field, year, value, other_year, other in con.execute(f"""
                 WITH a AS (SELECT cik, field, fiscal_year, value FROM fundamental_fact
                            WHERE period_type = 'annual' AND field IN ({fields}) AND value IS NOT NULL
                              AND abs(value) > 0 AND NOT preliminary
                            -- one value a fiscal year: the newest filing's, as a reader sees it
                            QUALIFY row_number() OVER (PARTITION BY cik, field, fiscal_year
                                                       ORDER BY filed DESC NULLS LAST, accn DESC) = 1)
                 SELECT a.cik, a.field, a.fiscal_year, a.value, b.fiscal_year, b.value
                 FROM a JOIN a b ON b.cik = a.cik AND b.field = a.field
                                AND b.fiscal_year = a.fiscal_year - 1 AND sign(b.value) = sign(a.value)
                 WHERE abs(a.value / b.value) >= {FACT_JUMP_FACTOR}
                    OR abs(b.value / a.value) >= {FACT_JUMP_FACTOR}
                 ORDER BY 1, 2, 3""").fetchall()]
    found += [("eps_over_1000", f"{cik}:{field}:{year}",
               f"{field} {value:,.2f} a share for {year}, over {FACT_EPS_MAX:,.0f}: a per-share figure in the "
               "wrong unit, named not dropped")
              for cik, field, year, value in con.execute(f"""
                  SELECT cik, field, fiscal_year, value FROM fundamental_fact
                  WHERE field IN ('eps_basic', 'eps_diluted') AND value IS NOT NULL
                    AND abs(value) > {FACT_EPS_MAX} AND NOT preliminary
                  ORDER BY 1, 2, 3""").fetchall()]
    return found


class FundamentalsTables:
    #: #812: the whole-universe build (5,352 Tier A tickers, 5.9 M facts on 12 Nov 2026) is the other half of
    #: the pass that was OOM-killed beside ``sec/companyfacts``.
    heavy = True
    name = NAME
    kind = KIND
    providers: tuple[str, ...] = ()
    tables = TABLES
    feeds: tuple[str, ...] = ()       # it builds every served table itself
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list:
        return []                                   # built from the sources' Parquet only

    def backfill(self, ctx: base.RunContext, start, end: date) -> None:
        return None

    def to_parquet(self, ctx, raw) -> list:
        return []

    def to_parquet_all(self, ctx, raws) -> list:
        return []

    # ``rules_state`` went with the cut (#858). It named the document cap and whether the pinned cut capped at all,
    # because both came from outside this package (``module_value_chain/splitter.py``) and a live copy keeps its
    # old CHECK unless something restates it. No CHECK of this package embeds a value from outside it any more,
    # and the files of this package this dataset's code reaches are hashed by ``dirty.dataset_fingerprint``, so
    # this change restates this dataset by itself - which is what drops the ``document`` rows from a live
    # ``filing_item``.

    def dirty(self, ctx: base.RunContext):
        """No Parquet of its own: what it serves is made from the sources' staging (#446)."""
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        uw_frozen.stage(con)                       # no dataset stages the frozen UW rows any more (5 Dec 2026)
        _ensure_staging(con)
        ciks = common.dirty_ciks(ctx, con)
        if ciks is not None:
            for view in VIEWS:                     # made again below, over the tables as this build leaves them
                con.execute(f"DROP VIEW IF EXISTS {view}")
        counts = {"fundamental_fact": _facts(con, ciks), "filing_item": _filing_items(con, ciks)}
        counts["fundamental_company"] = _companies(ctx, con, common.universe(), ciks)
        counts["earnings_event"] = _earnings(con, ciks)
        counts["earnings_report_history"] = _report_history(con, ciks)
        counts["earnings_reported"] = _earnings_reported(con, ciks)   # reads the report days just built
        counts["earnings_transcript"] = _transcripts(con, ciks)
        counts["fiscal_calendar"] = _fiscal_calendar(con, ciks)
        counts["audit_flag"] = _audit_flags(con, ciks)
        counts["fundamental_revision"] = _revisions(con, ciks)
        counts["segment_revenue"] = _segments(con, ciks)
        counts["customer_share"] = _customers(con, ciks)
        counts["estimate_latest"] = _estimates(con, ciks)
        counts["recommendation_trend"] = _recommendations(con, ciks)
        counts["analyst_action"] = _analyst_actions(con, ciks)
        counts["earnings_release"] = _earnings_releases(con, ciks)
        counts.update(_bonds(ctx, con, ciks))
        counts["peer_group"] = _peers(con, run_id=ctx.run_id, ciks=ciks)
        counts["source_difference"] = _differences(con, ciks)
        _views(con)
        _submission_view(con)
        _calendar_view(con)
        _estimate_view(con)
        found = _issues(con, ctx.as_of or self.default_as_of())
        # Read from the served tables: on the live copy the staging holds only the dirty companies.
        found += [("source_never_run", name, "no Parquet yet") for name, table, where in
                  ((companyfacts.NAME, "fundamental_fact", f"source = '{facts.SOURCE}'"),
                   (filings.NAME, "filing_item", "kind = 'item'")) if not common.count(con, table, where)]
        empty = _without_annual(con)
        found += cik_moves.issues(common.universe(), empty.values())
        lost = _lost_annual(con, empty)
        ctx.pending[NAME], ctx.pending[EMPTY] = found + lost, frozenset(empty)
        if lost:
            ctx.notes.append(f"{len(lost)} company(ies) lost their annual figures: "
                             + ", ".join(t for _, t, _ in lost[:10]) + (" ..." if len(lost) > 10 else ""))
        return counts

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["ticker", "cik", "gvkey", "gsubind"]
        added, removed = common.compare_live(con, f"SELECT {', '.join(cols)} FROM fundamental_company",
                                             "fundamental_company", cols)
        n_issues = len(ctx.pending.get(NAME, []))
        ctx.notes.append(f"{common.count(con, 'fundamental_company')} Tier A tickers, "
                         f"{common.count(con, 'fundamental_fact')} facts; {n_issues} build issues found; "
                         f"{differences.note(con)}")
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (ctx.as_of or self.default_as_of()).isoformat(),
                "rows": common.count(con, "fundamental_company"), "added": added, "removed": removed}

    def after_swap(self, ctx: base.RunContext) -> None:
        found = ctx.pending.get(NAME)
        if found is None:
            return
        # The next build compares with a live file that is empty already, so a lost company stays named while it is.
        empty = ctx.pending.get(EMPTY, frozenset())
        ops.sync_issues(NAME, ISSUE_KINDS, found, run_id=ctx.run_id,
                        keep=lambda kind, key: kind == "annual_figures_lost" and key in empty)


DATASET = FundamentalsTables()
