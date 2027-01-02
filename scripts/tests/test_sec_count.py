"""scripts/sec_count.py: every company counted with the live and the new code (#3279). All companies here are invented."""
from __future__ import annotations

import csv
import json
import os
import subprocess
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


def test_a_year_off_already_is_marked_only_when_it_gets_clearly_worse(tmp_path):
    off = {**GOOD, Y: 150}                                                                    # a third off
    _, listed = _compare(tmp_path, {"1": off, "2": off, "3": off}, {"1": {**off, Y: 160}, "2": GOOD, "3": {**off, Y: 250}})
    assert {cik: mark for (cik, *_), (_, mark) in listed.items()} == {"1": "", "2": "", "3": "year off"}


def test_only_the_four_quarters_of_the_year_itself_are_added_up(tmp_path):
    # A 52/53-week filer with two years on file. Then the last quarter is not there yet: nothing to judge the year by.
    ends = ("2023-12-30", "2024-03-30", "2024-06-29", "2024-09-28", "2024-12-28", "2025-03-29", "2025-06-28", "2025-09-27",
            "2026-01-03")
    rows = {("net_income", "quarterly", end): 25 for end in ends} | {("net_income", "annual", ends[-1]): 100}
    _, listed = _compare(tmp_path / "all", {"1": rows}, {"1": {**rows, ("net_income", "annual", ends[-1]): 130}})
    assert listed == {("1", "annual", ends[-1]): ("changed", "year off")}
    less = {k: v for k, v in rows.items() if k != ("net_income", "quarterly", ends[-1])}
    less["net_income", "quarterly", "2025-08-30"] = 25                                        # a fourth, not the year's last
    _, listed = _compare(tmp_path / "less", {"1": less}, {"1": {**less, ("net_income", "annual", ends[-1]): 130}})
    assert listed == {("1", "annual", ends[-1]): ("changed", "")}


def test_a_balance_is_not_added_up_from_its_quarters(tmp_path):
    assets = _year(100, 100, 100, 100, year=100, field="total_assets")
    _, listed = _compare(tmp_path, {"1": assets}, {"1": {**assets, ("total_assets", "annual", QUARTERS[-1]): 101}})
    assert listed == {("1", "annual", QUARTERS[-1]): ("changed", "")}


def test_the_rows_of_a_companys_second_file_count(tmp_path):
    # Years of an accounting standard the company left stand in a file of their own (#3141).
    side = _side(tmp_path / "side", {"1": GOOD}) / "cik=1"
    _side(tmp_path / "old", {"1": {("net_income", "annual_old", "2020-12-31"): 7}})
    (tmp_path / "old" / "cik=1" / "part-0.parquet").rename(side / "part-1.parquet")
    with duckdb.connect() as con:
        mod._rows(con, "after", side.parent)
        assert con.execute("SELECT count(*), max(value) FILTER (period_type = 'annual_old') FROM after").fetchone() == (6, 7)


def test_the_counts_are_of_all_companies(tmp_path):
    more = {**GOOD, ("net_income", "quarterly", "2026-03-31"): 5}
    less = {k: v for k, v in GOOD.items() if k != Q2}
    n, _ = _compare(tmp_path, {"1": GOOD, "2": GOOD, "3": GOOD}, {"1": more, "2": less, "3": GOOD})
    assert n == {"companies": 3, "changed": 0, "new": 1, "lost": 1, "marked": 1}


def test_one_value_served_twice_stops_the_count(tmp_path, capsys):
    # A comparison by key finds each of the two equal to the one before, and the year has five quarters to add up.
    before, after = _side(tmp_path / "b", {"1": GOOD}), _side(tmp_path / "a", {"1": GOOD})
    copy = _side(tmp_path / "copy", {"1": {Q2: GOOD[Q2]}}) / "cik=1" / "part-0.parquet"
    for twice in (False, True):
        if twice:
            copy.rename(after / "cik=1" / "part-1.parquet")
        with duckdb.connect() as con:
            mod._rows(con, "before", before)
            mod._rows(con, "after", after)
            if not twice:
                assert mod.compare(con, before, tmp_path / "out.csv")["marked"] == 0
                continue
            with pytest.raises(SystemExit):
                mod.compare(con, before, tmp_path / "out.csv")
    assert "serves 1 values twice, first 1 net_income quarterly 2025-06-30" in capsys.readouterr().err


# ---- the "before" side against the live store --------------------------------------------------------------------

ALL = {str(cik): GOOD for cik in range(1, 21)}


