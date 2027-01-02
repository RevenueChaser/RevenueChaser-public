"""A ticker whose SEC number changed is joined by itself only when the filings prove it (#2950).

Sysco became Sysco Holdings on 16 Dec 2026 under a new CIK and was served without its years for a day, and nothing
said so. The dates below are Sysco's; the other cases are the ones a join must refuse.
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import base, cik_history
from revenuechaser.rcdata.build.fundamentals import cik_moves, common, companyfacts, facts, filings, tables

from . import fund_fixture as fx

OLD, NEW, OTHER = "96021", "2134688", "777"
DAY = date(2026, 12, 16)
SYY = {"ticker": "SYY", "cik": NEW, "name": "SYSCO HOLDINGS CORP", "exchange": "NYSE", "tier": "A"}
MOVED = {"ticker": "SYY", "cik": NEW, "field": "cik", "value": OLD, "valid_from": date(2026, 11, 1),
         "valid_to": DAY, "source": "sec"}


@pytest.fixture(autouse=True)
def pairs(monkeypatch):
    """The hand list, empty: ``(joined, denied)`` a test fills."""
    joined: dict[str, str] = {}
    denied: set[tuple[str, str]] = set()
    monkeypatch.setattr(cik_history, "seed", lambda: joined)
    monkeypatch.setattr(cik_history, "denied", lambda: frozenset(denied))
    return joined, denied


def _write(path, schema, rows: list[dict]) -> None:
    con = duckdb.connect()
    try:
        base.rows_table(con, "t", schema, [{**{c: None for c, _ in schema}, **r} for r in rows])
        base.write_parquet(con, "SELECT * FROM t", path)
    finally:
        con.close()


def filed(cik: str, *forms: tuple[str, date]) -> None:
    _write(common.parquet_dir(filings.NAME) / f"cik={cik}" / "filings.parquet", filings.FILING,
           [{"cik": cik, "accession": f"{cik}-{i}", "form": f, "filing_date": d} for i, (f, d) in enumerate(forms)])


def years(cik: str, *rows: tuple[int, float, date]) -> None:
    _write(common.parquet_dir(companyfacts.NAME) / f"cik={cik}" / "part-0.parquet", facts.FACT,
           [{"cik": cik, "field": "revenue", "period_type": "annual", "period_end": date(y, 6, 30), "value": v,
             "unit": "USD", "filed": d, "accn": f"{cik}-{y}", "form": "10-K", "derived": False, "preliminary": False,
             "source": facts.SOURCE} for y, v, d in rows])


def a_real_move() -> None:
    fx.spine(rows=[SYY], history=[MOVED])
    filed(NEW, ("8-K", DAY), ("8-K12B", DAY))
    filed(OLD, ("10-K", date(2026, 8, 20)), ("25-NSE", DAY))
    years(OLD, (2025, 81.0, date(2025, 8, 20)), (2026, 82.0, date(2026, 8, 20)))


def only() -> cik_moves.Move:
    [move] = cik_moves.review(common.universe())
    return move


def test_a_move_the_filings_prove_is_joined_and_named():
    a_real_move()
    move = only()
    assert (move.tickers, move.old, move.new, move.status, move.day) == (("SYY",), OLD, NEW, "joined", DAY)
    assert common.predecessor_ciks() == {NEW: [OLD]} and common.moved_on() == {OLD: DAY}
    [(kind, key, detail)] = cik_moves.issues(common.universe())
    assert (kind, key) == ("cik_joined", f"{OLD}>{NEW}") and f"{NEW}-1" in detail and "SYY" in detail


def test_with_no_successor_form_it_is_named_and_never_joined():
    a_real_move()
    filed(NEW, ("8-K", DAY), ("8-K12B/A", DAY))
    assert only().status == "look" and common.predecessor_ciks() == {}
    [(kind, _, detail)] = cik_moves.issues(common.universe(), without_figures=[NEW])
    assert kind == "cik_needs_a_look" and "no 8-K12B" in detail and "no annual figures now" in detail


def test_a_successor_whose_ticker_changed_the_same_day_is_named_3383(pairs):
    """VBNK became VRSA: no ticker's number changed, so there is no pair, and nothing said that its years are missing."""
    joined, denied = pairs
    fx.spine(rows=[SYY])
    filed(NEW, ("8-K", DAY), ("8-K12B", DAY))
    [(kind, key, detail)] = cik_moves.issues(common.universe(), without_figures=[NEW])
    assert (kind, key) == ("cik_needs_a_look", f"?>{NEW}") and "SYY" in detail and f"{NEW}-1 on {DAY}" in detail
    assert cik_moves.issues(common.universe()) == []                                      # it has figures
    denied.add((OLD, NEW))
    assert cik_moves.issues(common.universe(), without_figures=[NEW]) == []               # settled, no
    denied.clear()
    joined[OLD] = NEW
    assert cik_moves.issues(common.universe(), without_figures=[NEW]) == []               # settled, joined


