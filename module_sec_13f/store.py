"""The 13F board's own file, ``boards/sec_13f.duckdb`` (#732; owner, 12 Nov 2026: "13F panosu sonuclarini kendi pano
duckdb sine yazmali, taki update etmesi gerekene kadar da oradan okumalali").

The one module that writes the file. Three tables (``core/rawstore.py`` MANIFEST, ``"db": "sec_13f"``):

- ``sec13f_board_cells``: per ticker and report period, the builder's metrics as filed (``core.ownership``'s
  ``sec13f_totals`` cell: shares, value, holders, flows, ...), ``complete`` and ``closed``.
- ``sec13f_board_breaks``: per ticker and settled period, each filer that started or stopped reporting it.
- ``sec13f_board_meta``: ``source``, the stamp of the ``ownership.duckdb`` build and the New York day the rows were
  taken from; ``page``, the stamp the page on disk was drawn from (#2787).

**When it updates.** The board reads this file while its stamp matches the live ownership build and today's New
York date (a quarter's ``complete`` turns on a date, so a new day is a new stamp). Otherwise ``sync`` (the Refresh
and the Fetch, through ``app.runners.run_sec_13f_latest``) reads the builder again and writes the file. A reader
that finds the file stale and cannot write (the chart route) reads the builder and merges it the same way, without
writing.

**A closed quarter does not change.** Once the file holds a period as ``closed`` (the SEC data set that covers its
filing deadline is published, ``rcdata`` ``sec13f_data_sets``), its cells and breaks are kept as stored and the
builder's rows for them are not taken, whatever a later build says (owner: "tam sayılsın ve üzerinde daha değişiklik
almayacak şekilde kapansın"). The rule is per cell (avo, 13 Dec 2026, #2152 "A"): a ``(ticker, period)`` the closed
quarter does not hold (a fund the spine named after the quarter closed) is taken from the builder once, with its
breaks, from ``engine.START_QUARTER`` on (the range the board shows), and is then kept like the rest. The
``reportable`` marks (#2664) are the exception: they say why a change is no trade and restate no number, so they are the
builder's in every quarter, and a mark it no longer makes leaves.

Once, the closed quarters are taken again (#2860; avo, 24 Dec 2026): they were stored before the build's fix to doubled
funds, and part of the older ones with dollars far too high; and once more for share counts filed far too high (#2850;
avo, 26 Dec 2026: BRK-A, BAC-PL), and for amendments that repeated the first report (#2957: JPMorgan counted twice) and
reports with no holding shown (#2958: Norges Bank read as a sale of everything) and a replaced share line (#2997: TEVA),
and for dollars and shares filed in the wrong unit or column (#2959, #3128: FLQM), and for corrected reports that were
taken for repeats (#3327: IFP Advisors 2023 Q2), and for shares filed under the CUSIP of another line of their issuer
(#2959: BAC-PL 2025 Q3) and the repeats that were left (#3327: GFS Advisors 2026 Q1).
``RETAKE`` names the last such time; a file that has not done it does it in its next ``sync``, and its quarters are closed again after it.

**A company that changed its ticker stands once** (#2998): the build gives the new ticker the whole history, and the
closed quarters keep the old ticker's cells. ``sync`` finds those copies (``renamed_cells``) and writes their names
beside the stamp; every reader leaves them out. The stored cells stay, and so does a delisted name with no successor.

**A quarter that only the file has shows no dollars unless a close confirms them** (#3149): no repair of the build reaches
it, and where there is a close, one in three stood over 1.5 times too high (UTZ 48 times). ``sync`` writes the others
beside the stamp (``carried_cells``) and every reader gives them without ``value``; shares, holders and the stored row stay.

The counts are kept as filed. The board puts them on today's share basis when it renders, with the split factors
of the prices store (``enrich.load_inputs``), because a split after a quarter changes that basis but not what was
filed.
"""
from __future__ import annotations

import json
import logging
import time

import duckdb

from revenuechaser.core import calendar, ownership, prices, rawstore
from revenuechaser.module_sec_13f.engine import START_QUARTER

logger = logging.getLogger(__name__)

