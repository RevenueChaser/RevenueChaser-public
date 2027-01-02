"""``spine/security``: the served spine, built from the sources' staging tables (no fetch, no network).

**Tables** (``spine.duckdb``; the serving schema version is ``serving.SERVING_SCHEMA_VERSION["spine"]``):

- ``security``: one row per ticker of the newest SEC file: CIK, name, exchange, the tier (``tier.py``) and the type
  it came from, the Compustat link (gvkey, iid, and how it was made), the CUSIP and the ISIN (Compustat's own
  ``ISIN`` item of the period in force, else derived from the CUSIP -- #1561), the
  FIGI fields, the current GICS codes and the sector and industry the old tables carry (bridge names, below), each
  with its source, and the SEC file's provenance (``source_as_of``, ``fetched_at``, ``run_id``);
- ``security_history``: one row per value and period: the SEC file's ``cik``, ``name`` and ``exchange`` per ticker
  over the stored snapshots, and Compustat's identifier history (``comp.sec_idhist``: ``tic``, ``cusip``, ``exchg``,
  ...) of the linked securities;
- ``gics_history``: Compustat's GICS periods (``comp.co_hgic``) of the linked companies;
- ``index_membership``: who is in each index and when, from the fund files (``funds/index_holdings``, voted) and
  from Compustat's constituents history (``wrds/idxcst_his``, the check);
- ``etf``: the ETF universe, one row per ticker, from Alpha Vantage's listing status, the N-CEN data sets and the
  ``etp`` rows of ``security`` (``etf.py``, #346).

Every period is ``valid_from`` inclusive and ``valid_to`` exclusive (the first day it no longer holds); ``valid_to``
is NULL while it holds. Compustat's inclusive end dates (``effthru``, ``indthru``, ``thru``) are moved one day on;
an open ``comp.sec_idhist`` period, which Compustat ends on 2900-01-01, is NULL like any other open one (review M4,
24 Nov 2026: 94,854 rows ended 2900-01-02). ``co_hgic`` and ``idxcst_his`` leave an open period's end NULL.

**The link.** A ticker's CIK finds its Compustat companies (``comp.company.cik``); among their securities the one
whose ticker (``tic``, ``BRK.B`` -> ``BRK-B``) is the SEC ticker is the link (``link_source`` ``tic``). With no ticker
match, a CIK with one SEC ticker and one active US security takes that one (``only_security``). A name still unlinked
is linked to the one active US security of its ticker whose Compustat company has no CIK at all (``tic_nocik``,
#1334 K-C, :func:`link_by_ticker`); one under another company CIK is refused, unless the company moved to a new
CIK (``tic_cikmoved``, #1601: the old CIK is gone from the SEC file, the new one has no Compustat company, the names
share a word or the daily price file has that security under the ticker on a US exchange, #2919 -- a re-domiciled
de-SPAC such as AGLT, a reverse merger such as SLTE). A listed row still unlinked takes the one active line of its CIK
that carried its ticker before and trades over the counter under a new one the SEC file does not list (``tic_former``,
#2944), which makes it Tier C. Last, an ``etp`` row still unlinked and with no composite
FIGI takes the Compustat series its ``etf`` row resolved (``etf_series``, #1334 K-A, :func:`link_funds`). A ticker
link whose SEC name and
Compustat ``conm`` share no word (:func:`names_share_word`) stays, and is named. That scan, and the delisted rule
(K-G), run only on a fresh whole Compustat snapshot (:data:`FRESH_SNAPSHOT_FROM`). Otherwise there is no link, and
no CUSIP.

**Bridge names.** ``sector`` is the GICS sector through ``core.gics_map.canonical_sector`` (one of the 11 Morningstar
names the boards use); ``industry`` is the GICS industry group's name (working choice: the spine holds no Unusual
Whales industry text). Both feed the views only. ``gics_source`` says where they came from (``bridge_sector``): a row
of :data:`GICS_MANUAL_FILE` (``manual``), Compustat's current GICS (``wrds/co_hgic``), or, for a name with no GICS,
Compustat's company SIC (``sic``): a blank check or shell (:data:`SHELL_SICS`) is the ``Shell/SPAC`` bucket, a code
of :data:`SIC_GICS` its GICS sector and group; then the SEC's own SIC of the company (``sec_sic``, the submissions
header ``sec/filings`` stores), through :data:`SIC_GICS` only. The SEC's code decides the SECTOR and nothing else:
the type rule and the served ``sic`` column stay Compustat's, because the SEC changes a code only on request and a
stale 6770 would type an operating company a SPAC and take it out of My Universe (avo's K5, 18 Nov 2026, and the
plan-v4 review). Anything else stays ``Unclassified`` with no source. ``gsector`` and
``ggroup`` are the codes the names came from, whatever the source; ``gind``, ``gsubind`` and ``gics_from`` are
Compustat's only, so they are NULL on a ``manual`` or ``sic`` row.

**The country.** ``country`` is where the company's business is, ISO 3166-1 alpha-2, with ``country_source``
beside it: Compustat's own ``loc`` (``comp.company``, alpha-3, read through ``iso3166``) where the row links to a
company, else the ISO country of the SEC submissions header's business address (``sec/filings``'s
``header.parquet``, coded by ``build/fundamentals/edgar_codes``). Compustat is first for the same reason it owns
the served ``sic``: it is maintained, where the SEC header changes only when the filer asks (avo, 21 Nov 2026).
A name neither places has no country, and a board reads that as unknown, never as "not US".

**Build issues** (``ISSUE_KINDS``) are computed here and written to ``ops.sqlite`` once the new file is live
(``after_swap``, ``ops.sync_issues``): an issue found again stays open, one no longer found is resolved. A rule that
needs a source that has never run is not applied; that source is one ``source_never_run`` issue instead.
"""
from __future__ import annotations

import json
import logging
import re
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.gics_map import SHELL_SPAC, UNCLASSIFIED, canonical_sector
from ....core.identity import isin as isin_mod
from ... import ops
from .. import base
from . import KIND, etf, etf_class, iso3166, my_universe, stage, tier as tier_rule, views
from . import wrds as wrds_src
from .funds import CHECKED, INDEXES, NAME as FUNDS
from .openfigi_map import FIGI_BY_CUSIP, FIGI_BY_TICKER, NAME as OPENFIGI, PRESENT
from .sec_tickers import NAME as SEC, held_back
from .sec_tickers_mf import NAME as SEC_MF
from .wrds import CO_HGIC, IDXCST_HIS, INDEX_GVKEYX, SEC_IDHIST, norm_cik

logger = logging.getLogger(__name__)

NAME = "spine/security"
TABLES = ("security", "security_history", "gics_history", "index_membership", etf.TABLE,
          my_universe.TABLE, my_universe.CHANGES, etf_class.TABLE, etf_class.CHANGES, etf_class.THEME)
# Compustat ``exchg`` codes of the US exchanges the SEC file's listed rows trade on: NYSE, AMEX, Nasdaq.
US_EXCHG = (11, 12, 14)
# How far ahead of a fund day's SEC snapshot (the newest on or before the day) a line is looked for (delta S1): a fund
# day is up to 6 days after its snapshot, the next weekly file 7 days, one missed week 14 more, so 21 days, the bound
# included. Two missed weeks of the SEC file is no lookahead. Only for a ticker the SEC file has not held yet, or held
# under the same CIK (delta-2 SF1, delta-3 SF-A).
LOOKAHEAD = timedelta(days=21)
#: The fresh-snapshot guard (plan v4 X6, #1334 K-C and K-G). Both rules read Compustat's ``secstat``, ``dldtei``
#: and empty company CIKs, which only a whole snapshot refreshes (a new-names delta asks only the new CIKs), and
#: the snapshots before this day predate the rules' review. So both run only when the newest ``snapshot=``
#: partition of ``wrds/sec_idhist`` -- the one staging reads -- is whole and as of this day or later; otherwise
#: they do nothing and the build writes one ``wrds_snapshot_not_armed`` issue. 22 Nov 2026 (New York date): the
#: fresh sequential fetch avo ordered for that night (``{"full": true}``).
FRESH_SNAPSHOT_FROM = date(2026, 11, 22)
WHOLE_SNAPSHOT = ("company", "security")
# Fund-file lines that are no stock, read on a line with no SEC match only (#1418, ``member_not_in_sec``). Cash
# (``CASH_USD``, any separator) is never a security, so its identifier does not matter: SSGA's dollar line carries a
# made-up ``999USDZ92``. A future (root, month code, year digit: ``RTYZ6``, Russell 2000 December 2026) only with no
# CUSIP, because a US exchange ticker is letters only but a line with a CUSIP may still be a stock.
CASH = re.compile(r"^CASH[^A-Z0-9]?[A-Z]{3}$")
FUTURE = re.compile(r"^[A-Z]{1,3}[FGHJKMNQUVXZ][0-9]$")