def _check(tmp_path, live: dict, version: int = 18, late: str = "", report: str = "", retyped: str = "", unread: str = "") -> int:
    """``late``: an answer of company 2 that came after the live typing. ``report``: its annual report that did.
    ``retyped``: a company the live store typed with the next version. ``unread``: an annual report of company 2 that only the live store holds."""
    before, served = _side(tmp_path / "before", ALL), _side(tmp_path / "live", {**ALL, **live}, version)
    answers = [tmp_path / "raw" / "sec" / "companyfacts" / cik / "2026-01-01.json.gz" for cik in ALL]
    newer = [tmp_path / "raw" / "sec" / late] if late else []
    for path in answers + newer:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        os.utime(path, (4e9, 4e9) if path in newer else (1, 1))
    if report:
        (before / "cik=2" / "own_xbrl.json").write_text(json.dumps({"reports": [report]}), encoding="utf-8")
        (served / "cik=2" / "own_xbrl.json").write_text(json.dumps({"reports": []}), encoding="utf-8")
    if unread:
        (before / "cik=2" / "own_xbrl.json").write_text(json.dumps({"reports": []}), encoding="utf-8")
        (served / "cik=2" / "own_xbrl.json").write_text(json.dumps({"reports": [unread]}), encoding="utf-8")
    if retyped:
        (served / f"cik={retyped}" / "extract_version").write_text(str(version + 1), encoding="utf-8")
    with duckdb.connect() as con:
        mod._rows(con, "before", before)
        return mod.check_live(con, before, served, answers)


def test_the_count_stops_when_before_is_not_what_is_live(tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        _check(tmp_path, {"2": {**GOOD, Q2: 21}})
    assert stop.value.code == 2 and "1 of 20 companies differ" in capsys.readouterr().err


def test_a_value_only_the_live_store_has_stops_it_too(tmp_path):
    with pytest.raises(SystemExit):
        _check(tmp_path, {"2": {**GOOD, ("net_income", "quarterly", "2026-03-31"): 5}})


def test_a_store_typed_with_another_version_proves_nothing(tmp_path, capsys):
    with pytest.raises(SystemExit):
        _check(tmp_path, {}, version=17)
    assert "only 0 of 20 companies" in capsys.readouterr().err


def test_one_company_typed_with_a_newer_version_shows_that_a_later_commit_is_live(tmp_path, capsys):
    with pytest.raises(SystemExit):
        _check(tmp_path, {}, retyped="2")
    assert "1 companies of the live store (2) are typed with a newer version" in capsys.readouterr().err


def test_one_company_with_a_report_before_does_not_read_shows_the_same(tmp_path, capsys):
    with pytest.raises(SystemExit):
        _check(tmp_path, {}, unread="0000000002-26-000001")
    assert "1 companies of the live store (2)" in capsys.readouterr().err


def test_a_live_store_that_can_confirm_too_few_companies_stops_it(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "COMPARED", 0.96)
    with pytest.raises(SystemExit):
        _check(tmp_path, {}, late="companyfacts/2/2026-01-01.json.gz")


@pytest.mark.parametrize("newer", [
    {"late": "companyfacts/2/2026-02-01.json.gz"}, {"late": "companyfacts/2/co_filer/a.json.gz"},
    {"report": "0000000002-26-000001"},
])
def test_a_company_with_a_file_newer_than_its_live_typing_is_left_out_of_the_check(tmp_path, newer):
    assert _check(tmp_path, {"2": {**GOOD, Q2: 21}}, **newer) == 19


def test_a_new_filing_no_figure_is_read_from_leaves_the_company_in_the_check(tmp_path):
    assert _check(tmp_path, {}, late="filings/documents/2/a.html.gz") == 20


# ---- a commit's own code over the stored answers -----------------------------------------------------------------

def _answer(cik: str, day: str, value: int) -> Path:
    raw = companyfacts.cik_dir(cik) / f"{day}.json.gz"
    fact = {"start": "2025-01-01", "end": "2025-03-31", "val": value, "accn": "0000000001-25-000001", "fy": 2025,
            "fp": "Q1", "form": "10-Q", "filed": "2025-05-01"}
    base.write_raw_json(raw, {"cik": int(cik), "entityName": f"Company {cik}",
                              "facts": {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [fact]}}}}})
    base.write_raw_json(common.meta_path(raw), {"cik": cik, "as_of": day, "fetched_at": 1.0, "run_id": "r", "accessions": []})
    return raw


def _files(folder: Path) -> dict:
    return {p: p.stat().st_mtime_ns for p in folder.rglob("*")}


def test_a_side_types_the_newest_answer_of_every_number_and_writes_nothing_live(tmp_path, monkeypatch):
    monkeypatch.setenv("RC_TMP_HDD_DIR", str(tmp_path / "shared"))
    _answer("1", "2025-05-02", 7)
    newest = [_answer("1", "2025-06-02", 8), _answer("22", "2025-05-02", 9)]
    market = common.raw_dir(companyfacts.NAME).parents[2]
    (market / "parquet" / mod.DATASET / "cik=1").mkdir(parents=True)
    assert mod.newest_answers(market) == newest
    work, live = tmp_path / "work", _files(market)
    work.mkdir()
    folder = mod.type_side(_REPO.parent, market, work, newest)
    with duckdb.connect() as con:
        mod._rows(con, "typed", folder)
        assert con.execute("SELECT cik, value FROM typed WHERE field = 'net_income' ORDER BY cik").fetchall() == [
            ("1", 8.0), ("22", 9.0)]
    assert folder.is_relative_to(work) and _files(market) == live and not (tmp_path / "shared").exists()


