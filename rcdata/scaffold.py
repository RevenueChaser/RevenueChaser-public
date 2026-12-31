"""Create a serving file with its tables and no rows, for a kind that has never been built.

Four of the seven serving files have never been built on the server. To a board, and to the Settings / Data screen,
"never created" and "created and empty" look identical: both answer no rows. They are not the same thing — one
means the build has never run, the other that it ran and found nothing — and only the first also makes every reader
of that kind raise on open. An empty file with its tables closes that gap: the screen can say which of the two it
is, and a reader gets no rows instead of a missing file.

The tables come from the build modules' own schemas, never from a list of their own here, so a table added to a
build appears in the empty file without a second edit. Creating a file is a write to the live store, so
``create_empty`` refuses a kind that already has one: it only ever fills a gap.
"""
from __future__ import annotations

from pathlib import Path

from . import serving


class AlreadyBuilt(FileExistsError):
    """This kind already has a live serving file; it is never replaced from here."""


def _options_schemas() -> dict[str, list[tuple[str, str]]]:
    from .build.options import tables
    return {name: list(t.schema) for name, t in tables.TABLES.items()}


def _ownership_schemas() -> dict[str, list[tuple[str, str]]]:
    """The ownership kind's tables: the 13F serve module's four, plus the ones each provider module serves.

    Each provider module names its served columns (``SERVED``: the raw schema with ``ticker`` and ``source`` added),
    and only those modules know them, so they are read from there rather than restated. A module that serves more
    than one table (``uw_frozen``: UW's frozen institution map and its successions, F31) names them in ``SCHEMAS``.
    """
    from .build.ownership import finra, form4, ftd, gleif, house, ibkr, lobbying, nport, senate, regsho, sched13dg, sec13f, sec13f_listing, serve
    from .build.ownership import short_volume, ti_ownership, uw_frozen
    out = {t: list(s) for t, s in serve.SCHEMAS.items()}
    for mod in (finra, ibkr, regsho, ftd, form4, sched13dg, sec13f, sec13f_listing, uw_frozen, nport, house, senate,
                lobbying, gleif, short_volume,
                ti_ownership):
        for table, columns in (getattr(mod, "SCHEMAS", None) or {mod.TABLE: mod.SERVED}).items():
            out[table] = list(columns)
    return out


def _schema_of_kind() -> dict[str, dict[str, list[tuple[str, str]]]]:
    """``{kind: {table: [(column, type), ...]}}``, each kind's from the module that builds it."""
    from .build.fundamentals import tables as fundamentals_tables
    from .build.market_series import SCHEMA as MARKET_SERIES_SCHEMA, TABLE as MARKET_SERIES_TABLE
    from .build.delisted import serving as delisted_serving
    from .build.prices import serving as prices_serving
    from .build.spine import etf_holdings as spine_etf_holdings, security as spine_security
    from .build.spine import sec_tickers_mf as spine_fund
    from .build.uw_greek_expiry_strike import SCHEMA as SPX_GREEK_SCHEMA, TABLE as SPX_GREEK_TABLE
    from .build.uw_spot_expiry_strike import SCHEMA as SPX_SCHEMA, TABLE as SPX_TABLE
    from .build import econ_calendar_sources, fda_calendar_sources, finnhub_ipo_calendar, finnhub_news
    from .build import kalshi_macro_odds, tickerinside_ai_debt
    from .build.sec_forms import forms as sec_forms_forms
    from .build.sec_reads import reads as sec_reads_reads

    return {
        "market": {MARKET_SERIES_TABLE: list(MARKET_SERIES_SCHEMA), SPX_TABLE: list(SPX_SCHEMA),
                   SPX_GREEK_TABLE: list(SPX_GREEK_SCHEMA),
                   econ_calendar_sources.TABLE: list(econ_calendar_sources.SCHEMA),
                   fda_calendar_sources.TABLE: list(fda_calendar_sources.SCHEMA),
                   tickerinside_ai_debt.TABLE: list(tickerinside_ai_debt.SCHEMA),
                   finnhub_ipo_calendar.TABLE: list(finnhub_ipo_calendar.SCHEMA),
                   finnhub_news.MARKET_TABLE: list(finnhub_news.MARKET_SCHEMA),
                   finnhub_news.COMPANY_TABLE: list(finnhub_news.COMPANY_SCHEMA),
                   kalshi_macro_odds.TABLE: list(kalshi_macro_odds.SCHEMA)},
        # ``spine/security`` builds five of the seven (``etf`` among them); ``sec/company_tickers_mf`` serves ``fund`` and
        # ``funds/etf_holdings`` serves ``etf_holdings`` themselves.
        "spine": {**{t: list(s) for t, s in spine_security.SCHEMAS.items()},
                  spine_fund.TABLE: list(spine_fund.FUND),
                  spine_etf_holdings.TABLE: list(spine_etf_holdings.SERVED)},
        "prices": {t: list(s) for t, s in prices_serving.SCHEMAS.items()},
        "delisted": {t: list(s) for t, s in delisted_serving.SCHEMAS.items()},
        "fundamentals": {t: list(s) for t, s in fundamentals_tables.SCHEMAS.items()},
        "ownership": _ownership_schemas(),
        "options": _options_schemas(),
        "sec_forms": {t: list(sc) for t, sc in sec_forms_forms.SCHEMAS.items()},
        "sec_reads": {t: list(sc) for t, sc in sec_reads_reads.SCHEMAS.items()},
    }


#: Resolved once at import, so a test can read it without building anything.
SCHEMA_OF_KIND = _schema_of_kind()


def create_empty(kind: str) -> Path:
    """Build ``kind``'s serving file with every table of its schema and no rows; the live path it was swapped to.

    :class:`AlreadyBuilt` when the kind already has a live file, so this never replaces data.
    """
    serving._kind(kind)
    if serving.live_path(kind).exists():
        raise AlreadyBuilt(f"{kind} already has a serving file at {serving.live_path(kind)}")
    schemas = SCHEMA_OF_KIND[kind]
    with serving.build(kind) as b:
        for table, columns in schemas.items():
            cols = ", ".join(f"{c} {t}" for c, t in columns)
            b.con.execute(f"CREATE TABLE {table} ({cols})")
        return b.swap({table: 0 for table in schemas})


def create_missing() -> dict[str, Path]:
    """Create an empty serving file for every kind that has none; ``{kind: path}`` of what was created."""
    made: dict[str, Path] = {}
    for kind in serving.KINDS:
        if not serving.live_path(kind).exists():
            made[kind] = create_empty(kind)
    return made
