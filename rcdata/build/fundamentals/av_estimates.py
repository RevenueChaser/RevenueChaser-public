"""Alpha Vantage ``EARNINGS_ESTIMATES``, asked once per company for the R1 backtest (avo, 24 Dec 2026 01:42 Amsterdam:
"Oncelikli olarak R1 icin gerekli olan datalar cekilecek sekilde kullanalim").

Not a dataset: no Parquet, no table, no board. A lane of the ``earnings_transcripts`` run (``transcripts.fetch``), after
every company's newest call and before the older quarters, through the same keys. It asks the tickers of
``raw/alphavantage/earnings_estimates/companies.txt`` in the file's order; without that file the lane is off.

Kept per ticker: the whole answer as sent (``<ticker>/<day>.json.gz``) and its ``.meta.json`` with the fetch time, the
sha256 of the answer and its number of rows. A company that answered is never asked again, an empty answer (``rows`` 0)
included. A refusal is never kept as an answer: ``<ticker>/refused`` marks it and the ticker is asked again a day later,
``<ticker>/unknown`` marks an ``Error Message`` (no such symbol there) and the ticker is left alone. Removing
``companies.txt`` ends the pull.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import date
from pathlib import Path
from typing import Callable, Iterable

from ....core.identity.sources import norm_ticker
from .. import base
from . import av_keys, common

FOLDER = "alphavantage/earnings_estimates"
FUNCTION = "EARNINGS_ESTIMATES"
#: This many refusals in a row stop the lane for 24 hours (``refused`` beside the list): the endpoint is refused, not one
#: ticker, and the rotation starts a run every two minutes.
REFUSED_IN_A_ROW = 10
#: The same stop for refused and unknown together: Alpha Vantage answers ``Error Message`` to a wrong function too, and
#: ``unknown`` is not asked again. Above the 20 companies that left, which may all be unknown.
NO_ANSWER_IN_A_ROW = 30


def list_path() -> Path:
    return common.raw_dir(FOLDER) / "companies.txt"


def write_list(left: Iterable[str] = ()) -> int:
    """Write ``companies.txt``, which turns the lane on: the watch lists, the rest of the universe, then ``left``
    (companies no longer listed, in Alpha Vantage's spelling). How many tickers."""
    from . import transcripts
    watch = transcripts.watch_tickers()
    universe = common.tickers_by_cik(common.universe()).values()
    picked = [next((t for t in ts if norm_ticker(t) in watch), None) for ts in universe]
    first = sorted(norm_ticker(t) for t in picked if t)
    rest = sorted(norm_ticker(ts[0]) for ts, t in zip(universe, picked) if not t)
    names = list(dict.fromkeys([*first, *rest, *left]))
    base.write_raw(list_path(), ("\n".join(names) + "\n").encode())
    return len(names)


def _lately(mark: Path) -> bool:
    return mark.exists() and time.time() - mark.stat().st_mtime < av_keys.REST_S


def waiting() -> list[str]:
    """The listed tickers with no answer on disk and no refusal in the last 24 hours, in the list's order."""
    folder = common.raw_dir(FOLDER)
    if not list_path().exists() or _lately(folder / "refused"):
        return []
    out = {p.parent.name for pattern in ("*/*.json.gz", "*/unknown") for p in folder.glob(pattern)}
    out |= {p.parent.name for p in folder.glob("*/refused") if _lately(p)}
    return [t for t in list_path().read_text(encoding="utf-8").split() if t not in out]


def parse(text: str) -> list:
    """The answer's rows as sent; ``[]`` for a company Alpha Vantage has nothing for; ``SourceError`` for a refusal or
    an answer of another shape."""
    from . import transcripts
    try:
        body = json.loads(text or "")
    except ValueError as exc:
        raise base.SourceError(f"{FOLDER}: the answer is not JSON") from exc
    if not isinstance(body, dict):
        raise base.SourceError(f"{FOLDER}: the answer is not an object")
    transcripts.refuse(body, FOLDER)
    rows = body.get("estimates") if body else []
    if not isinstance(rows, list):
        raise base.SourceError(f"{FOLDER}: no estimates list in the answer")
    return rows


def ask(ctx: base.RunContext, ticker: str, key: av_keys.Key, as_of: date) -> int | None:
    """One request for ``ticker``: the rows kept, None when it was refused, -1 when Alpha Vantage does not know it. A
    key's own "per day" refusal goes up."""
    from . import transcripts
    url = f"{transcripts.base_url()}/query"
    r = common.get(ctx, key.counter, url, keyed=True, spacing=transcripts.av_pacer(ctx, key.counter),
                   http=av_keys.client(ctx, key),
                   params={"function": FUNCTION, "symbol": ticker, "apikey": key.value})
    raw = common.raw_dir(FOLDER) / ticker / f"{as_of}.json.gz"
    try:
        rows = parse(r.text)
    except transcripts.KeyRefused:
        raise
    except base.SourceError as exc:
        ctx.notes.append(f"{ticker}: {exc}")
        raw.parent.mkdir(parents=True, exist_ok=True)
        unknown = "Error Message" in str(exc)
        (raw.parent / ("unknown" if unknown else "refused")).touch()
        return -1 if unknown else None
    base.write_raw_json(common.meta_path(raw), {
        "ticker": ticker, "as_of": as_of.isoformat(), "fetched_at": time.time(), "run_id": ctx.run_id, "url": url,
        "rows": len(rows), "sha256": hashlib.sha256(r.content).hexdigest()})
    base.write_raw(raw, r.content)
    return len(rows)


def pull(ctx: base.RunContext, with_key: Callable, as_of: date) -> bool:
    """Ask the waiting companies through ``with_key``; True when the keys ran out before the list did."""
    todo, kept, empty, unknown, refused, capped = waiting(), 0, 0, 0, 0, False
    refused_row = no_answer_row = 0
    for ticker in todo:
        done, rows = with_key(lambda k: ask(ctx, ticker, k, as_of))
        if not done:
            capped = True
            break
        refused_row = refused_row + 1 if rows is None else 0
        no_answer_row = no_answer_row + 1 if rows in (None, -1) else 0
        refused += rows is None
        unknown += rows == -1
        empty += rows == 0
        kept += (rows or 0) > 0
        if refused_row == REFUSED_IN_A_ROW or no_answer_row == NO_ANSWER_IN_A_ROW:
            (common.raw_dir(FOLDER) / "refused").touch()
            break
    if todo:
        ctx.notes.append(f"earnings estimates: {kept} answered, {empty} empty, {unknown} unknown, {refused} refused, "
                         f"{len(todo) - kept - empty - unknown - refused} left")
    return capped
