"""#3517: a SEC ticker list that lost many names at once is not used before a later weekly list is as short. The list
before it stays in use, and the run and one build issue name that one, the run with its age."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core import calendar
from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import ops, serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.spine import security, sec_tickers, wrds

from . import spine_fixture as fx

ROWS = fx.SEC_FILE["data"]                                   # 15 names
GONE = {"OTCX", "NOEX", "VYLR", "AEM", "WFC-PC"}
SHORT = [r for r in ROWS if r[2] not in GONE]                # 10 names
FULL_WEEK, SHORT_WEEK, NEXT_WEEK = "2026-10-27", "2026-11-03", "2026-11-10"


@pytest.fixture(autouse=True)
def env(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(serving, "MAX_SHRINK", 0.2)          # the fixture's file has 15 names: under 12 is too short
    return http_mock


def _run(http_mock, day: str, data, **params) -> dict:
    http_mock.routes[:] = [r for r in http_mock.routes if r[0] != "company_tickers_exchange.json"]
    http_mock.add("company_tickers_exchange.json", dict(fx.SEC_FILE, data=data))
    return base.run_request({"dataset": sec_tickers.NAME, "params": {"as_of": day, **params}})


def _tickers() -> set[str]:
    with serving.open_read("spine") as con:
        return {t for t, in con.execute("SELECT ticker FROM security").fetchall()}


def _short_issues() -> list[dict]:
    return [i for i in ops.open_issues(security.NAME, limit=500)[1] if i["kind"] == "sec_list_short"]


def test_a_short_list_is_kept_but_the_one_before_it_stays_in_use(env, monkeypatch):
    _run(env, FULL_WEEK, ROWS)
    before = _tickers()
    assert GONE <= before and not _short_issues()
    monkeypatch.setattr(calendar, "today_ny", lambda: date(2026, 11, 5))
    row = _run(env, SHORT_WEEK, SHORT)
    assert row["result"] != "failed"
    assert (sec_tickers.parquet_dir() / f"date={SHORT_WEEK}" / "part-0.parquet").exists()
    assert _tickers() == before
    with serving.open_read("spine") as con:                  # no period ends on the held list's day
        assert con.execute("SELECT count(*) FROM security_history WHERE valid_to IS NOT NULL").fetchone() == (0,)
    (issue,) = _short_issues()
    assert issue["key"] == SHORT_WEEK
    for text in (row["note"], issue["detail"]):
        assert "2026-11-03 has 10 names, 5 fewer than the list in use of 2026-10-27" in text
    assert "the list in use is 9 days old" in row["note"]
    monkeypatch.setattr(calendar, "today_ny", lambda: date(2026, 11, 8))           # a later build says the new age
    assert "the list in use is 12 days old" in _run(env, SHORT_WEEK, SHORT)["note"]
    assert "2000001" in {str(c).lstrip("0") for c in wrds._sec_ciks()}       # VYLR: asked for from the list in use


def test_a_second_short_list_the_next_week_is_used(env):
    _run(env, FULL_WEEK, ROWS)
    _run(env, SHORT_WEEK, SHORT)
    row = _run(env, NEXT_WEEK, SHORT, allow_shrink=True)     # the swap guard's own consent is a separate decision
    assert row["result"] == "changed"
    assert _tickers() == {t.replace(".", "-") for _, _, t, _ in SHORT}
    assert not _short_issues() and "not used until" not in (row["note"] or "")


def test_a_second_look_the_same_week_confirms_nothing(env):
    _run(env, FULL_WEEK, ROWS)
    _run(env, SHORT_WEEK, SHORT)
    _run(env, "2026-11-04", SHORT)
    assert GONE <= _tickers() and len(_short_issues()) == 1


def test_a_second_list_much_shorter_still_confirms_nothing(env):
    _run(env, FULL_WEEK, ROWS)
    _run(env, SHORT_WEEK, SHORT)
    _run(env, NEXT_WEEK, SHORT[:5])
    assert GONE <= _tickers() and [i["key"] for i in _short_issues()] == [NEXT_WEEK]


def test_a_list_that_is_coming_back_confirms_nothing(env):
    _run(env, FULL_WEEK, ROWS)
    _run(env, SHORT_WEEK, SHORT[:8])
    _run(env, NEXT_WEEK, SHORT + [[4000001, "NEW CO", "NEWC", "NYSE"]])            # 11 names after 8: between the two
    assert GONE <= _tickers() and [i["key"] for i in _short_issues()] == [NEXT_WEEK]


def test_a_full_list_after_a_short_one_is_used_and_closes_the_issue(env):
    _run(env, FULL_WEEK, ROWS)
    _run(env, SHORT_WEEK, SHORT)
    _run(env, NEXT_WEEK, ROWS + [[4000001, "NEW CO", "NEWC", "NYSE"]])
    assert GONE | {"NEWC"} <= _tickers() and not _short_issues()


def test_a_normal_weeks_loss_is_used_at_once(env):
    _run(env, FULL_WEEK, ROWS)
    _run(env, SHORT_WEEK, [r for r in ROWS if r[2] not in {"OTCX", "NOEX"}])
    assert not {"OTCX", "NOEX"} & _tickers() and not _short_issues()


def test_a_drop_is_used_exactly_as_far_as_the_swap_guard_lets_it_in(env, monkeypatch):
    """B, 2 Jan 2027: a list that the rule uses and the guard refuses would stop every build. No run here has a shrink
    allowed: one name of 100 goes in, one more than that waits, and neither build is refused."""
    monkeypatch.setattr(serving, "MAX_SHRINK", 0.01)
    names = [[5000000 + i, f"COMPANY {i} INC", f"Q{chr(65 + i // 26)}{chr(65 + i % 26)}", "NYSE"] for i in range(100)]
    _run(env, FULL_WEEK, names)
    assert _run(env, SHORT_WEEK, names[:99])["result"] == "changed" and len(_tickers()) == 99
    assert _run(env, NEXT_WEEK, names[:97])["result"] != "failed" and len(_tickers()) == 99
    assert [i["key"] for i in _short_issues()] == [NEXT_WEEK]
