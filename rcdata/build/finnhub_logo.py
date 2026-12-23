"""``finnhub/logo``: each Tier A company's logo, cut to the v2 symbol tile (#1858, contract §9.1).

One ``/stock/profile2`` request per due company through ``finnhub.get`` (its ticker in Finnhub's spelling), then the
image its ``logo`` names, from Finnhub's own file host and without the key. **Not identity:** nothing else of the
answer is kept. A company is asked again after ``DUE_DAYS``; the watch-list names go first, a run stops asking after
``RUN_BUDGET_S`` and the next one goes on.

A logo becomes a mark unless its trimmed aspect ratio is wider than :data:`MAX_ASPECT` (a wordmark, unreadable at 26
px). For such a name, and for one Finnhub has no logo of, two more sources are asked by ticker (avo, 23 Dec 2026), and
the answer is stored in its place: the public set ``nvstly/icons`` on GitHub (no key, CC BY-NC-SA 4.0), then Logo.dev's
square logo, where the set has none or a word wider than :data:`ICON_ASPECT`; that word is the mark until Logo.dev
gives a square one (avo, 23 Dec 2026, "Hepsini ayarla"). Neither source's ratio is limited. Logo.dev's free plan holds
250 logos a month and answers 402 after them, never a bill: the names left over are asked again after ``LATER_DAYS``.
A name with neither keeps its monogram, and a Logo.dev fault never fails the run. Where the icon set does not answer,
Logo.dev is not asked either, and a picture already held stays until its sources answer again.

The funds of ``my_universe`` are asked of Logo.dev alone (avo, 23 Dec 2026, "Butun tickerlarin logosunu bul"): Finnhub
has no logo of a fund, and Logo.dev answers with its issuer's, which is charged once per issuer and day. A watch-list
name in neither list is asked as a company is.

Raw: ``raw/finnhub/logo/<cik>.json.gz``, ``fund-<TICKER>`` for a fund, ``watch-<TICKER>`` for a watch-list name (when
and what was asked, and
``square``, which other source gave the image, or ``later``) and ``<cik>.img`` (the image as received).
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
import re
import time
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import duckdb
import httpx
from PIL import Image, ImageChops, ImageStat

from ...core import calendar, config, credentials
from ...core.identity.sources import norm_ticker
from . import base
from . import dirty as dirty_set
from . import finnhub

NAME = "finnhub/logo"
DUE_DAYS = 90
LATER_DAYS = 7                           # Logo.dev had no credit left or did not answer
FUND = "fund-"                           # the raw name of a fund: a trust's CIK is shared by all its funds
WATCH = "watch-"                         # the raw name of a watch-list name in neither list
MONOGRAM = frozenset({"NOW"})            # its square icon is unreadable at 26 px (avo, 23 Dec 2026)
FAIL_STREAK = 5
RUN_BUDGET_S = 20 * 60
IMAGE_PACE = (2, 1.0)                    # the file host names no limit: the politeness of the other keyless files
SQUARE = "logodev"
SQUARE_URL = "https://api.logo.dev/v2/brands/logo"
ICONS_URL = "https://raw.githubusercontent.com/nvstly/icons/main/ticker_icons/"
ICON_ASPECT = 3.5                        # a word as short as VISA (3.2) is read at 26 px and costs no credit
DARK = (43, 47, 54)                      # the ground of a logo drawn in white, on either theme
MAX_ASPECT = 2.2                         # contract §9.1
MARK_PX = 78                             # the 26 px tile at three device pixels
MAX_SIDE = 4096
MAX_BYTES = 2 * 1024 * 1024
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


def mark_of(data: bytes, max_aspect: float = MAX_ASPECT) -> bytes | None:
    """The tile's PNG of one logo file, or None: not a readable image, nothing drawn on it, or a wordmark."""
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as im:
            if max(im.size) > MAX_SIDE:
                return None
            im = im.convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    alpha = im.getchannel("A")
    drawn = alpha.point(lambda v: 255 if v > 127 else 0)
    light = alpha.getextrema()[0] < 255 and drawn.getbbox() and ImageStat.Stat(im.convert("L"), mask=drawn).mean[0] > 200
    flat = Image.new("RGB", im.size, DARK if light else "white")
    flat.paste(im, mask=alpha)
    ground = Image.new("RGB", flat.size, flat.getpixel((0, 0)))
    r, g, b = ImageChops.difference(flat, ground).split()
    box = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > INK else 0).getbbox()
    if box is None or (box[2] - box[0]) / (box[3] - box[1]) > max_aspect:
        return None
    flat.thumbnail((MARK_PX, MARK_PX), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    flat.save(out, "PNG")
    return out.getvalue()


def watched() -> set[str] | None:
    """The watch-list names in the spine's spelling (a list writes BRK.B, the spine BRK-B); None: lists unreadable."""
    from .. import read
    from . import finnhub_news
    try:
        return {norm_ticker(t) for t in finnhub_news.names()}
    except read.JobListUnreadable:
        return None


def companies() -> dict[str, list[str]]:
    """``{cik: tickers}`` of the companies, the ticker that is asked (the shortest) first, ``{fund-X: [X]}``, and
    ``{watch-X: [X]}`` of the watch-list names in neither."""
    from .. import read
    from .fundamentals import common
    funds = read.my_universe_tickers(("etf", "trust")) or ()
    out = {cik: sorted(ts, key=lambda t: (len(t), t))
           for cik, ts in common.tickers_by_cik(common.universe()).items()} | {FUND + t: [t] for t in funds}
    if not out:                          # no spine: every other name's mark would be pruned
        return out
    names = watched()
    if names is None:                    # the names asked before stay, or their marks would be pruned
        names = {p.name.removeprefix(WATCH).removesuffix(".json.gz") for p in raw_dir().glob(f"{WATCH}*.json.gz")}
    # a list also holds ^VIX and ES=F, which no source has a logo of and the door does not serve
    return out | {WATCH + t: [t] for t in names.difference(*out.values())
                  if re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,14}", t)}


def due(as_of: date, names: dict[str, list[str]]) -> list[str]:
    """The CIKs to ask on ``as_of``: watch-list names first, then never asked, then the longest ago;
    funds before companies, because one credit answers for all funds of an issuer."""
    first, out = watched() or set(), []
    for cik, tickers in names.items():
        raw = raw_dir() / f"{cik}.json.gz"
        held = base.read_raw_json(raw) if raw.exists() else {}
        day = date.fromisoformat(held["as_of"]) if held else date.min
        if (as_of - day).days >= (LATER_DAYS if held.get("square") == "later" else DUE_DAYS):
            out.append((first.isdisjoint(tickers), day, not cik.startswith(FUND), cik))
    return [cik for *_, cik in sorted(out)]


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
        return self._file(ctx, finnhub.PROVIDER, url, gone=(403, 404))

    def _file(self, ctx: base.RunContext, provider: str, url: str, params: dict | None = None,
              gone: tuple[int, ...] = (404,)) -> bytes | None:
        """One picture without any key, or None: a status in ``gone``, or more than ``MAX_BYTES``. Counted and logged as
        ``base.http_get`` counts and logs, but streamed, since that one holds any body in memory; one attempt."""
        pacers = ctx.pending.setdefault("_pacers_logo", {})
        if provider not in pacers:
            pacers[provider] = base.Pacer(*IMAGE_PACE, clock=ctx.clock, sleep=ctx.sleep)
        ctx.check_cap(provider)
        ctx.count(provider, calls=1, logged=True)
        pacers[provider].wait()
        started, status, result, body = time.monotonic(), None, "", bytearray()
        try:
            with ctx.http.stream("GET", url, params=params, follow_redirects=False) as r:
                status = r.status_code
                if status == 200:
                    for chunk in r.iter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            break
        except httpx.HTTPError as e:
            status, result = None, type(e).__name__
        base._log_http(ctx, provider, "GET", url, result or f"HTTP {status}", started)
        if status == 200:
            return bytes(body) if len(body) <= MAX_BYTES else None
        if status in gone:
            return None
        if base.counts_as_failure(status):
            ctx.count(provider, failures=1, logged=True)
        raise base.SourceError(f"{provider} {url}: {result or f'HTTP {status}'}", status=status,
                               transport=status is None)

    def _icon(self, ctx: base.RunContext, ticker: str) -> tuple[bool, bytes | None]:
        """``(answered, image)`` of ``nvstly/icons``, which writes BRK-B as BRKB; its faults never fail the run."""
        if ctx.pending.get("_icon_faults", 0) >= FAIL_STREAK:
            return False, None
        try:
            image = self._file(ctx, "github", f"{ICONS_URL}{ticker.replace('-', '')}.png")
        except base.SourceError:
            ctx.pending["_icon_faults"] = ctx.pending.get("_icon_faults", 0) + 1
            return False, None
        ctx.pending["_icon_faults"] = 0
        return True, image

    def _square(self, ctx: base.RunContext, ticker: str) -> tuple[str, bytes | None]:
        """``(state, image)`` of Logo.dev's square logo: ``held``, ``none`` (it has none) or ``later``."""
        from .fundamentals import recommendation
        key = credentials.key_for(SQUARE)
        if not key or ctx.pending.get("_logodev_stop"):
            return "later", None
        if "_pacer_logodev" not in ctx.pending:
            ctx.pending["_pacer_logodev"] = base.Pacer(*IMAGE_PACE, clock=ctx.clock, sleep=ctx.sleep)
        try:
            r = base.http_get(ctx, SQUARE, SQUARE_URL, {"ticker": recommendation.symbol_of(ticker)},
                              headers={"Authorization": f"Bearer {key}"}, keyed=True, accept=(404,), attempts=1,
                              follow_redirects=False, pacer=ctx.pending["_pacer_logodev"])
            if r.status_code == 404:
                ctx.pending["_logodev_faults"] = 0
                return "none", None
            if r.status_code != 200:
                return "later", None         # 202: Logo.dev is still reading the brand
            url = urlsplit(r.json()["data"]["url"])
            if url.scheme != "https" or url.hostname != "img.logo.dev":
                return "none", None
            # the address is signed: its query travels as params, which no log holds, and the key stays behind
            image = self._file(ctx, SQUARE, f"https://{url.hostname}{url.path}",
                               {**dict(parse_qsl(url.query)), "format": "png", "size": "256"})
            ctx.pending["_logodev_faults"] = 0       # only now: the lookup alone may answer while the pictures are down
            return ("held", image) if image else ("none", None)
        except base.SourceError as e:
            faults = ctx.pending["_logodev_faults"] = ctx.pending.get("_logodev_faults", 0) + 1
            if e.status in (401, 402, 403) or faults >= FAIL_STREAK:
                ctx.pending["_logodev_stop"] = True
                ctx.notes.append(f"Logo.dev answered {e.status or 'nothing'}: no more square logos this run")
            return "later", None
        except (AttributeError, KeyError, TypeError, ValueError):
            return "later", None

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
            raw, fund = raw_dir() / f"{cik}.json.gz", cik.startswith(FUND)
            prev = base.read_raw_json(raw) if raw.exists() else {}
            full = prev.get("full")          # the day Finnhub and the icon set last both answered
            owed = prev.get("square") == "later" and full and (as_of - date.fromisoformat(full)).days < DUE_DAYS
            logo, image, square, word = prev.get("logo") if owed else None, None, None, None
            try:
                if not fund and not owed:
                    logo, image = self._ask(ctx, names[cik][0])
            except base.SourceError as e:
                if e.status is None and not e.transport:
                    raise                # no key, the pace file, a cap: the run's fault, not the name's
                if e.transport or (e.status or 0) >= 500 or e.status == 429:
                    down.append(names[cik][0])
                    streak += 1
                    continue             # due again at once
            streak = 0
            full = full if owed else as_of.isoformat()
            if image is None or mark_of(image) is None:
                answered, icon = (True, None) if fund or owed else self._icon(ctx, names[cik][0])
                if icon and mark_of(icon, ICON_ASPECT):
                    square, image = "icon", icon
                elif not answered:
                    square, full = "later", None         # no Logo.dev credit for what the set may hold
                else:
                    square, held = self._square(ctx, names[cik][0])
                    word = icon if held is None and icon and mark_of(icon, float("inf")) else None
                    image = held or word or image
            path, kept = image_path(raw), None
            source = (prev.get("kept") or prev.get("square")) if path.exists() else None
            if path.exists() and (square == "later" and (source == "held" or not word)
                                  or square == "none" and owed and source == "icon"):
                kept = source            # the picture we hold stays, with where it is from
            elif image is not None:
                kept = "icon" if word else None
                base.write_raw(path, image)
            else:
                path.unlink(missing_ok=True)
            images += path.exists()
            base.write_raw_json(raw, {"cik": cik, "ticker": names[cik][0], "as_of": as_of.isoformat(), "logo": logo,
                                      "square": square, "kept": kept, "full": full,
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
            # both other sources' pictures are taken as they are: a word on them is what the brand shows small
            held = base.read_raw_json(raw)
            limit = float("inf") if (held.get("kept") or held.get("square")) in ("held", "icon") else MAX_ASPECT
            mark = mark_of(image.read_bytes(), limit) if image.exists() else None
            for ticker in tickers:
                png = index_path().with_name(f"{ticker}.png")
                if mark is None or ticker in MONOGRAM:
                    png.unlink(missing_ok=True)
                else:
                    base.write_raw(png, mark)
                index[ticker] = {"of": stamp, "v": hashlib.sha256(mark).hexdigest()[:12]
                                 if mark and ticker not in MONOGRAM else ""}
        listed = {t for ts in names.values() for t in ts}
        for gone in set(index) - listed if listed else ():      # its ticker may be another company's next
            index_path().with_name(f"{gone}.png").unlink(missing_ok=True)
            del index[gone]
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
