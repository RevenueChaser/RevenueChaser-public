"""scripts/sec_count.py: every company counted with the live and the new code (#3279). All companies here are invented."""
from __future__ import annotations

import csv
import os
from pathlib import Path

import duckdb
import pytest

from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import common, companyfacts
from revenuechaser.scripts import sec_count as mod

_REPO = Path(__file__).resolve().parents[2]
QUARTERS = ("2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31")


def _side(root: Path, companies: dict, version: int = 18) -> Path:
    """A Parquet tree: ``companies`` of cik -> {(field, period_type, period_end): value}."""
    con = duckdb.connect()
    for cik, rows in companies.items():
        folder = root / f"cik={cik}"
        folder.mkdir(parents=True)
        con.execute("CREATE OR REPLACE TABLE r (cik TEXT, field TEXT, period_type TEXT, period_end DATE, value DOUBLE, accn TEXT)")
        for key, value in rows.items():
            con.execute("INSERT INTO r VALUES (?, ?, ?, ?, ?, 'a')", [cik, *key, value])
        con.execute(f"COPY r TO '{folder / 'part-0.parquet'}'")
        con.execute(f"COPY (SELECT '{cik}' AS cik, 'Company {cik}' AS entity_name) TO '{folder / 'company.parquet'}'")
        (folder / "extract_version").write_text(str(version), encoding="utf-8")
    con.close()
    return root


def _year(*quarters: float, year: float, field: str = "net_income") -> dict:
    return {**{(field, "quarterly", end): v for end, v in zip(QUARTERS, quarters)}, (field, "annual", QUARTERS[-1]): year}


def _compare(tmp_path, before: dict, after: dict) -> tuple[dict, dict]:
    """The counts, and the listed rows as {(cik, period_type, period_end): (kind, mark)}."""
    b, a = _side(tmp_path / "b", before), _side(tmp_path / "a", after)
    with duckdb.connect() as con:
        mod._rows(con, "before", b)
        mod._rows(con, "after", a)
        n = mod.compare(con, b, tmp_path / "out.csv")
    with open(tmp_path / "out.csv", encoding="utf-8", newline="") as f:
        return n, {(r["cik"], r["period_type"], r["period_end"]): (r["kind"], r["mark"]) for r in csv.DictReader(f)}


GOOD = _year(10, 20, 30, 40, year=100)
Q2, Y = ("net_income", "quarterly", QUARTERS[1]), ("net_income", "annual", QUARTERS[-1])


@pytest.mark.parametrize("now, listed", [
    ({k: v for k, v in GOOD.items() if k != Q2}, {("1", "quarterly", QUARTERS[1]): ("lost", "lost")}),      # Calumet, BrilliA
    ({**GOOD, Q2: 40}, {("1", "quarterly", QUARTERS[1]): ("changed", "doubled"),                            # Calumet
                        ("1", "annual", QUARTERS[-1]): ("same", "year off")}),
    ({**GOOD, Q2: -20}, {("1", "quarterly", QUARTERS[1]): ("changed", "sign"),
                         ("1", "annual", QUARTERS[-1]): ("same", "year off")}),
    ({**GOOD, Y: 120}, {("1", "annual", QUARTERS[-1]): ("changed", "year off")}),
    ({**GOOD, Y: 0}, {("1", "annual", QUARTERS[-1]): ("changed", "year off")}),
    ({**GOOD, Q2: 21}, {("1", "quarterly", QUARTERS[1]): ("changed", "")}),
    (GOOD, {}),
])
def test_each_mark(tmp_path, now, listed):
    assert _compare(tmp_path, {"1": GOOD}, {"1": now})[1] == listed


def test_a_year_that_was_off_already_or_now_agrees_gets_no_mark(tmp_path):
    off = {**GOOD, Y: 150}
    _, listed = _compare(tmp_path, {"1": off, "2": off}, {"1": {**off, Y: 160}, "2": GOOD})
    assert {mark for _, mark in listed.values()} == {""}


def test_a_balance_is_not_added_up_from_its_quarters(tmp_path):
    assets = _year(100, 100, 100, 100, year=100, field="total_assets")
    _, listed = _compare(tmp_path, {"1": assets}, {"1": {**assets, ("total_assets", "annual", QUARTERS[-1]): 101}})
    assert listed == {("1", "annual", QUARTERS[-1]): ("changed", "")}


