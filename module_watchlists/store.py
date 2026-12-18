"""The watch lists' own file, ``boards/watchlists.duckdb`` (#786; avo, 12 Nov 2026: "listeleri tutmak icin bir
database ihtiyacin var, duckdb onerim").

The one module that writes the file. Four tables (``core/rawstore.py`` MANIFEST, ``"db": "watchlists"``):

- ``wl_list``: one row per list — its name, avo's free-text description, where it sits in the list of lists, and
  ``feeds``, which job group it serves (``option`` and ``stock`` since plan v5 step 7g; empty for avo's own).
- ``wl_section``: the ordered headings inside a list (avo's own, e.g. "AI ÇIPLERI — GPU VE ACCELERATOR").
  A list with no headings has one section whose name is empty, so a reader never special-cases "no sections".
- ``wl_item``: one row per symbol on a list, in its section, at its position, with avo's spelling kept
  exactly (``module_watchlists/symbols.py``).
- ``wl_change``: one row per user action (an add, a remove, a move, a note, a section or list edit), written in the
  same transaction as the change itself, so a list that loses a name can say when and by whom. A section action
  puts the section id in ``symbol``, a list action ``*``; ``note`` holds what was there before (a name, a place, an
  order) as JSON. Making a list writes no row: ``wl_list`` already keeps ``created_at`` and ``created_by``.

The names are ``wl_*`` and not ``watchlist*`` because the old store already owns ``watchlist`` and
``watchlist_changes`` (the pre-PR-4 tables, unwritten until their retirement).

**This file is not a board result.** Nothing recomputes it: it is what avo typed, and losing it loses the lists.
So no function here writes a table whole, every write is one list, one section or one symbol, and the file goes
into the ``boards`` step of the weekly backup with the board files (``rcdata/backup.py``).

**Order is data.** A list's sections and a section's symbols come back in avo's order, not alphabetically, because
the order is how he reads them. ``position`` is dense within its parent and is rewritten on a move.

Ids are slugs made from the name (``derive_id``), so an exported list keeps a stable id across a re-import; a
clash gets a numeric suffix.
"""
from __future__ import annotations

import json
import threading
import logging
import re
import time
import unicodedata

from revenuechaser.core import rawstore

from . import symbols as symbols_mod

logger = logging.getLogger(__name__)

DB = "watchlists"
LISTS = "wl_list"
SECTIONS = "wl_section"
ITEMS = "wl_item"
CHANGES = "wl_change"

#: The section every list has when avo gave no headings: one row, empty name, so a reader always walks sections.
DEFAULT_SECTION = "_"

MAX_NAME = 200
MAX_DESCRIPTION = 4000


class WatchlistError(Exception):
    """A watch-list write that cannot be made: an unknown list, a bad name, a section of another list."""


# ── reads ────────────────────────────────────────────────────────────────────

def _query(sql: str, params: list | None = None) -> list[dict]:
    """A read of the file. A file or a table that is not there yet is no rows (``rawstore.query``): the first start
    of a dashboard on a machine with no lists renders an empty page. Any other error (a held file, bad SQL) is
    raised, never read as "no lists": until Dec 2026 a held file drew an empty board that the render memo kept."""
    return rawstore.query(sql, params, db=DB)


def lists() -> list[dict]:
    """Every list, in avo's order, each with its symbol count."""
    return _query(
        "SELECT l.list_id, l.name, l.description, l.position, l.feeds, l.created_at, l.updated_at, "
        "       count(i.symbol) AS symbol_count "
        f"FROM {LISTS} l LEFT JOIN {ITEMS} i ON i.list_id = l.list_id "
        "GROUP BY l.list_id, l.name, l.description, l.position, l.feeds, l.created_at, l.updated_at "
        "ORDER BY l.position, l.name")


def get_list(list_id: str) -> dict | None:
    rows = _query(f"SELECT * FROM {LISTS} WHERE list_id = ?", [list_id])
    return rows[0] if rows else None


def sections(list_id: str) -> list[dict]:
    return _query(f"SELECT section_id, name, position FROM {SECTIONS} WHERE list_id = ? ORDER BY position, name",
                  [list_id])


