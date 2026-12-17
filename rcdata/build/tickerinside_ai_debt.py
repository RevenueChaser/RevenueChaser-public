"""AI infrastructure debt held by US registered funds (#1753): TickerInside's two files, served as ``ai_debt``.

TickerInside publishes, from SEC Form N-PORT, the loans, notes and asset-backed securities of the companies that
build or rent AI compute and data centers, as US registered funds hold them: ``ai-infrastructure-debt.json`` (the
newest data set, per borrower, with each borrower's convertible share and typical rate) and
``ai-infrastructure-debt/history.json`` (every data set since 2019q4: the total, each kind, each borrower's value and
funds). Both are CC BY 4.0. The owner's rule F34 (7 Dec 2026) keeps what is read from TickerInside internal: this
public repository holds the code only, and its tests invented numbers.

The builder fetches and the Credit Report board only reads (avo's choice of 7 Dec 2026, "Builder fetches, board only
reads"): two requests a run, counted under ``tickerinside``.

``ai_debt`` holds three kinds of row a data set (``row_kind``): ``total`` (``row_key`` ``all``), ``kind`` (the kind's
key) and ``borrower`` (the borrower's slug). A data set is one partition,
``parquet/tickerinside/ai_debt/dataset=<YYYYqN>/``, of two files: ``snapshot.parquet`` from the newest file, and
``history.parquet`` from the history file. The build serves the snapshot when the partition has one, so a data set
once read whole keeps its convertible shares and rates after a newer one replaces it; the history file only fills
the sets no snapshot was read for. The history file is the newest one read, so TickerInside's restatement of an old
set is served.

Raw: ``raw/tickerinside/ai_debt/<YYYY-MM-DD>/<HHMMSS>.json.gz``, both files as received.
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb

from ...core import calendar
from ...core.providers import tickerinside as ti
from . import base
from . import dirty as dirty_set
from . import partitions

NAME = "tickerinside/ai_debt"
TABLE = "ai_debt"
SCHEMA = [("dataset", "TEXT"), ("row_kind", "TEXT"), ("row_key", "TEXT"), ("name", "TEXT"), ("kind_key", "TEXT"),
          ("value_usd", "DOUBLE"), ("funds", "INTEGER"), ("borrowers", "INTEGER"), ("convertible_share", "DOUBLE"),
          ("typical_rate", "DOUBLE"), ("periods_ended", "TEXT"), ("source", "TEXT"), ("source_as_of", "DATE"),
          ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
KEY = ("dataset", "row_kind", "row_key")
COMPARE = [c for c, _ in SCHEMA if c not in ("fetched_at", "run_id", "source_as_of")]
#: A data set label as TickerInside writes it; anything else is refused, since the label names a folder and a filter.
LABEL = re.compile(r"\d{4}q[1-4]")


def snapshot_url() -> str:
    return ti.BASE + "/ai-infrastructure-debt.json"


def history_url() -> str:
    return ti.BASE + "/ai-infrastructure-debt/history.json"


def day_dir(day: date) -> Path:
    return base.dataset_dir("tickerinside/ai_debt", "raw") / day.isoformat()


def partition_dir(dataset: str) -> Path:
    return base.dataset_dir("tickerinside/ai_debt", "parquet") / f"dataset={dataset}"


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _int(v) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _label(v) -> str:
    if not (isinstance(v, str) and LABEL.fullmatch(v)):
        raise base.SourceError(f"{NAME}: data set label {v!r} is not YYYYqN")
    return v


def _kind_rows(kinds) -> list[dict]:
    out = []
    for k in kinds if isinstance(kinds, list) else []:
        if not isinstance(k, dict) or not k.get("borrower_kind_key") or _num(k.get("value_usd")) is None:
            raise base.SourceError(f"{NAME}: a borrower kind without its key or value_usd")
        out.append({"row_kind": "kind", "row_key": str(k["borrower_kind_key"]), "name": k.get("borrower_kind"),
                    "kind_key": str(k["borrower_kind_key"]), "value_usd": _num(k["value_usd"]), "funds": None,
                    "borrowers": _int(k.get("borrowers")), "convertible_share": _num(k.get("convertible_share")),
                    "typical_rate": _num(k.get("typical_rate")), "periods_ended": None})
    return out


def _borrower_rows(borrowers, kind_of: dict[str, str]) -> list[dict]:
    out = []
    for b in borrowers if isinstance(borrowers, list) else []:
        if not isinstance(b, dict) or not b.get("slug") or _num(b.get("value_usd")) is None:
            raise base.SourceError(f"{NAME}: a borrower without slug or value_usd")
        slug = str(b["slug"])
        out.append({"row_kind": "borrower", "row_key": slug, "name": b.get("borrower"),
                    "kind_key": b.get("borrower_kind_key") or kind_of.get(slug), "value_usd": _num(b["value_usd"]),
                    "funds": _int(b.get("funds")), "borrowers": None,
                    "convertible_share": _num(b.get("convertible_share")),
                    "typical_rate": _num(b.get("typical_rate")), "periods_ended": None})
    return out


def _total_row(s: dict, borrowers: int | None, convertible: float | None) -> dict:
    if _num(s.get("value_usd")) is None:
        raise base.SourceError(f"{NAME}: data set {s.get('dataset')} has no value_usd")
    periods = s.get("periods_ended")
    return {"row_kind": "total", "row_key": "all", "name": None, "kind_key": None, "value_usd": _num(s["value_usd"]),
            "funds": _int(s.get("funds")), "borrowers": borrowers, "convertible_share": convertible,
            "typical_rate": None,
            "periods_ended": ",".join(str(p) for p in periods) if isinstance(periods, list) else None}


def rows_of(snap, hist) -> dict[str, dict[str, list[dict]]]:
    """``{data set: {"snapshot" | "history": rows}}``; ``SourceError`` when either file lacks what is read, so a
    file of another shape is refused whole and the partitions held stay."""
    if not (isinstance(snap, dict) and isinstance(hist, dict)):
        raise base.SourceError(f"{NAME}: a file is not an object")
    label = _label(snap.get("dataset"))
    borrowers = _borrower_rows(snap.get("borrowers"), {})
    if not borrowers:
        raise base.SourceError(f"{NAME}: the snapshot lists no borrower")
    held = sum(r["value_usd"] for r in borrowers)
    conv = sum(r["value_usd"] * (r["convertible_share"] or 0) for r in borrowers)
    out = {label: {"snapshot": [_total_row(snap, len(borrowers), conv / held if held else None),
                                *_kind_rows(snap.get("borrower_kinds")), *borrowers]}}
    sets = hist.get("data_sets")
    if not isinstance(sets, list) or not sets:
        raise base.SourceError(f"{NAME}: the history file has no data_sets")
    kind_of = {r["row_key"]: r["kind_key"] for r in borrowers}
    for s in sets:
        if not isinstance(s, dict):
            raise base.SourceError(f"{NAME}: a history data set is not an object")
        out.setdefault(_label(s.get("dataset")), {})["history"] = [
            _total_row(s, _int(s.get("borrowers")), None), *_kind_rows(s.get("borrower_kinds")),
            *_borrower_rows(s.get("by_borrower"), kind_of)]
    return out


class TickerInsideAiDebt:
    name = NAME
    kind = "market"
    providers = (ti.PROVIDER,)
    tables = (TABLE,)
    cadence = "daily"                    # a new data set comes once a quarter, on a day TickerInside does not announce
    starts_by_hand = True                # a new dataset starts by hand (decision F4)
    backfill_needs_from = False

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        snap = _json(base.http_get(ctx, "tickerinside", snapshot_url()))
        hist = _json(base.http_get(ctx, "tickerinside", history_url()))
        rows_of(snap, hist)              # refuse a file of another shape before it is kept
        now = time.time()
        raw = day_dir(as_of) / f"{datetime.fromtimestamp(now, timezone.utc):%H%M%S}.json.gz"
        return [base.write_raw_json(raw, {"as_of": as_of.isoformat(), "fetched_at": now, "run_id": ctx.run_id,
                                          "snapshot": snap, "history": hist})]

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        doc = base.read_raw_json(raw)
        extra = {"source_as_of": date.fromisoformat(doc["as_of"]), "fetched_at": doc["fetched_at"],
                 "run_id": doc["run_id"]}
        out = []
        con = base.scratch_con()
        try:
            for label, by_source in sorted(rows_of(doc["snapshot"], doc["history"]).items()):
                for source, rows in by_source.items():
                    base.rows_table(con, "part", SCHEMA, [{"dataset": label, **r, "source": source, **extra}
                                                          for r in rows])
                    out.append(base.write_parquet(con, "SELECT * FROM part ORDER BY row_kind, row_key",
                                                  partition_dir(label) / f"{source}.parquet"))
        finally:
            con.close()
        return out

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        # Oldest first by file name (the fetch time), so the newest read of each data set is the one that stays.
        return [p for raw in sorted(raws, key=lambda r: (r.parent.name, r.name)) for p in self.to_parquet(ctx, raw)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        raise base.SourceError(f"{NAME} has no backfill: the history file brings every data set in one request")

    def dirty(self, ctx: base.RunContext):
        if getattr(ctx, "changed", None) is None:
            return dirty_set.ALL
        keys = dirty_set.keys_of(ctx.changed, dirty_set.dataset_dir(self), "dataset")
        return dirty_set.Dirty(keys=keys) if keys else dirty_set.CLEAN

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        parts = {}
        for d in dirty_set.dataset_dir(self).glob("dataset=*"):
            snap, hist = d / "snapshot.parquet", d / "history.parquet"
            if snap.exists() or hist.exists():
                parts[d.name.split("=", 1)[1]] = snap if snap.exists() else hist
        return partitions.load(ctx, con, NAME, TABLE, SCHEMA, KEY, parts, _where)

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = partitions.compare(ctx, con, self.kind, NAME, TABLE, COMPARE, _where)
        rows = int(con.execute(f"SELECT count(*) FROM {TABLE}").fetchone()[0])
        as_of = ctx.as_of or self.default_as_of()
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": rows, "added": added, "removed": removed,
                "coverage": None}


def _json(r) -> object:
    try:
        return r.json()
    except ValueError as e:
        raise base.SourceError(f"{r.url}: not JSON ({e})") from e


def _where(key: str) -> str:
    """The served rows of partition ``<data set>``."""
    return f"dataset = '{_label(key)}'"


DATASET = TickerInsideAiDebt()
