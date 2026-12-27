"""``rcdata/as_known`` (#3019): a past day read from the raw files, with nothing in it that came later."""
from __future__ import annotations

import copy
import gzip
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from revenuechaser.rcdata import as_known
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import common, companyfacts
from revenuechaser.rcdata.build.prices import wrds_history
from revenuechaser.rcdata.build.spine import wrds

from . import fund_fixture as fx

MSFT, CTX = "789019", SimpleNamespace(run_id="t")
FY25, Q1_27 = ("revenue", "annual", date(2025, 6, 30)), ("revenue", "quarterly", date(2026, 9, 30))


def _keep_facts(read_on: str, body: dict) -> None:
    base.write_raw_json(companyfacts.cik_dir(MSFT) / f"{read_on}.json.gz", body)


def _known(day: date) -> dict:
    return {(r["field"], r["period_type"], r["period_end"]): r for r in as_known.facts([MSFT], day)[MSFT]}


def _keep_prices(read_on: str, *rows: tuple, year: int = 2026) -> None:
    keys = ("gvkey", "iid", "datadate", "prccd", "cshoc", "curcdd")
    path = wrds_history.raw_dir("secd", year) / f"{read_on}{wrds_history.RAW_SUFFIX}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress("\n".join(json.dumps(dict(zip(keys, r))) for r in rows).encode()))


# ── facts ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_restated_figure_reads_as_it_stood_before_the_day():
    before = fx.msft_facts()
    after = copy.deepcopy(before)
    after["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0]["val"] = 270_000
    _keep_facts("2026-11-05", before)
    _keep_facts("2026-11-20", after)
    assert _known(date(2026, 11, 19))[FY25]["value"] == 281_000
    # The file read on the day itself can hold what came after the open: it counts from the next day on.
    assert _known(date(2026, 11, 20))[FY25]["value"] == 281_000
    row = _known(date(2026, 11, 21))[FY25]
    assert (row["value"], row["read_on"]) == (270_000, date(2026, 11, 20))
    assert Path(row["raw_file"]).name == "2026-11-20.json.gz"


def test_a_day_before_the_first_read_is_cut_by_the_filing_date():
    _keep_facts("2026-11-05", fx.msft_facts(with_new_quarter=True))      # the quarter was filed on 27 Oct 2026
    assert Q1_27 not in _known(date(2026, 10, 27))
    assert _known(date(2026, 10, 28))[Q1_27]["value"] == 80_000


def test_no_raw_file_and_nothing_filed_yet_are_told_apart():
    _keep_facts("2026-11-05", fx.msft_facts())
    assert as_known.facts([MSFT, "1"], date(2020, 1, 2)) == {MSFT: [], "1": None}


# ── prices ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_corrected_share_count_reads_as_it_stood_before_the_day():
    a, b = ("000001", "01", "2026-11-02", 10.0, 100.0, "USD"), ("000001", "01", "2026-11-03", 11.0, 100.0, "USD")
    _keep_prices("2026-11-04", a, b, ("000002", "01", "2026-11-03", 5.0, 1.0, "USD"),
                 ("000001", "01", "2026-12-31", None, None, "USD"))                  # Compustat's empty row to come
    _keep_prices("2026-11-10", (*a[:4], 200.0, "USD"), b)

    def ask(day):
        return [(r["session_date"].day, r["close"], r["shares_outstanding"], r["read_on"].day)
                for r in as_known.prices(["000001:01"], date(2026, 1, 1), day)]
    assert ask(date(2026, 11, 10)) == [(2, 10.0, 100.0, 4), (3, 11.0, 100.0, 4)]
    assert ask(date(2026, 11, 11)) == [(2, 10.0, 200.0, 10), (3, 11.0, 100.0, 10)]


def test_prices_refuse_a_day_before_their_first_read():
    _keep_prices("2026-10-28", ("000001", "01", "2026-10-27", 10.0, 100.0, "USD"))
    with pytest.raises(LookupError, match="2026-10-28"):
        as_known.prices(["000001:01"], date(2026, 1, 1), date(2026, 10, 28))


def test_the_first_days_of_january_read_the_old_year():
    _keep_prices("2026-12-31", ("000001", "01", "2026-12-30", 10.0, 100.0, "USD"))
    rows = as_known.prices(["000001:01"], date(2026, 12, 1), date(2027, 1, 2))
    assert [r["session_date"] for r in rows] == [date(2026, 12, 30)]


# ── What it rests on ──────────────────────────────────────────────────────────────────────────────────────────

def test_a_later_read_leaves_the_earlier_raw_files_alone(monkeypatch):
    """The raw files are the only record of a past day: a fetch that overwrote or removed one would lose it."""
    answers = iter([{"facts": {"n": 1}}, {"facts": {"n": 2}}])
    monkeypatch.setattr(common, "sec_get", lambda *a, **k: SimpleNamespace(json=lambda: next(answers)))
    monkeypatch.setattr(companyfacts, "_accessions", lambda body: set())
    first, second = (companyfacts.read_company(CTX, MSFT, date(2026, 11, d)) for d in (5, 6))
    assert [base.read_raw_json(p)["facts"]["n"] for p in (first, second)] == [1, 2]

    lines = iter([b"first", b"second"])
    monkeypatch.setattr(wrds, "query", lambda ctx, sql, raw: raw.write_bytes(next(lines)))
    ask = wrds_history.WrdsPrices()._ask
    first, second = (ask(CTX, "secd", 2026, date(2026, 11, d)) for d in (5, 6))
    assert [p.read_bytes() for p in (first, second)] == [b"first", b"second"]


def test_no_board_and_no_build_reads_it():
    root = Path(as_known.__file__).parents[1]
    readers = [str(p.relative_to(root)) for top in ("rcdata", "core", "app", "v2", "scripts", *root.glob("module_*"))
               for p in (root / top).rglob("*.py") if "as_known" in p.read_text(encoding="utf-8")]
    assert sorted(readers) == ["rcdata/as_known.py", "rcdata/tests/test_as_known.py"]