def items(list_id: str, section_id: str | None = None) -> list[dict]:
    """The symbols of a list, in avo's order; of one section when ``section_id`` is given."""
    # ``position`` counts inside a section, so the list's own order is the section's place first: ordering by
    # ``position`` alone put the second symbol of every section before the third of the first one.
    sql = (f"SELECT i.symbol, i.section_id, i.position, i.exchange, i.ticker, i.coverage, i.note, "
           f"i.added_at, i.added_by FROM {ITEMS} i "
           f"LEFT JOIN {SECTIONS} s ON s.list_id = i.list_id AND s.section_id = i.section_id "
           f"WHERE i.list_id = ?")
    params: list = [list_id]
    if section_id is not None:
        sql += " AND i.section_id = ?"
        params.append(section_id)
    return _query(sql + " ORDER BY s.position, i.position, i.symbol", params)


def read_list(list_id: str) -> dict | None:
    """One list whole: its row, its sections in order, and each section's symbols in order. This is what the
    board renders and what the export writes."""
    row = get_list(list_id)
    if row is None:
        return None
    by_section: dict[str, list[dict]] = {}
    for item in items(list_id):
        by_section.setdefault(item["section_id"], []).append(item)
    row["sections"] = [dict(s, items=by_section.get(s["section_id"], [])) for s in sections(list_id)]
    return row


def symbols(list_id: str) -> list[str]:
    """Just the symbols of a list, in order — what a job or an export asks for."""
    return [r["symbol"] for r in items(list_id)]


def coverage_counts(list_id: str | None = None) -> dict[str, int]:
    """How many symbols of a list (or of every list) fall in each coverage bucket. The Settings card and the
    board's header read this to say "64 symbols have no source yet" without walking the rows."""
    sql = f"SELECT coverage, count(*) AS n FROM {ITEMS}"
    params: list = []
    if list_id is not None:
        sql += " WHERE list_id = ?"
        params.append(list_id)
    rows = _query(sql + " GROUP BY coverage", params)
    return {r["coverage"]: int(r["n"]) for r in rows}


def changes(list_id: str | None = None, limit: int = 200) -> list[dict]:
    sql = f"SELECT list_id, symbol, action, changed_at, changed_by, note FROM {CHANGES}"
    params: list = []
    if list_id is not None:
        sql += " WHERE list_id = ?"
        params.append(list_id)
    return _query(sql + " ORDER BY changed_at DESC LIMIT ?", params + [int(limit)])


# ── names and ids ────────────────────────────────────────────────────────────

def _clean_name(name: str, *, what: str = "name") -> str:
    text = " ".join((name or "").split())
    if not text:
        raise WatchlistError(f"a watch list {what} cannot be empty")
    if len(text) > MAX_NAME:
        raise WatchlistError(f"a watch list {what} is at most {MAX_NAME} characters")
    return text


def derive_id(name: str, taken: set[str] | None = None) -> str:
    """A slug for ``name``, unique against ``taken``. Turkish letters keep their sound (ı -> i, ş -> s), because a
    list called "1- Büyüme Motoru" should read as ``1-buyume-motoru`` and not lose half its letters."""
    folded = (name or "").strip().lower()
    for src, dst in (("ı", "i"), ("İ", "i"), ("ş", "s"), ("ğ", "g"), ("ü", "u"), ("ö", "o"), ("ç", "c")):
        folded = folded.replace(src, dst)
    folded = unicodedata.normalize("NFKD", folded).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-") or "list"
    slug = slug[:60].strip("-") or "list"
    if not taken or slug not in taken:
        return slug
    for n in range(2, 1000):
        candidate = f"{slug}-{n}"
        if candidate not in taken:
            return candidate
    raise WatchlistError(f"cannot make a free id from {name!r}")


def _taken_list_ids() -> set[str]:
    return {r["list_id"] for r in _query(f"SELECT list_id FROM {LISTS}")}


def _next_position(table: str, where: str, params: list) -> int:
    rows = _query(f"SELECT coalesce(max(position), -1) AS p FROM {table} WHERE {where}", params)
    return int(rows[0]["p"]) + 1 if rows else 0


# ── writes ───────────────────────────────────────────────────────────────────

def _ensure_file() -> None:
    """Create all four tables, not just the one the next write touches.

    ``lists()`` counts a list's symbols with a LEFT JOIN on ``wl_item``, so a file that holds a list but no item
    table makes that read raise — and ``_query`` turns a raise into no rows, which reads as "no lists at all".
    A list is created before anything else, so the whole file is built here once and no read can meet half of it.
    """
    for table in (LISTS, SECTIONS, ITEMS, CHANGES):
        rawstore.ensure_table(table)


