"""The Database tab's ticker lookup: what the served files hold for one name, and since when.

avo, 11 Nov 2026: "Eskiden bir tane sorgulayici vardi orada. Ticker'in ismini giriyordun ... o ticker sana hangi
verileri oldugunu, ne zamandan kaldigini vesaire soyluyordu."

The old drill (``inventory.ticker_detail``) read ``.store/raw.duckdb``, the old store, and only ever showed the
newest date. This one reads **only** the six served DuckDB files through :mod:`revenuechaser.rcdata.serving`, and
every row carries both ends of the range: since when, and up to when.

Nothing here is hand-maintained per table. Each live file is asked for its own tables and columns
(``duckdb_columns()``), so a table a later build adds shows up by itself. A table is counted for the name when it
carries one of the key columns below; a table that carries none (a reference list, a calendar) is left out rather
than guessed at.
"""
from __future__ import annotations

import logging

from ..core.identity.sources import norm_ticker
from ..rcdata import read, serving

logger = logging.getLogger(__name__)

#: Never data about a name: the build's own bookkeeping.
META_TABLES = frozenset(serving.META_TABLES) | {serving.VERSION_TABLE, serving.WINDOW_TABLE}

#: How a row is tied to the name, best first. ``security_id`` and ``cik`` are matched against the stores' answer
#: for the ticker, so a table that never carries a symbol still reports. The id comes before the symbol: a
#: ``corporate_action`` row has its id always and its symbol almost never (3,154 of 349,095 rows, #3052).
KEY_COLUMNS = ("security_id", "ticker", "symbol", "cik")
#: The delisted file has ids of its own (``permno:``), so there the ticker is the only tie, and a ticker is reused:
#: :func:`_delisted_note` says when its rows are not today's company.
DELISTED = "delisted"

#: The column whose range is the "since when", best first. Every other column of a date type comes after these, in the
#: table's own order, so a table a later build adds has a range without a line here (#3052).
DATE_COLUMNS = ("session_date", "settlement_date", "period_end", "period", "report_date", "event_date", "ex_date",
                "transaction_date", "filed", "filing_date", "posted", "snapshot_date", "as_of", "valid_from", "date",
                "day", "published_at")
#: Asked last: an option's expiry is a day of the contract, not of our data.
LAST_DATE_COLUMNS = ("expiry",)
#: Kept as epoch seconds, so its type does not say that it is a day.
EPOCH_COLUMNS = frozenset({"published_at"})
#: Never the range: the day of the file a row came from, not a day the row is about.
NOT_A_RANGE = frozenset({"source_as_of"})

#: What each served file is called on the page, in the build order the Data flow draws.
FILE_TITLES = {"spine": "Identity and the universe", "prices": "Prices and shares",
               "fundamentals": "Statements, filings and earnings", "ownership": "Who owns it, who is short",
               "options": "Options", "market": "Market-wide series"}


def _columns(con, table: str) -> dict[str, str]:
    """``{column: type}`` of ``table``, in its own order."""
    return dict(con.execute("SELECT column_name, data_type FROM duckdb_columns() WHERE table_name = ? "
                            "ORDER BY column_index", [table]).fetchall())


def _date_columns(columns: dict[str, str]) -> list[str]:
    """The columns that can carry the table's range, best first."""
    typed = [c for c, kind in columns.items() if kind == "DATE" or kind.startswith("TIMESTAMP")]
    wanted = dict.fromkeys((*DATE_COLUMNS, *(c for c in typed if c not in LAST_DATE_COLUMNS), *LAST_DATE_COLUMNS))
    days = {*typed, *EPOCH_COLUMNS} - NOT_A_RANGE          # ``estimate_latest.period`` is the text ``0q``, not a day
    return [c for c in wanted if c in columns and c in days]


def _tables(con) -> list[str]:
    rows = con.execute("SELECT table_name FROM duckdb_tables() ORDER BY table_name").fetchall()
    return [r[0] for r in rows if r[0] not in META_TABLES]


def _ends(column: str) -> str:
    """The first and the last day of ``column``, as text."""
    day = f'make_timestamp(CAST("{column}" * 1000000 AS BIGINT))' if column in EPOCH_COLUMNS else f'"{column}"'
    return f"CAST(min({day}) AS VARCHAR), CAST(max({day}) AS VARCHAR)"


def _match(columns: dict[str, str], ids: dict[str, str | None]) -> tuple[str, str, list[str]] | None:
    """``(key, where, values)``: how the table's rows are tied to the name, by the best key that has a value here.

    A row that has no id is still matched by its symbol, so a table whose ids are not complete loses nothing.
    """
    key = next((c for c in KEY_COLUMNS if c in columns and ids.get(c)), None)
    if key is None:
        return None
    where, values = f'"{key}" = ?', [ids[key]]
    if key == "security_id" and "symbol" in columns:
        where, values = f'({where} OR ("{key}" IS NULL AND "symbol" = ?))', [*values, ids["symbol"]]
    return key, where, values


def _one(con, table: str, match: tuple[str, str, list[str]], date_columns: list[str]) -> dict:
    """One table's answer for the name: how many rows, and the first and last day they cover, read from the first
    date column that is filled on any of them."""
    key, where, values = match
    ends = "".join(f", {_ends(c)}" for c in date_columns)
    rows, *found = con.execute(f'SELECT count(*){ends} FROM "{table}" WHERE {where}', values).fetchone()
    ranges = zip(date_columns, found[::2], found[1::2])
    column, first, last = next((r for r in ranges if r[1] is not None), (None, None, None))
    return {"table": table, "rows": int(rows or 0), "matched_on": key, "date_column": column,
            "first": first and first[:10], "last": last and last[:10]}


