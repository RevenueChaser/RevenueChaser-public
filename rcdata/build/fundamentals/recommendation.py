"""``finnhub/recommendation``: the monthly analyst rating counts per Tier A company (#1856).

One request per due company (``/stock/recommendation`` through ``finnhub.get``: the shared pace file, the hard stops
and the key header of #1854), for its shortest ticker in Finnhub's spelling (:func:`symbol_of`). The answer is the
last four months, each with five counts: strong buy, buy, hold, sell, strong sell. The source keeps no more than
that and cannot be back-filled, so the history is what this dataset has asked since its first run.

**Due** is read from the raw tree, never from the served table or a row's ``period``: a company with no answer
file, or whose newest one is ``DUE_DAYS`` old. The cadence is daily and the 30-day rule is each company's own, as
``yfinance/estimates`` does with 7: a whole sweep is about 5,300 calls at the pacer's 1.1 s, more than a fetch may
hold, so a run stops asking after ``RUN_BUDGET_S`` and the next day's run goes on (plan of 9 Dec 2026, 1b).

**Whose answer.** The source answers many companies under another symbol than the one asked: another share class of
ours (``GOOG`` -> ``GOOGL``), or the listing at home (``TSM`` -> ``2330.TW``), one name in nine of the run of 25 Dec
2026. Such an answer is taken for a ticker of the same CIK, or when the source's own profile of the asked symbol names
that symbol and the SEC's company name (:func:`same_name`); one more request, for those names only.

**A failed name** is one of two things. The source refuses it (a 4xx that is no stop, a body that is no list, an
answer for another symbol): an issue and a ``.refused`` raw file, asked again after ``REFUSED_DAYS``, and it ends no
run. Or the source is down (5xx or transport after the client's retries): an issue, no file, due at once, and
``FAIL_STREAK`` of them in a row end the run. A run where every request failed is a failed run. An empty list is an
answer (no analyst covers the name): parked like any other, no issue.

Raw: ``raw/finnhub/recommendation/<as-of>/<cik>.json.gz`` (``<cik>.refused.json.gz`` for a refusal), keyed by CIK
so two companies never share a file. Parquet: ``parquet/finnhub/recommendation/date=<as-of>/part-0.parquet``,
rewritten from the day's raw files, every day kept. Staging: ``stg_fh_recommendation``, every snapshot.

Served: ``recommendation_trend`` (``tables.py``): for each company and month the newest answer whose five counts are
all valid, so a later bad or empty answer never replaces a good month.
"""
from __future__ import annotations

import json
import time
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.identity.names import norm_name
from ... import retried_issues
from .. import base, finnhub
from .. import dirty as dirty_set
from . import KIND, common, estimates

NAME = "finnhub/recommendation"
STAGING = "stg_fh_recommendation"
DUE_DAYS = 30
REFUSED_DAYS = 7
#: The last day the refusals knew the asked symbol alone (:func:`same_listing`). A run after it asks those of that day
#: or before without waiting their week, ahead of the names never asked.
OLD_RULE_UNTIL = date(2026, 12, 27)
FAIL_STREAK = 5
RUN_BUDGET_S = 20 * 60
#: The kinds a later run that asks the same company again closes (``retried_issues``).
RETRIED_KINDS = ("fetch_failed",)
REFUSED = ".refused"

#: From this likeness on, two company names are one company's (:func:`same_name`). Of the 153 answers of 25 Dec 2026
#: that no ticker of ours explained, 142 stood above 0.81 and the other 11 at 0.67 or less. Not
#: ``names.name_score``: it calls a name that contains the other the same (Oracle, Oracle Financial Services Software).
NAME_MIN = 0.8
#: The companies' own names where the SEC's list has a translation or another form, by the ticker we ask. Each was read
#: by hand on 25 Dec 2026; a new one is added the same way, from the open issue that names both, never by a lower bar.
#: QVCG is left out on purpose: the source calls it "Old QVC Group", which may be the company before its restructuring.
OWN_NAMES = {
    "ASR": "Grupo Aeroportuario del Sureste SAB de CV",
    "CRESY": "Cresud SACIF y A",
    "DB": "Deutsche Bank AG",
    "ELPC": "Companhia Paranaense de Energia",
    "FMX": "Fomento Economico Mexicano SAB de CV",
    "LND": "BrasilAgro Companhia Brasileira de Propriedades Agricolas",
    "PAC": "Grupo Aeroportuario del Pacifico SAB de CV",
    "SID": "Companhia Siderurgica Nacional SA",
    "TLK": "PT Telkom Indonesia (Persero) Tbk",
    "UGP": "Ultrapar Participacoes SA",
}