def create_list(name: str, *, description: str = "", by: str = "avo", feeds: str = "",
                list_id: str | None = None) -> str:
    """Make a list and its default section. Returns the list's id. A name already taken is an error, not a second
    list of the same name: two lists called "Energy" cannot be told apart in a menu."""
    name = _clean_name(name)
    description = (description or "").strip()[:MAX_DESCRIPTION]
    _ensure_file()
    taken = _taken_list_ids()
    if any(r["name"] == name for r in _query(f"SELECT name FROM {LISTS}")):
        raise WatchlistError(f"a watch list called {name!r} is already there")
    list_id = (list_id or derive_id(name, taken)).strip()
    if not list_id:
        raise WatchlistError("a watch list id cannot be empty")
    if list_id in taken:
        raise WatchlistError(f"the watch list id {list_id!r} is already there")
    now = time.time()
    rawstore.write_rows(LISTS, [{
        "list_id": list_id, "name": name, "description": description,
        "position": _next_position(LISTS, "1 = 1", []), "feeds": feeds or "",
        "created_at": now, "created_by": by, "updated_at": now,
    }])
    rawstore.write_rows(SECTIONS, [{
        "list_id": list_id, "section_id": DEFAULT_SECTION, "name": "", "position": 0, "created_at": now,
    }])
    return list_id


def update_list(list_id: str, *, name: str | None = None, description: str | None = None,
                feeds: str | None = None, by: str = "avo") -> None:
    """Rename a list, give it a description, or say which job group it feeds. Only what is passed changes."""
    found = get_list(list_id)
    if found is None:
        raise WatchlistError(f"no watch list {list_id!r}")
    sets, params, was = [], [], {}
    if name is not None:
        name = _clean_name(name)
        clash = _query(f"SELECT list_id FROM {LISTS} WHERE name = ? AND list_id <> ?", [name, list_id])
        if clash:
            raise WatchlistError(f"a watch list called {name!r} is already there")
        sets.append("name = ?")
        params.append(name)
        was["name"] = found.get("name")
    if description is not None:
        sets.append("description = ?")
        params.append((description or "").strip()[:MAX_DESCRIPTION])
        was["description"] = found.get("description")
    if feeds is not None:
        sets.append("feeds = ?")
        params.append(feeds or "")
        was["feeds"] = found.get("feeds")
    if not sets:
        return
    sets.append("updated_at = ?")
    params.append(time.time())
    with rawstore.transaction(db=DB) as tx:
        tx.execute(f"UPDATE {LISTS} SET {', '.join(sets)} WHERE list_id = ?", params + [list_id])
        _record(list_id, "*", "list_edit", by, _was(was), tx=tx)


def add_section(list_id: str, name: str, *, section_id: str | None = None, position: int | None = None,
                by: str = "avo") -> str:
    """Add a heading to a list, at the end unless ``position`` says otherwise. A name the list already carries
    returns that section instead of making a second one with the same heading."""
    if get_list(list_id) is None:
        raise WatchlistError(f"no watch list {list_id!r}")
    name = _clean_name(name, what="section name")
    existing = _query(f"SELECT section_id FROM {SECTIONS} WHERE list_id = ? AND name = ?", [list_id, name])
    if existing:
        return existing[0]["section_id"]
    taken = {r["section_id"] for r in sections(list_id)}
    section_id = (section_id or derive_id(name, taken)).strip() or derive_id(name, taken)
    if section_id in taken:
        raise WatchlistError(f"the section id {section_id!r} is already on {list_id!r}")
    at = _next_position(SECTIONS, "list_id = ?", [list_id]) if position is None else int(position)
    with rawstore.transaction(db=DB) as tx:
        tx.write_rows(SECTIONS, [{"list_id": list_id, "section_id": section_id, "name": name, "position": at,
                                  "created_at": time.time()}])
        _record(list_id, section_id, "section_add", by, None, tx=tx)
        _touch(list_id, tx=tx)
    return section_id


def rename_section(list_id: str, section_id: str, name: str, *, by: str = "avo") -> None:
    """Give one heading another name. The id stays as it is, so the symbols under it do not move and an export
    keeps the same id for a heading avo only re-worded."""
    old = _query(f"SELECT name FROM {SECTIONS} WHERE list_id = ? AND section_id = ?", [list_id, section_id])
    if not old:
        raise WatchlistError(f"no section {section_id!r} on watch list {list_id!r}")
    name = _clean_name(name, what="section name")
    clash = _query(f"SELECT section_id FROM {SECTIONS} WHERE list_id = ? AND name = ? AND section_id <> ?",
                   [list_id, name, section_id])
    if clash:
        raise WatchlistError(f"the watch list {list_id!r} already has a section called {name!r}")
    with rawstore.transaction(db=DB) as tx:
        tx.execute(f"UPDATE {SECTIONS} SET name = ? WHERE list_id = ? AND section_id = ?", [name, list_id, section_id])
        _record(list_id, section_id, "section_rename", by, _was({"name": old[0]["name"]}), tx=tx)
        _touch(list_id, tx=tx)


