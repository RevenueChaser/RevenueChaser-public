"""A ticker whose SEC number (CIK) changed: joined by itself when the filings prove it, named when they do not (#2950).

A company that moves under a new holding company files under a new CIK from one day to the next, and everything keyed
by CIK would start empty (Sysco, 16 Dec 2026). The hand list ``successor_ciks.csv`` (``build/cik_history.py``) knows
the pairs a person wrote; this module finds the others. The spine's ``security_history`` says that a ticker's CIK
changed, and the Parquet the fetch already holds says whether the two are one company:

(a) the new number filed an 8-K12B, the SEC's successor form;
(b) the old number ended its registration around that day: a 25-NSE, 15-12B or 15-12G;
(c) the old number has annual figures filed before that day, and the new one has none;
(d) where both report the same figure for the same period, most of them agree.

Read on the SEC's lists on 26 Dec 2026: (a) and (b) hold for all 11 pairs of the hand list that moved since May 2026,
the old number ending 0 to 6 days after the 8-K12B. A ticker another company took over fails (a) or (c): SUPN's new
holder, the former Indivior, has older annual reports of its own.

Anything less is never joined: it is a build issue that names the ticker and both numbers (:func:`issues`). So is a
pair this module joined, until a person writes its row into the hand list, which always wins.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

import duckdb

from ... import serving
from .. import base, cik_history
from . import common

SUCCESSOR_FORM = "8-K12B"
END_FORMS = ("25-NSE", "15-12B", "15-12G")
#: How many days before and after the 8-K12B the old number's end is looked for. Viper's 15-12G came after 58 days.
END_BEFORE, END_AFTER = 5, 60
#: The figures compared in (d), and how far two may lie apart: a successor's first report may round to millions.
COMPARED = ("total_assets", "net_income", "revenue")
COMPARE_WITHIN = 0.01

LISTED, DENIED, JOINED, LOOK = "listed", "denied", "joined", "look"


@dataclass(frozen=True)
class Move:
    """One changed number. ``why`` is the proof of a join, or the first thing missing; ``day`` the 8-K12B's."""
    tickers: tuple[str, ...]
    old: str
    new: str
    status: str
    why: str
    day: date | None = None


def changed(rows: Iterable[dict]) -> dict[tuple[str, str], tuple[str, ...]]:
    """``{(old CIK, new CIK): tickers}`` of the companies of ``rows`` whose ticker had another CIK in an earlier SEC
    snapshot. A CIK that some ticker holds today is no old number: its company goes on under another ticker."""
    now = {r["ticker"]: cik for r in rows if (cik := common.norm_cik(r.get("cik")))}
    if not now:
        return {}
    try:
        con = serving.open_read("spine")
    except serving.ServingFileMissing:
        return {}
    try:
        if not con.execute("SELECT 1 FROM duckdb_tables() WHERE table_name = 'security_history'").fetchone():
            return {}
        found = con.execute("""
            SELECT DISTINCT ticker, value FROM security_history
            WHERE field = 'cik' AND valid_to IS NOT NULL AND value IS NOT NULL ORDER BY ticker, value""").fetchall()
        held = {common.norm_cik(r[0]) for r in con.execute("SELECT DISTINCT cik FROM security").fetchall()}
    finally:
        con.close()
    out: dict[tuple[str, str], tuple[str, ...]] = {}
    for ticker, value in found:
        old, new = common.norm_cik(value), now.get(ticker)
        if old and new and old != new and old not in held:
            out[(old, new)] = (*out.get((old, new), ()), ticker)
    return out


def _part(dataset: str, cik: str, name: str) -> Path:
    return common.parquet_dir(dataset) / f"cik={cik}" / name


def _read(con: duckdb.DuckDBPyConnection, path: Path, sql: str, params: tuple = ()) -> list[tuple]:
    """The rows of ``sql`` over the Parquet file ``path`` (``{f}`` in the text); [] when the file is not there yet."""
    if not path.exists():
        return []
    return con.execute(sql.format(f=f"read_parquet({base.sql_path(path)})"), params).fetchall()


def _filed(con: duckdb.DuckDBPyConnection, cik: str, forms: tuple[str, ...]) -> list[tuple[date, str, str]]:
    """``(day, form, accession)`` of the filings of ``cik`` of exactly these forms, oldest first."""
    return _read(con, _part("sec/filings", cik, "filings.parquet"),
                 "SELECT DISTINCT filing_date, form, accession FROM {f} WHERE list_contains(?, form) "
                 "AND filing_date IS NOT NULL ORDER BY 1, 2, 3", (list(forms),))


def _annual_before(con: duckdb.DuckDBPyConnection, cik: str, day: date) -> bool:
    return bool(_read(con, _part("sec/companyfacts", cik, "part-0.parquet"),
                      "SELECT 1 FROM {f} WHERE period_type = 'annual' AND filed < ? LIMIT 1", (day,)))


