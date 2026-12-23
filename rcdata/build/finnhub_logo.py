"""``finnhub/logo``: each Tier A company's logo, cut to the v2 symbol tile (#1858, contract §9.1).

One ``/stock/profile2`` request per due company through ``finnhub.get`` (its ticker in Finnhub's spelling), then the
image its ``logo`` names, from Finnhub's own file host and without the key. **Not identity:** nothing else of the
answer is kept. A company is asked again after ``DUE_DAYS``; the watch-list names go first, a run stops asking after
``RUN_BUDGET_S`` and the next one goes on.

A logo becomes a mark unless its trimmed aspect ratio is wider than :data:`MAX_ASPECT` (a wordmark, unreadable at
26 px): that name, like one without a logo, keeps its monogram.

Raw: ``raw/finnhub/logo/<cik>.json.gz`` (when and what was asked) and ``<cik>.img`` (the image as received).
Marks: ``config.V2_MARKS_DIR/<TICKER>.png``, one per ticker of the company, and ``index.json``,
``{ticker: {of, v}}``: ``of`` is the raw answer it was cut from, ``v`` the mark's version, empty where there is none.
Written from the raw files alone, so a cleared ``.cache`` is refilled by the next run. No table: the v2 door serves
the files.

Terms: ``build/finnhub.py`` (personal use, nothing of it in this repository) and ``docs/v2/logo-licence.md``.
"""
from __future__ import annotations

import hashlib
import io
import json
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import duckdb
from PIL import Image, ImageChops

from ...core import calendar, config
from ...core.identity.sources import norm_ticker
from . import base
from . import dirty as dirty_set
from . import finnhub

NAME = "finnhub/logo"
DUE_DAYS = 90
FAIL_STREAK = 5
RUN_BUDGET_S = 20 * 60
IMAGE_PACE = (2, 1.0)                    # the file host names no limit: the politeness of the other keyless files
MAX_ASPECT = 2.2                         # contract §9.1
MARK_PX = 78                             # the 26 px tile at three device pixels
MAX_SIDE = 4096
INK = 48                                 # a pixel this far from the corner's colour is the logo, not a gradient


def raw_dir() -> Path:
    return base.raw_root() / "finnhub" / "logo"


def image_path(raw: Path) -> Path:
    return raw.with_name(raw.name.removesuffix(".json.gz") + ".img")


def index_path() -> Path:
    return Path(config.V2_MARKS_DIR) / "index.json"


def read_index() -> dict[str, dict]:
    try:
        return json.loads(index_path().read_bytes())
    except (OSError, ValueError):
        return {}


def image_url(logo) -> str | None:
    """The address to ask for ``logo``, or None when it is not an https file of Finnhub's.
    shortcut: an SVG is asked as the PNG beside it, add a rasteriser when many names have the SVG only."""
    try:
        parts = urlsplit(str(logo or ""))
        host = parts.hostname or ""
    except ValueError:
        return None
    if parts.scheme != "https" or not host.endswith(".finnhub.io"):
        return None
    path = parts.path.removesuffix(".svg") + ".png" if parts.path.endswith(".svg") else parts.path
    return f"https://{host}{path}"