DB = "sec_13f"
CELLS = "sec13f_board_cells"
BREAKS = "sec13f_board_breaks"
META = "sec13f_board_meta"
SOURCE_KEY = "source"
PAGE_KEY = "page"
RENAMED_KEY = "renamed"                  # {old ticker: [quarters its successor holds too]} (#2998)
CARRIED_KEY = "carried"                  # {ticker: [quarters only the file has, dollars not confirmed]} (#3149)
CONFIRMED = 1.5                          # such dollars stand when they are within this many times shares x close
RENAME_HOLDERS = 5                       # a pair is one company when a quarter this widely held is equal under both
RETAKE_KEY, RETAKE = "retake", "#2959"
# (ticker, closed quarter, dollars): a build that still has more there was made without the fix, so the retake waits for
# the next one. Franklin's Bank of America common shares go out of BAC-PL: $2.75bn before the fix, about $2.3bn with it.
RETAKE_WAITS = ("BAC-PL", "2025-09-30", 2.5e9)
DRIFT = 0.10                             # a closed cell this far from the builder's is counted in the log

METRICS = ownership.SEC13F_METRICS
REPORTABLE = "reportable"                # rcdata's kind of a whole-ticker break (#2664)
BREAK_FIELDS = ("kind", "shares", "cik", "filer_name")


def _iso(v) -> str | None:
    return v.isoformat() if hasattr(v, "isoformat") else v


def _query(sql: str, params: list | None = None, *, strict: bool = False, table: str = "") -> list[dict]:
    """A read of the board file; a file or a table that is not there yet is no rows, never an error.

    The page reads stay lenient: any error reads as no rows. ``strict`` is the write path's (``sync``, #2180): only a
    file or a ``table`` not there yet is no rows, and any other error raises. Read leniently, a locked or broken file
    looked empty, so the write that followed kept no closed quarter and rewrote them all."""
    if not strict:
        try:
            return rawstore.query(sql, params, db=DB)
        except Exception as exc:                      # noqa: BLE001 - a missing table is an empty board file
            logger.debug("13F board file read: %s", exc)
            return []
    if not rawstore.board_db_path(DB).exists():
        return []
    try:
        # Not read-only: that branch of ``rawstore.query`` answers [] for every catalog error, not only a missing table.
        return rawstore.query(sql, params, read_only=False, db=DB)
    except duckdb.CatalogException as exc:
        if "does not exist" in str(exc) and table in str(exc):
            return []
        raise


# ── the stamp ────────────────────────────────────────────────────────────────

def source_stamp() -> str | None:
    """The live ownership build (its file's size and modification time) and today's New York date; None when there
    is no ownership store to read."""
    from revenuechaser.rcdata import serving
    path = serving.live_path("ownership")
    try:
        st = path.stat()
    except OSError:
        return None
    return f"{st.st_size}:{st.st_mtime_ns}:{calendar.today_ny().isoformat()}"


def stored_stamp(*, strict: bool = False, key: str = SOURCE_KEY) -> str | None:
    rows = _query(f"SELECT value FROM {META} WHERE key = ?", [key], strict=strict, table=META)
    return json.loads(rows[0]["value"]) if rows and rows[0]["value"] is not None else None


def is_stale() -> bool:
    """A live ownership build or a new New York day the page was not drawn from: it is out of date (#732). The page's
    own stamp, not the file's: a draw that breaks off after ``sync`` leaves the file new and the page old (#2787). False
    when there is no ownership store, so a page is not re-rendered for nothing."""
    stamp = source_stamp()
    return stamp is not None and stamp != stored_stamp(key=PAGE_KEY)


def mark_drawn(stamp: str) -> None:
    """The page on disk is drawn from ``stamp``; called once it is written."""
    rawstore.atomic(lambda tx: tx.write_rows(META, [{"key": PAGE_KEY, "value": json.dumps(stamp),
                                                     "updated_at": time.time()}]), db=DB)


def is_current() -> bool:
    """The file holds the rows of the live build of today: the board reads it and asks the builder nothing."""
    stamp = source_stamp()
    return stamp is not None and stamp == stored_stamp()


# ── what the file holds ──────────────────────────────────────────────────────

def stored_totals(tickers=None, *, strict: bool = False) -> dict[str, dict]:
    """``{ticker: {period: cell}}`` from the file, in ``core.ownership.sec13f_totals``' shape; only ``tickers`` when
    given (the chart route reads one ticker, not the whole file: #732)."""
    out: dict[str, dict] = {}
    sql, params = f"SELECT * FROM {CELLS}", []
    if tickers is not None:
        params = sorted({str(t).strip().upper() for t in tickers if t})
        if not params:
            return {}
        sql += f" WHERE ticker IN ({', '.join('?' * len(params))})"
    for r in _query(sql + " ORDER BY ticker, period", params, strict=strict, table=CELLS):
        cell = {m: r.get(m) for m in METRICS}
        cell["complete"] = bool(r["complete"])
        if r.get("closed") is not None:
            cell["closed"] = bool(r["closed"])
        out.setdefault(r["ticker"], {})[_iso(r["period"])] = cell
    return out