@pytest.mark.parametrize("wrong", ["an unreadable answer", "a tree without the code"])
def test_a_side_that_did_not_type_every_company_stops_the_count(tmp_path, capsys, wrong):
    answers = [_answer("1", "2025-05-02", 7), _answer("22", "2025-05-02", 9)]
    market = common.raw_dir(companyfacts.NAME).parents[2]
    (market / "parquet").mkdir(exist_ok=True)
    tree = _REPO.parent
    if wrong == "an unreadable answer":
        answers[1].write_bytes(b"cut off")
    else:
        tree = tmp_path / "empty"
        tree.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(SystemExit) as stop:
        mod.type_side(tree, market, work, answers)
    assert stop.value.code == 2
    assert ("1 of 2 companies not typed: 22" if tree == _REPO.parent else "did not run") in capsys.readouterr().err


@pytest.mark.parametrize("late, said", [
    ("raw/sec/companyfacts/22/co_filer/a.json.gz", ["22"]), ("raw/sec/filings/documents/1/a.html.gz", ["1"]),
    ("parquet/yfinance/fx/part-0.parquet", ["the exchange rates"]), ("parquet/wrds/exrt/a/part-0.parquet", ["the exchange rates"]),
    ("raw/sec/companyfacts/22/2026-02-01.json.gz", []),                 # a newer answer of its own: both sides read the older one
    ("parquet/prices/part-0.parquet", []),
])
def test_a_file_both_sides_read_that_came_in_meanwhile_is_named(tmp_path, late, said):
    answers = [tmp_path / "raw" / mod.DATASET / cik / "2026-01-01.json.gz" for cik in ("1", "22")]
    path = tmp_path / late
    path.parent.mkdir(parents=True)
    path.touch()
    os.utime(path, (100, 100))
    assert mod.came_in(tmp_path, answers, 99) == said and mod.came_in(tmp_path, answers, 101) == []


# ---- the whole command -------------------------------------------------------------------------------------------

def _main(tmp_path, monkeypatch, live: dict, *options: str) -> tuple[int, Path]:
    """Run the command in a repository of two commits. What each types is invented: with the second, company 2 loses a
    quarter and company 3 gets one more."""
    market, out, repo = tmp_path / "market", tmp_path / "out", tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    for args in (["init", "-q"], *([["add", "code.txt"], ["commit", "-qm", "c"]] * 2)):
        if args[0] == "add":
            (repo / "code.txt").write_text("new" if (repo / "code.txt").exists() else "old", encoding="utf-8")
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo, check=True)
    monkeypatch.setattr(mod, "__file__", str(repo / "scripts" / "sec_count.py"))
    _side(market / "parquet" / mod.DATASET, live)
    for cik in ALL:
        answer = market / "raw" / mod.DATASET / cik / "2026-01-01.json.gz"
        answer.parent.mkdir(parents=True)
        answer.touch()
        os.utime(answer, (1, 1))
    typed = {"old": ALL, "new": {**ALL, "2": {k: v for k, v in GOOD.items() if k != Q2},
                                 "3": {**GOOD, ("net_income", "quarterly", "2026-03-31"): 5}}}

    def type_side(tree, market, work, answers):
        assert all(a.is_relative_to(market) for a in answers)               # the real one names them from there
        return _side(work / "typed", typed[(tree / "revenuechaser" / "code.txt").read_text(encoding="utf-8")])
    monkeypatch.setattr(mod, "type_side", type_side)
    monkeypatch.setenv("RC_MARKET_RAW_DIR", str(market))
    out.mkdir()
    (out / "sec-count.csv").write_text("an older result", encoding="utf-8")
    return mod.main(["HEAD~1", "HEAD", "--out", str(out), *options]), out / "sec-count.csv"


def test_the_command_prints_the_line_for_the_pull_request(tmp_path, monkeypatch, capsys):
    code, listed = _main(tmp_path, monkeypatch, ALL)
    last = capsys.readouterr().out.splitlines()[-1]
    assert code == 0 and last.startswith("Live check: ") and "equal to the live store at 20 of them" in last
    assert ", 20 companies counted, 0 changed, 1 new, 1 lost, 1 marked" in last
    assert "net_income" in listed.read_text(encoding="utf-8") and list(listed.parent.iterdir()) == [listed]


def test_a_market_folder_named_by_a_link_is_read(tmp_path, monkeypatch):
    (tmp_path / "disk").mkdir()
    (tmp_path / "market").symlink_to(tmp_path / "disk")
    assert _main(tmp_path, monkeypatch, ALL)[0] == 0


def test_the_command_stops_without_a_result_when_before_is_not_live(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        _main(tmp_path, monkeypatch, {**ALL, "3": {**GOOD, Q2: 21}})
    assert "Live check:" not in capsys.readouterr().out and list((tmp_path / "out").iterdir()) == []


def test_a_count_that_skipped_the_live_store_gives_no_line(tmp_path, monkeypatch, capsys):
    code, _ = _main(tmp_path, monkeypatch, {**ALL, "3": {**GOOD, Q2: 21}}, "--no-live")
    assert code == 0 and "Live check:" not in capsys.readouterr().out