def test_a_company_without_figures_and_without_a_successor_form_is_not_named_3383():
    fx.spine(rows=[SYY])
    filed(NEW, ("8-K", DAY))
    assert cik_moves.issues(common.universe(), without_figures=[NEW]) == []


@pytest.mark.parametrize("left, status", [(date(2026, 12, 11), "joined"), (date(2026, 12, 10), "look"),
                                          (date(2027, 1, 15), "joined"), (date(2027, 1, 16), "look")])
def test_the_successor_form_has_to_be_of_the_days_the_ticker_moved(left, status):
    """An 8-K12B from an older reorganisation of the company that took the ticker over proves nothing."""
    a_real_move()
    fx.spine(rows=[SYY], history=[{**MOVED, "valid_to": left}])
    assert only().status == status, only().why


def test_a_pair_the_spine_alone_ends_leaves_the_served_file_too():
    """No partition changes when a second ticker is found to have left the same number, so nothing but the open move
    itself can mark the company."""
    a_real_move()
    fx.run(tables.NAME, "2026-12-18")
    served = "SELECT count(*) FROM fundamental_fact WHERE cik = ? AND field = 'revenue'"
    assert fx.q(served, NEW) == [(2,)]
    fx.spine(rows=[SYY, {**SYY, "ticker": "NEXT", "cik": OTHER}],
             history=[MOVED, {**MOVED, "ticker": "NEXT", "cik": OTHER}])
    check = fx.run(tables.NAME, "2026-12-19", allow_shrink=True)
    assert "built on the live file" in (check.get("note") or ""), check
    assert fx.q(served, NEW) == [(0,)]


@pytest.mark.parametrize("end", [date(2026, 12, 10), date(2027, 2, 15)])
def test_an_old_number_that_did_not_end_around_that_day_is_not_joined(end):
    a_real_move()
    filed(OLD, ("25-NSE", end))
    assert only().status == "look" and "no end of its registration" in only().why


@pytest.mark.parametrize("end", [date(2026, 12, 11), date(2027, 2, 14)])
def test_the_window_is_five_days_before_to_sixty_after(end):
    a_real_move()
    filed(OLD, ("15-12G", end))
    assert only().status == "joined"


def test_a_new_number_with_older_years_of_its_own_is_another_company():
    """SUPN: the buyer took the ticker over and has annual reports from before."""
    a_real_move()
    years(NEW, (2024, 1.0, date(2025, 3, 1)))
    assert only().status == "look" and "of its own" in only().why


def test_an_old_number_with_no_annual_figures_is_not_joined():
    a_real_move()
    years(OLD, (2026, 82.0, date(2027, 1, 5)))
    assert only().status == "look" and "no annual figures held" in only().why


@pytest.mark.parametrize("own, status", [
    (((2025, 81.0), (2026, 82.0)), "joined"), (((2025, 81.0), (2026, 5.0)), "look"), (((2027, 9.0),), "joined"),
    (((2026, 82.5),), "joined"), (((2026, 90.0),), "look")])
def test_the_figures_both_report_have_to_agree_for_the_most_part(own, status):
    a_real_move()
    years(NEW, *((y, v, date(2027, 8, 20)) for y, v in own))
    assert only().status == status, only().why


def test_the_hand_list_wins_both_ways(pairs):
    joined, denied = pairs
    a_real_move()
    denied.add((OLD, NEW))
    assert only().status == "denied" and common.predecessor_ciks() == {} == dict(cik_moves.to_read(common.universe()))
    denied.clear()
    joined[OLD] = NEW
    assert only().status == "listed" and common.predecessor_ciks() == {NEW: [OLD]}
    joined[OLD] = OTHER
    assert only().status == "look" and common.predecessor_ciks() == {}
    assert [k for k, _, _ in cik_moves.issues(common.universe())] == ["cik_needs_a_look"]


def test_a_number_another_ticker_still_holds_is_no_old_number():
    a_real_move()
    fx.spine(rows=[SYY, {**SYY, "ticker": "SYYB", "cik": OLD}], history=[MOVED])
    assert cik_moves.review(common.universe()) == []