def delete_section(list_id: str, section_id: str, *, by: str = "avo") -> int:
    """Remove one heading and move its symbols to the list's first remaining section, at the end of it.

    The symbols are kept, never deleted with the heading: a list is avo's and a heading is only how it is read.
    Returns how many symbols moved. The last section of a list cannot go, because every symbol lives under one.
    """
    rows = sections(list_id)
    if not any(s["section_id"] == section_id for s in rows):
        raise WatchlistError(f"no section {section_id!r} on watch list {list_id!r}")
    rest = [s for s in rows if s["section_id"] != section_id]
    if not rest:
        raise WatchlistError("a watch list keeps at least one section")
    into = rest[0]["section_id"]
    gone = next(s for s in rows if s["section_id"] == section_id)
    moved = [r["symbol"] for r in items(list_id, section_id)]
    at = _next_position(ITEMS, "list_id = ? AND section_id = ?", [list_id, into])
    with rawstore.transaction(db=DB) as tx:
        for step, symbol in enumerate(moved):
            tx.execute(f"UPDATE {ITEMS} SET section_id = ?, position = ? WHERE list_id = ? AND symbol = ?",
                       [into, at + step, list_id, symbol])
        tx.execute(f"DELETE FROM {SECTIONS} WHERE list_id = ? AND section_id = ?", [list_id, section_id])
        for position, section in enumerate(rest):
            tx.execute(f"UPDATE {SECTIONS} SET position = ? WHERE list_id = ? AND section_id = ?",
                       [position, list_id, section["section_id"]])
        _record(list_id, section_id, "section_delete", by,
                _was({"name": gone["name"], "at": gone["position"], "moved": moved, "into": into}), tx=tx)
        _touch(list_id, tx=tx)
    return len(moved)


def reorder_sections(list_id: str, ordered: list[str], *, by: str = "avo") -> None:
    """Give a list's sections the order of ``ordered``; a section not named keeps its place after them. An order
    that is already the list's writes nothing."""
    current = [s["section_id"] for s in sections(list_id)]
    wanted = [s for s in ordered if s in current]
    rest = [s for s in current if s not in wanted]
    if wanted + rest == current:
        return
    with rawstore.transaction(db=DB) as tx:
        for at, section_id in enumerate(wanted + rest):
            tx.execute(f"UPDATE {SECTIONS} SET position = ? WHERE list_id = ? AND section_id = ?",
                       [at, list_id, section_id])
        _record(list_id, "*", "section_order", by, _was({"order": current}), tx=tx)
        _touch(list_id, tx=tx)


def add_symbol(list_id: str, symbol: str, *, section_id: str = DEFAULT_SECTION, by: str = "avo",
               note: str | None = None, position: int | None = None) -> bool:
    """Put one symbol on a list. False when it was already on that list — a second add is not an error, because a
    menu that ticks a box twice should do nothing, not fail.

    The symbol is stored as avo wrote it; ``coverage`` is read from the spelling (``symbols.parse``), so an
    unsupported one (#785) is kept with the rest and simply shows no data.
    """
    if get_list(list_id) is None:
        raise WatchlistError(f"no watch list {list_id!r}")
    parsed = symbols_mod.parse(symbol)
    if not parsed.raw:
        raise WatchlistError("a watch-list symbol cannot be empty")
    known = {s["section_id"] for s in sections(list_id)}
    if section_id not in known and section_id != DEFAULT_SECTION:
        raise WatchlistError(f"no section {section_id!r} on watch list {list_id!r}")
    if _query(f"SELECT 1 AS x FROM {ITEMS} WHERE list_id = ? AND symbol = ?", [list_id, parsed.raw]):
        return False
    if parsed.coverage == "us_equity" and _holds_ticker(list_id, parsed.ticker):
        return False                       # NYSE:BRK.B is on the list and BRK-B was added: one name, no second row
    now = time.time()
    at = (_next_position(ITEMS, "list_id = ? AND section_id = ?", [list_id, section_id])
          if position is None else int(position))
    with rawstore.transaction(db=DB) as tx:
        if section_id not in known:
            tx.write_rows(SECTIONS, [{"list_id": list_id, "section_id": DEFAULT_SECTION, "name": "",
                                      "position": 0, "created_at": now}])
        tx.write_rows(ITEMS, [{
            "list_id": list_id, "symbol": parsed.raw, "section_id": section_id, "position": at,
            "exchange": parsed.exchange, "ticker": parsed.ticker, "coverage": parsed.coverage,
            "note": note, "added_at": now, "added_by": by,
        }])
        _record(list_id, parsed.raw, "add", by, note, tx=tx)
        _touch(list_id, tx=tx)
    return True


