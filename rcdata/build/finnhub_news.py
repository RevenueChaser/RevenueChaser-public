"""Finnhub's market news and company news (#1857, market 9): two datasets on the Finnhub client of #1854.

``finnhub/market_news`` (hourly) asks ``/news`` once a category of :data:`CATEGORIES` with that category's own
``minId``: the largest story id already in its raw files, read from their names, so there is no stored cursor and it
moves only when a file was written. The source answers the newest :data:`PAGE` stories above ``minId`` and nothing
older (measured 10 Dec 2026), so a full page, after a gap or as a category's first answer, means older stories were
never served: issue ``window_lost``, and the run goes on. Served as ``market_news``; the News pass copies it into its
Market lane.

``finnhub/company_news`` (daily) asks ``/company-news`` once a name of the watch lists the News board reads, from the
day of the name's last stored answer (at most :data:`BACK_DAYS` back) to the run's day. The source cuts an answer at
about 250 stories, newest first, so an answer of :data:`CUT` or more is asked again one day at a time. A name is
asked once a day; a run stops asking at :data:`RUN_BUDGET_S` and the names left are first the next day. An empty
answer is a stored file (the name is not first for ever); a name the source refuses waits :data:`REFUSED_DAYS`.
Served as ``company_news``, which only the list a click on a name opens reads: never a lane, never the reading.

Both served tables hold the stories published in the last :data:`SERVED_DAYS`; every Parquet day is kept. A story
is its headline, publisher, time, URL and the source's summary: the article is never fetched. Terms:
``build/finnhub.py`` (no value from here goes into this repository).

Raw: ``raw/finnhub/market_news/<day>/<category>-<largest id>.json.gz``,
``raw/finnhub/company_news/<day>/<TICKER>.json.gz`` (``<TICKER>.refused.json.gz`` for a refusal).
Parquet: ``parquet/finnhub/<market_news|company_news>/date=<day>/part-0.parquet``, the day being the fetch day.
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb

from ...core import calendar
from . import base
from . import dirty as dirty_set
from . import finnhub
from . import partitions

MARKET, COMPANY = "finnhub/market_news", "finnhub/company_news"
MARKET_TABLE, COMPANY_TABLE = "market_news", "company_news"
CATEGORIES = ("general", "merger")
PAGE = 100                    # the source's limit on one /news answer
CUT = 240                     # a /company-news answer this long is taken as cut (the limit is about 250)
BACK_DAYS = 7
SERVED_DAYS = 7
REFUSED_DAYS = 7
RUN_BUDGET_S = 15 * 60
FAIL_STREAK = 5
REFUSED = ".refused"
#: The watch lists whose names are asked: ``module_news.headlines.LISTS``, which a test holds equal to this.
LISTS = ("", "stock", "news")
# ``publisher``, not ``source`` (the provider, as everywhere) and not ``status`` (``rcdata.read`` stamps its own).
_STORY = [("news_id", "BIGINT"), ("published_at", "DOUBLE"), ("headline", "TEXT"), ("publisher", "TEXT"),
          ("url", "TEXT"), ("summary", "TEXT")]
_STAMPS = [("source", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
MARKET_SCHEMA = [("category", "TEXT"), *_STORY, *_STAMPS]
COMPANY_SCHEMA = [("ticker", "TEXT"), *_STORY, *_STAMPS]
MARKET_KEY, COMPANY_KEY = ("category", "news_id"), ("ticker", "news_id")


def stories(items) -> tuple[list[dict], int]:
    """``(the stories of one answer, how many items were left out)``: an item needs a whole-number id, a time and
    a headline with a word in it."""
    out, bad = {}, 0
    for it in items if isinstance(items, list) else []:
        news_id, at = (it.get("id"), it.get("datetime")) if isinstance(it, dict) else (None, None)
        headline = str(it.get("headline") or "").strip() if isinstance(it, dict) else ""
        if (isinstance(news_id, bool) or not isinstance(news_id, int) or isinstance(at, bool)
                or not isinstance(at, (int, float)) or at <= 0 or not headline):
            bad += 1
            continue
        out[news_id] = {"news_id": news_id, "published_at": float(at), "headline": headline,
                        "publisher": str(it.get("source") or "").strip() or None,
                        "url": str(it.get("url") or "").strip() or None,
                        "summary": str(it.get("summary") or "").strip() or None}
    return list(out.values()), bad


def _raw(name: str) -> Path:
    return base.raw_root() / name


def _parquet(name: str) -> Path:
    return base.parquet_root() / name


def _days(name: str) -> list[Path]:
    root = _raw(name)
    return sorted(d for d in root.iterdir() if d.is_dir()) if root.is_dir() else []


def _unbuilt(name: str) -> list[Path]:
    """The raw files of every day whose Parquet is missing or older than its newest raw file (a stopped run's
    answers are taken by the next run's Parquet step)."""
    out: list[Path] = []
    for folder in _days(name):
        raws = sorted(folder.glob("*.json.gz"))
        parquet = _parquet(name) / f"date={folder.name}" / "part-0.parquet"
        if raws and (not parquet.exists() or parquet.stat().st_mtime < max(r.stat().st_mtime for r in raws)):
            out.extend(raws)
    return out


def _json(r, what: str):
    try:
        return json.loads(r.content.decode("utf-8-sig"))
    except ValueError as e:
        raise base.SourceError(f"{what}: not JSON ({e})") from e


class _News:
    """What the two datasets share: a Parquet file a fetch day, a served table of the last days, reloaded whole."""
    kind = "market"
    providers = (finnhub.PROVIDER,)
    starts_by_hand = True                # a new dataset starts by hand (decision F4)
    backfill_needs_from = False
    name: str
    table: str
    schema: list[tuple[str, str]]
    key: tuple[str, ...]

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def rows_of(self, doc: dict) -> tuple[list[dict], int]:
        raise NotImplementedError

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for day in sorted({raw.parent.name for raw in raws}):
            by_key, bad = {}, 0
            for raw in sorted((_raw(self.name) / day).glob("*.json.gz")):
                try:
                    doc = base.read_raw_json(raw)
                    rows, n = self.rows_of(doc)
                    stamps = {"source": finnhub.PROVIDER, "source_as_of": date.fromisoformat(day),
                              "fetched_at": float(doc["fetched_at"]), "run_id": doc["run_id"]}
                except Exception as e:  # noqa: BLE001 - one bad file must not hold the day's Parquet back for ever
                    ctx.issue("raw_unreadable", f"{day}/{raw.name}", f"{type(e).__name__}: left out of the day")
                    continue
                bad += n
                for r in rows:
                    by_key[tuple(r[k] for k in self.key)] = {**r, **stamps}
            if bad:
                ctx.issue("bad_story", day, f"{bad} items without an id, a time or a headline")
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", self.schema, list(by_key.values()))
                out.append(base.write_parquet(con, f"SELECT * FROM rows ORDER BY {', '.join(self.key)}",
                                              _parquet(self.name) / f"date={day}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        raise base.SourceError(f"{self.name} has no back-read (#1857: none is built)")

    def dirty(self, ctx: base.RunContext):
        """A window of days, a story a key across them: reloaded whole by every build, on the live copy too."""
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        if partitions.dirty_keys(ctx, self.name) is None and not partitions._everything(ctx, self.name):
            cols = ", ".join(f'"{c}" {t}' for c, t in self.schema)
            con.execute(f"CREATE TABLE {self.table} ({cols}, PRIMARY KEY ({', '.join(self.key)}))")
        else:
            con.execute(f"DELETE FROM {self.table}")
        as_of = ctx.as_of or self.default_as_of()
        since = datetime.combine(as_of - timedelta(days=SERVED_DAYS), datetime.min.time(), timezone.utc).timestamp()
        # A fetch day is a New York day and ``since`` is a UTC midnight, so the window's first hours were fetched on
        # the New York day before it (#2250 SC007-P3-K6); no older fetch day can hold a story of the window.
        files = [p for p in sorted(_parquet(self.name).glob("date=*/part-0.parquet"))
                 if p.parent.name.split("=", 1)[1] >= (as_of - timedelta(days=SERVED_DAYS + 1)).isoformat()]
        if files:
            names = ", ".join(f'"{c}"' for c, _ in self.schema)
            listed = ", ".join(base.sql_path(p) for p in files)
            con.execute(f"INSERT INTO {self.table} SELECT {names} FROM read_parquet([{listed}], union_by_name = true) "
                        f"WHERE published_at >= {since} QUALIFY row_number() OVER "
                        f"(PARTITION BY {', '.join(self.key)} ORDER BY fetched_at DESC) = 1")
        return {self.table: int(con.execute(f"SELECT count(*) FROM {self.table}").fetchone()[0])}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = [c for c, _ in self.schema if c not in ("fetched_at", "run_id", "source_as_of")]
        added, removed = base.compare_with_live(con, self.kind, self.table, cols)
        rows = int(con.execute(f"SELECT count(*) FROM {self.table}").fetchone()[0])
        return {"dataset": self.name, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (ctx.as_of or self.default_as_of()).isoformat(), "rows": rows, "added": added,
                "removed": removed, "coverage": None}


def cursor(category: str) -> int:
    """The largest story id in ``category``'s raw files, from their names; 0 before the first."""
    ids = [0]
    for p in _raw(MARKET).glob(f"*/{category}-*.json.gz"):
        try:
            ids.append(int(p.name[len(category) + 1:].split(".", 1)[0]))
        except ValueError:
            continue
    return max(ids)


class MarketNews(_News):
    name, table, schema, key = MARKET, MARKET_TABLE, MARKET_SCHEMA, MARKET_KEY
    tables = (MARKET_TABLE,)
    cadence = "hourly"

    def rows_of(self, doc: dict) -> tuple[list[dict], int]:
        rows, bad = stories(doc["items"])
        return [{"category": doc["category"], **r} for r in rows], bad

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        new = 0
        for category in CATEGORIES:
            after = cursor(category)
            r = finnhub.get(ctx, "/news", {"category": category, **({"minId": after} if after else {})})
            items = _json(r, f"{MARKET} {category}")
            if not isinstance(items, list):
                raise base.SourceError(f"{MARKET} {category}: the answer is not a list")
            # The ids of one answer are in no order: the largest, never the last.
            fresh = [it for it in items if isinstance(it, dict) and isinstance(it.get("id"), int)
                     and not isinstance(it.get("id"), bool) and it["id"] > after]
            if not fresh:
                continue
            if len(items) >= PAGE:              # a category's first answer too (#2273 item 19)
                where = f"after id {after}" if after else "as the first answer"
                ctx.issue("window_lost", category, f"a full page of {len(items)} stories {where}: the source serves "
                          f"only its newest {PAGE}, the older stories were not served")
            top = max(it["id"] for it in fresh)
            base.write_raw_json(_raw(MARKET) / as_of.isoformat() / f"{category}-{top}.json.gz",
                                {"category": category, "as_of": as_of.isoformat(), "fetched_at": time.time(),
                                 "run_id": ctx.run_id, "items": fresh})
            new += len(fresh)
        ctx.notes.append(f"{new} new market stories")
        return _unbuilt(MARKET)


def names() -> list[str]:
    """The names of the watch lists the News board reads, sorted, no repeats. Strict: an unreadable list raises."""
    from .. import read
    return sorted({str(t).upper() for kind in LISTS for t in read.job_list(kind) if t})


def newest() -> dict[str, tuple[date, bool]]:
    """Each name's newest raw file: its day and whether it was a refusal."""
    out: dict[str, tuple[date, bool]] = {}
    for folder in _days(COMPANY):
        try:
            day = date.fromisoformat(folder.name)
        except ValueError:
            continue
        for p in folder.glob("*.json.gz"):
            stem = p.name[:-len(".json.gz")]
            out[stem.removesuffix(REFUSED)] = (day, stem.endswith(REFUSED))
    return out


def due(as_of: date) -> list[tuple[str, date | None]]:
    """``(name, the day of its last answer)`` of the names to ask on ``as_of``: never asked first, then the longest
    ago. A name answered today is done; a refused one waits ``REFUSED_DAYS``."""
    seen, out = newest(), []
    for name in names():
        day, refused = seen.get(name, (None, False))
        if day is None or (as_of - day).days >= (REFUSED_DAYS if refused else 1):
            out.append((day or date.min, name, None if refused else day))
    return [(name, last) for _, name, last in sorted(out, key=lambda t: (t[0], t[1]))]


class CompanyNews(_News):
    name, table, schema, key = COMPANY, COMPANY_TABLE, COMPANY_SCHEMA, COMPANY_KEY
    tables = (COMPANY_TABLE,)
    cadence = "daily"

    def rows_of(self, doc: dict) -> tuple[list[dict], int]:
        if doc.get("refused") or not isinstance(doc.get("items"), list):
            return [], 0
        rows, bad = stories(doc["items"])
        return [{"ticker": doc["ticker"], **r} for r in rows], bad

    def _ask(self, ctx: base.RunContext, symbol: str, start: date, end: date) -> tuple[list | None, str | None, bool]:
        """``(answer, refusal, outage)`` of one name and span. A ``ProviderStop`` (429, 401, 403) is not caught."""
        try:
            r = finnhub.get(ctx, "/company-news", {"symbol": symbol, "from": start.isoformat(),
                                                   "to": end.isoformat()})
        except base.SourceError as e:
            if e.status is None and not e.transport:
                raise                                # no key, the pace file, a cap: the run's fault, not the name's
            if e.transport or (e.status or 0) >= 500:
                return None, f"finnhub HTTP {e.status or 'transport'}", True
            return None, f"finnhub HTTP {e.status}", False
        try:
            body = json.loads(r.content.decode("utf-8-sig"))
        except ValueError:
            return None, "the answer is not JSON", False
        return (body, None, False) if isinstance(body, list) else (None, "the answer is not a list", False)

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        todo = due(as_of)
        folder = _raw(COMPANY) / as_of.isoformat()
        started, asked, answered, refused, down, streak, why = ctx.clock(), 0, 0, 0, [], 0, ""
        for name, last in todo:
            if streak >= FAIL_STREAK:
                why = f"{FAIL_STREAK} failures in a row"
                break
            if ctx.clock() - started >= RUN_BUDGET_S:
                why = f"the run's budget of {RUN_BUDGET_S // 60} minutes"
                break
            symbol = name.replace("-", ".")
            start = max(last or date.min, as_of - timedelta(days=BACK_DAYS))
            items, refusal, outage = self._ask(ctx, symbol, start, as_of)
            asked += 1
            if items is not None and len(items) >= CUT:
                # Cut by the source, newest first: each day of the span on its own, what answers is kept.
                for n in range((as_of - start).days + 1):
                    more = self._ask(ctx, symbol, start + timedelta(days=n), start + timedelta(days=n))[0]
                    items += more or []
            if outage:
                down.append(name)
                streak += 1
                ctx.issue("fetch_failed", name, refusal)
                continue
            streak = 0
            doc = {"ticker": name, "symbol": symbol, "from": start.isoformat(), "as_of": as_of.isoformat(),
                   "fetched_at": time.time(), "run_id": ctx.run_id, "items": items, "refused": refusal}
            if refusal:
                refused += 1
                ctx.issue("fetch_failed", name, f"{refusal}; asked again in {REFUSED_DAYS} days")
                base.write_raw_json(folder / f"{name}{REFUSED}.json.gz", doc)
                continue
            answered += 1
            (folder / f"{name}{REFUSED}.json.gz").unlink(missing_ok=True)
            base.write_raw_json(folder / f"{name}.json.gz", doc)
        if down and not answered and not refused:
            raise base.SourceError(f"finnhub company news: every request failed ({len(down)}, first {down[0]})")
        ctx.notes.append(f"{asked} names asked: {answered} answered, {refused} refused, {len(down)} failed"
                         + (f"; {len(todo) - asked} not asked: {why}, the next run goes on" if why else ""))
        return _unbuilt(COMPANY)


MARKET_DATASET, COMPANY_DATASET = MarketNews(), CompanyNews()
