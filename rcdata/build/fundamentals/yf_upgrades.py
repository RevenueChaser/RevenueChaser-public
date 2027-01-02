"""``yfinance/upgrades``: every dated analyst action Yahoo lists for a company, with the price targets (#3449).

``core/providers/yfinance.get_upgrades_downgrades`` answers a company's whole history in one read (measured 31 Dec 2026:
NVDA 984 actions since September 2019): the second it was published, the firm, the grade before and after, the kind of
action, and since Yahoo has them the price target before and after. It answers nothing for a company that left the
market, so this history starts complete only for the companies listed on the first run and keeps what they had later.

**Due** is read from the raw tree: a company with no answer, or whose newest one is ``REFRESH_DAYS`` old, the longest
without one first, and after them the names whose last try failed, the oldest failure first. A run asks ``RUN_COMPANIES`` at most, and none after
``RUN_BUDGET_S``; the next day's run goes on. That is a share of the week's round, not a pace: Yahoo publishes no limit and
avo removed ours (23 Nov 2026, #1473). It is there because the first run asked 3,515 companies in 378 seconds (31 Dec 2026) and Yahoo
then refused this address, which the store's other Yahoo readers use too.

**Yahoo refuses.** The first failure in the words of a throttle (``THROTTLED``) ends the run: nothing more is asked, and the
name stays due.

**A failed name.** After ``FAIL_STREAK`` other failures in a row, and at the end of a run whose last names failed, ``PROBE``
is asked, a company Yahoo is known to list. If it answers, the failures are the names' own: each is parked with a
``.refused`` raw file, asked again after ``REFRESH_DAYS``, and the run goes on. If not, the run stops and its last names stay
due. A run without one answer fails.

Raw: ``raw/yfinance/upgrades/<as-of>/<ticker>.json.gz`` (``<ticker>.refused.json.gz``). Parquet:
``parquet/yfinance/upgrades/date=<as-of>/part-0.parquet`` holds only the rows that differ from the newest the
earlier days hold, because an answer repeats the whole history: so ``source_as_of`` is the day this store first saw a row as it stands, and a row
Yahoo later drops stays. Staging: ``stg_yf_upgrades``. Served: ``analyst_action`` (``tables.py``).
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime
from pathlib import Path

import duckdb

from ....core import calendar
from ... import ops, retried_issues
from .. import base
from .. import dirty as dirty_set
from . import KIND, common, estimates

NAME = "yfinance/upgrades"
PROVIDER = "yfinance"
STAGING = "stg_yf_upgrades"
REFRESH_DAYS = 7
FAIL_STREAK = 10
RUN_COMPANIES = 1_200                # five runs a week cover 5,200 companies
RUN_BUDGET_S = 20 * 60
PROBE = "NVDA"
THROTTLED = re.compile(r"too many requests|rate.?limit|invalid crumb|\b(?:401|429)\b", re.I)
RETRIED_KINDS = ("fetch_failed",)
REFUSED = ".refused"

TEXTS = ("firm", "to_grade", "from_grade", "action", "target_action")
TARGETS = ("target", "prior_target")
#: What makes a row the row it is: two answers that agree on all of it are one row.
VALUES = ("cik", "graded_at", *TEXTS, *TARGETS)
SCHEMA = ([("cik", "TEXT"), ("ticker", "TEXT"), ("graded_at", "TIMESTAMP")] + [(c, "TEXT") for c in TEXTS]
          + [(c, "DOUBLE") for c in TARGETS]
          + [("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")])


def day_dir(as_of: date | str) -> Path:
    return common.raw_dir(NAME) / str(as_of)


def _days() -> list[Path]:
    root = common.raw_dir(NAME)
    return sorted(d for d in root.iterdir() if d.is_dir()) if root.is_dir() else []


def newest() -> dict[str, date]:
    """The day each ticker was last asked and answered or parked. One listing a day folder."""
    return {p.name.removesuffix(".json.gz").removesuffix(REFUSED): date.fromisoformat(folder.name)
            for folder in _days() for p in folder.glob("*.json.gz")}


def due(as_of: date) -> list[tuple[str, str]]:
    """``(cik, ticker)`` of the companies to ask on ``as_of``: never asked first, then the longest ago; those whose last
    try failed come after all others, the oldest failure first, so that one name Yahoo keeps refusing holds no other back."""
    seen = newest()
    tried: dict[str, int] = {}                          # ticker -> its newest open failure, a running number
    for row in ops.open_issues_of_kind(NAME, "fetch_failed", limit=100_000):
        tried.setdefault(row["key"], row["id"])
    out = [(tried.get(ticker, 0), seen.get(ticker, date.min), ticker, cik) for cik, ticker in estimates.companies()]
    return [(cik, ticker) for _, day, ticker, cik in sorted(out)
            if day == date.min or (as_of - day).days >= REFRESH_DAYS]


def rows_of(doc: dict) -> tuple[list[dict], int]:
    """One raw answer's rows, and how many of its items have no moment."""
    rows, bad = [], 0
    stamps = {"cik": common.norm_cik(doc["cik"]), "ticker": doc["ticker"], "fetched_at": float(doc["fetched_at"]),
              "source_as_of": date.fromisoformat(doc["as_of"]), "run_id": doc["run_id"]}
    for r in doc.get("rows") or []:
        try:
            graded_at = datetime.fromisoformat(r["graded_at"])
        except (KeyError, TypeError, ValueError):
            bad += 1
            continue
        rows.append({**stamps, "graded_at": graded_at, **{c: r.get(c) for c in TEXTS + TARGETS}})
    return rows, bad