def test_the_counts_are_of_all_companies(tmp_path):
    more = {**GOOD, ("net_income", "quarterly", "2026-03-31"): 5}
    less = {k: v for k, v in GOOD.items() if k != Q2}
    n, _ = _compare(tmp_path, {"1": GOOD, "2": GOOD, "3": GOOD}, {"1": more, "2": less, "3": GOOD})
    assert n == {"companies": 3, "changed": 0, "new": 1, "lost": 1, "marked": 1}


# ---- the "before" side against the live store --------------------------------------------------------------------

def _check(tmp_path, live: dict, version: int = 18, answered_after: bool = False) -> int:
    before, served = _side(tmp_path / "before", {"1": GOOD, "2": GOOD}), _side(tmp_path / "live", live, version)
    answers = []
    for cik in ("1", "2"):
        answers.append(tmp_path / "raw" / cik / "2026-01-01.json.gz")
        answers[-1].parent.mkdir(parents=True)
        answers[-1].touch()
        late = answered_after and cik == "2"
        os.utime(answers[-1], (4e9, 4e9) if late else (1, 1))
    with duckdb.connect() as con:
        mod._rows(con, "before", before)
        return mod.check_live(con, before, served, answers)


def test_the_count_stops_when_before_is_not_what_is_live(tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        _check(tmp_path, {"1": GOOD, "2": {**GOOD, Q2: 21}})
    assert stop.value.code == 2 and "1 of 2 companies differ" in capsys.readouterr().err


def test_a_value_only_the_live_store_has_stops_it_too(tmp_path):
    with pytest.raises(SystemExit):
        _check(tmp_path, {"1": GOOD, "2": {**GOOD, ("net_income", "quarterly", "2026-03-31"): 5}})


def test_a_store_typed_with_another_version_proves_nothing(tmp_path, capsys):
    with pytest.raises(SystemExit):
        _check(tmp_path, {"1": GOOD, "2": GOOD}, version=17)
    assert "no company" in capsys.readouterr().err


def test_an_answer_newer_than_the_live_typing_is_left_out_of_the_check(tmp_path):
    assert _check(tmp_path / "all", {"1": GOOD, "2": GOOD}) == 2
    assert _check(tmp_path / "late", {"1": GOOD, "2": {**GOOD, Q2: 21}}, answered_after=True) == 1


# ---- a commit's own code over the stored answers -----------------------------------------------------------------

def _answer(cik: str, day: str, value: int) -> Path:
    raw = companyfacts.cik_dir(cik) / f"{day}.json.gz"
    fact = {"start": "2025-01-01", "end": "2025-03-31", "val": value, "accn": "0000000001-25-000001", "fy": 2025,
            "fp": "Q1", "form": "10-Q", "filed": "2025-05-01"}
    base.write_raw_json(raw, {"cik": int(cik), "entityName": f"Company {cik}",
                              "facts": {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [fact]}}}}})
    base.write_raw_json(common.meta_path(raw), {"cik": cik, "as_of": day, "fetched_at": 1.0, "run_id": "r", "accessions": []})
    return raw


def test_a_side_types_the_newest_answer_of_every_number_and_writes_nothing_live(tmp_path):
    _answer("1", "2025-05-02", 7)
    newest = [_answer("1", "2025-06-02", 8), _answer("22", "2025-05-02", 9)]
    market = common.raw_dir(companyfacts.NAME).parents[2]
    live = market / "parquet" / mod.DATASET / "cik=1"
    live.mkdir(parents=True)
    assert mod.newest_answers(market) == newest
    work = tmp_path / "work"
    work.mkdir()
    folder = mod.type_side(_REPO.parent, market, work, newest)
    with duckdb.connect() as con:
        mod._rows(con, "typed", folder)
        assert con.execute("SELECT cik, value FROM typed WHERE field = 'net_income' ORDER BY cik").fetchall() == [
            ("1", 8.0), ("22", 9.0)]
    assert folder.is_relative_to(work) and list(live.iterdir()) == [] and not (live.parent / "cik=22").exists()