def _figures(con: duckdb.DuckDBPyConnection, cik: str) -> dict[tuple, float]:
    return {(f, t, e): v for f, t, e, v in _read(
        con, _part("sec/companyfacts", cik, "part-0.parquet"),
        "SELECT field, period_type, period_end, value FROM {f} WHERE list_contains(?, field) "
        "AND period_type IN ('annual', 'quarterly') AND value IS NOT NULL AND unit IS NOT NULL "
        "ORDER BY filed", (list(COMPARED),))}


def _agree(con: duckdb.DuckDBPyConnection, old: str, new: str) -> tuple[int, int]:
    """``(figures of one period both numbers report, how many of them agree)``."""
    a, b = _figures(con, old), _figures(con, new)
    both = a.keys() & b.keys()
    return len(both), sum(abs(a[k] - b[k]) <= COMPARE_WITHIN * max(abs(a[k]), abs(b[k])) for k in both)


def _judge(con: duckdb.DuckDBPyConnection, old: str, new: str) -> tuple[str, str, date | None]:
    """``(status, why, the 8-K12B's day)`` of a pair no row of the hand list speaks of."""
    forms = _filed(con, new, (SUCCESSOR_FORM,))
    if not forms:
        return LOOK, f"no {SUCCESSOR_FORM} under {new}", None
    day, _, accession = forms[0]
    ends = [d for d, _, _ in _filed(con, old, END_FORMS)
            if day - timedelta(END_BEFORE) <= d <= day + timedelta(END_AFTER)]
    if not ends:
        return LOOK, f"{old} shows no end of its registration around the {SUCCESSOR_FORM} of {day}", day
    if not _annual_before(con, old, day):
        return LOOK, f"no annual figures held under {old}", day
    if _annual_before(con, new, day):
        return LOOK, f"{new} has annual figures of its own from before {day}", day
    both, same = _agree(con, old, new)
    if both and same * 2 <= both:
        return LOOK, f"only {same} of {both} figures of the same periods agree", day
    return JOINED, f"{SUCCESSOR_FORM} {accession} of {day}, {old} ended {ends[0]}", day


def review(rows: Iterable[dict]) -> list[Move]:
    """Every changed number of the companies of ``rows``, judged."""
    pairs = changed(rows)
    if not pairs:
        return []
    seed, denied = cik_history.seed(), cik_history.denied()
    olds = [old for old, _ in pairs]
    out = []
    con = duckdb.connect()
    try:
        for (old, new), tickers in sorted(pairs.items()):
            if (old, new) in denied:
                move = Move(tickers, old, new, DENIED, "marked no in the list")
            elif cik_history.successor(old, seed) == new:
                move = Move(tickers, old, new, LISTED, "in the list")
            elif old in seed or olds.count(old) > 1:
                move = Move(tickers, old, new, LOOK, f"{old} has another successor")
            else:
                move = Move(tickers, old, new, *_judge(con, old, new))
            out.append(move)
    finally:
        con.close()
    return out


def pairs(rows: Iterable[dict]) -> dict[str, str]:
    """``{old CIK: new CIK}`` of the pairs joined by themselves."""
    return {m.old: m.new for m in review(rows) if m.status == JOINED}


def to_read(rows: Iterable[dict]) -> dict[str, date]:
    """``{old CIK: the 8-K12B's day}`` of every pair with an 8-K12B: the fetch reads the old number's files too, or
    a company that joined the list with its new number could never be judged."""
    return {m.old: m.day for m in review(rows) if m.day is not None}


#: The build issues :func:`issues` finds; ``key`` is ``<old CIK>><new CIK>``.
ISSUE_KINDS = {
    "cik_joined": ("a ticker's SEC number changed and its older figures were joined by rule, not yet written into "
                   "successor_ciks.csv (key: old>new)"),
    "cik_needs_a_look": ("a ticker's SEC number changed and nothing proves that both are one company, so nothing was "
                         "joined; settle it with a row in successor_ciks.csv, join or no (key: old>new)"),
}


def issues(rows: Iterable[dict], without_figures: Iterable[str] = ()) -> list[tuple[str, str, str]]:
    """``(kind, key, detail)`` of the pairs a person has not settled; ``without_figures``: the CIKs that are served
    no annual figure, which the detail says."""
    empty, out = set(without_figures), []
    for m in review(rows):
        if m.status not in (JOINED, LOOK):
            continue
        detail = f"{', '.join(m.tickers)}: {m.old} to {m.new}: {m.why}"
        if m.status == LOOK and m.new in empty:
            detail += "; it has no annual figures now"
        out.append(("cik_joined" if m.status == JOINED else "cik_needs_a_look", f"{m.old}>{m.new}", detail))
    return out