def replace_items(list_id: str, sections: list, *, by: str = "avo") -> tuple[int, int]:
    """Replace every symbol of a list with a file's sections, in one transaction.

    Returns ``(added, skipped)``: the items written and the symbols dropped as duplicates inside the file. A replace
    with no symbol left is refused before any write, and a failure midway rolls the whole list back to what it was.
    """
    prepared: list[tuple[str, list]] = []
    seen_raw: set[str] = set()
    seen_tickers: set[str] = set()
    skipped = 0
    for section in sections:
        name = _clean_name(section.name, what="section name") if section.name else ""
        kept = []
        for symbol in section.symbols:
            parsed = symbols_mod.parse(symbol)
            if not parsed.raw:
                continue
            if parsed.raw in seen_raw:
                skipped += 1
                continue
            if parsed.coverage == "us_equity":
                key = symbols_mod.ticker_key(parsed.ticker)
                if key in seen_tickers:
                    skipped += 1
                    continue
                seen_tickers.add(key)
            seen_raw.add(parsed.raw)
            kept.append(parsed)
        prepared.append((name, kept))
    added = sum(len(kept) for _, kept in prepared)
    if not added:
        raise WatchlistError(f"the file for {list_id!r} has no symbol: a replace would empty the list")
    now = time.time()
    with rawstore.transaction(db=DB) as tx:
        found = tx.execute(f"SELECT list_id, feeds FROM {LISTS} WHERE list_id = ?", [list_id]).fetchall()
        if not found:
            raise WatchlistError(f"no watch list {list_id!r}")
        if found[0][1]:
            raise WatchlistError(f"the {found[0][1]!r} jobs read this watch list")
        rows = tx.execute(f"SELECT section_id, name, position FROM {SECTIONS} WHERE list_id = ? "
                          "ORDER BY position, name", [list_id]).fetchall()
        by_name: dict[str, str] = {}
        taken: set[str] = set()
        highest = -1
        for section_id, name, position in rows:
            taken.add(section_id)
            if name not in by_name:
                by_name[name] = section_id
            if position is not None:
                highest = max(highest, int(position))
        next_position = highest + 1
        if DEFAULT_SECTION not in taken and any(name == "" for name, _ in prepared):
            tx.write_rows(SECTIONS, [{"list_id": list_id, "section_id": DEFAULT_SECTION, "name": "",
                                      "position": 0, "created_at": now}])
            taken.add(DEFAULT_SECTION)
            highest = max(highest, 0)
            next_position = highest + 1
        resolved: list[tuple[str, list]] = []
        for name, kept in prepared:
            if name == "":
                section_id = DEFAULT_SECTION
            elif name in by_name:
                section_id = by_name[name]
            else:
                section_id = derive_id(name, taken)
                taken.add(section_id)
                by_name[name] = section_id
                tx.write_rows(SECTIONS, [{"list_id": list_id, "section_id": section_id, "name": name,
                                          "position": next_position, "created_at": now}])
                next_position += 1
                _record(list_id, section_id, "section_add", by, None, tx=tx)
            resolved.append((section_id, kept))
        old = [r[0] for r in tx.execute(
            f"SELECT symbol FROM {ITEMS} WHERE list_id = ? ORDER BY section_id, position", [list_id]).fetchall()]
        tx.execute(f"DELETE FROM {ITEMS} WHERE list_id = ?", [list_id])
        for symbol in old:
            _record(list_id, symbol, "remove", by, None, tx=tx)
        item_rows = []
        positions: dict[str, int] = {}
        for section_id, kept in resolved:
            for parsed in kept:
                at = positions.get(section_id, 0)
                positions[section_id] = at + 1
                item_rows.append({
                    "list_id": list_id, "symbol": parsed.raw, "section_id": section_id, "position": at,
                    "exchange": parsed.exchange, "ticker": parsed.ticker, "coverage": parsed.coverage,
                    "note": None, "added_at": now, "added_by": by,
                })
        tx.write_rows(ITEMS, item_rows)
        for _section_id, kept in resolved:
            for parsed in kept:
                _record(list_id, parsed.raw, "add", by, None, tx=tx)
        _touch(list_id, tx=tx)
    return added, skipped