#: Finnhub's field -> our column, in the served order.
COUNTS = {"strongBuy": "strong_buy", "buy": "buy", "hold": "hold", "sell": "sell", "strongSell": "strong_sell"}
SCHEMA = ([("cik", "TEXT"), ("ticker", "TEXT"), ("period", "DATE")] + [(c, "INTEGER") for c in COUNTS.values()]
          + [("valid", "BOOLEAN"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")])


def symbol_of(ticker: str) -> str:
    """``ticker`` as Finnhub spells it: upper case, a share class after a dot (``BRK-B`` -> ``BRK.B``)."""
    return str(ticker).strip().upper().replace("-", ".")


def same_listing(asked: str, answered) -> bool:
    """Whether an answer's ``symbol`` is the name that was asked. The source answers a company listed at home and
    in the US under its home listing (``RY`` -> ``RY.TO``, ``SAP`` -> ``SAP.DE``; measured 10 Dec 2026, about one
    name in ten of the first run), which is the same company's ratings; any other symbol is another name's."""
    return answered is None or answered == asked or str(answered).startswith(asked + ".")


def same_name(ours, theirs) -> bool:
    """Whether two company names are one company's: their content words, in any order, read nearly the same."""
    a, b = (" ".join(sorted(w for w in norm_name(name) if len(w) > 1)) for name in (ours, theirs))
    return bool(a and b) and SequenceMatcher(None, a, b).ratio() >= NAME_MIN


def _count(value) -> int | None:
    """A whole number at or above 0 (``3`` or ``3.0``), else None: never 0 for a value that is missing or bad."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value < 0 or value != int(value):
        return None
    return int(value)


def rows_of(items: list) -> tuple[list[dict], int]:
    """The months of one answer and how many of its items carry a bad month or count. A month with a bad count is
    kept with ``valid`` false (the snapshot says what the source sent); an item with no day is left out."""
    rows, bad = [], 0
    for it in items:
        try:
            period = date.fromisoformat(str(it.get("period") or "")[:10]) if isinstance(it, dict) else None
        except ValueError:
            period = None
        if period is None:
            bad += 1
            continue
        counts = {col: _count(it.get(field)) for field, col in COUNTS.items()}
        valid = all(v is not None for v in counts.values())
        bad += not valid
        rows.append({"period": period, **counts, "valid": valid})
    return rows, bad


def _days() -> list[Path]:
    root = common.raw_dir(NAME)
    return sorted(d for d in root.iterdir() if d.is_dir()) if root.is_dir() else []


def newest() -> dict[str, tuple[date, bool]]:
    """Each company's newest answer file: its day and whether it was a refusal. One listing a day folder."""
    out: dict[str, tuple[date, bool]] = {}
    for folder in _days():
        try:
            day = date.fromisoformat(folder.name)
        except ValueError:
            continue
        for p in folder.glob("*.json.gz"):
            cik, _, rest = p.name.partition(".")
            out[cik] = (day, rest.startswith(REFUSED[1:]))
    return out


def due(as_of: date) -> list[tuple[str, str]]:
    """``(cik, ticker)`` of the companies to ask on ``as_of``: refused under the old rule first, then never asked, then
    the longest ago."""
    seen, out = newest(), []
    for cik, ticker in estimates.companies():
        day, refused = seen.get(str(cik), (None, False))
        old_rule = refused and day <= OLD_RULE_UNTIL < as_of
        if day is None or old_rule or (as_of - day).days >= (REFUSED_DAYS if refused else DUE_DAYS):
            out.append((not old_rule, day or date.min, str(cik), ticker))
    return [(cik, ticker) for _, _, cik, ticker in sorted(out)]


def owners() -> tuple[dict[str, str], dict[str, str]]:
    """``({symbol: cik}, {cik: name})`` of every security of the spine, also those never asked about, a symbol in
    Finnhub's spelling; the CIK is empty for one without."""
    from ... import read
    rows = read.universe(common.LIST_TIERS)
    return ({symbol_of(r["ticker"]): common.norm_cik(r.get("cik")) or "" for r in rows},
            {common.norm_cik(r.get("cik")) or "": r.get("name") for r in rows})


def _unbuilt() -> list[Path]:
    """The raw files of every day whose Parquet is missing or older than its newest raw file: a run a stop ended
    left its answers on disk, and the next run's Parquet step must take them (its own day may be another)."""
    out: list[Path] = []
    for folder in _days():
        raws = sorted(folder.glob("*.json.gz"))
        parquet = common.parquet_dir(NAME) / f"date={folder.name}" / "part-0.parquet"
        if raws and (not parquet.exists() or parquet.stat().st_mtime < max(r.stat().st_mtime for r in raws)):
            out.extend(raws)
    return out


class Recommendation:
    name = NAME
    kind = KIND
    providers = (finnhub.PROVIDER,)
    tables: tuple[str, ...] = ()
    feeds = ("recommendation_trend",)
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def _get(self, ctx: base.RunContext, path: str, symbol: str) -> tuple[object, str | None, bool]:
        """``(body, refusal, outage)`` of one request. A ``ProviderStop`` (429, 401, 403) is not caught."""
        try:
            r = finnhub.get(ctx, path, {"symbol": symbol})
        except base.SourceError as e:
            if e.status is None and not e.transport:
                raise                                # no key, the pace file, a cap: the run's fault, not the name's
            if e.transport or (e.status or 0) >= 500:
                return None, f"finnhub HTTP {e.status or 'transport'}", True
            return None, f"finnhub HTTP {e.status}", False
        try:
            return json.loads(r.content.decode("utf-8-sig")), None, False
        except ValueError:
            return None, "the answer is not JSON", False

    def _ask(self, ctx: base.RunContext, cik: str, symbol: str) -> tuple[list | None, str | None, bool]:
        """``(answer, refusal, outage)`` of one company."""
        body, refusal, outage = self._get(ctx, "/stock/recommendation", symbol)
        if refusal:
            return None, refusal, outage
        if not isinstance(body, list):
            return None, "the answer is not a list", False
        other = {str(it.get("symbol")) for it in body
                 if isinstance(it, dict) and not same_listing(symbol, it.get("symbol"))}
        if other:
            refusal, outage = self._stranger(ctx, cik, symbol, other)
        return (None, refusal, outage) if refusal else (body, None, False)

    def _stranger(self, ctx: base.RunContext, cik: str, symbol: str, answered: set[str]) -> tuple[str | None, bool]:
        """``(refusal, outage)`` of an answer under ``answered``, not the ``symbol`` asked: ``(None, False)`` when it
        is the company's own (the module docstring's "Whose answer")."""
        if "_owners" not in ctx.pending:
            ctx.pending["_owners"] = owners()
        by_symbol, names = ctx.pending["_owners"]
        said = f"the answer names another symbol ({', '.join(sorted(answered))})"
        held_by = {by_symbol.get(s) for s in answered}
        if held_by == {cik}:
            return None, False
        if len(answered) > 1 or held_by != {None}:
            return f"{said}, another company's", False
        profile, refusal, outage = self._get(ctx, "/stock/profile2", symbol)
        if refusal:
            return f"{said} and its profile: {refusal}", outage
        profile = profile if isinstance(profile, dict) else {}
        home, name = profile.get("ticker"), profile.get("name")
        if {home} != answered:
            return f"{said}, its profile {home}", False
        if any(same_name(ours, name) for ours in (names.get(cik), OWN_NAMES.get(symbol))):
            return None, False
        return f"{said}: {name}, not {names.get(cik)}", False

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        todo = due(as_of)
        folder = common.raw_dir(NAME) / as_of.isoformat()
        started, asked, answered, refused, down, streak, why = ctx.clock(), 0, 0, 0, [], 0, ""
        for cik, ticker in todo:
            if streak >= FAIL_STREAK:
                why = f"{FAIL_STREAK} failures in a row"
                break
            if ctx.clock() - started >= RUN_BUDGET_S:
                why = f"the run's budget of {RUN_BUDGET_S // 60} minutes"
                break
            symbol = symbol_of(ticker)
            answer, refusal, outage = self._ask(ctx, cik, symbol)
            asked += 1
            retried_issues.tried(ctx, cik)
            if outage:
                down.append(ticker)
                streak += 1
                retried_issues.issue(ctx, "fetch_failed", cik, f"{ticker}: {refusal}")
                continue
            streak = 0
            doc = {"cik": cik, "ticker": ticker, "symbol": symbol, "as_of": as_of.isoformat(),
                   "fetched_at": time.time(), "run_id": ctx.run_id, "answer": answer, "refused": refusal}
            if refusal:
                refused += 1
                retried_issues.issue(ctx, "fetch_failed", cik, f"{ticker}: {refusal}; asked again in "
                                                              f"{REFUSED_DAYS} days")
                base.write_raw_json(folder / f"{cik}{REFUSED}.json.gz", doc)
                continue
            answered += 1
            # A refusal of an earlier run of this day gives way to the answer.
            (folder / f"{cik}{REFUSED}.json.gz").unlink(missing_ok=True)
            base.write_raw_json(folder / f"{cik}.json.gz", doc)
        if down and not answered and not refused:
            raise base.SourceError(f"finnhub recommendation: every request failed ({len(down)}, first {down[0]})"
                                   + (f"; {why}, {len(todo) - asked} not asked" if why else ""))
        retried_issues.resolve(ctx, NAME, RETRIED_KINDS)
        ctx.notes.append(f"{asked} companies asked: {answered} answered, {refused} refused, {len(down)} failed"
                         + (f"; {len(todo) - asked} not asked: {why}, the next run goes on" if why else "")
                         + ("" if todo else f"; every company asked within {DUE_DAYS} days"))
        return _unbuilt()

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # The source serves the last four months only: a backfill is the 30-day rule at its end day.
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for day in sorted({raw.parent.name for raw in raws}):
            rows, bad = [], 0
            for raw in sorted((common.raw_dir(NAME) / day).glob("*.json.gz")):
                try:
                    doc = base.read_raw_json(raw)
                    if doc.get("refused") or not isinstance(doc.get("answer"), list):
                        continue
                    months, n = rows_of(doc["answer"])
                    stamps = {"cik": common.norm_cik(doc["cik"]), "ticker": doc["ticker"],
                              "source_as_of": date.fromisoformat(doc["as_of"]),
                              "fetched_at": float(doc["fetched_at"]), "run_id": doc["run_id"]}
                except Exception as e:  # noqa: BLE001 - one bad file must not hold the day's Parquet back for ever
                    ctx.issue("raw_unreadable", f"{day}/{raw.name}", f"{type(e).__name__}: left out of the day")
                    continue
                bad += n
                rows.extend({**m, **stamps} for m in months)
            if bad:
                ctx.issue("bad_number", day, f"{bad} months with a count or a day that cannot be read")
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY cik, period",
                                              common.parquet_dir(NAME) / f"date={day}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    def dirty(self, ctx: base.RunContext):
        """Small and not partitioned by company: reloaded whole by every build, on the live copy too."""
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        common.stage_glob(con, STAGING, SCHEMA, common.parquet_dir(NAME), "date=*/part-0.parquet")
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["cik", "period", *COUNTS.values()]
        added, removed = common.compare_live(con, f"SELECT {', '.join(cols)} FROM recommendation_trend",
                                             "recommendation_trend", cols)
        on = ctx.as_of or self.default_as_of()
        tier_a = con.execute("SELECT count(DISTINCT cik) FROM fundamental_company").fetchone()[0]
        have = con.execute("SELECT count(DISTINCT cik) FROM recommendation_trend "
                           "WHERE cik IN (SELECT cik FROM fundamental_company)").fetchone()[0]
        ctx.notes.append(f"{have} of {tier_a} Tier A companies have a rated month")
        as_of = con.execute(f"SELECT max(source_as_of) FROM {STAGING}").fetchone()[0]
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (as_of or on).isoformat(), "rows": common.count(con, STAGING), "added": added,
                "removed": removed, "coverage": round(have / tier_a, 4) if tier_a else None}


DATASET = Recommendation()