def newest_period() -> str | None:
    """The newest report period the file holds, or None: the board's date on the Settings page."""
    rows = _query(f"SELECT max(period) AS v FROM {CELLS}")
    return _iso(rows[0]["v"]) if rows else None


def stored_breaks(tickers=None, *, strict: bool = False) -> dict[str, list[dict]]:
    """``{ticker: [break]}`` from the file, in ``core.ownership.sec13f_filer_breaks``' shape."""
    sql, params = f"SELECT * FROM {BREAKS}", []
    wanted = sorted({str(t).strip().upper() for t in tickers if t}) if tickers is not None else None
    if wanted is not None:
        if not wanted:
            return {}
        sql += f" WHERE ticker IN ({', '.join('?' * len(wanted))})"
        params = wanted
    out: dict[str, list[dict]] = {}
    for r in _query(sql + " ORDER BY ticker, period, kind, shares DESC, cik", params, strict=strict, table=BREAKS):
        out.setdefault(r["ticker"], []).append({"period": _iso(r["period"]), **{k: r.get(k) for k in BREAK_FIELDS}})
    return out


def closed_periods(totals: dict) -> set[str]:
    """The periods a totals mapping holds as closed."""
    return {p for periods in totals.values() for p, cell in periods.items() if cell.get("closed") is True}


# ── a company under its old ticker (#2998) ───────────────────────────────────

def _one_listing(a: dict, b: dict | None) -> bool:
    """Whether two cells of one quarter, under two tickers known to be one company, are the same holding: nearly as many
    filers and shares, or just as many filers. The build has corrected its own cell since and not the old ticker's (#2860):
    ARKB's shares of 30 Sep 2026 are twice TBIT's, and dollars are up to 126 times too high, so those are not compared."""
    def near(m: str, by: float, least: float = 0) -> bool:
        x, y = a.get(m), b.get(m)
        return x == y or (x is not None and y is not None and abs(x - y) <= max(least, by * max(x, y)))
    if b is None:
        return False
    return near("holders", 0.1, 2) and near("shares", 0.25) or RENAME_HOLDERS <= (b.get("holders") or 0) == a.get("holders")


def renamed_cells(stored: dict, source: dict) -> dict[str, list[str]]:
    """``{old ticker: [period]}``: the file's closed cells the build no longer has, whose quarter stands under another
    ticker of the build. The proof that two tickers are one company is a quarter that at least ``RENAME_HOLDERS`` filers
    held and that is equal in shares, dollars and filers: two companies with one small holder each can agree by chance.
    Of such a pair every quarter that both have goes (``_one_listing``), so the old ticker keeps no part of the history; a
    quarter the successor lacks, or has with other figures, stays, for it may be the only copy. A ticker whose history
    ends later than the other's is the successor itself: for some renames the build keeps the history under the earlier ticker
    (SGMOQ and SGMO), and the two are left as they are."""
    def same(cell: dict | None) -> tuple | None:
        found = tuple((cell or {}).get(m) for m in ("shares", "value", "holders"))
        return found if all(found) else None

    live: dict[tuple, set[str]] = {}
    for t, periods in source.items():
        for p, cell in periods.items():
            # The build's cell and the file's own: a later build restates the first and not the second.
            for c in (cell, stored.get(t, {}).get(p)):
                if (k := same(c)) is not None:
                    live.setdefault((p, k), set()).add(t)
    kept = {t: {p: c for p, c in periods.items() if c.get("closed") is True and p not in source.get(t, {})}
            for t, periods in stored.items()}
    pairs = {(old, new) for old, periods in kept.items() for p, c in periods.items()
             if (c.get("holders") or 0) >= RENAME_HOLDERS for new in live.get((p, same(c)), ())}
    last = {t: max({*stored.get(t, {}), *source.get(t, {})}) for t in {t for pair in pairs for t in pair}}
    out: dict[str, set[str]] = {}
    for old, new in pairs:
        if last[old] > last[new]:
            continue
        out.setdefault(old, set()).update(
            p for p, c in kept[old].items()
            if any(_one_listing(c, twin) for twin in (source[new].get(p), stored.get(new, {}).get(p))))
    return {t: sorted(periods) for t, periods in sorted(out.items())}