def _unbuilt() -> list[Path]:
    """The raw files of every day whose Parquet is missing or older than its newest raw file (a run a stop ended)."""
    out: list[Path] = []
    for folder in _days():
        raws = sorted(folder.glob("*.json.gz"))
        parquet = common.parquet_dir(NAME) / f"date={folder.name}" / "part-0.parquet"
        if raws and (not parquet.exists() or parquet.stat().st_mtime < max(r.stat().st_mtime for r in raws)):
            out.extend(raws)
    return out


class YahooUpgrades:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables: tuple[str, ...] = ()
    feeds = ("analyst_action",)
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        from ....core.providers import yfinance as yf_provider
        todo, folder = due(as_of), day_dir(as_of)
        started, asked, answered, empty, failed, why = ctx.clock(), 0, 0, 0, [], ""
        streak: list[tuple[str, dict]] = []             # the failures since the last answer, not yet the names' own
        refusing = False

        def ask(ticker: str):
            ctx.check_cap(PROVIDER)
            ctx.count(PROVIDER, calls=1)
            with yf_provider.spend_owned_by_caller():
                res = yf_provider.get_upgrades_downgrades(ticker)
            if res.status != "ok":
                ctx.count(PROVIDER, failures=1)
            return res

        def park() -> None:
            for ticker, doc in streak:
                base.write_raw_json(folder / f"{ticker}{REFUSED}.json.gz", doc)
            streak.clear()

        def settle() -> bool:
            """Whether Yahoo answers at all; then the open failures are the names' own."""
            res = ask(PROBE)
            if res.status == "ok" and res.data:
                park()
                return True
            return False

        for cik, ticker in todo:
            if asked >= RUN_COMPANIES:
                why = f"{RUN_COMPANIES:,} companies are a run's share"
                break
            if ctx.clock() - started >= RUN_BUDGET_S:
                why = f"the run's budget of {RUN_BUDGET_S // 60} minutes"
                break
            res = ask(ticker)
            asked += 1
            retried_issues.tried(ctx, ticker)
            doc = {"ticker": ticker, "cik": cik, "as_of": as_of.isoformat(), "fetched_at": time.time(),
                   "run_id": ctx.run_id}
            if res.status != "ok":
                failed.append(ticker)
                error = str((res.error or {}).get("error"))
                retried_issues.issue(ctx, "fetch_failed", ticker, f"yfinance upgrades_downgrades: {error}")
                if THROTTLED.search(error):
                    ctx.count(PROVIDER, http_429=int("401" not in error))
                    refusing, why = True, f"Yahoo refused {ticker} as one request too many"
                    break
                streak.append((ticker, {**doc, "refused": error}))
                if len(streak) >= FAIL_STREAK and not settle():
                    refusing, why = True, f"{FAIL_STREAK} failures in a row, and {PROBE} failed too"
                    break
                continue
            park()
            answered += 1
            empty += not res.data
            (folder / f"{ticker}{REFUSED}.json.gz").unlink(missing_ok=True)
            base.write_raw_json(folder / f"{ticker}.json.gz", {**doc, "rows": res.data})
        if streak and not refusing and not settle():
            refusing, why = True, why or f"{PROBE} failed too"
        if refusing and not answered:
            raise base.SourceError(f"yfinance upgrades: every request failed ({len(failed)}, first {failed[0]})"
                                   + (f"; {why}, {len(todo) - asked} not asked" if why else ""))
        retried_issues.resolve(ctx, NAME, RETRIED_KINDS)
        ctx.notes.append(f"{asked} companies asked in {ctx.clock() - started:.0f} s: {answered} answered ({empty} without an action), "
                         f"{len(failed)} failed"
                         + (f"; {len(todo) - asked} not asked: {why}, the next run goes on" if why else "")
                         + ("" if todo else f"; every company asked within {REFRESH_DAYS} days"))
        return _unbuilt()

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # Yahoo serves the whole history in one answer: a backfill is the weekly rule at its end day.
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out, root = [], common.parquet_dir(NAME)
        for day in sorted({raw.parent.name for raw in raws}):
            rows, bad = [], 0
            for raw in sorted(day_dir(day).glob("*.json.gz")):
                doc = base.read_raw_json(raw)
                if doc.get("refused"):
                    continue
                found, n = rows_of(doc)
                rows.extend(found)
                bad += n
            if bad:
                ctx.issue("bad_row", day, f"{bad} actions without a day that can be read")
            earlier = [p for p in sorted(root.glob("date=*/part-0.parquet")) if p.parent.name[len("date="):] < day]
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, rows)
                # An answer may hold one firm's action of one second twice with other values: one of them, always the
                # same one and the one ``analyst_action`` would serve, or the pair would look new every week.
                one = ", ".join(f'"{c}"' for c in TEXTS + TARGETS)
                new = ""
                if earlier:
                    same = " AND ".join(f'o."{c}" IS NOT DISTINCT FROM r."{c}"' for c in VALUES)
                    held = ", ".join(base.sql_path(p) for p in earlier)
                    # Against each action's newest stored version: a value that goes back to an older one is news.
                    new = f"""WHERE NOT EXISTS (SELECT 1 FROM (
                        SELECT * FROM read_parquet([{held}])
                        QUALIFY row_number() OVER (PARTITION BY cik, graded_at, firm
                                                   ORDER BY source_as_of DESC, fetched_at DESC, {one}) = 1) o WHERE {same})"""
                out.append(base.write_parquet(con, f"""SELECT * FROM (SELECT * FROM rows QUALIFY row_number() OVER
                    (PARTITION BY cik, graded_at, firm ORDER BY fetched_at DESC, {one}) = 1) r {new}
                    ORDER BY cik, graded_at, firm""",
                                              root / f"date={day}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    def dirty(self, ctx: base.RunContext):
        """Not partitioned by company: reloaded whole by every build, on the live copy too."""
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        common.stage_glob(con, STAGING, SCHEMA, common.parquet_dir(NAME), "date=*/part-0.parquet")
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["cik", *VALUES[1:]]
        added, removed = common.compare_live(con, f"SELECT {', '.join(cols)} FROM analyst_action", "analyst_action",
                                             cols)
        tier_a = con.execute("SELECT count(DISTINCT cik) FROM fundamental_company").fetchone()[0]
        have = con.execute("SELECT count(DISTINCT cik) FROM analyst_action "
                           "WHERE cik IN (SELECT cik FROM fundamental_company)").fetchone()[0]
        as_of = con.execute(f"SELECT max(source_as_of) FROM {STAGING}").fetchone()[0]
        ctx.notes.append(f"{have} of {tier_a} Tier A companies have a dated analyst action")
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (as_of or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": common.count(con, "analyst_action"), "added": added, "removed": removed,
                "coverage": round(have / tier_a, 4) if tier_a else None}


DATASET = YahooUpgrades()
