"""Alpha Vantage ``EARNINGS_ESTIMATES``, every company of the universe three times a week for R1 (avo, 26 Dec 2026;
the first pass of 24-25 Dec 2026 asked each company once).

Not a dataset and not served: a lane of the ``earnings_transcripts`` run (``transcripts.fetch``), before its other work
and through the same keys.

**Rounds.** avo's times are Monday 00:15, Wednesday 22:00 and Saturday 23:00 Amsterdam. A key rests 24 hours after its
last call, so the calls of a round go out from about 06:07 Amsterdam (New York midnight): a round is a New York day,
Monday, Thursday or Sunday (``ROUND_DAYS``). A company is due when it has no answer since the newest round day, so what
a round day leaves goes on the day after. The companies that report within ``SOON_DAYS`` first, then the watch lists,
then the rest. A company whose last answer was empty waits ``EMPTY_DAYS``.

Kept per ticker: the whole answer as sent (``<ticker>/<day>.json.gz``) and its ``.meta.json`` with the fetch time, the
sha256 of the answer and its number of rows. A refusal is never kept as an answer: ``<ticker>/refused`` marks it and the
ticker is asked again a day later, ``<ticker>/unknown`` marks an ``Error Message`` (no such symbol there) and the ticker
is left alone. Parquet, one file per ask day with the day in every row (``SCHEMA``):
``parquet/alphavantage/earnings_estimates/day=<day>/part-0.parquet``.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from ....core.identity.sources import norm_ticker
from .. import base
from . import av_keys, common

FOLDER = "alphavantage/earnings_estimates"
FUNCTION = "EARNINGS_ESTIMATES"
#: This many refusals in a row stop the lane for 24 hours (``refused`` in the folder): the endpoint is refused, not one
#: ticker, and the rotation starts a run every two minutes.
REFUSED_IN_A_ROW = 10
#: The same stop for refused and unknown together: Alpha Vantage answers ``Error Message`` to a wrong function too, and
#: ``unknown`` is not asked again.
NO_ANSWER_IN_A_ROW = 30
#: The New York days a round starts on: Monday, Thursday, Sunday (``date.weekday``).
ROUND_DAYS = (0, 3, 6)
#: The first round. Before it, one answer per company is enough.
FIRST_ROUND = date(2026, 12, 28)
SOON_DAYS = 7
#: How long a company with an empty answer is left alone ("the empty ones once a month"; 493 on 25 Dec 2026).
EMPTY_DAYS = 30
#: The numbers of one row, as Alpha Vantage names them.
VALUES = (*(f"eps_estimate_{x}" for x in (
    "average", "high", "low", "analyst_count", "average_7_days_ago", "average_30_days_ago", "average_60_days_ago",
    "average_90_days_ago", "revision_up_trailing_7_days", "revision_down_trailing_7_days",
    "revision_up_trailing_30_days", "revision_down_trailing_30_days")),
    *(f"revenue_estimate_{x}" for x in ("average", "high", "low", "analyst_count")))
#: One row per company, ask day, period and horizon.
SCHEMA = [("ticker", "TEXT"), ("as_of", "DATE"), ("period_end", "DATE"), ("horizon", "TEXT"),
          *((v, "DOUBLE") for v in VALUES), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]


def round_day(as_of: date) -> date | None:
    """The newest round day up to ``as_of``; None before the first round."""
    day = next(d for n in range(7) if (d := as_of - timedelta(days=n)).weekday() in ROUND_DAYS)
    return day if day >= FIRST_ROUND else None


def companies(as_of: date) -> list[str]:
    """One ticker per company of the universe: those that report within ``SOON_DAYS`` first, then the watch lists."""
    from ... import read
    from . import transcripts
    watch = transcripts.watch_tickers()
    soon = {common.norm_cik(e.get("cik"))
            for e in read.earnings_events(start=as_of, end=as_of + timedelta(days=SOON_DAYS))}
    ranked = []
    for cik, tickers in common.tickers_by_cik(common.universe()).items():
        names = [norm_ticker(t) for t in tickers]
        listed = next((t for t in names if t in watch), None)
        ranked.append((cik not in soon, listed is None, listed or names[0]))
    return list(dict.fromkeys(t for _, _, t in sorted(ranked)))


def _lately(mark: Path) -> bool:
    return mark.exists() and time.time() - mark.stat().st_mtime < av_keys.REST_S


def _files() -> dict[str, set[str]]:
    """``{ticker: the names in its folder}``, read once per run."""
    folder = common.raw_dir(FOLDER)
    return {d.name: {p.name for p in d.iterdir()} for d in folder.iterdir() if d.is_dir()} if folder.is_dir() else {}


def _days(names: set[str]) -> list[str]:
    return sorted(n.removesuffix(".json.gz") for n in names if n.endswith(".json.gz"))


def _raw(ticker: str, day: date | str) -> Path:
    return common.raw_dir(FOLDER) / ticker / f"{day}.json.gz"


def waiting(as_of: date) -> list[str]:
    """The companies this round still has to ask, in the order they are asked."""
    folder = common.raw_dir(FOLDER)
    if _lately(folder / "refused"):
        return []
    since, files, out = round_day(as_of), _files(), []
    for ticker in companies(as_of):
        names = files.get(ticker, set())
        if "unknown" in names or "refused" in names and _lately(folder / ticker / "refused"):
            continue
        newest = max(_days(names), default=None)
        if newest is not None:
            if since is None or newest >= since.isoformat():
                continue
            if (as_of - date.fromisoformat(newest)).days < EMPTY_DAYS \
                    and not base.read_raw_json(common.meta_path(_raw(ticker, newest)))["rows"]:
                continue
        out.append(ticker)
    return out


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
    raw = _raw(ticker, as_of)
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


def pull(ctx: base.RunContext, todo: list[str], with_key: Callable, as_of: date) -> bool:
    """Ask ``todo`` (``waiting``) through ``with_key`` and type the answers; True when the keys ran out before the
    companies did."""
    try:
        return _ask_all(ctx, todo, with_key, as_of)
    finally:
        to_parquet(as_of if todo else None)


def to_parquet(today: date | None) -> list[Path]:
    """The Parquet file of ``today``, written whole from its answers, and of every earlier ask day that has none."""
    by_day: dict[str, list[str]] = {}
    for ticker, names in _files().items():
        for day in _days(names):
            by_day.setdefault(day, []).append(ticker)
    out = []
    for day, tickers in sorted(by_day.items()):
        final = common.parquet_dir(FOLDER) / f"day={day}" / "part-0.parquet"
        if final.exists() and (today is None or day != today.isoformat()):
            continue
        con = base.scratch_con()
        try:
            base.rows_table(con, "rows", SCHEMA, [r for t in tickers for r in _typed(t, day)])
            out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY ticker, period_end, horizon", final))
        finally:
            con.close()
    return out


def _typed(ticker: str, day: str) -> list[dict]:
    """One answer's rows in ``SCHEMA``'s shape."""
    from .av_earnings import _day, _num
    raw = _raw(ticker, day)
    meta = base.read_raw_json(common.meta_path(raw))
    return [{"ticker": ticker, "as_of": date.fromisoformat(day), "period_end": _day(row.get("date")),
             "horizon": row.get("horizon"), **{v: _num(row.get(v)) for v in VALUES},
             "fetched_at": float(meta["fetched_at"]), "run_id": meta["run_id"]}
            for row in parse(base.read_raw(raw).decode("utf-8", "replace")) if isinstance(row, dict)]


def _ask_all(ctx: base.RunContext, todo: list[str], with_key: Callable, as_of: date) -> bool:
    kept, empty, unknown, refused, capped = 0, 0, 0, 0, False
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
