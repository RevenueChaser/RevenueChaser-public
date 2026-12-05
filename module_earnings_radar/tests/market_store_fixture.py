"""A ``market.duckdb`` holding FRED observations, for the Earnings board's market-store reader tests.

Written the way the builder writes it: a FRED JSON answer under ``raw/fred/series/<as-of>/<SERIES>.json`` with its
metadata sidecar, typed to Parquet by the dataset's own ``to_parquet_all``, then the serving file built and swapped
in by ``base.build_kind``. No SQL is written into the serving file by hand.
"""
from __future__ import annotations

import json
from datetime import date

from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import base, market_series as ms
from revenuechaser.rcdata.build.sources import fred

RUN_ID = "earnings-fixture-run"


def fred_body(observations: dict[str, float]) -> bytes:
    """FRED's own answer shape; a missing value is the dot FRED writes."""
    return json.dumps({"observations": [{"date": d, "value": "." if v is None else repr(float(v))}
                                        for d, v in sorted(observations.items())]}).encode()


def serve(observations: dict[str, float], *, series: str = "DGS10", as_of: date | None = None,
          check: str | None = "changed") -> None:
    """Build and swap in a ``market`` serving file holding ``observations`` (ISO day -> value) of ``series``."""
    as_of = as_of or date.fromisoformat(max(observations))
    ctx = base.RunContext(run_id=RUN_ID, dataset=ms.NAME, trigger="test", allow_shrink=True)
    path = base.raw_root() / fred.SOURCE / fred.DATASET_DIR / as_of.isoformat() / f"{series}.json"
    raw = ms.save_raw(ctx, path, fred_body(observations), as_of, fred.BASE, series=series)
    ms.DATASET.to_parquet_all(ctx, [raw])
    base.parquet_root().mkdir(parents=True, exist_ok=True)
    base.build_kind(ctx, ms.DATASET)
    if check:
        ops.record_check(ms.NAME, check, run_id=RUN_ID, source_as_of=as_of.isoformat())


#: The dataset names the two calendar fixtures write their check row under: UW's removed calendars (5 Dec 2026), as
#: before, so a reader's freshness -- the keyless datasets' -- is not set by these fixtures.
UW_ECON_NAME = "uw/economic_calendar"
UW_FDA_NAME = "uw/fda_calendar"


def _uw_partition(folder: str, day: date, schema: list, rows: list[dict], order: str) -> None:
    """One snapshot day of UW's frozen Parquet folder (``parquet/uw/<folder>/date=<day>/part-0.parquet``), the folder
    the keyless calendar datasets still read since UW's calendar code was removed (5 Dec 2026)."""
    path = base.parquet_root() / "uw" / folder / f"date={day.isoformat()}" / "part-0.parquet"
    con = base.scratch_con()
    try:
        base.rows_table(con, "snap", schema, rows)
        base.write_parquet(con, f"SELECT * FROM snap ORDER BY {order}", path)
    finally:
        con.close()


def _text(value) -> str | None:
    s = None if value is None else str(value).strip()
    return s or None


def serve_economic(sweeps: dict, *, fetched_at: float = 1.0, check: str | None = "changed") -> None:
    """Build ``market.economic_event`` from ``sweeps`` (snapshot day -> UW calendar items): each day written as a
    partition of UW's frozen Parquet folder, typed the way UW's removed dataset typed it, then the kind built by
    ``public/economic_calendar`` and swapped in. A later call adds its days and replaces a day it names again. An item
    may give ``event_ts`` (epoch seconds) in place of UW's ``time`` text."""
    from datetime import datetime, timezone

    from revenuechaser.rcdata.build import econ_calendar_sources as econ

    ctx = base.RunContext(run_id=RUN_ID, dataset=econ.NAME, trigger="test", allow_shrink=True)
    days = []
    for day, items in sorted(sweeps.items()):
        day = day if isinstance(day, date) else date.fromisoformat(str(day))
        rows, seen = [], set()
        for i in items:
            when = i.get("time") or datetime.fromtimestamp(float(i["event_ts"]), timezone.utc).isoformat()
            ts, event, kind = econ.event_ts(when), _text(i.get("event")), _text(i.get("type"))
            if ts is None or event is None or kind is None or (ts, event, kind) in seen:
                continue
            seen.add((ts, event, kind))
            rows.append({"snapshot_date": day, "event_ts": ts, "event": event, "type": kind, "event_time": _text(when),
                         "forecast": _text(i.get("forecast")), "prev": _text(i.get("prev")),
                         "reported_period": _text(i.get("reported_period")), "source": "uw", "source_as_of": day,
                         "fetched_at": fetched_at, "run_id": RUN_ID})
        _uw_partition("economic_calendar", day, econ.SCHEMA, rows, "event_ts, event, type")
        days.append(day)
    base.parquet_root().mkdir(parents=True, exist_ok=True)
    base.build_kind(ctx, econ.DATASET)
    if check:
        ops.record_check(UW_ECON_NAME, check, run_id=RUN_ID, source_as_of=max(days).isoformat())


def _uw_target(value) -> tuple[date | None, str | None]:
    """UW's target-date text (``2027-01-15``, ``2027-Q2``, ``2027-H1``, ``2027-MID``, ``2027-LATE``) as
    ``(day, precision)``, the first day of the span it names."""
    import re

    raw = _text(value)
    if raw is None:
        return None, None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), "day"
        except ValueError:
            return None, None
    m = re.match(r"^(\d{4})-(Q[1-4]|H[12]|MID|LATE)$", raw, re.I)
    if not m:
        return None, None
    year, part = int(m.group(1)), m.group(2).upper()
    if part.startswith("Q"):
        return date(year, 3 * (int(part[1]) - 1) + 1, 1), "quarter"
    if part.startswith("H"):
        return date(year, 1 if part == "H1" else 7, 1), "half"
    return date(year, 7 if part == "MID" else 10, 1), part.lower()