def _bare(value) -> str:
    return str(value or "").strip().lstrip("0")


def _delisted_note(con, ticker: str, row: dict) -> str | None:
    """Whose rows the delisted file holds under ``ticker``, when that is not (or may not be) today's company.

    META's 2,747 delisted bars belong to a company that stopped trading in 2002 (#3052). A security is the same
    company when its gvkey or its CIK is the spine's, another one when one of them can be compared and none matches,
    and unknown otherwise. No spine row: there is no company of today to mix it up with.
    """
    if not row:
        return None
    held = con.execute("SELECT s.gvkey, s.cik, max(y.valid_to) FROM delisted_security_symbol y "
                       "LEFT JOIN delisted_security s USING (security_id) WHERE y.symbol = ? GROUP BY ALL",
                       [ticker]).fetchall()
    same, other, unknown = 0, [], []
    for gvkey, cik, until in held:
        pairs = [(_bare(a), _bare(b)) for a, b in ((gvkey, row.get("gvkey")), (cik, row.get("cik")))]
        pairs = [p for p in pairs if all(p)]
        if any(a == b for a, b in pairs):
            same += 1
        else:
            (other if pairs else unknown).append(until)
    part = "in part " if same else ""
    said = [f"{part}{what} that used this ticker until {max(days).year}"
            for what, days in (("another company", other), ("maybe another company", unknown)) if days]
    return "; ".join(said) or None


def _scan(kind: str, ids: dict[str, str | None], row: dict) -> tuple[list[dict], str | None, bool]:
    """Every table of one served file that can speak about the name, its note, and whether the read **failed**.

    A file that is not built yet is not a failure: it is a line on its own group and nothing more, or an unknown
    name would read as "could not tell" on a tree where half the files have never been built.
    """
    try:
        con = serving.open_read(kind)
    except serving.ServingFileMissing:
        return [], f"no {kind}.duckdb yet", False
    except Exception as exc:  # noqa: BLE001 - one unreadable file must not take the lookup down
        logger.warning("ticker lookup could not open %s: %s", kind, exc)
        return [], f"{type(exc).__name__}: {exc}"[:200], True
    out: list[dict] = []
    error, hard = None, False
    try:
        con.execute("SET python_enable_replacements = false")
        for table in _tables(con):
            columns = _columns(con, table)
            match = _match(columns, ids)
            if match is None:
                continue
            key = match[0]
            try:
                found = _one(con, table, match, _date_columns(columns))
                if kind == DELISTED and key == "symbol" and found["rows"]:
                    found["note"] = _delisted_note(con, ids["symbol"], row)
                out.append(found)
            except Exception as exc:  # noqa: BLE001 - a table that cannot be read is said, by name
                logger.warning("ticker lookup could not read %s.%s: %s", kind, table, exc)
                out.append({"table": table, "rows": None, "matched_on": key, "date_column": None,
                            "first": None, "last": None, "error": f"{type(exc).__name__}: {exc}"[:200]})
    except Exception as exc:  # noqa: BLE001
        logger.warning("ticker lookup failed inside %s: %s", kind, exc)
        error, hard = f"{type(exc).__name__}: {exc}"[:200], True
    finally:
        con.close()
    return out, error, hard


def _identity(ticker: str) -> tuple[dict, str | None]:
    try:
        rows = read.identity([ticker])
    except Exception as exc:  # noqa: BLE001 - no spine is "nothing known", not a 500
        logger.warning("ticker lookup could not read the spine: %s", exc)
        return {}, f"{type(exc).__name__}: {exc}"[:200]
    return (rows[0] if rows else {}), None


def _security_id(ticker: str) -> str | None:
    try:
        return read.security_ids([ticker]).get(ticker)
    except Exception as exc:  # noqa: BLE001
        logger.warning("ticker lookup could not resolve the security id: %s", exc)
        return None


def lookup(ticker: str) -> dict | None:
    """What the served files hold for ``ticker``, by file, each table with its row count and date range.

    ``None`` when no served file holds a row for the name and the spine does not know it, so the route answers 404.
    A file that is missing or unreadable is a named line in ``errors``; it never raises and never reads the old store.
    """
    t = norm_ticker(ticker)                 # the served files write BRK.B as BRK-B
    if not t:
        return None
    row, spine_error = _identity(t)
    cik = str(row.get("cik")) if row.get("cik") else None
    security_id = _security_id(t)

    ids = {"ticker": t, "symbol": t, "security_id": security_id, "cik": cik}
    files, errors = [], ([spine_error] if spine_error else [])
    for kind in serving.KINDS:
        tables, error, hard = _scan(kind, {**ids, "security_id": None} if kind == DELISTED else ids, row)
        if hard:
            errors.append(f"{kind}: {error}")
        held = [x for x in tables if x.get("rows") or x.get("error")]
        files.append({"kind": kind, "name": f"{kind}.duckdb", "title": FILE_TITLES.get(kind, kind),
                      "tables": sorted(held, key=lambda x: x["table"]),
                      "looked_at": len(tables), "error": error})
    if not row and not any(f["tables"] for f in files) and not errors:
        return None
    return {"ticker": t, "name": row.get("name") or t, "security_id": security_id, "cik": cik,
            "figi": row.get("figi"), "cusip": row.get("cusip"), "isin": row.get("isin"),
            "sector": row.get("sector"), "industry": row.get("industry"), "sic": row.get("sic"),
            "files": files, "errors": errors}