def _holds_ticker(list_id: str, ticker: str) -> bool:
    """Whether a US listing of ``ticker`` is on the list in any spelling of its share class (plan v6 step 5c)."""
    key = symbols_mod.ticker_key(ticker)
    for item in items(list_id):
        other = symbols_mod.parse(item["symbol"])
        if other.coverage == "us_equity" and symbols_mod.ticker_key(other.ticker) == key:
            return True
    return False


def remove_symbol(list_id: str, symbol: str, *, by: str = "avo", may_empty: bool = False) -> bool:
    """Take one symbol off a list. False when it was not there. The last symbol of a list a job reads stays:
    an emptied list would read to the job as "fetch nothing" (plan v5 step 7c). ``may_empty`` is for the option
    and stock lists, where no name at all is avo's choice (the stock list was empty on 17 Nov 2026)."""
    parsed = symbols_mod.parse(symbol)
    if not _query(f"SELECT 1 AS x FROM {ITEMS} WHERE list_id = ? AND symbol = ?", [list_id, parsed.raw]):
        return False
    feeds = (get_list(list_id) or {}).get("feeds")
    if feeds and not may_empty and len(symbols(list_id)) == 1:
        raise WatchlistError(f"{parsed.raw!r} is the last symbol of a list the {feeds!r} jobs read")
    with rawstore.transaction(db=DB) as tx:
        tx.execute(f"DELETE FROM {ITEMS} WHERE list_id = ? AND symbol = ?", [list_id, parsed.raw])
        _record(list_id, parsed.raw, "remove", by, None, tx=tx)
        _touch(list_id, tx=tx)
    return True


def delete_list(list_id: str, *, by: str = "avo") -> bool:
    """Remove a list, its sections and its symbols. The change rows are kept, so what the list held is still
    readable afterwards: one ``remove`` row per symbol it held, or one ``*`` row when it held none. False when there
    is no such list. A list a job reads is refused: take its job mark off first (``update_list(feeds="")``), so the
    job fails loudly instead of running on nothing."""
    found = get_list(list_id)
    if found is None:
        return False
    if found.get("feeds"):
        raise WatchlistError(f"the {found['feeds']!r} jobs read this watch list")
    held = symbols(list_id)
    with rawstore.transaction(db=DB) as tx:
        tx.execute(f"DELETE FROM {ITEMS} WHERE list_id = ?", [list_id])
        tx.execute(f"DELETE FROM {SECTIONS} WHERE list_id = ?", [list_id])
        tx.execute(f"DELETE FROM {LISTS} WHERE list_id = ?", [list_id])
        for symbol in held:
            _record(list_id, symbol, "remove", by, "list deleted", tx=tx)
        if not held:
            _record(list_id, "*", "list_delete", by, _was({"name": found["name"]}), tx=tx)
    return True


def job_list_id(kind: str) -> str | None:
    """The id of the list the ``kind`` jobs read (``wl_list.feeds``), the first by position; None when no list is
    marked yet."""
    rows = _query(f"SELECT list_id FROM {LISTS} WHERE feeds = ? ORDER BY position, list_id LIMIT 1", [kind])
    return rows[0]["list_id"] if rows else None


def seed_job_lists(*, by: str = "seed") -> dict[str, dict]:
    """Make the option and stock lists from ``ops.sqlite``'s rows, once (plan v5 step 7g; avo, 18 Nov 2026:
    "listeni tek bir kaynaktan almalisin"): a list already marked for a kind is left as it is.
    ``{kind: {created, ops, list, same}}``; ``same`` says the marked list holds exactly the tickers ops holds, which
    is what the switch is checked by."""
    from ..rcdata import ops, read
    from .board import JOB_LISTS
    out = {}
    for list_id, spec in JOB_LISTS.items():
        kind, rows = spec["kind"], ops.watch_rows(spec["kind"])
        created = job_list_id(kind) is None
        if created:
            create_list(spec["name"], description=spec["description"], by=by, feeds=kind, list_id=list_id)
            for r in rows:
                add_symbol(list_id, r["ticker"], by=r.get("added_by") or by, note=r.get("note"))
        was, now = {r["ticker"] for r in rows}, read.watched(kind)
        out[kind] = {"created": created, "ops": len(was), "list": len(now), "same": was == now}
    return out