def test_two_new_numbers_of_one_old_one_are_both_left_to_a_person():
    a_real_move()
    fx.spine(rows=[SYY, {**SYY, "ticker": "NEXT", "cik": OTHER}],
             history=[MOVED, {**MOVED, "ticker": "NEXT", "cik": OTHER}])
    assert [m.status for m in cik_moves.review(common.universe())] == ["look", "look"]
    assert common.predecessor_ciks() == {}


def test_two_tickers_of_one_company_are_one_move():
    a_real_move()
    fx.spine(rows=[SYY, {**SYY, "ticker": "SYY-P"}], history=[MOVED, {**MOVED, "ticker": "SYY-P"}])
    assert only().tickers == ("SYY", "SYY-P")


def test_the_old_numbers_files_are_read_before_it_can_be_judged():
    a_real_move()
    (common.parquet_dir(companyfacts.NAME) / f"cik={OLD}" / "part-0.parquet").unlink()
    (common.parquet_dir(filings.NAME) / f"cik={OLD}" / "filings.parquet").unlink()
    assert only().status == "look"
    assert cik_moves.to_read(common.universe()) == {OLD: DAY}


def test_a_build_on_the_live_file_serves_a_joined_company_once():
    """A joined company is built again every time, so its copied years, filings and report days must not pile up."""
    a_real_move()
    _write(common.parquet_dir(filings.NAME) / f"cik={OLD}" / "filings.parquet", filings.FILING, [
        {"cik": OLD, "accession": "0-1", "form": "8-K", "item": "2.02", "filing_date": date(2026, 7, 28)},
        {"cik": OLD, "accession": "0-2", "form": "25-NSE", "filing_date": DAY}])

    def served() -> list[int]:
        return [fx.q(f"SELECT count(*) FROM {t} WHERE cik = ?", NEW)[0][0]
                for t in ("fundamental_fact", "filing_item", "earnings_event")]

    fx.run(tables.NAME, "2026-12-18")
    first = served()
    assert first[0] == 2 and first[2] == 1
    check = fx.run(tables.NAME, "2026-12-19")
    assert "built on the live file" in (check.get("note") or ""), check
    assert served() == first


def test_the_old_numbers_list_is_read_again_for_its_end(monkeypatch, http_mock):
    """The day index is asked for a few days only, so the old list read before the move would never show the 25-NSE."""
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine(rows=[{**SYY, "cik": OLD}])
    fx.filing_routes(http_mock, {
        OLD: fx.submissions(OLD, [("0-1", "25-NSE", DAY.isoformat(), "", "x.xml", "")]),
        NEW: fx.submissions(NEW, [("0-2", "8-K12B", DAY.isoformat(), "", "x.htm", "")])})
    fx.sec_routes(http_mock, {}, {})

    def asked() -> int:
        return len(http_mock.calls(f"submissions/CIK{int(OLD):010d}"))

    fx.run(filings.NAME, "2026-12-10")
    fx.spine(rows=[SYY], history=[MOVED])
    fx.run(filings.NAME, "2026-12-17")                       # the new number's own list, which names the day
    fx.run(filings.NAME, "2026-12-18")
    assert asked() == 2
    fx.run(filings.NAME, "2026-12-21")
    assert asked() == 2, "read once after the day, not every night"


def test_a_company_that_loses_its_annual_figures_is_named_until_it_has_some_again():
    """The live file had SYY's years under the old number; the ticker moves with nothing that proves the move."""
    def lost() -> list[str]:
        return [i["key"] for i in ops.open_issues(tables.NAME, limit=50)[1] if i["kind"] == "annual_figures_lost"]

    fx.spine(rows=[{**SYY, "cik": OLD}])
    fx.parquet_root()
    years(OLD, (2026, 82.0, date(2026, 8, 20)))
    assert fx.run(tables.NAME, "2026-12-15")["result"] != "failed"
    assert lost() == []
    fx.spine(rows=[SYY], history=[MOVED])
    check = fx.run(tables.NAME, "2026-12-16")
    assert "1 company(ies) lost their annual figures: SYY" in (check.get("note") or ""), check
    assert lost() == ["SYY"]
    fx.run(tables.NAME, "2026-12-17")
    assert lost() == ["SYY"], "still empty, though the live file it is compared with is empty too"
    filed(NEW, ("8-K12B", DAY))
    filed(OLD, ("25-NSE", DAY))
    fx.run(tables.NAME, "2026-12-18")
    assert lost() == []
    assert fx.q("SELECT value FROM fundamental_fact WHERE cik = ? AND field = 'revenue'", NEW) == [(82.0,)]
