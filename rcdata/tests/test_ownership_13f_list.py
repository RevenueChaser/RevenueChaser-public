"""``sec/13f_list`` (#926): the SEC's Official List of Section 13(f) Securities, one text file per quarter, a held
quarter not asked again, typed to one Parquet file. Offline: the page and the files are fixtures."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import sec, sec13f_list

PAGE = sec13f_list.PAGE_PATH
Q2, Q3 = "/files/investment/13flist2026q2-txt.txt", "/files/investment/13flist2026q3.txt"
LIST = (b"037833100*APPLE INC                     COM                                    E\n"
        b"037833900 APPLE INC                     CALL                                   E\n"
        b"C10268AC1 BLACKBERRY LTD                DEBT  3.750%11/1           *D*         U\n")
DROPPED = b"C10268AC2 BLACKBERRY LTD                DEBT  3.750%11/1           *D*         U\n"


@pytest.fixture
def sets(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    page = (f'<a href="/files/investment/13flist2026q3.pdf">pdf</a><a href="{Q2}">q2</a>'
            f'<a href="{Q3}">q3</a><a href="{Q3}">again</a>').encode()
    http_mock.add(PAGE, page)
    http_mock.add(Q2, LIST)
    http_mock.add(Q3, LIST + DROPPED)
    return http_mock


def _run():
    ctx = base.RunContext(run_id="r1", dataset=sec13f_list.NAME, sleep=lambda s: None)
    return ctx, sec13f_list.DATASET.to_parquet_all(ctx, sec13f_list.DATASET.fetch(ctx, date(2026, 11, 17)))


def test_each_quarters_text_list_is_fetched_once_and_typed(sets):
    ctx, out = _run()
    assert sorted(p.name for p in sec13f_list.raw_dir().glob("*.txt")) == ["2026q2.txt", "2026q3.txt"]
    assert len(sets.calls("/files/investment/")) == 2 and len(out) == 1
    sql = f"SELECT * FROM read_parquet({base.sql_path(out[0])}) ORDER BY quarter, cusip"
    rows = duckdb.connect().execute(sql).fetchall()
    apple = [("037833100", True, "APPLE INC", "COM"), ("037833900", False, "APPLE INC", "CALL")]
    assert rows == [(q, *r) for q in ("2026q2", "2026q3") for r in apple]           # the *D* row is not on it
    sets.requests.clear()
    ctx, again = _run()
    assert not sets.calls("/files/investment/") and len(sets.calls(PAGE)) == 1     # held: the page only
    assert again == []                       # and the file is left alone: a rewrite derives a quarter again (#2664)


def test_a_list_that_repeats_an_earlier_quarters_is_not_kept_and_a_held_one_is_asked_again(sets):
    """2025q3 was held byte for byte as 2025q1 (found 23 Dec 2026), and a held quarter was never asked again."""
    held = sec13f_list.raw_dir() / "2026q3.txt"
    sets.routes.insert(0, (Q3, LIST, 200, {}))
    ctx, _ = _run()
    assert not held.exists() and any("2026q3" in n and "is the list of 2026q2" in n for n in ctx.notes)
    held.write_bytes(LIST)
    _run()
    assert held.read_bytes() == LIST                                               # still the copy: left as it is
    sets.routes.pop(0)
    _run()
    assert held.read_bytes() == LIST + DROPPED
    sets.requests.clear()
    _run()
    assert not sets.calls("/files/investment/")


def _held_copy(sets, answer: tuple[bytes, int]) -> None:
    """2026q2 is held as a copy of 2026q1 and its link answers ``answer``; 2026q3 is new."""
    sec13f_list.raw_dir().mkdir(parents=True)
    for quarter in ("2026q1", "2026q2"):
        (sec13f_list.raw_dir() / f"{quarter}.txt").write_bytes(LIST)
    q1 = "/files/investment/13flist2026q1.txt"
    page = f'<a href="{q1}">q1</a><a href="{Q2}">q2</a><a href="{Q3}">q3</a>'.encode()
    sets.routes[:0] = [(PAGE, page, 200, {}), (Q2, *answer, {})]


@pytest.mark.parametrize("answer", [(b"gone", 404), (b"<html>busy</html>", 200)])
def test_a_held_copy_that_cannot_be_asked_again_does_not_stop_the_newer_lists(sets, answer):
    _held_copy(sets, answer)
    ctx, _ = _run()
    assert (sec13f_list.raw_dir() / "2026q3.txt").exists() and any("held copy stays" in n for n in ctx.notes)
    assert (sec13f_list.raw_dir() / "2026q2.txt").read_bytes() == LIST


def test_a_dead_link_of_an_older_quarter_does_not_stop_the_newer_lists_and_a_dropped_connection_does(
        sets, monkeypatch):
    sets.routes.insert(0, (Q2, b"gone", 404, {}))
    ctx, out = _run()
    assert [p.stem for p in sec13f_list.held()] == ["2026q3"] and len(out) == 1
    assert any("2026q2 is missing" in n for n in ctx.notes)
    (sec13f_list.raw_dir() / "2026q3.txt").unlink()
    asked, get = len(sets.calls(Q3)), sec.get

    def dropped(ctx, pacer, url, **kw):
        if url.endswith(Q2):
            raise base.SourceError("connection dropped", transport=True)
        return get(ctx, pacer, url, **kw)
    monkeypatch.setattr(sec, "get", dropped)
    with pytest.raises(base.SourceError):
        _run()
    assert len(sets.calls(Q3)) == asked


def test_a_backfill_types_the_held_lists_again_and_a_stray_file_is_no_list(sets, monkeypatch):
    _run()
    (sec13f_list.raw_dir() / "readme.txt").write_bytes(LIST)
    assert sec13f_list.arrived_after(0.0) == [date(2026, 6, 30), date(2026, 9, 30)]
    parse = sec13f_list.parse
    monkeypatch.setattr(sec13f_list, "parse", lambda q, body: parse(q, body)[:1])
    ctx = base.RunContext(run_id="r2", dataset=sec13f_list.NAME, sleep=lambda s: None)
    sec13f_list.DATASET.backfill(ctx, None, date(2026, 11, 18))
    sql = f"SELECT quarter, cusip FROM read_parquet({base.sql_path(sec13f_list.parquet_path())}) ORDER BY 1"
    assert duckdb.connect().execute(sql).fetchall() == [("2026q2", "037833100"), ("2026q3", "037833100")]


@pytest.mark.parametrize("status", [403, 429, 503])
def test_a_refusal_for_a_held_copy_stops_the_run(sets, status):
    _held_copy(sets, (b"slow down", status))
    with pytest.raises(base.SourceError) as e:
        _run()
    assert e.value.status == status and not sets.calls(Q3)


def test_the_day_cap_reached_at_a_held_copy_stops_the_run(sets, monkeypatch):
    _held_copy(sets, (LIST, 200))
    get = sec.get

    def capped(ctx, pacer, url, **kw):
        if url.endswith(Q2):
            raise base.CapReached("sec: day cap reached")
        return get(ctx, pacer, url, **kw)
    monkeypatch.setattr(sec, "get", capped)
    with pytest.raises(base.CapReached):
        _run()
    assert not sets.calls(Q3)


def test_an_answer_that_is_not_the_list_is_not_kept(sets):
    sets.routes.insert(0, (Q3, b"<html>busy</html>", 200, {}))
    with pytest.raises(base.SourceError, match="not the fixed-width list"):
        _run()
    assert not (sec13f_list.raw_dir() / "2026q3.txt").exists()