def seed_map_lists(*, by: str = "seed") -> dict[str, dict]:
    """Make the Sector Rotation map list and its industry-group list from the seed in
    ``core/rotation_reference.py``, once (plan v5 step 7b): a list already marked for a feed is left as it is.
    ``{feed: {created, seed, list, same}}``; ``same`` says the marked list holds the seed's funds, section by
    section and in its order (after avo's first edit it no longer does, which is the point)."""
    from ..core import rotation_reference
    from ..rcdata import read
    from .board import MAP_LISTS
    out = {}
    for list_id, spec in MAP_LISTS.items():
        feed, rows = spec["feed"], rotation_reference.seed_sections(spec["feed"])
        created = job_list_id(feed) is None
        if created:
            # Marked for the job last: a seed that stops half way leaves an unmarked list, which no job reads.
            create_list(spec["name"], description=spec["description"], by=by, list_id=list_id)
            for r in rows:
                add_section(list_id, r["name"], section_id=r["section"], by=by)
                if r["ticker"]:
                    add_symbol(list_id, r["ticker"], section_id=r["section"], by=by, note=r["note"])
            delete_section(list_id, DEFAULT_SECTION, by=by)
            update_list(list_id, feeds=feed, by=by)
        was, now = _by_section(rows), _by_section(read.job_sections(feed))
        out[feed] = {"created": created, "seed": sum(map(len, was.values())), "list": sum(map(len, now.values())),
                     "same": was == now}
    return out


def seed_news_lists(*, by: str = "seed") -> dict[str, dict]:
    """Make the News list from its seed in ``board.NEWS_LISTS``, once: a list already marked for the feed is left as
    it is. ``{feed: {created, seed, list}}``."""
    from ..rcdata import read
    from .board import NEWS_LISTS
    out = {}
    for list_id, spec in NEWS_LISTS.items():
        created = job_list_id(spec["feed"]) is None
        if created:
            # Marked for the job last: a seed that stops half way leaves an unmarked list, which no job reads.
            create_list(spec["name"], description=spec["description"], by=by, list_id=list_id)
            for ticker in spec["seed"]:
                add_symbol(list_id, ticker, by=by)
            update_list(list_id, feeds=spec["feed"], by=by)
        out[spec["feed"]] = {"created": created, "seed": len(spec["seed"]), "list": len(read.job_list(spec["feed"]))}
    return out


