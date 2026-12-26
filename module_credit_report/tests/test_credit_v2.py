"""What v2's Credit Report screen reads (``/api/credit-report/v2`` and its ``/debts``, #1238): v1's page as words. Every
number here is invented."""
from __future__ import annotations

import json
from datetime import date
from html import unescape

import pytest

from revenuechaser.app import dashboard
from revenuechaser.module_credit_report import ai_debt, board, extract, ingest, own_debt, v2
from revenuechaser.module_credit_report.tests import v2_rows as rows


@pytest.fixture(autouse=True)
def fresh_memo():
    dashboard._RENDER_MEMO.clear()
    yield
    dashboard._RENDER_MEMO.clear()


def _page(data: dict, ai: dict | None, own: dict | None, today: date = rows.TODAY) -> str:
    return " ".join(unescape(board.render_html({**data, "ai_debt": ai, "own_debt": own}, today=today)).split())


def _texts(answer: object):
    """Every text of an answer, but the ones that only v2 has or that are no text of the page."""
    if isinstance(answer, str):
        yield answer
    elif isinstance(answer, list | tuple):
        for item in answer:
            yield from _texts(item)
    elif isinstance(answer, dict):
        for key, item in answer.items():
            if key not in ("help", "tone", "total"):
                yield from _texts(item)


def test_the_sample_of_the_web_is_what_the_dashboard_answers():
    """Written by ``python -m revenuechaser.module_credit_report.tests.v2_rows``."""
    assert json.loads(rows.SAMPLE.read_text(encoding="utf-8")) == json.loads(json.dumps(rows.sample()))


@pytest.mark.parametrize("back", [0, 2])
def test_every_text_stands_on_v1s_page(back):
    ai, own = rows.ai(), rows.own()
    answer = {**v2.report_answer(rows.report(back), rows.TODAY), **v2.debts_answer(ai, own)}
    page = _page(rows.report(back), ai, own)
    assert [t for t in _texts(answer) if " ".join(t.split()) not in page] == []


def test_a_rejected_cell_keeps_its_reason_and_shows_no_value():
    answer = v2.report_answer(rows.report(), rows.TODAY)
    cell = answer["sections"][0]["rows"][2]
    assert cell["value"] == "not shown: snippet not on page 2" and cell["bad"] is True
    assert "999" not in json.dumps(answer)
    assert answer["trend"]["rows"][3]["cells"][11] == {
        "value": "not shown", "title": "a cell of this row failed its check", "bad": True}
    assert answer["trend"]["rows"][2]["cells"][4] is None


def test_the_age_line_warns_after_a_missed_week():
    assert v2.report_answer(rows.report(), rows.TODAY)["late"] is False
    late = v2.report_answer(rows.report(), date(2031, 9, 20))
    assert late["late"] is True and late["age"].endswith("22 days ago — a weekly report is overdue")


def test_a_skipped_report_has_its_reason_and_its_next_try_and_a_read_one_has_neither():
    """#1834 N5."""
    answer = v2.report_answer(rows.report(), rows.TODAY)
    files = {line.split(":")[0]: line for line in answer["files"]}
    assert len(answer["skipped"]["lines"]) == 3 and answer["skipped"]["head"].startswith("3 reports not shown.")
    for line in answer["skipped"]["lines"]:
        assert line.startswith(files[line.split(":")[0]])
    assert [line.split(" · ")[-1] for line in answer["skipped"]["lines"]] == [
        "next try: the next reading pass", "no next try while its reading stays the same",
        "next try: the next reading pass checks its stored reading"]
    assert v2.report_answer({**rows.report(), "skipped": []}, rows.TODAY)["skipped"] == {"head": "", "lines": []}