def carried_cells(stored: dict, source: dict, before: dict | None = None) -> dict[str, list[str]] | None:
    """``{ticker: [period]}``: the closed cells the board shows that only the file has and whose dollars no quarter-end close
    confirms (#3149), shares and close both on today's share basis. One of ``before`` (the last answer) that the build has
    again stays while its stored dollars are far from the build's, for the file keeps the stored ones. None when the
    prices cannot be read: that says nothing about the dollars."""
    before = before or {}
    alone = {t: gone for t, periods in stored.items()
             if (gone := sorted(p for p, c in periods.items() if c.get("closed") is True and p >= START_QUARTER
                                and (p not in source.get(t, {}) or p in before.get(t, ()))))}
    if not alone:
        return {}
    closes = prices.quarter_end_closes(alone, {p for periods in alone.values() for p in periods})
    factors = ownership.split_factors_13f(alone)
    if not closes or not factors:
        logger.warning("13F board file: no closes or split factors, so the dollars only the file has are not judged")
        return None

    def confirmed(t: str, p: str) -> bool:
        value, shares = stored[t][p].get("value"), stored[t][p].get("shares")
        worth = source.get(t, {}).get(p, {}).get("value") or (
            (shares or 0) / factors.get(t, {}).get(p, 1.0) * closes.get(t, {}).get(p, 0.0))
        return bool(value) and worth / CONFIRMED <= value <= worth * CONFIRMED

    out = {t: [p for p in periods if not confirmed(t, p)] for t, periods in alone.items()}
    return {t: periods for t, periods in sorted(out.items()) if periods}


def _shown_totals(totals: dict, renamed: dict, carried: dict) -> dict:
    out = {t: {p: {**c, "value": None} if p in carried.get(t, ()) else c
               for p, c in periods.items() if p not in renamed.get(t, ())} for t, periods in totals.items()}
    return {t: periods for t, periods in out.items() if periods}


def _shown_breaks(breaks: dict, renamed: dict) -> dict:
    out = {t: [b for b in rows if b["period"] not in renamed.get(t, ())] for t, rows in breaks.items()}
    return {t: rows for t, rows in out.items() if rows}


# ── the merge ────────────────────────────────────────────────────────────────

def merge(stored: dict, source: dict, stored_brk: dict, source_brk: dict) -> tuple[dict, dict]:
    """``(totals, breaks)``: the builder's rows, except that every period the file holds as closed keeps the file's
    rows. There it takes a builder cell only for a ``(ticker, period)`` the file holds no cell for, from
    ``START_QUARTER`` on (#2152), and a builder break only with such a cell (plan S1: a break with no cell of its
    own is not taken); a stored break wins over the builder's of the same key. A ``reportable`` mark (#2664) is the
    builder's in every quarter beside a cell; the stored one stays only where the builder has no cell to judge.

    shortcut: a quarter that closed with the mark holds no flow counts, and they stay unknown when the mark leaves (its
    change comes back, from the shares); upgrade when a rule change unmarks such a quarter."""
    frozen = closed_periods(stored)

    def takes(t: str, p: str) -> bool:
        return p not in frozen or (p not in stored.get(t, {}) and p >= START_QUARTER)

    totals: dict[str, dict] = {}
    added: set[tuple[str, str]] = set()                # builder cells taken into a closed quarter
    for t, periods in source.items():
        for p, cell in periods.items():
            if takes(t, p):
                totals.setdefault(t, {})[p] = cell
                if p in frozen:
                    added.add((t, p))
    for t, periods in stored.items():
        for p, cell in periods.items():
            if p in frozen:
                totals.setdefault(t, {})[p] = cell
    breaks: dict[str, list[dict]] = {}
    for t, rows in stored_brk.items():
        kept = [b for b in rows if b["period"] in frozen
                and (b["kind"] != REPORTABLE or b["period"] not in source.get(t, {}))]
        if kept:
            breaks.setdefault(t, []).extend(kept)
    for t, rows in source_brk.items():
        have = {(b["period"], b["kind"], b.get("cik")) for b in breaks.get(t, [])}
        kept = [b for b in rows if (b["period"] not in frozen or (t, b["period"]) in added
                                      or (b["kind"] == REPORTABLE and b["period"] in totals.get(t, {})))
                and (b["period"], b["kind"], b.get("cik")) not in have]
        if kept:
            breaks.setdefault(t, []).extend(kept)
    for rows in breaks.values():
        rows.sort(key=lambda b: (b["period"], b["kind"], -(b.get("shares") or 0), b.get("cik") or ""))
    return totals, breaks


