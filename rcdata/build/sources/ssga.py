"""SSGA's NAV-history workbooks for the 11 Select Sector SPDRs (#1908): the issuer's own daily shares outstanding.

``navhist-us-en-<ticker>.xlsx`` is keyless and holds the fund's whole history in one sheet, newest first: a
``Date`` (``10-Dec-2026``), ``NAV``, ``Shares Outstanding``, ``Total Net Assets`` header row under two title rows
(checked against the live XLK file, 12 Dec 2026: 5,952 days). A daily fetch is already the backfill. The count on a
date is SSGA's count as of that date's close; the stored Compustat count on session S is the issuer's count of S-1,
which landed on the right day on only about half the days (#1908 step 1). Series id ``<TICKER>.shares_outstanding``.

The raw counts are kept as published: the SPDR splits of early December 2025 show as a ~+50 % jump in one day, which
the board's own jump rule (``module_sector_rotation/etf_flow.JUMP``) drops.
"""
from __future__ import annotations

import io
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from ....core import calendar
from .. import base

SOURCE, DATASET_DIR = "ssga", "navhist"
BINARY = True                         # an xlsx: ``market_series`` hands ``parse`` the bytes, not text
BASE = (os.getenv("RC_SSGA_BASE") or "https://www.ssga.com") + "/library-content/products/fund-data/etfs/us"
FUNDS = ("XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY")
SUFFIX = ".shares_outstanding"


def series_id(ticker: str) -> str:
    return f"{ticker}{SUFFIX}"


def fetch(ctx, as_of: date) -> list[Path]:
    from ..market_series import save_raw
    out, failed = [], 0
    want = calendar.previous_trading_day(as_of - timedelta(days=1))   # SSGA posts a day's count the next morning
    for t in FUNDS:
        path = base.raw_root() / SOURCE / DATASET_DIR / as_of.isoformat() / f"navhist-{t.lower()}.xlsx"
        if not path.exists() or newest(path) < want:
            url = f"{BASE}/navhist-us-en-{t.lower()}.xlsx"
            try:
                r = base.http_get(ctx, SOURCE, url, headers={"Accept": "*/*"})
                parse(r.content, {"symbol": t})     # refuse a page that is not the workbook before it is kept
            except base.CapReached:
                raise
            except base.SourceError as e:
                ctx.issue("fetch_failed", f"ssga:{t}", str(e)[:300])
                failed += 1
                continue
            save_raw(ctx, path, r.content, as_of, url, symbol=t)
        out.append(path)
    if failed and not out:
        raise base.SourceError(f"every ssga file failed ({failed})")
    return out


def newest(path: Path) -> date:
    rows = parse(path.read_bytes(), {"symbol": path.stem.split("-", 1)[1].upper()})
    return max((r["obs_date"] for r in rows), default=date.min)


def backfill(ctx, start: date, end: date) -> list[Path]:
    return fetch(ctx, end)


def parse(body: bytes, meta: dict) -> list[dict]:
    """The dated rows with a positive count; ``SourceError`` when the body is not a workbook with that column."""
    import openpyxl
    try:
        ws = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=True).active
        cells = list(ws.iter_rows(values_only=True))
    except Exception:  # noqa: BLE001 - a zip/xml error from a page that is not the workbook
        raise base.SourceError(f"ssga {meta['symbol']}: the answer is not an xlsx workbook") from None
    col = None
    rows = []
    for r in cells:
        if not r:
            continue
        if col is None:
            heads = [str(c or "").strip().lower() for c in r]
            if "date" in heads and "shares outstanding" in heads:
                col = heads.index("shares outstanding")
            continue
        try:
            obs = r[0] if isinstance(r[0], date) else datetime.strptime(str(r[0]).strip(), "%d-%b-%Y").date()
            value = float(r[col])
        except (TypeError, ValueError, IndexError):
            continue
        if isinstance(obs, datetime):
            obs = obs.date()
        if value > 0:
            rows.append({"series_id": series_id(meta["symbol"]), "obs_date": obs, "value": value, "open": None,
                         "high": None, "low": None, "close": None, "frequency": "daily"})
    if col is None:
        raise base.SourceError(f"ssga {meta['symbol']}: no Shares Outstanding column")
    return rows