SECURITY = [
    ("ticker", "TEXT PRIMARY KEY"), ("cik", "TEXT"), ("name", "TEXT"), ("exchange", "TEXT"),
    ("tier", "TEXT"), ("tier_rule", "INTEGER"), ("security_type", "TEXT"), ("type_source", "TEXT"),
    ("gvkey", "TEXT"), ("iid", "TEXT"), ("link_source", "TEXT"),
    ("cusip", "TEXT"), ("cusip_source", "TEXT"), ("isin", "TEXT"), ("isin_source", "TEXT"),
    ("figi", "TEXT"), ("composite_figi", "TEXT"), ("share_class_figi", "TEXT"), ("exch_code", "TEXT"),
    ("figi_ticker", "TEXT"), ("security_description", "TEXT"), ("figi_source", "TEXT"),
    ("gsector", "TEXT"), ("ggroup", "TEXT"), ("gind", "TEXT"), ("gsubind", "TEXT"), ("gics_from", "DATE"),
    ("gics_source", "TEXT"), ("sector", "TEXT"), ("industry", "TEXT"), ("sic", "TEXT"),
    ("country", "TEXT"), ("country_source", "TEXT"),
    ("source", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT"),
]
HISTORY = [("ticker", "TEXT"), ("cik", "TEXT"), ("gvkey", "TEXT"), ("iid", "TEXT"), ("field", "TEXT"),
           ("value", "TEXT"), ("valid_from", "DATE"), ("valid_to", "DATE"), ("source", "TEXT")]
GICS = [("gvkey", "TEXT"), ("cik", "TEXT"), ("gsector", "TEXT"), ("ggroup", "TEXT"), ("gind", "TEXT"),
        ("gsubind", "TEXT"), ("valid_from", "DATE"), ("valid_to", "DATE"), ("source", "TEXT"),
        ("source_as_of", "DATE")]
MEMBERSHIP = [("index_slug", "TEXT"), ("ticker", "TEXT"), ("cik", "TEXT"), ("gvkey", "TEXT"), ("iid", "TEXT"),
              ("valid_from", "DATE"), ("valid_to", "DATE"), ("source", "TEXT"), ("files_held", "INTEGER"),
              ("files_counted", "INTEGER"), ("source_as_of", "DATE")]
def _sic_text(v) -> str | None:
    """Compustat's SIC as its four-digit text (``6770.0`` from a pandas frame reads ``6770``), or None."""
    code = tier_rule.sic_code(v)
    return f"{code:04d}" if code is not None else None


SCHEMAS = {"security": SECURITY, "security_history": HISTORY, "gics_history": GICS, "index_membership": MEMBERSHIP,
           etf.TABLE: etf.SCHEMA, my_universe.TABLE: my_universe.SCHEMA,
           my_universe.CHANGES: my_universe.CHANGES_SCHEMA,
           etf_class.TABLE: etf_class.SCHEMA, etf_class.CHANGES: etf_class.CHANGES_SCHEMA,
           etf_class.THEME: etf_class.THEME_SCHEMA}

# The plan's named problems, one kind each; ``key`` is the ticker unless the kind says otherwise.
ISSUE_KINDS = {
    "source_never_run": "a source this build needs has no data yet (key: the dataset)",
    "tier_a_no_wrds_link": "a Tier A name whose CIK finds no Compustat security",
    "linked_by_ticker": ("a name linked by its ticker alone, to the one active US Compustat security of that "
                         "ticker whose company has no CIK (K-C, link_source tic_nocik)"),
    "linked_by_ticker_name_differs": ("a name linked by its ticker alone (K-C) whose SEC name and Compustat company "
                                      "name share no word beyond legal forms: kept, a warning only"),
    "ticker_link_cik_differs": ("an unlinked name whose ticker an active US Compustat security carries under "
                                "another company CIK: refused, not linked (K-C)"),
    "linked_cik_moved": ("a name linked by its ticker to the one active US Compustat security of that ticker whose "
                         "company carries an older CIK the SEC file no longer lists, while the SEC CIK has no "
                         "Compustat company and the names share a word, or the daily price file has it on a US "
                         "exchange (#1601, #2919, link_source tic_cikmoved)"),
    "fell_over_the_counter": ("a listed SEC ticker whose Compustat security trades over the counter under a new ticker "
                              "the SEC file does not list: linked, Tier C (#2944, link_source tic_former)"),
    "compustat_renamed": ("an SEC ticker whose Compustat security now trades under another ticker the SEC file "
                          "lists under the same CIK: the link went to the new ticker, this row has none (#1750)"),
    "tier_a_compustat_inactive": ("a name the SEC file lists that would be Tier A, whose linked Compustat security "
                                  "is inactive with a deletion date on or before the SEC file's day: Tier C (K-G)"),
    "wrds_snapshot_not_armed": ("the newest wrds/sec_idhist snapshot is no whole snapshot from FRESH_SNAPSHOT_FROM "
                                "on, so the ticker link (K-C) and the delisted rule (K-G) did nothing "
                                "(key: the dataset)"),
    "sec_list_short": ("the SEC's newest ticker list lost many names at once, so the list before it stays in use until "
                       "the next weekly list is as short (#3517) (key: the short list's day)"),
    "tier_a_no_cusip": "a Tier A name with a Compustat link but no CUSIP",
    "tier_a_no_figi": "a Tier A name with a CUSIP that OpenFIGI has no FIGI for, by CUSIP or by ticker "
                      "(asked: absent; or not asked yet)",
    # A Tier A row with no CUSIP is asked by ticker instead (``openfigi_map.wanted_tickers``); it is this kind only
    # once that answer is absent too.
    "tier_a_no_figi_by_ticker": "a Tier A name with no CUSIP that OpenFIGI has no FIGI for by ticker "
                                "(asked: absent; or not asked yet)",
    "figi_by_ticker_with_cusip": "a Tier A row whose CUSIP comes from Compustat and whose FIGI came from a TICKER "
                                 "job: nothing checks the two name the same security",
    "tier_a_no_gics": "a Tier A name with a Compustat link but no current GICS",
    "figi_ticker_differs": "OpenFIGI's ticker for the CUSIP is not the SEC ticker",
    "cusip_shared": "one CUSIP linked to two SEC tickers (key: the CUSIP)",
    "cik_many_gvkeys": "a CIK with several Compustat companies and no ticker match among them (key: the CIK)",
    "index_key_empty": "an index key of INDEX_GVKEYX with no comp.idxcst_his rows (key: the index)",
    "fund_file_short": "a fund file under its index's floor today, so it did not count (key: index:provider-fund)",
    "member_not_in_sec": "a fund-file holding that matches no SEC ticker (key: index:ticker)",
    "member_not_tier_a": "an index member that is not Tier A (key: index:ticker)",
    "membership_files_disagree": "the fund files of an index disagree on a name today (key: index:ticker)",
    "membership_wrds_differs": ("fund-file members and Compustat's differ on the Compustat snapshot day "
                                "(key: index:ticker)"),
    "my_universe_etf_undecided": ("the ETFs with no AUM and no 20-session dollar volume yet, so the universe rule "
                                  "cannot judge them: one issue naming them (key: etf)"),
    "my_universe_etf_volume_lost": ("the ETFs of the live my_universe that entered on their 20-session dollar "
                                    "volume and have none now: held on their live numbers, not dropped "
                                    "(key: etf)"),
    "my_universe_etf_row_gone": ("the ETFs of the live my_universe that entered on their 20-session dollar volume, "
                                 "or on their AUM and are still priced, and that the etf table holds no row for at "
                                 "all today: held on their live numbers, not dropped (key: etf)"),
    "my_universe_etf_dead": ("the ETFs whose AUM is N-CEN's only and that no price source has a bar of in "
                             "my_universe.DEAD_DAYS days: no members (avo, 2 Dec 2026) (key: etf)"),
    "my_universe_stock_unpriced": ("the stocks that first entered my_universe.DEAD_DAYS days ago or more and have no "
                                   "trade in the newest my_universe.UNTRADED_SESSIONS sessions, or in the newest "
                                   "my_universe.DELISTED_SESSIONS with a recent Form 25: no members until they trade again "
                                   "(key: stock); more than my_universe.MAX_UNPRICED leaving at once: a price file is "
                                   "short and none of them leaves (key: short_file)"),
    "my_universe_manual_unknown": ("a line of the manual universe file naming a ticker the spine does not hold "
                                   "(key: the ticker)"),
    "my_universe_both_kinds": ("a ticker the stock rule and the ETF rule both claim; kept as the stock "
                               "(key: the ticker)"),
    "my_universe_list_unknown": ("the funds on a list the jobs read (the map list, the industry-group list) that "
                                 "the etf table does not hold: one issue naming them (key: etf)"),
    "etf_cik_conflict": ("an etf row whose CIK TickerInside's identifiers.json gives another one: nothing is "
                         "taken from TickerInside for it (key: the ticker)"),
    "etf_label_not_a_fund": ("a ticker Alpha Vantage lists as an ETF, or the spine types etp as a listed note, that "
                             "security types a non-fund (etf.NOT_A_FUND_TYPES, or etp by etf.NOTE_TYPE_SOURCES) and "
                             "the SEC holds no fund record for: no etf row (key: the ticker)"),
    "etf_category_unmapped": ("a TickerInside category with no asset class in etf.CATEGORY_ASSET_CLASS: the funds "
                              "of it keep asset_class NULL (key: the category id)"),
    "etf_ticker_sources_disagree": ("the SEC fund file lists an N-CEN series under another ticker and Compustat "
                                    "still prices N-CEN's, not the file's: N-CEN's ticker kept, no rename "
                                    "(key: the series id)"),
    "etf_series_id_shared": ("two etf rows carry one series id: one fund under two tickers; my_universe keeps one "
                             "of them (key: the series id)"),
    "etf_series_file_disagrees": ("an etf row whose series id (N-CEN's, else TickerInside's) is none the SEC fund "
                                  "file lists for its ticker as an ETF, and that etf._settle_series cannot settle: "
                                  "kept (key: the ticker)"),
    "etf_class_manual_unknown": ("a line of the manual ETF class file naming a ticker that is no ETF of "
                                 "my_universe (key: the ticker)"),
}

# GICS names (the 2023 structure) of the two levels the bridge names come from.
GICS_SECTORS = {"10": "Energy", "15": "Materials", "20": "Industrials", "25": "Consumer Discretionary",
                "30": "Consumer Staples", "35": "Health Care", "40": "Financials", "45": "Information Technology",
                "50": "Communication Services", "55": "Utilities", "60": "Real Estate"}
GICS_GROUPS = {
    "1010": "Energy", "1510": "Materials", "2010": "Capital Goods", "2020": "Commercial & Professional Services",
    "2030": "Transportation", "2510": "Automobiles & Components", "2520": "Consumer Durables & Apparel",
    "2530": "Consumer Services", "2550": "Consumer Discretionary Distribution & Retail",
    "3010": "Consumer Staples Distribution & Retail", "3020": "Food, Beverage & Tobacco",
    "3030": "Household & Personal Products", "3510": "Health Care Equipment & Services",
    "3520": "Pharmaceuticals, Biotechnology & Life Sciences", "4010": "Banks", "4020": "Financial Services",
    "4030": "Insurance", "4510": "Software & Services", "4520": "Technology Hardware & Equipment",
    "4530": "Semiconductors & Semiconductor Equipment", "5010": "Telecommunication Services",
    "5020": "Media & Entertainment", "5510": "Utilities", "6010": "Equity Real Estate Investment Trusts (REITs)",
    "6020": "Real Estate Management & Development"}


_rows = my_universe._rows


#: The ``effthru`` Compustat writes for a period that has not ended.
OPEN_EFFTHRU = "2900-01-01"
#: ``security_history.valid_to`` of a ``comp.sec_idhist`` row: the day after ``effthru``, NULL for an open period.
_OPEN_END = f"CASE WHEN h.effthru >= DATE '{OPEN_EFFTHRU}' THEN NULL ELSE h.effthru + 1 END"


def _next_day(d: date | None) -> date | None:
    return None if d is None else d + timedelta(days=1)


def compustat_ticker(tic) -> str | None:
    """Compustat's ``tic`` as the SEC file writes it: ``BRK.B`` -> ``BRK-B``."""
    t = str(tic or "").strip().upper().replace(".", "-")
    return t or None


def sector_names(gsector, ggroup) -> tuple[str, str]:
    """The bridge ``(sector, industry)``: the Morningstar sector of the GICS sector, and the GICS group's name."""
    name = GICS_SECTORS.get(str(gsector or ""))
    return (canonical_sector(name) if name else UNCLASSIFIED), GICS_GROUPS.get(str(ggroup or ""), UNCLASSIFIED)


# A name with no Compustat GICS (avo, 17 Nov 2026: the 221 ``Unclassified`` listed names). Compustat's SIC 9995
# ("non-operating establishments") and 6770 ("blank checks") are shells: their own bucket, not a sector.
SHELL_SICS = tier_rule.SHELL_SICS
SIC_SOURCE = "sic"
SEC_SIC_SOURCE = "sec_sic"
#: Where a row's ``country`` came from: Compustat's ``comp.company.loc`` (the company's own country, alpha-3, read
#: alpha-2 here), else the business address of the SEC submissions header.
LOC_SOURCE = "loc"
SEC_COUNTRY_SOURCE = "sec_business_country"
#: Where a row's ``isin`` came from. Compustat's own ``ISIN`` item wins (``SEC_IDHIST.name``); the derivation is the
#: fallback for a security it has no item for, and it is only ever right for a US one -- ``US`` + CUSIP + check
#: digit is a *construction*, and for a Canadian issuer whose CUSIP body is numeric it produced an ISIN that is not
#: that security's at all (#1561: 646 rows, measured 26 Nov 2026).
ISIN_DERIVED = "derived from the CUSIP (ISO 6166)"
SEC_FILINGS = "sec/filings"      # its ``cik=<cik>/header.parquet`` carries the SEC's SIC and business address
# The SEC's code describes the ISSUER. For an exchange-traded note or a closed-end fund that is the bank or the
# trust, not what the product holds (measured 18 Nov 2026: Deutsche Bank's gold notes DGP, DGZ and DZZ read "Banks").
ISSUER_IS_NOT_THE_PRODUCT = frozenset({"etp", "cef"})
MANUAL_SOURCE = "manual"
# SIC -> (GICS sector, GICS industry group) for a name with a SIC but no GICS yet. Only codes seen on such names
# are listed, each read against the GICS 2023 structure.
# shortcut: an explicit list, not the full SIC range map; add a code when a build's Unclassified names carry it.
SIC_GICS: dict[int, tuple[str, str]] = {
    1090: ("10", "1010"),   # miscellaneous metal ores (uranium) -> Energy
    2834: ("35", "3520"),   # pharmaceutical preparations
    2836: ("35", "3520"),   # biological products
    2890: ("15", "1510"),   # miscellaneous chemical products
    3714: ("25", "2510"),   # motor vehicle parts and accessories
    3721: ("20", "2010"),   # aircraft
    3841: ("35", "3510"),   # surgical and medical instruments
    4412: ("20", "2030"),   # deep-sea foreign freight transportation
    4522: ("20", "2030"),   # air transportation, nonscheduled
    4833: ("50", "5020"),   # television broadcasting stations
    4899: ("50", "5010"),   # communications services, not elsewhere classified
    5600: ("25", "2550"),   # apparel and accessory stores
    6020: ("40", "4010"),   # commercial banks
    6022: ("40", "4010"),   # state commercial banks
    6036: ("40", "4010"),   # savings institutions, not federally chartered
    6411: ("40", "4030"),   # insurance agents, brokers and service
    6726: ("40", "4020"),   # unit investment trusts, face-amount certificate offices, closed-end funds
    7372: ("45", "4510"),   # prepackaged software
    7374: ("45", "4510"),   # computer processing and data preparation
    7900: ("25", "2530"),   # amusement and recreation services
}
GICS_MANUAL_FILE = Path(__file__).with_name("gics_manual.json")


def gics_manual(path: Path | None = None) -> dict[str, dict]:
    """``ticker -> {"gsector", "ggroup", "reason"}`` of :data:`GICS_MANUAL_FILE`; a row needs both codes known."""
    rows = json.loads(Path(path or GICS_MANUAL_FILE).read_text(encoding="utf-8"))["rows"]
    for t, r in rows.items():
        if r.get("gsector") not in GICS_SECTORS or r.get("ggroup") not in GICS_GROUPS or not r.get("reason"):
            raise ValueError(f"{GICS_MANUAL_FILE.name}: {t} needs a known gsector, a known ggroup and a reason")
    return rows


def wrds_armed() -> bool:
    """Whether K-C and K-G may run: the newest full ``wrds/sec_idhist`` snapshot in Parquet holds every table they
    read and is as of :data:`FRESH_SNAPSHOT_FROM` or later (a ``delta=`` partition never counts)."""
    snaps = wrds_src._snapshots(SEC_IDHIST.name)
    if not snaps or date.fromisoformat(snaps[-1]) < FRESH_SNAPSHOT_FROM:
        return False
    folder = wrds_src.parquet_dir(SEC_IDHIST.name) / f"snapshot={snaps[-1]}"
    return all((folder / f"{t}.parquet").is_file() for t in WHOLE_SNAPSHOT)


def compustat_inactive(sec_row: dict | None, source_as_of) -> bool:
    """K-G: the linked security is not active in Compustat and was deleted on or before the SEC row's day."""
    d = (sec_row or {}).get("dldtei")
    return bool(sec_row) and sec_row.get("secstat") != "A" and d is not None and source_as_of is not None \
        and d <= source_as_of


def _sec_header_column(con: duckdb.DuckDBPyConnection, column: str) -> dict[str, str]:
    """``cik -> <column>`` from every ``header.parquet`` :data:`SEC_FILINGS` wrote, NULLs left out.

    Empty when that dataset has not run on this machine, and empty when the files hold no such column: a store
    whose filing lists were written before the column reads as "not known", never as a build error.
    """
    root = base.parquet_root().joinpath(*SEC_FILINGS.split("/"))
    if not next(root.glob("cik=*/header.parquet"), None):
        return {}
    files = base.sql_path(root / "cik=*" / "header.parquet")
    read = f"read_parquet({files}, union_by_name = true, hive_partitioning = false)"
    held = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {read}").fetchall()}
    if column not in held:
        return {}
    cur = con.execute(f'SELECT cik, "{column}" FROM {read} WHERE "{column}" IS NOT NULL')
    return {cik: v for cik, v in ((norm_cik(c), v) for c, v in cur.fetchall()) if cik}


def sec_sic_by_cik(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """``cik -> SIC`` as the SEC assigns it (:func:`_sec_header_column`)."""
    return _sec_header_column(con, "sic")


def shell_closed(con: duckdb.DuckDBPyConnection, cik) -> bool | None:
    """Whether the company's stored filing list holds an 8-K item 5.06 ("change in shell company status"): no longer a
    shell. None, not known, with no stored list or one that cannot be read."""
    path = base.parquet_root().joinpath(*SEC_FILINGS.split("/")) / f"cik={norm_cik(cik)}" / "filings.parquet"
    if not path.exists():
        return None
    try:
        return con.execute(
            f"SELECT count(*) FROM read_parquet({base.sql_path(path)}) WHERE form LIKE '8-K%' AND item = '5.06'"
            ).fetchone()[0] > 0
    except duckdb.Error as exc:                 # one broken list is "no stored list", never a failed spine build (#2791)
        logger.warning("filing list of CIK %s unread: %s", norm_cik(cik), exc)
        return None


def _live_former_shells() -> set[str]:
    """The CIKs the live ``security`` table types a common stock under Compustat's 9995, out of the shell sector: the
    answer for a company whose filing list is not known today. A merged one (AASE, 5.06 on 4 Jun 2025) stays in Tier A
    when its list goes missing, and a new blank check is no member until its list is read (#3009: FBLL and FFM entered
    ``my_universe``). Common in the shell sector is what the rule before #3108 made of a shell with no list."""
    return {norm_cik(r["cik"]) for r in stage.live_rows("security", ["cik", "security_type", "sic", "sector"]) or []
            if r["security_type"] == "common" and r["sic"] == "9995" and r["sector"] != SHELL_SPAC}


def sec_country_by_cik(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """``cik -> the ISO alpha-2 country of the SEC business address`` (:func:`_sec_header_column`)."""
    return {cik: str(v).strip().upper() for cik, v in _sec_header_column(con, "business_country").items()
            if str(v or "").strip()}


def bridge_country(loc, sec_country=None) -> tuple[str | None, str | None]:
    """``(country, country_source)``: Compustat's own country of the company first, then the SEC business address.

    Compustat is the source for the same reason it is the source of the served ``sic`` -- it is maintained, where
    the SEC header changes only when the filer asks -- so the SEC's address is the fallback for a name Compustat
    does not link or does not place (avo, 21 Nov 2026: "Wrds de ulke bilgisini de al"). A code neither of them
    knows is no country, not a guess.
    """
    a2 = iso3166.alpha2(loc)
    if a2:
        return a2, LOC_SOURCE
    code = (sec_country or "").strip().upper()
    if code:
        return code, SEC_COUNTRY_SOURCE
    return None, None


def bridge_sector(ticker: str, gics: dict | None, sic, manual: dict[str, dict], sec_sic=None,
                  shell_closed: bool = False) -> tuple:
    """``(sector, industry, gics_source, gsector, ggroup)``: the manual file, then Compustat's GICS, then Compustat's
    SIC, then the SEC's SIC (``sec_sic``, a sector code only: a shell code of the SEC's decides nothing), else
    Unclassified. Compustat's shell code says nothing about a company known to be no shell any more (``shell_closed``,
    #3080). The codes are the ones the names came from (NULL for ``Shell/SPAC`` and ``Unclassified``)."""
    def coded(gsector, ggroup, source):
        return (*sector_names(gsector, ggroup), source, gsector, ggroup)
    m = manual.get(ticker)
    if m:
        return coded(m["gsector"], m["ggroup"], MANUAL_SOURCE)
    if gics:
        return coded(gics.get("gsector"), gics.get("ggroup"), CO_HGIC.name)
    code = tier_rule.sic_code(sic)
    if code in SHELL_SICS and not shell_closed:
        return SHELL_SPAC, SHELL_SPAC, SIC_SOURCE, None, None
    if code in SIC_GICS:
        return coded(*SIC_GICS[code], SIC_SOURCE)
    sec_code = tier_rule.sic_code(sec_sic)
    if sec_code in SIC_GICS:
        return coded(*SIC_GICS[sec_code], SEC_SIC_SOURCE)
    return UNCLASSIFIED, UNCLASSIFIED, None, None, None


# ── The link ──────────────────────────────────────────────────────────────────────────────────────────────────

def link(ticker: str, cik: str, gvkeys_of_cik: dict[str, list[str]], securities: dict[str, list[dict]],
         tickers_of_cik: dict[str, int], sec_names: dict[str, str] | None = None, name: str = "",
         ) -> tuple[dict | None, str | None, str | None]:
    """``(security row, link_source, issue)`` for one SEC ticker; issue is ``cik_many_gvkeys`` or None.

    ``only_security`` never takes a security whose own ticker is **another** SEC ticker of the same issuer
    (``sec_names``, ticker -> SEC name, a word in common with ``name``): that security is the other row's listing.
    WISeQey's OTC line WSKEF (CIK 1738699) took Compustat's ``321467:01``, whose ``tic`` is WQEY, the Nasdaq
    listing the SEC files under a new CIK, so both rows carried one composite FIGI (#1334, measured 3 Dec 2026).
    A stale Compustat ``tic`` that the SEC has since given to **another** company still links (Eaton's ETN, now
    ETNX, while a new ETN is another CIK)."""
    gvkeys = gvkeys_of_cik.get(cik) or []
    candidates = [s for g in gvkeys for s in securities.get(g, [])]
    matched = [s for s in candidates if compustat_ticker(s.get("tic")) == ticker]
    if matched:
        matched.sort(key=lambda s: (s.get("secstat") != "A", str(s.get("iid"))))
        return matched[0], "tic", None
    active = [s for s in candidates if s.get("secstat") == "A" and s.get("exchg") in US_EXCHG and s.get("cusip")]
    if len(active) == 1 and tickers_of_cik.get(cik, 0) == 1:
        own = compustat_ticker(active[0].get("tic"))
        other = (sec_names or {}).get(own) if own != ticker else None
        if other is None or not names_share_word(other, name):
            return active[0], "only_security", None
    return None, None, ("cik_many_gvkeys" if len(gvkeys) > 1 else None)


# Legal-form words that make two names look alike without naming the same business (the K-C name check).
LEGAL_WORDS = frozenset({"INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "PLC",
                         "THE", "HOLDINGS", "GROUP", "LLC", "LP", "TRUST", "AG"})


def names_share_word(a, b) -> bool:
    """Whether two names share a word of two or more upper-case letters or digits that is no :data:`LEGAL_WORDS`."""
    def words(n):
        return {w for w in re.findall(r"[A-Z0-9]+", str(n or "").upper()) if len(w) > 1 and w not in LEGAL_WORDS}
    return bool(words(a) & words(b))


def link_by_ticker(ticker: str, cik: str, by_tic: dict[str, list[tuple[dict, str | None]]],
                   sec_ciks=frozenset(), has_company: bool = True, name: str = "", conm=None, holder=None,
                   ) -> tuple[dict | None, str | None, list[tuple[str, str, str]]]:
    """K-C (#1334, plan v4 S6c): ``(security row, link_source, issues)`` for an SEC ticker :func:`link` left unlinked.

    A second scan, not an edit of :func:`link`'s CIK loop: a company whose Compustat CIK is empty never enters
    ``gvkeys_of_cik``, so that loop cannot see it. ``by_tic`` holds the active US Compustat securities (``secstat``
    A, ``exchg`` in :data:`US_EXCHG`) by their ticker read as the SEC file writes it, each with its company's
    CIK through ``norm_cik`` (None when empty). The one candidate whose company has **no** CIK is the link; two or
    more is no link. A candidate whose company CIK is filled and is not the SEC row's (``norm_cik`` on both sides:
    Compustat pads it) is another issuer's that carries the ticker, so it is refused and named, and no link is
    made beside it (13 names on 21 Nov 2026).

    #1601: the one exception is a company that moved to a new CIK. A de-SPAC that re-domiciles files under a new
    CIK (Agility Robotics: SEC 2074973) while Compustat keeps the SPAC's (1727116) on the same gvkey. The single
    other-CIK candidate links (``tic_cikmoved``) when its CIK is in none of ``sec_ciks`` (the SEC file's CIKs, so
    no listed issuer owns it), the SEC row's CIK has no Compustat company (``has_company`` False) and the SEC name
    shares a word with the candidate's ``conm`` (``conm``: gvkey -> name). WISeQey (WQEY) stays refused: the
    SEC file still lists its old CIK (11 linked of 22 refused on the 22 Nov snapshot).

    #2919: a reverse merger changes the name too. Fulcrum (FULC) became Slate Medicines (SLTE) on 15 Dec 2026;
    Compustat holds SLTE under another CIK and the new name while the SEC file still had the old one. ``holder``,
    the ``(gvkey, iid)`` the daily price file has under the ticker on a US exchange, stands in for the shared word.
    It says the candidate traded there within ``etf.TIC_RECENT_DAYS``, not that the SEC row is the same issuer: a
    ticker another company takes over within those days could link wrongly."""
    own = norm_cik(cik)
    cands = by_tic.get(ticker) or []
    empty = [sr for sr, c in cands if not c]
    other = [(sr, c) for sr, c in cands if c and c != own]
    if not empty and len(other) == 1 and not has_company:
        sr, c = other[0]
        if c not in sec_ciks and (names_share_word(name, (conm or {}).get(sr["gvkey"]))
                                  or holder == (sr["gvkey"], sr["iid"])):
            return sr, "tic_cikmoved", [("linked_cik_moved", ticker,
                                         f"gvkey {sr['gvkey']} iid {sr['iid']}: Compustat CIK {c} is in no SEC row, "
                                         f"the SEC file says {own}: linked as the same company")]
    found = [("ticker_link_cik_differs", ticker,
              f"Compustat gvkey {sr['gvkey']} iid {sr['iid']} carries the ticker under CIK {c}, the SEC file "
              f"says {own}: refused") for sr, c in other]
    if len(empty) == 1 and not other:
        sr = empty[0]
        return sr, "tic_nocik", found + [("linked_by_ticker", ticker, f"gvkey {sr['gvkey']} iid {sr['iid']}: its Compustat "
                                                         "company has no CIK, linked by the ticker alone")]
    return None, None, found


FUND_LINK = "etf_series"


def link_funds(con: duckdb.DuckDBPyConnection) -> int:
    """#1334 K-A (avo, 6 Dec 2026 "A"): an ``etp`` row :func:`link` and :func:`link_by_ticker` left unlinked takes
    the Compustat series its ``etf`` row resolved by ticker (:func:`etf.etf_series`), ``link_source``
    :data:`FUND_LINK`. Compustat's company CIK is empty for these funds and their ``exchg`` is no
    :data:`US_EXCHG` code (17 and 21 on the rows measured), so they stayed unlinked: their spine id was ``cik:``,
    while prices serves their bars under that ``gvkey:iid`` (79 of 79 ``my_universe`` trusts and ETFs checked one
    by one, 6 Dec 2026: same ticker, CUSIP and name, the CRSP PERMNO agreeing).

    Only a row with no composite FIGI: a FIGI id (FGDL, BTA) is where prices keeps such a fund's bars today, so it
    stays. Not when another ``security`` row already carries the series, or two ``etf`` rows claim it. Returns the
    number of rows linked."""
    where = f"""s.security_type = 'etp' AND s.gvkey IS NULL AND s.composite_figi IS NULL
                AND e.ticker = s.ticker AND e.gvkey IS NOT NULL AND e.iid IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM security o WHERE o.gvkey = e.gvkey AND o.iid = e.iid)
                AND (SELECT count(*) FROM {etf.TABLE} x WHERE x.gvkey = e.gvkey AND x.iid = e.iid) = 1"""
    n = con.execute(f"SELECT count(*) FROM security s, {etf.TABLE} e WHERE {where}").fetchone()[0]
    con.execute(f"UPDATE security s SET gvkey = e.gvkey, iid = e.iid, link_source = '{FUND_LINK}' "
                f"FROM {etf.TABLE} e WHERE {where}")
    return n


# ── Periods ───────────────────────────────────────────────────────────────────────────────────────────────────

def sec_history(snapshots: list[dict], fields=("cik", "name", "exchange")) -> list[dict]:
    """``security_history`` rows from the SEC-file snapshots: one per ticker, field and run of equal values.

    A ticker missing from a snapshot ends its periods on that snapshot's day; a later return starts new ones.
    """
    days = sorted({r["source_as_of"] for r in snapshots})
    by_ticker: dict[str, dict[date, dict]] = defaultdict(dict)
    for r in snapshots:
        by_ticker[r["ticker"]][r["source_as_of"]] = r
    out = []
    for ticker, seen in sorted(by_ticker.items()):
        for field in fields:
            cur, start = None, None
            for d in days:
                row = seen.get(d)
                value = None if row is None else row.get(field)
                present = row is not None
                if start is not None and (not present or value != cur):
                    out.append({"ticker": ticker, "cik": seen[start]["cik"], "field": field, "value": cur,
                                "valid_from": start, "valid_to": d, "source": SEC})
                    start = None
                if present and start is None:
                    cur, start = value, d
            if start is not None:
                out.append({"ticker": ticker, "cik": seen[start]["cik"], "field": field, "value": cur,
                            "valid_from": start, "valid_to": None, "source": SEC})
    return out


# ── The vote of the fund files ────────────────────────────────────────────────────────────────────────────────

def squash(tickers) -> dict[str, str | None]:
    """``{ticker without its dashes: the ticker}`` over ``tickers``; None where two tickers squash alike."""
    out: dict[str, str | None] = {}
    for t in sorted(tickers):
        k = t.replace("-", "")
        out[k] = None if k in out and out[k] != t else t
    return out


def match_holding(line: dict, by_cusip: dict[str, str], cusip_owners: dict[str, set[tuple[str, str]]],
                  link_of: dict[str, tuple[str, str]], tickers: set[str], squashed: dict[str, str | None]) -> str | None:
    """The SEC ticker of one holdings line: by CUSIP; else its own ticker when ``tickers`` (the SEC tickers of the
    snapshot) holds it, or its ticker without the class dash (iShares writes ``BRKB``) when exactly one of them
    squashes to it (``squash(tickers)``).

    A ticker match is refused when the line's CUSIP is known (``cusip_owners``: Compustat's current and historical
    CUSIPs, by security) to belong to another security than the one the ticker is linked to (``link_of``): a line
    written before the ticker was reused (should-fix 4a). The ticker's own earlier CUSIP, or a CUSIP nobody knows,
    does not break the match (delta S2). ``link_of`` is the link **as of the line's day**, not today's: a ticker that
    changed hands since has no link there, so the guard cannot refuse the old member's own lines (#236)."""
    cusip = line.get("cusip")
    if cusip and cusip in by_cusip:
        return by_cusip[cusip]
    t = line.get("ticker")
    if not t:
        return None
    hit = t if t in tickers else squashed.get(t.replace("-", ""))
    owners = cusip_owners.get(cusip) if cusip else None
    if hit and owners and hit in link_of and link_of[hit] not in owners:
        return None
    return hit


# The vote, in SQL over the whole fund-file history (it grows by about 6,000 lines a day): ``_fund_snap`` gives each
# fund day the SEC snapshot of that day (the newest on or before it, else the first), and ``_fund_map`` names the SEC
# ticker of each distinct (snapshot, ticker, CUSIP) the files wrote, matched against that snapshot's tickers (then
# the next three weeks', for a ticker the weekly file has not held yet) and the snapshot it matched (``msnap``, whose
# row gives the CIK), so a member that later left the SEC file keeps its
# past (should-fix 4b); a name is a member of an index on a day when more than
# half of that day's counting files hold it; the periods are the runs of member days ("gaps and islands"), each
# ending on the index's next day with a counting file, so a day with no counting file is no absence.
VOTE_SQL = """
CREATE OR REPLACE TEMP TABLE _fund_days AS
    SELECT as_of, index_slug, count(*) AS files FROM stg_fund_files
    WHERE counted AND index_slug IN (__INDEXES__) GROUP BY ALL;
CREATE OR REPLACE TEMP TABLE _fund_held AS
    SELECT l.as_of, l.index_slug, m.sec_ticker AS ticker, count(DISTINCT l.provider || '/' || l.fund) AS held,
           min(m.msnap) AS msnap
    FROM stg_fund_lines l
    JOIN _fund_snap s ON s.as_of = l.as_of
    JOIN _fund_map m ON m.snap = s.snap AND m.tk = coalesce(l.ticker, '') AND m.cu = coalesce(l.cusip, '')
    JOIN stg_fund_files f ON f.as_of = l.as_of AND f.index_slug = l.index_slug AND f.provider = l.provider
                         AND f.fund = l.fund AND f.counted
    WHERE m.sec_ticker IS NOT NULL GROUP BY ALL;
CREATE OR REPLACE TEMP TABLE _fund_dense AS
    SELECT d.as_of, d.index_slug, n.ticker, d.files, coalesce(h.held, 0) AS held,
           coalesce(h.held, 0) * 2 > d.files AS member
    FROM _fund_days d
    JOIN (SELECT DISTINCT index_slug, ticker FROM _fund_held) n USING (index_slug)
    LEFT JOIN _fund_held h ON h.as_of = d.as_of AND h.index_slug = d.index_slug AND h.ticker = n.ticker;
CREATE OR REPLACE TEMP TABLE _fund_periods AS
    WITH runs AS (
        SELECT *, row_number() OVER (PARTITION BY index_slug, ticker ORDER BY as_of)
                  - row_number() OVER (PARTITION BY index_slug, ticker, member ORDER BY as_of) AS grp
        FROM _fund_dense),
    islands AS (
        SELECT index_slug, ticker, min(as_of) AS valid_from, max(as_of) AS last_day
        FROM runs WHERE member GROUP BY index_slug, ticker, grp)
    SELECT i.index_slug, i.ticker, i.valid_from,
           (SELECT min(d.as_of) FROM _fund_days d WHERE d.index_slug = i.index_slug AND d.as_of > i.last_day)
               AS valid_to,
           x.held AS files_held, x.files AS files_counted,
           -- The member's CIK as of its period's last day (delta S3): that of the SEC snapshot its lines matched
           -- that day (``msnap``, the day's own or one ahead of it), so never a later owner of the ticker (delta-2).
           (SELECT s.cik FROM stg_sec_all s WHERE s.ticker = i.ticker AND s.source_as_of = h.msnap) AS cik,
           (SELECT max(d.as_of) FROM _fund_days d WHERE d.index_slug = i.index_slug) AS source_as_of
    FROM islands i
    JOIN _fund_dense x ON x.index_slug = i.index_slug AND x.ticker = i.ticker AND x.as_of = i.last_day
    JOIN _fund_held h ON h.index_slug = i.index_slug AND h.ticker = i.ticker AND h.as_of = i.last_day;
""".replace("__INDEXES__", ", ".join(f"'{i}'" for i in INDEXES))   # dow: one file (DIA), its holdings are the members


# ── The build ─────────────────────────────────────────────────────────────────────────────────────────────────

def _create(con: duckdb.DuckDBPyConnection, table: str, rows: list[dict]) -> int:
    schema = SCHEMAS[table]
    cols = ", ".join(f'"{c}" {t}' for c, t in schema)
    con.execute(f"CREATE TABLE {table} ({cols})")
    if rows:
        plain = [(c, t.replace(" PRIMARY KEY", "")) for c, t in schema]
        base.rows_table(con, f"_load_{table}", plain, rows)
        con.execute(f"INSERT INTO {table} SELECT * FROM _load_{table}")
        con.execute(f"DROP TABLE _load_{table}")
    return stage.count(con, table)


class SpineSecurity:
    name = NAME
    kind = KIND
    providers: tuple[str, ...] = ()
    tables = TABLES
    feeds: tuple[str, ...] = ()       # it builds every derived table itself
    # The ETFs' holdings behind ``etf_class``, and the SEC's SIC per company (dirty.read_dirs).
    parquet_reads = (etf_class.NPORT, SEC_FILINGS)
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True             # not due until a first CLI run or Fetch built it (review should-fix 2)

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list:
        return []                                   # built from the other datasets' Parquet only

    def backfill(self, ctx: base.RunContext, start, end: date) -> None:
        return None

    def to_parquet(self, ctx, raw) -> list:
        return []

    def to_parquet_all(self, ctx, raws) -> list:
        return []

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        found: list[tuple[str, str, str]] = []
        have = {SEC: stage.count(con, "stg_sec"), SEC_MF: stage.count(con, "stg_sec_mf"),
                SEC_IDHIST.name: stage.count(con, "stg_wrds_company"),
                CO_HGIC.name: stage.count(con, "stg_wrds_hgic"), IDXCST_HIS.name: stage.count(con, "stg_wrds_idx"),
                OPENFIGI: stage.count(con, "stg_figi") + stage.count(con, "stg_figi_ticker"),
                FUNDS: stage.count(con, "stg_fund_lines")}
        for ds, n in have.items():
            if not n:
                found.append(("source_never_run", ds, f"{ds} has no rows in this build"))
        short = held_back(con)
        if short:                # no age here: an open issue keeps the words it was opened with (``ops.sync_issues``)
            found.append(("sec_list_short", short[1].isoformat(), short[2]))
        wrds_on, figi_on = bool(have[SEC_IDHIST.name]), bool(have[OPENFIGI])
        armed = wrds_on and wrds_armed()
        if wrds_on and not armed:
            found.append(("wrds_snapshot_not_armed", SEC_IDHIST.name,
                          f"newest snapshot {(wrds_src._snapshots(SEC_IDHIST.name) or ['none'])[-1]}, rules from "
                          f"{FRESH_SNAPSHOT_FROM}: the ticker link and the delisted rule did nothing"))

        sec = _rows(con, "SELECT * FROM stg_sec ORDER BY ticker")
        company = _rows(con, "SELECT gvkey, conm, cik, sic, loc FROM stg_wrds_company")
        gvkeys_of_cik: dict[str, list[str]] = defaultdict(list)
        cik_of_gvkey: dict[str, str] = {}
        sic_of_gvkey: dict[str, str] = {}
        loc_of_gvkey: dict[str, str] = {}
        for c in company:
            if c.get("sic"):
                sic_of_gvkey[c["gvkey"]] = c["sic"]
            if c.get("loc"):
                loc_of_gvkey[c["gvkey"]] = c["loc"]
            cik = norm_cik(c["cik"])
            if cik:
                gvkeys_of_cik[cik].append(c["gvkey"])
                cik_of_gvkey[c["gvkey"]] = cik
        securities: dict[str, list[dict]] = defaultdict(list)
        for s in _rows(con, "SELECT * FROM stg_wrds_security"):
            securities[s["gvkey"]].append(s)
        tickers_of_cik: dict[str, int] = defaultdict(int)
        sec_tickers_of_cik: dict[str, set[str]] = defaultdict(set)
        on_exchange: set[tuple[str, str]] = set()
        for r in sec:
            tickers_of_cik[r["cik"]] += 1
            sec_tickers_of_cik[r["cik"]].add(r["ticker"])
            if tier_rule.listed(r["exchange"]):
                on_exchange.add((r["cik"], r["ticker"]))
        # #1750: a security's newest Compustat ticker (its open ``TIC`` period) stands in for ``comp.security.tic``
        # when the SEC file lists it under the company's CIK too, so the link follows the rename. Compustat had
        # opened AVZO and VESI on 23 Nov 2026 while ``tic`` still said RLYB and BKHA, and the SEC file listed both:
        # AVZO and VESI were Tier A rows with no gvkey beside the old tickers that held it.
        # #2747: the daily price file has the last word. It had OMSW and TSGB while three weekly name files still said
        # OMH and TGL (23 Dec 2026). Its last priced day may be older than a rename, so it brings back a former ticker
        # beside the present one in the SEC file only when it still prices it more than
        # ``TIC_RECENT_DAYS`` after that ticker's period ended (#2788): within them it may be the old name, not yet moved.
        # Only a ticker on a listed exchange: an OTC one (AMZED, AHTR) would take the link, and with it the universe
        # place, of the ticker the SEC file still lists.
        still_open = f"(effthru IS NULL OR effthru >= DATE '{OPEN_EFFTHRU}')"
        names = "FROM stg_wrds_idhist WHERE upper(item) = 'TIC' AND itemvalue IS NOT NULL AND"
        former: dict[tuple[str, str, str], date] = {}              # (gvkey, iid, old ticker) -> its last day
        for gk, ii, tic, end in con.execute(
                f"SELECT gvkey, iid, itemvalue, CAST(effthru AS DATE) {names} NOT {still_open} "
                "ORDER BY effthru").fetchall():
            former[(gk, ii, compustat_ticker(tic))] = end
        renamed: dict[str, tuple[str, str, str, str]] = {}          # old SEC ticker -> (cik, gvkey, iid, new)
        line_of = {(gk, s["iid"]): s for gk, ss in securities.items() for s in ss}
        for gk, ii, tic in con.execute(f"SELECT gvkey, iid, arg_max(itemvalue, efffrom) {names} {still_open} "
                                       "GROUP BY gvkey, iid").fetchall():
            new, cik, s = compustat_ticker(tic), cik_of_gvkey.get(gk), line_of.get((gk, ii))
            listed = sec_tickers_of_cik.get(cik, ())
            if s and new in listed and (old := compustat_ticker(s.get("tic"))) != new:
                s["tic"] = tic
                if old in listed:
                    renamed[old] = (cik, gk, ii, new)
        # All the day's holders are read against the name file before any ticker moves, so their order says nothing.
        holds = []
        daily = etf.daily_tickers([r["ticker"] for r in sec if tier_rule.listed(r["exchange"])], ctx.as_of)
        for new, (gk, ii, exchg, day) in daily.items():
            cik, s = cik_of_gvkey.get(gk), line_of.get((gk, ii))
            listed = sec_tickers_of_cik.get(cik, ())
            old = compustat_ticker(s.get("tic")) if s else None
            ended = former.get((gk, ii, new))
            back = ended is None or day > ended + timedelta(days=etf.TIC_RECENT_DAYS)
            if s and new in listed and (old == new or old not in listed or back):
                # The company's other lines the name file has on this ticker: ``link`` would take any of them.
                stale = [o for g in gvkeys_of_cik[cik] for o in securities.get(g, [])
                         if o is not s and compustat_ticker(o.get("tic")) == new]
                if s.get("secstat") != "A" and any(o.get("secstat") == "A" for o in stale):
                    continue            # a delisted line priced last: the ticker is the active line's (#2788)
                holds.append((s, new, exchg, stale))
                if old != new and old in listed:
                    renamed[old] = (cik, gk, ii, new)
        for _, _, _, stale in holds:
            for o in stale:
                o["tic"] = None
        for s, new, exchg, stale in holds:
            # A kept link takes the day's code only when the security fell over the counter (#2789, avo 24 Dec 2026:
            # CRIS and STEM leave): the name file lags. The other way, a new listing waits for the name file.
            moved = compustat_ticker(s.get("tic")) != new
            if exchg is not None and (moved or stale or exchg in tier_rule.COMPUSTAT_OTC):
                s["exchg"] = exchg              # the name file's is of before the rename (RITR: still OTC)
            if moved:
                s["tic"] = new
        # The same under a ticker the SEC file has on no exchange (#3320: BRAG trades as BRGGF): the row keeps its link
        # and its ticker, and takes the day's code. Not under a ticker that ended about that day: the daily file is late.
        for (gk, ii), (new, day) in etf.over_the_counter(ctx.as_of).items():
            s, cik, ended = line_of.get((gk, ii)), cik_of_gvkey.get(gk), former.get((gk, ii, new))
            if ended is not None and day <= ended + timedelta(days=etf.TIC_RECENT_DAYS):
                continue
            listed = sec_tickers_of_cik.get(cik, ())
            if s and (cik, new) not in on_exchange and compustat_ticker(s.get("tic")) in listed:
                s["exchg"] = tier_rule.COMPUSTAT_OTC[0]
        figi = {r["cusip"]: r for r in _rows(con, "SELECT * FROM stg_figi")}
        # The ticker lane: the answer for a name with no CUSIP, so no ``ID_CUSIP`` job could ever answer for it
        # (``openfigi_map``, the our-universe plan of 2026-11-04 item 1).
        figi_by_ticker = {r["asked_ticker"]: r for r in _rows(con, "SELECT * FROM stg_figi_ticker")}
        # The current GICS row of each company only; the periods are written in SQL below (should-fix 5).
        hgic: dict[str, list[dict]] = defaultdict(list)
        for g in _rows(con, "SELECT * FROM stg_wrds_hgic WHERE indthru IS NULL ORDER BY gvkey, indfrom"):
            hgic[g["gvkey"]].append(g)

        # K-C's index: the active US securities by ticker, with their company's CIK (None when it is empty).
        by_tic: dict[str, list[tuple[dict, str | None]]] = defaultdict(list)
        conm = {c["gvkey"]: c["conm"] for c in company}
        if armed:
            co_cik = {c["gvkey"]: norm_cik(c["cik"]) for c in company}
            for g, ss in securities.items():
                for s in ss:
                    t = compustat_ticker(s.get("tic"))
                    if g in co_cik and t and s.get("secstat") == "A" and s.get("exchg") in US_EXCHG:
                        by_tic[t].append((s, co_cik[g]))
        # Compustat's ``ISIN`` item of the period in force, one value per security (#1561). Read in SQL and
        # aggregated there, like ``cusip_owners`` below: ``stg_wrds_idhist`` holds millions of rows and must not
        # pass through Python dicts (should-fix 5). A security with two open periods is left to the derivation
        # rather than served an arbitrary one of them.
        isin_now: dict[tuple[str, str], str] = {}
        for gk, ii, val in con.execute(
                "SELECT gvkey, iid, min(upper(itemvalue)) FROM stg_wrds_idhist WHERE upper(item) = 'ISIN' "
                f"AND itemvalue IS NOT NULL AND (effthru IS NULL OR effthru >= DATE '{OPEN_EFFTHRU}') "
                "GROUP BY gvkey, iid HAVING count(DISTINCT upper(itemvalue)) = 1").fetchall():
            isin_now[(gk, ii)] = val
        manual = gics_manual()
        sec_sic = sec_sic_by_cik(con)
        sec_country = sec_country_by_cik(con)
        former_shells = _live_former_shells()
        rows, linked = [], {}
        sec_names = {r["ticker"]: r.get("name") for r in sec}
        sec_ciks = {norm_cik(r["cik"]) for r in sec}
        for r in sec:
            sec_row, how, problem = link(r["ticker"], r["cik"], gvkeys_of_cik, securities, tickers_of_cik,
                                         sec_names, r.get("name") or "")
            if problem:
                found.append((problem, r["cik"], f"CIK {r['cik']}: {len(gvkeys_of_cik[r['cik']])} companies"))
            is_old = sec_row is None and renamed.get(r["ticker"], ("",))[0] == r["cik"]
            if is_old:
                _, gk, ii, new = renamed[r["ticker"]]
                found.append(("compustat_renamed", r["ticker"], f"Compustat gvkey {gk} iid {ii} trades as {new} "
                              f"now, which the SEC file lists under CIK {r['cik']} too: linked to {new}"))
            if sec_row is None and armed:
                sec_row, how, by_tic_issues = link_by_ticker(
                    r["ticker"], r["cik"], by_tic, sec_ciks, bool(gvkeys_of_cik.get(norm_cik(r["cik"]))),
                    r.get("name") or "", conm,
                    d[:2] if (d := daily.get(r["ticker"])) and d[2] in US_EXCHG else None)
                found += by_tic_issues
                if sec_row and not names_share_word(r["name"], conm.get(sec_row["gvkey"])):
                    found.append(("linked_by_ticker_name_differs", r["ticker"],
                                  f"SEC name {r['name']!r}, Compustat conm {conm.get(sec_row['gvkey'])!r}"))
            if sec_row is None and armed and daily and r["ticker"] not in daily and tier_rule.listed(r["exchange"]):
                # #2944: CSTE and LVWR fell over the counter as CSTEQ and LVWRQ (23 Dec 2026), which the SEC file does
                # not list, so neither the ticker nor the one-active-US-line rule finds them any more. Only an active
                # line that is over the counter now, and no line priced under the old ticker: the row becomes Tier C.
                fell = [s for g in gvkeys_of_cik.get(r["cik"], ()) for s in securities.get(g, ())
                        if (g, s["iid"], r["ticker"]) in former and s.get("secstat") == "A"
                        and s.get("exchg") in tier_rule.COMPUSTAT_OTC
                        and (now := compustat_ticker(s.get("tic"))) and now not in sec_tickers_of_cik[r["cik"]]]
                if len(fell) == 1:
                    sec_row, how = fell[0], "tic_former"
                    found.append(("fell_over_the_counter", r["ticker"],
                                  f"Compustat gvkey {sec_row['gvkey']} iid {sec_row['iid']} trades over the counter as "
                                  f"{sec_row['tic']} now, which the SEC file does not list: linked, Tier C"))
            cusip = (sec_row or {}).get("cusip")
            cusip = str(cusip).strip().upper() if cusip else None
            f = figi.get(cusip) if cusip else None
            f_ok = f if f and f.get("status") == PRESENT else None
            figi_src = FIGI_BY_CUSIP if f_ok else None
            if not f_ok:
                by_ticker = figi_by_ticker.get(r["ticker"])
                # The old ticker's answer is the renamed security's: OMEX and TGL stayed common stocks of the universe
                # beside AOMC and TSGB on it (#2747). An answer by CUSIP needs a linked row, so it is none of these.
                if by_ticker and by_ticker.get("status") == PRESENT and not (is_old and sec_row is None):
                    f_ok, figi_src = by_ticker, FIGI_BY_TICKER
            # The current GICS row is read before the type, because the shell SIC rule uses its sector as the
            # de-SPAC guard (``tier.shell_sector``).
            current = [g for g in hgic.get((sec_row or {}).get("gvkey"), []) if g.get("indthru") is None]
            g = current[-1] if current else None
            sic = sic_of_gvkey.get((sec_row or {}).get("gvkey"))
            code = tier_rule.sic_code(sic)
            closed = shell_closed(con, r["cik"]) if code in SHELL_SICS else False
            if closed is None:                       # not known today: what the live file says, for type and sector alike
                closed = code == 9995 and norm_cik(r["cik"]) in former_shells
            typ, typ_src = tier_rule.security_type(r["ticker"], r["name"], f_ok, (sec_row or {}).get("tpci"),
                                                    exchange=r["exchange"], sic=sic,
                                                    gsector=(g or {}).get("gsector"),
                                                    shell_closed=closed)
            # The SEC's SIC goes to the sector only; ``security_type`` above and ``sic`` below keep Compustat's.
            its_sec_sic = None if typ in ISSUER_IS_NOT_THE_PRODUCT else sec_sic.get(norm_cik(r["cik"]))
            sector, industry, gics_src, gsector, ggroup = bridge_sector(r["ticker"], g, sic, manual, its_sec_sic,
                                                                         shell_closed=closed)
            # The country of the business, Compustat's first (``bridge_country``); the SEC address is the fallback.
            country, country_src = bridge_country(loc_of_gvkey.get((sec_row or {}).get("gvkey")),
                                                  sec_country.get(norm_cik(r["cik"])))
            from_co = gics_src == CO_HGIC.name     # a manual row's codes must not sit beside Compustat's finer ones
            isin = isin_now.get(((sec_row or {}).get("gvkey"), (sec_row or {}).get("iid")))
            isin_src = SEC_IDHIST.name if isin else None
            if isin is None and (isin := isin_mod.from_cusip(cusip)):
                isin_src = ISIN_DERIVED
            exchg = (sec_row or {}).get("exchg")
            gone = armed and compustat_inactive(sec_row, r["source_as_of"])
            the_tier = tier_rule.tier(r["exchange"], typ, exchg, compustat_inactive=gone)
            if gone and tier_rule.tier(r["exchange"], typ, exchg) == "A":
                found.append(("tier_a_compustat_inactive", r["ticker"],
                              f"gvkey {sec_row['gvkey']} iid {sec_row['iid']}: secstat {sec_row.get('secstat')}, "
                              f"deleted {sec_row.get('dldtei')}"))
            row = {
                "ticker": r["ticker"], "cik": r["cik"], "name": r["name"], "exchange": r["exchange"],
                "tier": the_tier, "tier_rule": tier_rule.VERSION,
                "security_type": typ, "type_source": typ_src,
                "gvkey": (sec_row or {}).get("gvkey"), "iid": (sec_row or {}).get("iid"), "link_source": how,
                "cusip": cusip, "cusip_source": SEC_IDHIST.name if cusip else None,
                "isin": isin, "isin_source": isin_src if isin else None,
                "figi": (f_ok or {}).get("figi"), "composite_figi": (f_ok or {}).get("composite_figi"),
                "share_class_figi": (f_ok or {}).get("share_class_figi"), "exch_code": (f_ok or {}).get("exch_code"),
                "figi_ticker": (f_ok or {}).get("ticker"),
                "security_description": (f_ok or {}).get("security_description"),
                "figi_source": figi_src,
                "gsector": gsector, "ggroup": ggroup, "gind": (g or {}).get("gind") if from_co else None,
                "gsubind": (g or {}).get("gsubind") if from_co else None,
                "gics_from": (g or {}).get("indfrom") if from_co else None,
                "gics_source": gics_src, "sector": sector, "industry": industry,
                "sic": _sic_text(sic),
                "country": country, "country_source": country_src,
                "source": SEC, "source_as_of": r["source_as_of"], "fetched_at": r["fetched_at"], "run_id": r["run_id"],
            }
            rows.append(row)
            if sec_row:
                linked[(sec_row["gvkey"], sec_row["iid"])] = r["ticker"]
            if not (is_old and sec_row is None):        # ``compustat_renamed`` says why it has no link and no FIGI
                found += self._row_issues(row, f, wrds_on, figi_on, figi_by_ticker.get(r["ticker"]))
        by_cusip: dict[str, list[str]] = defaultdict(list)
        for row in rows:
            if row["cusip"]:
                by_cusip[row["cusip"]].append(row["ticker"])
        for cusip, tickers in sorted(by_cusip.items()):
            if len(tickers) > 1:
                found.append(("cusip_shared", cusip, "linked to " + ", ".join(sorted(tickers))))
        counts = {"security": _create(con, "security", rows)}

        history = sec_history(_rows(con, "SELECT ticker, cik, name, exchange, source_as_of FROM stg_sec_all"))
        _create(con, "security_history", history)
        # Compustat's history of the linked companies, filtered and written in SQL: comp.sec_idhist holds millions
        # of rows and this runs on every spine build (should-fix 5). Exclusive ends: Compustat's inclusive end + 1.
        base.rows_table(con, "_linked", [("gvkey", "TEXT"), ("iid", "TEXT"), ("ticker", "TEXT")],
                        [{"gvkey": g, "iid": i, "ticker": t} for (g, i), t in linked.items()])
        base.rows_table(con, "_gvkey_cik", [("gvkey", "TEXT"), ("cik", "TEXT")],
                        [{"gvkey": g, "cik": c} for g, c in cik_of_gvkey.items()])
        con.execute(f"""INSERT INTO security_history
            SELECT l.ticker, c.cik, h.gvkey, h.iid, lower(h.item), h.itemvalue, h.efffrom, {_OPEN_END},
                   '{SEC_IDHIST.name}'
            FROM stg_wrds_idhist h
            JOIN (SELECT DISTINCT gvkey FROM _linked) g ON g.gvkey = h.gvkey
            LEFT JOIN _linked l ON l.gvkey = h.gvkey AND l.iid = h.iid
            LEFT JOIN _gvkey_cik c ON c.gvkey = h.gvkey
            ORDER BY h.gvkey, h.iid, h.item, h.efffrom""")
        counts["security_history"] = stage.count(con, "security_history")

        _create(con, "gics_history", [])
        con.execute(f"""INSERT INTO gics_history
            SELECT h.gvkey, c.cik, h.gsector, h.ggroup, h.gind, h.gsubind, h.indfrom, h.indthru + 1,
                   '{CO_HGIC.name}', h.source_as_of
            FROM stg_wrds_hgic h
            JOIN (SELECT DISTINCT gvkey FROM _linked) g ON g.gvkey = h.gvkey
            LEFT JOIN _gvkey_cik c ON c.gvkey = h.gvkey
            ORDER BY h.gvkey, h.indfrom""")
        counts["gics_history"] = stage.count(con, "gics_history")
        for tmp in ("_linked", "_gvkey_cik"):
            con.execute(f"DROP TABLE {tmp}")

        members, member_issues = self._membership(con, rows, linked)
        found += member_issues
        counts["index_membership"] = _create(con, "index_membership", members)
        counts[etf.TABLE] = _create(con, etf.TABLE, etf.rows(ctx, con, found))  # reads ``security``: after it
        # A fund from the fund file is linked to no SEC equity row, so its Compustat history (ticker renames: PHB ->
        # IFLN) came in only through ``_linked``. Its own gvkey/iid brings it in under its current ticker (avo, 24 Nov
        # 2026, the ticker rename research); a gvkey already copied above is not copied twice.
        con.execute(f"""INSERT INTO security_history
            SELECT e.ticker, e.cik, h.gvkey, h.iid, lower(h.item), h.itemvalue, h.efffrom, {_OPEN_END},
                   '{SEC_IDHIST.name}'
            FROM stg_wrds_idhist h
            JOIN {etf.TABLE} e ON e.gvkey = h.gvkey AND e.iid = h.iid
            WHERE h.gvkey NOT IN (SELECT gvkey FROM security_history
                                  WHERE source = '{SEC_IDHIST.name}' AND gvkey IS NOT NULL)
            ORDER BY h.gvkey, h.iid, h.item, h.efffrom""")
        # Every other Compustat security's CUSIP and ticker periods, with no spine ticker (#1562, avo 4 Dec 2026
        # "Birleşsin"): a 13F filing names a CUSIP whose owner in its quarter is no listed name today (Equity
        # Residential's 29476L107), and ownership names it from these dated periods. After the two inserts above
        # and gvkey by gvkey, so a fund's history still comes in under its ticker (PHB -> IFLN); cusip and tic only,
        # so no reader of another field (cik, isin) sees rows it did not see before.
        con.execute(f"""INSERT INTO security_history
            SELECT NULL, c.cik, h.gvkey, h.iid, lower(h.item), h.itemvalue, h.efffrom, {_OPEN_END},
                   '{SEC_IDHIST.name}'
            FROM stg_wrds_idhist h
            LEFT JOIN (SELECT gvkey, any_value(CAST(TRY_CAST(cik AS BIGINT) AS TEXT)) AS cik FROM stg_wrds_company
                       GROUP BY gvkey) c
                   ON c.gvkey = h.gvkey
            WHERE lower(h.item) IN ('cusip', 'tic')
              AND h.gvkey NOT IN (SELECT gvkey FROM security_history
                                  WHERE source = '{SEC_IDHIST.name}' AND gvkey IS NOT NULL)
            ORDER BY h.gvkey, h.iid, h.item, h.efffrom""")
        counts["security_history"] = stage.count(con, "security_history")
        mine, changes, mine_issues = my_universe.rows(ctx, con)                # reads both of them: after both
        found += mine_issues
        counts[my_universe.TABLE] = _create(con, my_universe.TABLE, mine)
        counts[my_universe.CHANGES] = _create(con, my_universe.CHANGES, changes)
        ctx.notes.append(f"{sum(1 for r in mine if r['kind'] == my_universe.STOCK)} stocks and "
                         f"{sum(1 for r in mine if r['kind'] == my_universe.ETF)} ETFs and "
                         f"{sum(1 for r in mine if r['kind'] == my_universe.TRUST)} trusts in {my_universe.TABLE}")
        classes, class_changes, class_issues = etf_class.rows(ctx, con)       # reads all three: after them
        found += class_issues
        counts[etf_class.TABLE] = _create(con, etf_class.TABLE, classes)
        counts[etf_class.CHANGES] = _create(con, etf_class.CHANGES, class_changes)
        counts[etf_class.THEME] = _create(con, etf_class.THEME, etf_class.themes(ctx, con, classes))
        # Last, so ``my_universe`` and ``etf_class`` read the rows exactly as before; only the id changes.
        ctx.notes.append(f"fund link: {link_funds(con)} etp rows took their etf row's Compustat series")
        views.create(con)
        ctx.pending[NAME] = found
        return counts

    @staticmethod
    def _row_issues(row: dict, figi_row: dict | None, wrds_on: bool, figi_on: bool,
                    ticker_row: dict | None = None) -> list[tuple[str, str, str]]:
        if row["tier"] != "A":
            return []
        t, out = row["ticker"], []
        if wrds_on and row["gvkey"] is None:
            out.append(("tier_a_no_wrds_link", t, f"CIK {row['cik']} finds no Compustat security"))
        if wrds_on and row["gvkey"] is not None and not row["cusip"]:
            out.append(("tier_a_no_cusip", t, f"gvkey {row['gvkey']} iid {row['iid']} has no CUSIP"))
        if wrds_on and row["gvkey"] is not None and not row["gsubind"] and row["gics_source"] != MANUAL_SOURCE:
            out.append(("tier_a_no_gics", t, f"gvkey {row['gvkey']} has no current GICS"))
        # One issue per name, so ``issues_open`` does not count a name twice (review should-fix 5): a row with
        # a CUSIP is the CUSIP kind's, and its message names both lanes; a row without one is the ticker kind's.
        if figi_on and not row["figi"]:
            by_cusip = (figi_row or {}).get("status") or "not asked yet"
            by_ticker = (ticker_row or {}).get("status") or "not asked yet"
            if row["cusip"]:
                out.append(("tier_a_no_figi", t, f"CUSIP {row['cusip']}: {by_cusip}; TICKER {t}: {by_ticker}"))
            else:
                out.append(("tier_a_no_figi_by_ticker", t, f"TICKER {t}: {by_ticker}"))
        # Review should-fix 4: the CUSIP (and the ISIN derived from it) came from Compustat while the FIGI came
        # from a ``TICKER`` job, because OpenFIGI did not answer for that CUSIP. A reorganised issuer is exactly
        # that case, so the row is named on the board rather than trusted silently.
        if row["cusip"] and row["figi_source"] == FIGI_BY_TICKER:
            out.append(("figi_by_ticker_with_cusip", t,
                        f"CUSIP {row['cusip']} from Compustat, FIGI {row['figi']} from the ticker {t}"))
        if row["figi_ticker"] and row["figi_ticker"] != t:
            asked = f"CUSIP {row['cusip']}" if row["cusip"] else f"the ticker {t}"
            out.append(("figi_ticker_differs", t, f"OpenFIGI says {row['figi_ticker']} for {asked}"))
        return out

    @staticmethod
    def _membership(con, rows: list[dict], linked: dict) -> tuple[list[dict], list[tuple]]:
        found: list[tuple[str, str, str]] = []
        tier = {r["ticker"]: r["tier"] for r in rows}
        link_of = {t: gi for gi, t in linked.items()}
        # Every CUSIP Compustat knows, current or past, with the securities it named (delta S2).
        cusip_owners: dict[str, set[tuple[str, str]]] = defaultdict(set)
        for g, i, c in con.execute(
                "SELECT gvkey, iid, upper(cusip) FROM stg_wrds_security WHERE cusip IS NOT NULL UNION "
                "SELECT gvkey, iid, upper(itemvalue) FROM stg_wrds_idhist WHERE upper(item) = 'CUSIP' "
                "AND itemvalue IS NOT NULL").fetchall():
            cusip_owners[c].add((g, i))
        files = _rows(con, "SELECT * FROM stg_fund_files")
        latest = max((f["as_of"] for f in files), default=None)
        for f in files:
            if f["as_of"] == latest and not f["counted"]:
                found.append(("fund_file_short", f"{f['index_slug']}:{f['provider']}-{f['fund']}",
                              f"{f['lines']} stock lines on {f['as_of']}, under the floor: not counted"))
        # Each fund day's SEC snapshot; each distinct (snapshot, ticker, CUSIP) is matched once, in Python, against
        # that snapshot's tickers; the vote runs in SQL (VOTE_SQL).
        con.execute("CREATE OR REPLACE TEMP TABLE _fund_snap AS SELECT d.as_of, coalesce("
                    "(SELECT max(source_as_of) FROM stg_sec_all WHERE source_as_of <= d.as_of), "
                    "(SELECT min(source_as_of) FROM stg_sec_all)) AS snap "
                    "FROM (SELECT DISTINCT as_of FROM stg_fund_lines) d")
        on_snap: dict[date, set[str]] = defaultdict(set)
        # Each ticker's (snapshot, CIK) rows, oldest first: who held it as of a snapshot (delta-3 SF-A).
        held_by: dict[str, list[tuple[date, str]]] = defaultdict(list)
        cik_on: dict[date, dict[str, str]] = defaultdict(dict)
        for t, d, cik in con.execute("SELECT ticker, source_as_of, cik FROM stg_sec_all "
                                     "ORDER BY source_as_of").fetchall():
            on_snap[d].add(t)
            held_by[t].append((d, str(cik)))
            cik_on[d][t] = str(cik)
        squashed = {d: squash(ts) for d, ts in on_snap.items()}
        # ``link_of`` is today's link, from the newest SEC rows. A ticker whose new owner is linked would otherwise
        # judge the old member's own lines by that link, and the 4a guard would refuse them all: the old member
        # loses its past, against fix 4b (#236). So the link holds for a snapshot only while the CIK that held the
        # ticker then is the one today's row carries; a ticker that changed hands has no link as of that day.
        cik_now = {r["ticker"]: str(r["cik"]) for r in rows}
        link_on: dict[date, dict[str, tuple[str, str]]] = {
            d: {t: gi for t, gi in link_of.items() if t in ts and cik_on[d].get(t) == cik_now.get(t)}
            for d, ts in on_snap.items()}
        by_cusip_all = {r["cusip"]: r["ticker"] for r in rows if r["cusip"]}
        # Each snapshot's CUSIP map, built once (not once per distinct line).
        by_cusip = {d: {c: t for c, t in by_cusip_all.items() if t in ts} for d, ts in on_snap.items()}
        snaps = sorted(on_snap)
        held_on = {t: [d for d, _ in rs] for t, rs in held_by.items()}

        def same_holder(ticker: str, snap: date, ahead_snap: date) -> bool:
            """Whether the ticker's row in ``ahead_snap`` is a ticker the SEC file had not held by ``snap``, or is held
            by the same CIK as its last row on or before ``snap`` (a name the file dropped and took back)."""
            rows_ = held_by[ticker]
            i = bisect_right(held_on[ticker], snap)
            if i == 0:
                return True
            prior = rows_[i - 1][1]
            return any(d == ahead_snap and cik == prior for d, cik in rows_[i:])
        mapping = []
        for snap, tk, cu in con.execute(
                "SELECT DISTINCT s.snap, coalesce(l.ticker, ''), coalesce(l.cusip, '') FROM stg_fund_lines l "
                "JOIN _fund_snap s USING (as_of) WHERE (l.ticker IS NOT NULL OR l.cusip IS NOT NULL) "
                "AND s.snap IS NOT NULL").fetchall():
            line = {"ticker": tk or None, "cusip": cu or None}
            hit = match_holding(line, by_cusip[snap], cusip_owners, link_on[snap], on_snap[snap], squashed[snap])
            msnap = snap
            # The SEC file is weekly, so a name the files already write under its new ticker (a new joiner, a rename)
            # is looked for in the snapshots up to LOOKAHEAD after the day's, oldest first (delta S1). Only a ticker
            # the SEC file had not held by the day's snapshot, or one it held under the same CIK (it dropped the name
            # for a while, delta-3 SF-A): a later row of a ticker under another CIK is its next owner (delta-2 SF1).
            if hit is None:
                for d in snaps[snaps.index(snap) + 1:]:
                    if d > snap + LOOKAHEAD:
                        break
                    ahead = match_holding(line, by_cusip[d], cusip_owners, link_on[d], on_snap[d], squashed[d])
                    if ahead and same_holder(ahead, snap, d):
                        hit, msnap = ahead, d
                        break
            mapping.append({"snap": snap, "tk": tk, "cu": cu, "sec_ticker": hit, "msnap": msnap if hit else None})
        base.rows_table(con, "_fund_map", [("snap", "DATE"), ("tk", "TEXT"), ("cu", "TEXT"), ("sec_ticker", "TEXT"),
                                           ("msnap", "DATE")], mapping)
        con.execute(VOTE_SQL)
        if latest is not None:
            for ln in _rows(con, "SELECT DISTINCT l.index_slug, l.provider, l.fund, l.ticker, l.ticker_raw, l.cusip, "
                                 "l.name "
                                 "FROM stg_fund_lines l JOIN _fund_snap s ON s.as_of = l.as_of "
                                 "JOIN _fund_map m ON m.snap = s.snap AND m.tk = coalesce(l.ticker, '') "
                                 "AND m.cu = coalesce(l.cusip, '') JOIN stg_fund_files f ON f.as_of = l.as_of "
                                 "AND f.index_slug = l.index_slug AND f.provider = l.provider AND f.fund = l.fund "
                                 "AND f.counted JOIN _fund_days d ON d.as_of = l.as_of AND d.index_slug = "
                                 f"l.index_slug WHERE m.sec_ticker IS NULL AND l.as_of = DATE '{latest}' "
                                 f"AND l.index_slug IN ({', '.join(repr(i) for i in CHECKED)})"):
                raw = str(ln.get("ticker_raw") or "").strip().upper()
                if CASH.match(raw) or (not ln.get("cusip") and FUTURE.match(raw)):
                    continue
                found.append(("member_not_in_sec", f"{ln['index_slug']}:{ln.get('ticker') or ln.get('cusip')}",
                              f"{ln['provider']} {ln['fund']} holds {ln.get('name') or '?'}"))
            for d in _rows(con, f"SELECT index_slug, ticker, held, files, member FROM _fund_dense "
                                f"WHERE as_of = DATE '{latest}'"):
                key = f"{d['index_slug']}:{d['ticker']}"
                if d["member"] and d["index_slug"] in CHECKED and tier.get(d["ticker"]) != "A":
                    found.append(("member_not_tier_a", key, f"tier {tier.get(d['ticker'])}"))
                if 0 < d["held"] < d["files"]:
                    found.append(("membership_files_disagree", key, f"held by {d['held']} of {d['files']} files"))
        out = [{**m, "source": FUNDS}
               for m in _rows(con, "SELECT * FROM _fund_periods ORDER BY index_slug, ticker, valid_from")]
        con.execute("DROP TABLE _fund_map")              # base.rows_table makes a real table: not for the file
        # A Compustat constituent's ticker comes only from the link, so it is a current SEC row: its CIK is that row's.
        cik_now = {r["ticker"]: r["cik"] for r in rows}
        slug_of = {v: k for k, v in INDEX_GVKEYX.items()}
        wrds = _rows(con, "SELECT * FROM stg_wrds_idx ORDER BY gvkeyx, gvkey, iid, valid_from")
        for w in wrds:
            # Only a security the link step tied to an SEC ticker gets one. Compustat's current tic of an unlinked
            # security is not used: a delisted member's tic may belong to another company today (should-fix 3).
            ticker = linked.get((w["gvkey"], w["iid"]))
            out.append({"index_slug": slug_of.get(w["gvkeyx"], w["gvkeyx"]), "ticker": ticker, "cik": cik_now.get(ticker),
                        "gvkey": w["gvkey"], "iid": w["iid"], "valid_from": w["valid_from"],
                        "valid_to": _next_day(w["thru"]), "source": IDXCST_HIS.name,
                        "source_as_of": w["source_as_of"]})
        found += _wrds_differs(out, wrds)
        if wrds:
            # One wrong index key among right ones answers no rows for it: say so once, not per member.
            seen = {w["gvkeyx"] for w in wrds}
            found += [("index_key_empty", slug, f"comp.idxcst_his answered no rows for gvkeyx {key}")
                      for slug, key in sorted(INDEX_GVKEYX.items()) if key not in seen]
        return out, found

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["ticker", "cik", "name", "exchange", "tier", "security_type", "gvkey", "iid", "cusip", "figi",
                "gsubind"]
        added, removed = stage.compare_live(con, f"SELECT {', '.join(cols)} FROM security", "security", cols)
        tier_a = stage.count(con, "security", "tier = 'A'")
        with_cusip = stage.count(con, "security", "tier = 'A' AND cusip IS NOT NULL")
        as_of = con.execute("SELECT max(source_as_of) FROM security").fetchone()[0]
        n_issues = len(ctx.pending.get(NAME, []))
        ctx.notes.append(f"{tier_a} Tier A, {with_cusip} with a CUSIP; {n_issues} build issues found")
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (as_of or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": stage.count(con, "security"), "added": added, "removed": removed,
                "coverage": round(with_cusip / tier_a, 4) if tier_a else None}

    def after_swap(self, ctx: base.RunContext) -> None:
        found = ctx.pending.get(NAME)
        if found is None:
            return
        ops.sync_issues(NAME, ISSUE_KINDS, found, run_id=ctx.run_id)


def _wrds_differs(members: list[dict], wrds_rows: list[dict]) -> list[tuple[str, str, str]]:
    """Fund-file members against Compustat's on the Compustat snapshot day, for the indexes both cover."""
    if not wrds_rows:
        return []
    day = max(w["source_as_of"] for w in wrds_rows)

    def on(source: str) -> dict[str, set[str]]:
        out: dict[str, set[str]] = defaultdict(set)
        for m in members:
            if m["source"] == source and m["ticker"] and m["valid_from"] <= day and \
                    (m["valid_to"] is None or m["valid_to"] > day):
                out[m["index_slug"]].add(m["ticker"])
        return out

    fund_days = {m["valid_from"] for m in members if m["source"] == FUNDS}
    if not fund_days or min(fund_days) > day:
        return []                                       # the fund files start after the snapshot: nothing to compare
    funds, wrds = on(FUNDS), on(IDXCST_HIS.name)
    out = []
    for idx in sorted(INDEX_GVKEYX):
        if idx not in funds:
            continue
        for t in sorted(funds[idx] - wrds.get(idx, set())):
            out.append(("membership_wrds_differs", f"{idx}:{t}", f"in the fund files, not in Compustat on {day}"))
        for t in sorted(wrds.get(idx, set()) - funds[idx]):
            out.append(("membership_wrds_differs", f"{idx}:{t}", f"in Compustat on {day}, not in the fund files"))
    return out


DATASET = SpineSecurity()
