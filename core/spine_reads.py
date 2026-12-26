"""The spine reads one board render needs, kept until the spine file changes (Opus review S6, PR 6).

``rcdata.read`` opens the live ``spine.duckdb`` per call, by design (D4: a connection kept open across a swap goes on
reading the build it opened). On the spine default one render asked it for the same answers many times over: the
registry, the filter labels, the universe counts, the classification universe, the security types and the card
badges each read the 7.7k listed names again (16 opens, about 1 s, on the real-data scratch spine of 28 Oct). The
spine only changes when a build swaps the file, so an answer is kept under the file's identity (path, inode, mtime, size)
and read again as soon as that changes. Callers get copies: changing a returned row never changes the kept one.

The rows' ``status`` is the dataset check of when they were read; no board reads it from these.
"""
from __future__ import annotations

import threading
from datetime import date

_LOCK = threading.Lock()
_KEPT: dict[tuple, list[dict]] = {}


def clear() -> None:
    with _LOCK:
        _KEPT.clear()


def _file_key(kind: str = "spine"):
    from ..rcdata import serving
    path = serving.live_path(kind)
    try:
        st = path.stat()
    except OSError:
        return None
    return (str(path), st.st_ino, st.st_mtime_ns, st.st_size)


def _kept(name: str, args: tuple, fetch, kind: str = "spine", also: tuple[str, ...] = (), keep_empty: bool = True) -> list[dict]:
    """``fetch()``'s rows, read once per ``kind`` file: kept under ``(name, args, file identity)``; a new file drops
    every older answer read from that file. No file yet is never kept (the first build must be seen at once).
    ``also``: the other kinds the answer reads, whose files join the identity (a new one reads it again).
    ``keep_empty`` False: a reader that answers nothing when it fails, so an empty answer is asked again next time."""
    key = _file_key(kind)
    if key is None:
        return [dict(r) for r in fetch()]
    key = key + tuple(_file_key(k) for k in also)
    with _LOCK:
        rows = _KEPT.get((name, args, key))
    if rows is None:
        rows = fetch()
        if not rows and not keep_empty:
            return []
        with _LOCK:
            for old in [k for k in _KEPT if k[2][0] == key[0] and k[2] != key]:
                del _KEPT[old]
            _KEPT[(name, args, key)] = rows
    return [dict(r) for r in rows]


def universe(tiers=("A",)) -> list[dict]:
    from ..rcdata import read
    tiers = tuple(str(t) for t in tiers)
    return _kept("universe", tiers, lambda: read.universe(tiers=tiers))


def my_universe_tickers(kinds=()) -> set[str] | None:
    """``read.my_universe_tickers`` kept under the spine file's identity: one read a render, not one a board.

    The answer is held as one row whose ``tickers`` is the sorted list, or None for a spine with no such table, so
    the "no list" and "an emptied list" answers stay apart through the cache.
    """
    from ..rcdata import read
    kinds = tuple(str(k) for k in kinds)

    def read_once() -> list[dict]:
        tickers = read.my_universe_tickers(kinds)
        return [{"tickers": None if tickers is None else sorted(tickers)}]

    kept = _kept("my_universe_tickers", kinds, read_once)[0]["tickers"]
    return None if kept is None else set(kept)


def my_universe(kinds=()) -> list[dict]:
    """avo's list rows (``SELECT *``), as ``read.my_universe(kinds)``; [] for a spine without the table."""
    from ..rcdata import read
    kinds = tuple(str(k) for k in kinds)
    return _kept("my_universe", kinds, lambda: read.my_universe(kinds))


def membership(index: str | None = None) -> list[dict]:
    """Current membership (``on`` None, the fund files), as ``read.membership(index)``."""
    from ..rcdata import read
    return _kept("membership", (index,), lambda: read.membership(index=index))


def identity_all() -> list[dict]:
    """Every ``security`` row, as ``read.identity()``."""
    from ..rcdata import read
    return _kept("identity", (), lambda: read.identity())


def latest_market(tickers) -> dict[str, dict]:
    """``read.latest_market(tickers)``, kept until the prices file changes (PR 7). No prices file yet: ``{}`` without a
    read, so a render before the first prices build opens nothing more than it did."""
    from ..rcdata import read
    prices = _file_key("prices")
    if prices is None:
        return {}
    wanted = tuple(sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()}))
    # The read goes through the whole table whatever it is asked for (0.5 s on the Dell, 24 Dec 2026), so a name an earlier
    # read of these files asked for too is taken from it: the universe's read holds every one.
    files = prices + (_file_key("spine"),)
    with _LOCK:
        earlier = next((rows for (name, args, key), rows in _KEPT.items() if name == "latest_market"
                        and key == files and len(args) > len(wanted) and set(wanted) <= set(args)), None)
    if earlier is not None:
        asked = set(wanted)
        return {r["ticker"]: dict(r) for r in earlier if r["ticker"] in asked}
    rows = _kept("latest_market", wanted, lambda: list(read.latest_market(wanted).values()), kind="prices",
                 also=("spine",))                     # it finds the tickers' securities through the spine
    return {r["ticker"]: r for r in rows}


def next_earnings() -> dict[str, date]:
    """``{ticker: next earnings date}`` as the screener cards read it: the served calendar, the options layer's over it
    (``core.earnings_dates``, which logs a failed read). Kept until the fundamentals or options file or New York's day
    changes. No fundamentals file yet: ``{}`` without a read."""
    from . import calendar, earnings_dates
    if _file_key("fundamentals") is None:
        return {}
    today = calendar.today_ny()

    def read_once() -> list[dict]:
        dates = {**earnings_dates.calendar_next_dates(today), **earnings_dates.stored_next_dates(today)}
        return [{"ticker": t, "day": d} for t, d in dates.items()]

    rows = _kept("next_earnings", (today,), read_once, kind="fundamentals", also=("options",), keep_empty=False)
    return {r["ticker"]: r["day"] for r in rows}