@pytest.mark.parametrize("path", ["/view/module_credit_report", "/api/credit-report/v2"])
def test_a_failed_try_is_said_although_no_data_file_changed(path, rawstore_tmp_db, monkeypatch):
    """A failed try writes only the reader's own file in the inbox, so the kept answer looks at the inbox too."""
    asked = []
    monkeypatch.setattr(board, "report", lambda week=None: asked.append(week) or rows.report())
    monkeypatch.setattr(ai_debt, "payload", rows.ai)
    monkeypatch.setattr(own_debt, "payload", rows.own)

    def read() -> int:
        assert dashboard.app.test_client().get(path).status_code == 200
        return len(asked)

    assert (read(), read()) == (1, 1)
    ingest.inbox().mkdir(parents=True)
    (ingest.inbox() / "sha14.reader.json").write_text("{}", encoding="utf-8")
    assert read() == 2


def test_no_report_and_a_section_the_reading_leaves_out_say_so():
    none = v2.report_answer(rows.EMPTY, rows.TODAY)
    assert (none["age"], none["sections"], none["read"], none["shown"]) == (board.NO_REPORT, [], False, None)
    last = v2.report_answer(rows.report(), rows.TODAY)["sections"][-1]
    assert last == {"title": board.SECTION_TITLES[extract.SECTIONS[-1]], "rows": [], "empty": board.NO_SECTION}


def test_a_value_that_is_not_known_is_blank_and_never_the_word_none():
    """A report with no stated date and a level without its printed form are blank, as v1 always wrote them."""
    data = rows.report()
    data["weeks"][13].update(report_date=None, run=None)
    data["trend"][0]["cells"][0]["printed"] = None
    answer = v2.report_answer(data, rows.TODAY)
    assert answer["weeks"][13] == {"date": "", "label": ""}
    assert answer["trend"]["rows"][0]["cells"][0]["title"].startswith("as printed: ,")
    assert "None" not in _page(data, None, None)


def test_the_help_is_v1s_but_for_its_two_buttons():
    said = v2.report_answer(rows.EMPTY, rows.TODAY)["help"]
    page = _page(rows.EMPTY, None, None)
    assert said[0] in page and said[2] in page and "Fetch" not in " ".join(said)


def test_a_debt_section_without_rows_says_which_kind_of_nothing_it_is():
    empty = v2.debts_answer(None, None)
    assert (empty["ai"]["message"], empty["own"]["message"], empty["whole"]) == (ai_debt.NOT_BUILT, own_debt.NOT_BUILT, True)
    broken = v2.debts_answer({}, {})
    assert broken["ai"]["message"] == "The stored file could not be drawn (KeyError)."
    assert broken["own"]["message"] == "The stored rows could not be drawn (KeyError)." and broken["whole"] is False
    unread = v2.debts_answer(rows.ai(), rows.own(debts=None))
    assert unread["own"]["no_debts"] == own_debt.NO_DEBTS and unread["whole"] is False


def _get(path: str) -> dict:
    r = dashboard.app.test_client().get("/api/credit-report/v2" + path)
    assert r.status_code == 200
    return r.get_json()


def test_the_routes_read_a_week_and_the_debts_apart(monkeypatch):
    asked = []
    monkeypatch.setattr(board, "report", lambda week=None: asked.append(week) or rows.report(2 if week else 0))
    monkeypatch.setattr(ai_debt, "payload", lambda: asked.append("ai") or rows.ai())
    monkeypatch.setattr(own_debt, "payload", lambda: asked.append("own") or rows.own())
    assert _get("")["shown"] == "2031-08-29"
    assert _get("?week=2031-08-15")["shown"] == "2031-08-15"
    assert asked == [None, "2031-08-15"]                       # a picked week does not read the debts again
    assert _get("/debts")["ok"] is True and _get("/debts")["whole"] is True
    assert asked[2:] == ["ai", "own"]                          # kept while no data file changed


def test_an_unread_store_is_asked_again(monkeypatch):
    answers = [{}, rows.ai()]
    monkeypatch.setattr(ai_debt, "payload", lambda: answers.pop(0))
    monkeypatch.setattr(own_debt, "payload", rows.own)
    assert _get("/debts")["whole"] is False
    assert _get("/debts")["ai"]["message"] == ""