def serve_fda(sweeps: dict, *, fetched_at: float = 1.0, check: str | None = "changed") -> None:
    """Build ``market.fda_event`` from ``sweeps`` (snapshot day -> UW FDA calendar items): each day written as a
    partition of UW's frozen Parquet folder, typed the way UW's removed dataset typed it, then the kind built by
    ``public/fda_calendar`` and swapped in. An item carries UW's own fields (``ticker``, ``drug``, ``start_date``,
    ``catalyst``, ...); a later call adds its days and replaces a day it names again (#807)."""
    from revenuechaser.rcdata.build import fda_calendar_sources as fda

    ctx = base.RunContext(run_id=RUN_ID, dataset=fda.NAME, trigger="test", allow_shrink=True)
    days = []
    for day, items in sorted(sweeps.items()):
        day = day if isinstance(day, date) else date.fromisoformat(str(day))
        rows, seen = [], set()
        for i in items:
            ticker, drug = _text(i.get("ticker")), _text(i.get("drug"))
            target, precision = _uw_target(i.get("start_date"))
            if target is None or ticker is None or drug is None or (target, ticker, drug) in seen:
                continue
            seen.add((target, ticker, drug))
            end, _ = _uw_target(i.get("end_date"))
            cap = _text(i.get("marketcap"))
            rows.append({"snapshot_date": day, "target_date": target, "ticker": ticker, "drug": drug,
                         "target_text": _text(i.get("start_date")), "target_precision": precision,
                         "end_date": end, "end_text": _text(i.get("end_date")), "catalyst": _text(i.get("catalyst")),
                         "application_status": _text(i.get("status")), "indication": _text(i.get("indication")),
                         "description": _text(i.get("description")), "notes": _text(i.get("notes")),
                         "outcome": _text(i.get("outcome")), "outcome_brief": _text(i.get("outcome_brief")),
                         "source_link": _text(i.get("source_link")), "has_options": i.get("has_options"),
                         "marketcap": None if cap is None else float(cap.replace(",", "")),
                         "source": "uw", "source_as_of": day, "fetched_at": fetched_at, "run_id": RUN_ID})
        _uw_partition("fda_calendar", day, fda.SCHEMA, rows, "target_date, ticker, drug")
        days.append(day)
    base.parquet_root().mkdir(parents=True, exist_ok=True)
    base.build_kind(ctx, fda.DATASET)
    if check:
        ops.record_check(UW_FDA_NAME, check, run_id=RUN_ID, source_as_of=max(days).isoformat())


def serve_estimates(rows: list[dict], *, as_of: date | None = None, check: str | None = "changed") -> None:
    """Build and swap in a ``fundamentals`` serving file whose ``estimate_latest`` holds ``rows``.

    The same way ``rcdata/tests/fund_fixture.spine`` builds a spine: the dataset's own schema, the columns a row
    leaves out written NULL. ``rows`` carry at least ``ticker`` and ``period``. ``as_of`` (default New York's today, so
    a reader's age limit sees a fresh row whenever the suite runs) is every row's ``source_as_of`` unless it names its own.
    """
    from revenuechaser.core import calendar
    from revenuechaser.rcdata import serving
    from revenuechaser.rcdata.build.fundamentals import estimates as est

    as_of = as_of or calendar.today_ny()
    schema = est.schema()
    full = [{**{c: None for c, _ in schema}, "cik": "1", "source_as_of": as_of, "fetched_at": 1.0,
             "run_id": RUN_ID, **r} for r in rows]
    cols = ", ".join(f'"{c}" {t}' for c, t in schema)
    names = [c for c, _ in schema]
    with serving.build("fundamentals") as b:
        b.con.execute(f"CREATE TABLE estimate_latest ({cols})")
        if full:
            b.con.executemany(f"INSERT INTO estimate_latest VALUES ({', '.join('?' * len(names))})",
                              [[r[c] for c in names] for r in full])
        b.swap({"estimate_latest": len(full)})
    if check:
        ops.record_check(est.NAME, check, run_id=RUN_ID, source_as_of=as_of.isoformat())


def serve_short_interest(finra_rows: list[dict], shortable_rows: list[dict] = (), *,
                         check: str | None = "changed") -> None:
    """Build and swap in an ``ownership`` serving file with ``finra_short_interest`` and ``ibkr_shortable`` (#287).

    Each table has its dataset's own served schema, the columns a row leaves out written NULL. A FINRA row carries at
    least ``ticker`` and ``settlement_date`` (``symbol`` defaults to the ticker); a shortable row ``ticker`` and
    ``session_date``.
    """
    from revenuechaser.rcdata import serving
    from revenuechaser.rcdata.build.ownership import finra, ibkr

    with serving.build("ownership") as b:
        counts = {}
        for table, schema, rows in ((finra.TABLE, finra.SERVED, finra_rows),
                                    (ibkr.TABLE, ibkr.SERVED, shortable_rows)):
            names = [c for c, _ in schema]
            full = [{**{c: None for c in names}, "symbol": r.get("ticker"), "fetched_at": 1.0, "run_id": RUN_ID, **r}
                    for r in rows]
            b.con.execute(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in schema)})")
            if full:
                b.con.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(names))})",
                                  [[r[c] for c in names] for r in full])
            counts[table] = len(full)
        b.swap(counts)
    if check:
        ops.record_check(finra.NAME, check, run_id=RUN_ID)