def mark_of(data: bytes) -> bytes | None:
    """The tile's PNG of one logo file, or None: not a readable image, nothing drawn on it, or a wordmark."""
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as im:
            if max(im.size) > MAX_SIDE:
                return None
            im = im.convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    flat = Image.new("RGB", im.size, "white")
    flat.paste(im, mask=im.getchannel("A"))
    ground = Image.new("RGB", flat.size, flat.getpixel((0, 0)))
    r, g, b = ImageChops.difference(flat, ground).split()
    box = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > INK else 0).getbbox()
    if box is None or (box[2] - box[0]) / (box[3] - box[1]) > MAX_ASPECT:
        return None
    flat.thumbnail((MARK_PX, MARK_PX), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    flat.save(out, "PNG")
    return out.getvalue()


def companies() -> dict[str, list[str]]:
    """``{cik: tickers}`` of the Tier A companies, the shortest ticker (the one that is asked) first."""
    from .fundamentals import common
    return {cik: sorted(ts, key=lambda t: (len(t), t))
            for cik, ts in common.tickers_by_cik(common.universe()).items()}


def due(as_of: date, names: dict[str, list[str]]) -> list[str]:
    """The CIKs to ask on ``as_of``: watch-list names first, then never asked, then the longest ago."""
    from .. import read
    from . import finnhub_news
    try:
        watched = {norm_ticker(t) for t in finnhub_news.names()}     # a list writes BRK.B, the spine BRK-B
    except read.JobListUnreadable:
        watched = set()                  # only the order depends on it
    out = []
    for cik, tickers in names.items():
        raw = raw_dir() / f"{cik}.json.gz"
        day = date.fromisoformat(base.read_raw_json(raw)["as_of"]) if raw.exists() else date.min
        if (as_of - day).days >= DUE_DAYS:
            out.append((watched.isdisjoint(tickers), day, cik))
    return [cik for _, _, cik in sorted(out)]


class FinnhubLogo:
    name = NAME
    kind = "market"
    providers = (finnhub.PROVIDER,)
    tables = ()
    cadence = "daily"
    starts_by_hand = True                # a new dataset starts by hand (decision F4)
    backfill_needs_from = False

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def _image(self, ctx: base.RunContext, logo) -> bytes | None:
        """The logo's file, or None when the name has none. A host that is down raises, as the profile request does."""
        url = image_url(logo)
        if url is None:
            return None
        if "_pacer_finnhub_files" not in ctx.pending:
            ctx.pending["_pacer_finnhub_files"] = base.Pacer(*IMAGE_PACE, clock=ctx.clock, sleep=ctx.sleep)
        r = base.http_get(ctx, finnhub.PROVIDER, url, accept=(403, 404), follow_redirects=False,
                          pacer=ctx.pending["_pacer_finnhub_files"])
        return r.content if r.status_code == 200 else None

    def _ask(self, ctx: base.RunContext, ticker: str) -> tuple[str | None, bytes | None]:
        """``(logo address, image)`` of one company; ``ProviderStop`` and an outage are the caller's."""
        from .fundamentals import recommendation
        symbol = recommendation.symbol_of(ticker)
        try:
            body = json.loads(finnhub.get(ctx, "/stock/profile2", {"symbol": symbol}).content)
        except ValueError:
            return None, None
        if not isinstance(body, dict) or not recommendation.same_listing(symbol, body.get("ticker")):
            return None, None
        logo = body.get("logo")
        return (logo, self._image(ctx, logo)) if isinstance(logo, str) else (None, None)

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        names = companies()
        todo = due(as_of, names)
        started, asked, images, down, streak, why = ctx.clock(), 0, 0, [], 0, ""
        for cik in todo:
            if streak >= FAIL_STREAK:
                why = f"{FAIL_STREAK} failures in a row"
                break
            if ctx.clock() - started >= RUN_BUDGET_S:
                why = f"the run's budget of {RUN_BUDGET_S // 60} minutes"
                break
            asked += 1
            logo = image = None
            try:
                logo, image = self._ask(ctx, names[cik][0])
            except base.SourceError as e:
                if e.status is None and not e.transport:
                    raise                # no key, the pace file, a cap: the run's fault, not the name's
                if e.transport or (e.status or 0) >= 500 or e.status == 429:
                    down.append(names[cik][0])
                    streak += 1
                    continue             # due again at once
            streak = 0
            raw = raw_dir() / f"{cik}.json.gz"
            if image is not None:
                base.write_raw(image_path(raw), image)
                images += 1
            else:
                image_path(raw).unlink(missing_ok=True)
            base.write_raw_json(raw, {"cik": cik, "ticker": names[cik][0], "as_of": as_of.isoformat(), "logo": logo,
                                      "fetched_at": time.time(), "run_id": ctx.run_id})
        if down:
            ctx.issue("fetch_failed", as_of.isoformat(), f"{len(down)} companies not answered, first {down[0]}")
        if down and len(down) == asked:
            raise base.SourceError(f"{NAME}: every request failed ({len(down)}, first {down[0]})")
        ctx.pending[NAME] = asked - len(down)
        ctx.notes.append(f"{asked} companies asked, {images} with a logo, {len(down)} failed"
                         + (f"; {len(todo) - asked} not asked: {why}, the next run goes on" if why else ""))
        return sorted(raw_dir().glob("*.json.gz"))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        """The marks of ``raws`` whose newest answer the index does not hold yet; no Parquet."""
        names, index = companies(), read_index()
        for raw in raws:
            cik = raw.name.removesuffix(".json.gz")
            stamp = f"{cik}@{raw.stat().st_mtime_ns}"
            tickers = [t for t in names.get(cik, []) if index.get(t, {}).get("of") != stamp]
            if not tickers:
                continue
            image = image_path(raw)
            mark = mark_of(image.read_bytes()) if image.exists() else None
            for ticker in tickers:
                png = index_path().with_name(f"{ticker}.png")
                if mark is None:
                    png.unlink(missing_ok=True)
                else:
                    base.write_raw(png, mark)
                index[ticker] = {"of": stamp, "v": hashlib.sha256(mark).hexdigest()[:12] if mark else ""}
        base.write_raw(index_path(), json.dumps(index, sort_keys=True).encode("utf-8"))
        return []

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        raise base.SourceError(f"{NAME} has no history: a logo is what the source shows today")

    def dirty(self, ctx: base.RunContext):
        return dirty_set.CLEAN           # serves no table, so it never makes the market file build whole

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        index = read_index()
        marks = sum(1 for e in index.values() if e["v"])
        ctx.notes.append(f"{marks} of {len(index)} tickers read so far have a mark")
        asked = ctx.pending.get(NAME, 0)
        return {"dataset": NAME, "result": "changed" if asked else "unchanged", "source_as_of": as_of.isoformat(),
                "rows": marks, "added": asked, "removed": 0, "coverage": None}


DATASET = FinnhubLogo()