def _builder_breaks(source: dict, stored: dict) -> dict[str, list[dict]]:
    """The builder's breaks that ``merge`` can take beside the cells of ``source``: all of an open quarter; of a closed
    one those of a ticker with a cell the file lacks, and every ``reportable`` mark. The rest is 2.7 million rows the
    file holds already (#2782). Strict: a failed read raises."""
    periods = {p for cells in source.values() for p in cells}
    frozen = periods & closed_periods(stored)
    new = {t for t, cells in source.items()
           if any(p in frozen and p >= START_QUARTER and p not in stored.get(t, {}) for p in cells)}
    out: dict[str, list[dict]] = {}
    for tickers, quarters, kind in ((source, periods - frozen, None), (new, frozen, None),
                                    (source.keys() - new, frozen, REPORTABLE)):
        for t, rows in ownership.sec13f_filer_breaks(tickers, strict=True, periods=quarters, kind=kind).items():
            out.setdefault(t, []).extend(rows)
    return out


def read_totals() -> dict:
    """The totals the board shows: the file when it is current, else the builder's merged over the file's closed
    quarters (nothing written). ``engine.load_totals`` is this. Which companies were renamed is what the last ``sync``
    found, as in ``read_ticker`` and ``read_breaks``: a list worked out here alone made the total and the chart differ
    until the next Fetch (#3198)."""
    totals = stored_totals()
    if not is_current():
        totals = merge(totals, ownership.sec13f_totals(), {}, {})[0]
    return _shown_totals(totals, stored_stamp(key=RENAMED_KEY) or {}, stored_stamp(key=CARRIED_KEY) or {})


def read_ticker(ticker: str) -> dict:
    """One ticker's ``{period: cell}`` by the rule of ``read_totals``, reading only that ticker's rows. Whether it was
    renamed, and which dollars are left out, is what the last ``sync`` found."""
    totals = stored_totals([ticker])
    if not is_current():
        totals = merge(totals, ownership.sec13f_totals([ticker]), {}, {})[0]
    return _shown_totals(totals, stored_stamp(key=RENAMED_KEY) or {}, stored_stamp(key=CARRIED_KEY) or {}).get(ticker, {})


def read_breaks(tickers) -> dict[str, list[dict]]:
    """The breaks of ``tickers`` the board shows, by the same rule as ``read_ticker``."""
    renamed = stored_stamp(key=RENAMED_KEY) or {}
    if is_current():
        return _shown_breaks(stored_breaks(tickers), renamed)
    stored = stored_totals()
    # The builder's cells of ``tickers`` too: a closed quarter takes a builder break only with its cell (``merge``).
    return _shown_breaks(merge(stored, ownership.sec13f_totals(tickers), stored_breaks(tickers),
                               ownership.sec13f_filer_breaks(tickers))[1], renamed)


def sync() -> tuple[dict, dict, bool]:
    """``(totals, breaks, written)``: bring the file up to the live build when it is not current, then return what
    it holds. Nothing is written when the file is current or there is no ownership store; a closed quarter in the
    file is not rewritten, it only takes the cells it does not hold (``merge``, #2152), but for the one ``_retake``.

    Every read here is strict (#2180): a read that fails raises before anything is deleted, and the caller
    (``app.runners.run_sec_13f_latest``) says so on the board, which renders from the builder."""
    stamp = source_stamp()
    # False: this build cannot be retaken from, so the closed quarters stay and the next build is asked again.
    retaken = stamp is None or stored_stamp(strict=True, key=RETAKE_KEY) == RETAKE or _retake()
    renamed = stored_stamp(strict=True, key=RENAMED_KEY)       # None: a file from before #2998, which looks once
    carried = stored_stamp(strict=True, key=CARRIED_KEY)       # the same for #3149
    if stamp is not None and stamp == stored_stamp(strict=True) and None not in (renamed, carried):
        return (_shown_totals(stored_totals(strict=True), renamed, carried),
                _shown_breaks(stored_breaks(strict=True), renamed), False)
    # ``sec13f_totals`` has no catch of its own: a failed read raises, and a missing file is no rows (nothing written).
    src_totals, stored = ownership.sec13f_totals(), stored_totals(strict=True)
    keep = closed_periods(stored)
    _log_drift(stored, src_totals, keep)
    totals, breaks = merge(stored, src_totals, stored_breaks(strict=True), _builder_breaks(src_totals, stored))
    written = stamp is not None and bool(src_totals)        # no build to take: the file stays as it is
    renamed = renamed_cells(stored, src_totals) if src_totals else renamed or {}
    found = carried_cells(stored, src_totals, carried) if src_totals else None
    carried = carried if found is None else found          # still None: not written, so the next sync looks again
    if written:
        write(totals, breaks, stamp, keep=keep, retaken=retaken, renamed=renamed, carried=carried)
    totals, breaks = _shown_totals(totals, renamed, carried or {}), _shown_breaks(breaks, renamed)
    # In the file's order, so the draw of the sync and the next one, which reads the file, are the same.
    return dict(sorted(totals.items())), breaks, written


