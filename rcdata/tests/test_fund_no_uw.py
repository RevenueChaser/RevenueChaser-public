"""The fundamentals kind calls Unusual Whales no more; the UW rows already stored stay served, frozen.

avo, 5 Dec 2026: "UW hic kullanilmasin. kodu da kaldir" (``uw/earnings`` and ``uw/screener_analysts`` removed with
their code), and "kalsın" (option A, 09:25): the earnings rows UW served up to 30 Nov 2026 are not deleted. The rules
below are written over the source and the build's behaviour, so each is red on the code before this change.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import duckdb

from revenuechaser.rcdata.build import DATASETS, base
from revenuechaser.rcdata.build.fundamentals import KIND, av_earnings, tables, uw_frozen

FUNDAMENTALS = Path(uw_frozen.__file__).resolve().parent


def test_no_fundamentals_module_asks_unusual_whales():
    """No module of the kind reaches a UW client or names UW as its provider: a fetch from UW cannot come back by a
    dataset nobody registered."""
    offenders = []
    for path in sorted(FUNDAMENTALS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if re.search(r"uw_client\(|unusual_whales|^PROVIDER\s*=\s*[\"']uw[\"']", text, flags=re.M):
            offenders.append(path.name)
    assert not offenders, offenders


def test_no_registered_fundamentals_dataset_names_uw_as_its_provider():
    mine = {name: ds for name, ds in DATASETS.items() if ds.kind == KIND}
    assert mine, "no fundamentals dataset registered at all: the search is broken"
    assert not [n for n, ds in mine.items() if "uw" in getattr(ds, "providers", ())]
    assert "uw/earnings" not in DATASETS and "uw/screener_analysts" not in DATASETS


def _frozen_parquet(day: str, rows: list[dict]) -> Path:
    con = base.scratch_con()
    try:
        base.rows_table(con, "rows", uw_frozen.SCHEMA, rows)
        return base.write_parquet(con, "SELECT * FROM rows", base.parquet_root() / "uw" / "earnings"
                                  / f"date={day}" / "part-0.parquet")
    finally:
        con.close()


def _row(cik: str, period_end: str, eps: float, as_of: str, fetched: float) -> dict:
    return {"cik": cik, "ticker": "ORCL", "period_end": date.fromisoformat(period_end),
            "report_date": date.fromisoformat(period_end) + timedelta(days=28), "eps_reported": eps, "eps_estimate": 1.0,
            "surprise_pct": 2.0, "source": uw_frozen.NAME, "source_as_of": date.fromisoformat(as_of),
            "fetched_at": fetched, "run_id": "uw-old"}


def test_the_frozen_uw_rows_on_disk_are_staged_newest_snapshot_first():
    _frozen_parquet("2026-11-23", [_row("1341439", "2026-05-31", 1.50, "2026-11-23", 1.0)])
    _frozen_parquet("2026-11-30", [_row("1341439", "2026-05-31", 1.60, "2026-11-30", 2.0),
                                   _row("1341439", "2026-02-28", 1.40, "2026-11-30", 2.0)])
    con = duckdb.connect()
    assert uw_frozen.stage(con) == 2
    got = con.execute(f"SELECT period_end, eps_reported FROM {uw_frozen.STAGING} ORDER BY period_end").fetchall()
    assert got == [(date(2026, 2, 28), 1.40), (date(2026, 5, 31), 1.60)]


def test_no_frozen_file_is_an_empty_typed_table_not_an_error():
    con = duckdb.connect()
    assert uw_frozen.stage(con) == 0
    cols = [r[0] for r in con.execute(f"DESCRIBE {uw_frozen.STAGING}").fetchall()]
    assert cols == [c for c, _ in av_earnings.SCHEMA]


def test_the_table_build_serves_a_frozen_uw_quarter_no_newer_source_has(monkeypatch):
    """The rows stay on the board: ``fundamentals/tables`` stages them itself, since no dataset does any more."""
    from revenuechaser.rcdata.build import ticker_history
    monkeypatch.setattr(ticker_history, "periods", lambda *a, **k: [])
    _frozen_parquet("2026-11-30", [_row("1341439", "2026-02-28", 1.40, "2026-11-30", 2.0)])
    con = duckdb.connect()
    tables.create(con, "fundamental_company")
    con.execute("INSERT INTO fundamental_company (ticker, cik) VALUES ('ORCL', '1341439')")
    tables.create(con, "earnings_report_history")
    uw_frozen.stage(con)
    tables._ensure_staging(con)
    tables._earnings_reported(con)
    assert con.execute("SELECT period_end, eps_reported, source FROM earnings_reported").fetchall() == [
        (date(2026, 2, 28), 1.40, "uw/earnings")]