def _by_section(rows: list[dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in rows:
        out.setdefault(r["section"], []).extend([r["ticker"]] if r["ticker"] else [])
    return out


def set_note(list_id: str, symbol: str, note: str | None, *, by: str = "avo") -> None:
    """Write one symbol's note: on a map list it is the fund's hand-written short name (plan v5 step 7b)."""
    parsed = symbols_mod.parse(symbol)
    if not _query(f"SELECT 1 AS x FROM {ITEMS} WHERE list_id = ? AND symbol = ?", [list_id, parsed.raw]):
        raise WatchlistError(f"{parsed.raw!r} is not on watch list {list_id!r}")
    note = (note or "").strip()[:MAX_NAME] or None
    with rawstore.transaction(db=DB) as tx:
        tx.execute(f"UPDATE {ITEMS} SET note = ? WHERE list_id = ? AND symbol = ?", [note, list_id, parsed.raw])
        _record(list_id, parsed.raw, "note", by, note, tx=tx)
        _touch(list_id, tx=tx)


def _job_tickers(list_id: str) -> dict[str, str]:
    return {str(i.get("ticker") or "").upper(): i["symbol"] for i in items(list_id)}


#: One job-list write at a time in this process: the dashboard's request threads share the file, and a toggle is a
#: read then a write (two clicks that race must flip in turn, and the first write of all makes the list once).
_JOB_LOCK = threading.RLock()


def _job_list(kind: str, by: str) -> str:
    """The id of the ``kind`` job list. The first write makes it from the ``ops.sqlite`` rows
    (:func:`seed_job_lists`), never as a new list of one name: that would read to the job as its whole list."""
    list_id = job_list_id(kind)
    if list_id is None:
        seed_job_lists(by=by)
        list_id = job_list_id(kind)
    if list_id is None:
        raise WatchlistError(f"no watch list for the {kind!r} jobs")
    return list_id


def job_set(kind: str, ticker: str, on: bool, *, by: str) -> bool:
    """Put the bare ``ticker`` on the list the ``kind`` jobs read, or take it off: a board button's write (plan v5
    step 7g). True when a row was written."""
    with _JOB_LOCK:
        list_id = _job_list(kind, by)
        ticker, held = (ticker or "").strip().upper(), _job_tickers(list_id)
        if on:
            return ticker not in held and add_symbol(list_id, ticker, by=by)
        return ticker in held and remove_symbol(list_id, held[ticker], by=by, may_empty=True)


def job_toggle(kind: str, ticker: str, *, by: str) -> bool:
    """Flip ``ticker`` on the ``kind`` job list; whether it is on the list now."""
    with _JOB_LOCK:
        on = (ticker or "").strip().upper() not in _job_tickers(_job_list(kind, by))
        job_set(kind, ticker, on, by=by)
        return on


def move_symbol(list_id: str, symbol: str, *, section_id: str, position: int | None = None,
                order: list[str] | None = None, by: str = "avo") -> None:
    """Move one symbol to another section of the same list, or to another place in its own: a dropped row.

    With ``order`` the target section then takes that order (symbols by name; one not named keeps its place after
    them), in the same transaction, so a drop is one write and one history row. A drop that changes nothing writes
    nothing."""
    parsed = symbols_mod.parse(symbol)
    found = _query(f"SELECT section_id, position FROM {ITEMS} WHERE list_id = ? AND symbol = ?",
                   [list_id, parsed.raw])
    if not found:
        raise WatchlistError(f"{parsed.raw!r} is not on watch list {list_id!r}")
    if section_id not in {s["section_id"] for s in sections(list_id)}:
        raise WatchlistError(f"no section {section_id!r} on watch list {list_id!r}")
    before = [r["symbol"] for r in items(list_id, section_id)]
    if order:
        current = [s for s in before if s != parsed.raw] + [parsed.raw]
        wanted = [s for s in dict.fromkeys(symbols_mod.parse(x).raw for x in order) if s in current]
        places = {s: at for at, s in enumerate(wanted + [s for s in current if s not in wanted])}
    else:
        at = (_next_position(ITEMS, "list_id = ? AND section_id = ?", [list_id, section_id])
              if position is None else int(position))
        places = {parsed.raw: at}
    was = found[0]
    if was["section_id"] == section_id and (
            sorted(places, key=places.get) == before if order else places[parsed.raw] == was["position"]):
        return
    with rawstore.transaction(db=DB) as tx:
        tx.execute(f"UPDATE {ITEMS} SET section_id = ? WHERE list_id = ? AND symbol = ?",
                   [section_id, list_id, parsed.raw])
        for sym, at in places.items():
            tx.execute(f"UPDATE {ITEMS} SET position = ? WHERE list_id = ? AND symbol = ?", [at, list_id, sym])
        _record(list_id, parsed.raw, "move", by, _was({"section": was["section_id"], "at": was["position"]}), tx=tx)
        _touch(list_id, tx=tx)


def reorder(list_id: str, section_id: str, ordered: list[str], *, by: str = "avo") -> None:
    """Give a section's symbols the order of ``ordered``; any symbol of the section not named keeps its place
    after them, in its old order. An order that is already the section's writes nothing."""
    current = [r["symbol"] for r in items(list_id, section_id)]
    wanted = [s for s in dict.fromkeys(symbols_mod.parse(x).raw for x in ordered) if s in current]
    rest = [s for s in current if s not in wanted]
    if wanted + rest == current:
        return
    with rawstore.transaction(db=DB) as tx:
        for at, symbol in enumerate(wanted + rest):
            tx.execute(f"UPDATE {ITEMS} SET position = ? WHERE list_id = ? AND symbol = ?", [at, list_id, symbol])
        _record(list_id, section_id, "reorder", by, _was({"order": current}), tx=tx)
        _touch(list_id, tx=tx)


# ── bookkeeping ──────────────────────────────────────────────────────────────

def _record(list_id: str, symbol: str, action: str, by: str, note: str | None, *, tx) -> None:
    """One history row, on the handle of the change it describes: the change and its row land together or not."""
    tx.write_rows(CHANGES, [{
        "list_id": list_id, "symbol": symbol, "action": action, "changed_at": time.time(), "changed_by": by, "note": note,
    }])


def _was(before: dict) -> str:
    """What a change replaced, as the ``note`` of its history row."""
    return json.dumps(before, ensure_ascii=False, default=str)


def _touch(list_id: str, *, tx) -> None:
    tx.execute(f"UPDATE {LISTS} SET updated_at = ? WHERE list_id = ?", [time.time(), list_id])