def _retake() -> bool:
    """Take the file's closed quarters again from the build, once (``RETAKE``). One quarter at a time, each whole in its
    own transaction, so neither the 2.7 million breaks nor their rewrite are in memory together. ``RETAKE`` is written
    last: after a break-off every quarter is wholly old or wholly new, and the next ``sync`` starts over. A cell the build
    no longer has stays with its breaks, and so does a quarter before ``START_QUARTER``. False when there is no build, or none with
    the fix (``RETAKE_WAITS``)."""
    closed = {_iso(r["period"]) for r in _query(f"SELECT DISTINCT period FROM {CELLS} WHERE closed", strict=True,
                                                table=CELLS)}
    by_period: dict[str, dict[str, dict]] = {}
    for t, periods in ownership.sec13f_totals().items():
        for p, cell in periods.items():
            if p >= START_QUARTER:
                by_period.setdefault(p, {})[t] = cell
    ticker, quarter, dollars = RETAKE_WAITS
    if (by_period.get(quarter, {}).get(ticker, {}).get("value") or 0) > dollars:
        logger.warning("13F board file: the closed quarters wait for a build with %s's fix (%s)", ticker, RETAKE)
        return False
    if not closed:                                          # a new file: ``write`` sets the mark
        return True
    if not by_period:
        return False
    now = time.time()

    def _quarter(tx, p: str, breaks: list[dict]) -> None:
        for table in (CELLS, BREAKS):
            tx.ensure_table(table)
        tx.write_rows(CELLS, [{"ticker": t, "period": p, **{m: c.get(m) for m in METRICS},
                               "complete": bool(c.get("complete")), "closed": True, "stored_at": now}
                              for t, c in by_period[p].items()])
        taken = f"period = ? AND ticker IN (SELECT ticker FROM {CELLS} WHERE period = ? AND stored_at = ?)"
        gone = tx.execute(f"DELETE FROM {BREAKS} WHERE {taken}", [p, p, now]).fetchone()[0]
        # A build without its breaks table reads as no rows, and the stored ones would be lost for good.
        if gone and not breaks:
            raise RuntimeError(f"13F board file: the ownership build has no breaks for {p}; the quarter stays as it is")
        tx.insert_new(BREAKS, breaks)
        # DuckDB before 1.2 drops a key deleted and inserted again in one transaction, and says nothing.
        held = tx.execute(f"SELECT count(*) FROM {BREAKS} WHERE {taken}", [p, p, now]).fetchone()[0]
        want = len({(b["ticker"], b["kind"], b["cik"]) for b in breaks})       # the build's table has no key
        if held != want:
            raise RuntimeError(f"13F board file: {held} of {want} breaks of {p} written; the quarter stays as it is")

    todo = sorted(closed & by_period.keys())
    for p in todo:
        read = ownership.sec13f_filer_breaks(by_period[p], strict=True, periods=[p])
        breaks = [{"ticker": t, "period": p, **{k: b.get(k) for k in BREAK_FIELDS}, "stored_at": now}
                  for t, rows in read.items() for b in rows]
        rawstore.atomic(lambda tx, p=p, breaks=breaks: _quarter(tx, p, breaks), db=DB)
    rawstore.atomic(lambda tx: tx.write_rows(META, [{"key": RETAKE_KEY, "value": json.dumps(RETAKE),
                                                     "updated_at": now}]), db=DB)
    logger.info("13F board file: %d closed quarter(s) taken again (%s)", len(todo), RETAKE)
    return True


def _log_drift(stored: dict, source: dict, closed: set[str]) -> None:
    """Say in the log how many closed cells the builder now puts elsewhere, or a fix of the build is never seen here."""
    def off(a, b) -> bool:
        return a is not None and b is not None and abs(a - b) > DRIFT * max(abs(a), abs(b))
    far = [f"{t} {p}" for t, periods in stored.items() for p, c in periods.items()
           if p in closed and p >= START_QUARTER and p in source.get(t, {})
           and any(off(c.get(m), source[t][p].get(m)) for m in ("shares", "value"))]
    if far:
        logger.warning("13F board file: %d closed cell(s) are over %.0f %% from the ownership build, e.g. %s",
                       len(far), DRIFT * 100, ", ".join(far[:5]))


def write(totals: dict, breaks: dict, stamp: str, keep: set[str] = frozenset(),
          retaken: bool = True, renamed: dict | None = None, carried: dict | None = None) -> None:
    """Replace the file's rows of every period not in ``keep`` with ``totals`` and ``breaks``, and set the stamp, in
    one transaction. In a period in ``keep`` (a closed quarter) no stored row changes: a cell is inserted only where its
    key is not stored yet (#2152), and a break only with it, so a second sync that read the file before this one wrote
    cannot restate it. The ``reportable`` marks are replaced in every period. Only rows to write are prepared: a closed
    quarter's others are in the file (#2782). ``retaken`` False leaves the ``RETAKE`` mark as it is; ``renamed`` and ``carried``
    are written beside the stamp (``renamed_cells``, ``carried_cells``); a ``carried`` of None leaves the stored one."""
    now = time.time()

    def cell_rows(wanted) -> list[dict]:
        return [{"ticker": t, "period": p, **{m: cell.get(m) for m in METRICS},
                 "complete": bool(cell.get("complete")), "closed": cell.get("closed"), "stored_at": now}
                for t, periods in totals.items() for p, cell in periods.items() if wanted(t, p)]

    def break_rows(wanted) -> list[dict]:
        return [{"ticker": t, "period": b["period"], **{k: b.get(k) for k in BREAK_FIELDS}, "stored_at": now}
                for t, rows in breaks.items() for b in rows if wanted(t, b)]

    kept = sorted(keep)
    marks = ", ".join("?" * len(kept))
    not_kept = f" WHERE period NOT IN ({marks})" if kept else ""

    def _write(tx):
        tx.ensure_table(CELLS)
        tx.ensure_table(BREAKS)
        # #2180: a closed quarter the file holds and ``keep`` lacks (a read that came back short, or an overlapping
        # sync's older read) would be deleted below. Nothing is written then.
        closed = {_iso(r[0]) for r in tx.execute(f"SELECT DISTINCT period FROM {CELLS} WHERE closed").fetchall()}
        if closed - set(kept):
            raise RuntimeError(f"13F board file: closed period(s) {sorted(closed - set(kept))} not kept; nothing "
                               "written")
        tx.execute(f"DELETE FROM {CELLS}{not_kept}", kept)
        tx.execute(f"DELETE FROM {BREAKS}{not_kept}", kept)
        tx.execute(f"DELETE FROM {BREAKS} WHERE kind = ?", [REPORTABLE])
        # What is left are the closed quarters' cells. One that another sync inserted since the read is among them, and
        # its breaks are that sync's (plan S1); a ``reportable`` mark is about the held cell.
        held = {(t, _iso(p)) for t, p in tx.execute(f"SELECT ticker, period FROM {CELLS}").fetchall()}
        cells = cell_rows(lambda t, p: (t, p) not in held)
        brk = break_rows(lambda t, b: b["kind"] == REPORTABLE or (t, b["period"]) not in held)
        tx.write_rows(CELLS, cells)
        tx.insert_new(BREAKS, brk)
        tx.write_rows(META, [{"key": k, "value": json.dumps(v), "updated_at": now}
                             for k, v in ((SOURCE_KEY, stamp), (RETAKE_KEY, RETAKE), (RENAMED_KEY, renamed or {}),
                                          (CARRIED_KEY, carried))
                             if v is not None and (retaken or k != RETAKE_KEY)])
        return len(cells), len(brk)

    logger.info("13F board file: %d cells and %d breaks written, %d closed period(s) kept",
                *rawstore.atomic(_write, db=DB), len(kept))
