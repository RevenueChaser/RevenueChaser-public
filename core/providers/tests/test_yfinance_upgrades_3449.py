"""``get_upgrades_downgrades`` (#3449) over the installed library's own reader and a faked answer: an upgrade of yfinance
that renames a column or changes its words for "none" is red here. Yahoo is never asked."""
from __future__ import annotations

import logging
import threading

import pytest
from yfinance.scrapers.quote import Quote

from revenuechaser.core.providers import yfinance as yfp


def _yahoo(monkeypatch, said) -> None:
    def fetch(self, modules, *args, **kwargs):
        assert list(modules) == ["upgradeDowngradeHistory"]
        if isinstance(said, Exception):
            raise said
        return said
    monkeypatch.setattr(Quote, "_fetch", fetch)


def _history(*items) -> dict:
    return {"quoteSummary": {"result": [{"upgradeDowngradeHistory": {"history": list(items)}}]}}


def test_every_field_is_read_oldest_first_and_a_target_of_zero_is_none(monkeypatch):
    _yahoo(monkeypatch, _history(
        {"epochGradeDate": 1793151000, "firm": "Beta", "toGrade": "Buy", "fromGrade": "Hold", "action": "up",
         "priceTargetAction": "Raises", "currentPriceTarget": 520.0, "priorPriceTarget": 480.0},
        {"epochGradeDate": 1569236700, "firm": "Alpha", "toGrade": "Hold", "fromGrade": "", "action": "init",
         "priceTargetAction": "", "currentPriceTarget": 0.0, "priorPriceTarget": 0.0}))
    res = yfp.get_upgrades_downgrades("NVDA")
    assert res.status == "ok" and res.data == [
        {"graded_at": "2019-09-23T11:05:00", "firm": "Alpha", "to_grade": "Hold", "from_grade": None, "action": "init",
         "target_action": None, "target": None, "prior_target": None},
        {"graded_at": "2026-10-28T01:30:00", "firm": "Beta", "to_grade": "Buy", "from_grade": "Hold", "action": "up",
         "target_action": "Raises", "target": 520.0, "prior_target": 480.0}]


def test_an_answer_without_targets_is_read(monkeypatch):
    _yahoo(monkeypatch, _history({"epochGradeDate": 1569236700, "firm": "Alpha", "toGrade": "Hold", "action": "init"}))
    assert yfp.get_upgrades_downgrades("NVDA").data[0]["target"] is None


def test_a_company_yahoo_lists_no_action_for_is_an_answer(monkeypatch):
    _yahoo(monkeypatch, _history())
    res = yfp.get_upgrades_downgrades("HEI")
    assert (res.status, res.data) == ("ok", [])


def _logs(monkeypatch, text: str) -> None:
    """yfinance's own way with an HTTP error: the text goes to its logger, the caller gets nothing."""
    monkeypatch.setattr(Quote, "_fetch", lambda self, modules, *a, **k: logging.getLogger("yfinance").error(text))


def test_a_symbol_yahoo_does_not_cover_is_an_answer(monkeypatch):
    _logs(monkeypatch, 'HTTP Error 404: {"quoteSummary":{"result":null,"error":{"code":"Not Found",'
                       '"description":"No fundamentals data found for symbol: AACB"}}}')
    res = yfp.get_upgrades_downgrades("AACB")
    assert (res.status, res.data) == ("ok", [])


def test_what_another_thread_hears_from_yahoo_is_not_this_reads_answer(monkeypatch):
    def fetch(self, modules, *args, **kwargs):
        other = threading.Thread(target=logging.getLogger("yfinance").error, args=("HTTP Error 404: No fundamentals data found",))
        other.start()
        other.join()
    monkeypatch.setattr(Quote, "_fetch", fetch)
    assert yfp.get_upgrades_downgrades("NVDA").status == "failed"


def test_another_http_error_is_a_failure_that_says_what_yahoo_said(monkeypatch):
    _logs(monkeypatch, "HTTP Error 429: Too Many Requests")
    res = yfp.get_upgrades_downgrades("NVDA")
    assert res.status == "failed" and "429: Too Many Requests" in res.error["error"]


@pytest.mark.parametrize("said", [None, {"quoteSummary": {"result": []}}, RuntimeError("Too Many Requests")],
                         ids=["an HTTP error yfinance swallowed", "a body of another shape", "a refusal"])
def test_no_answer_is_a_failure_and_never_no_actions(monkeypatch, said):
    _yahoo(monkeypatch, said)
    res = yfp.get_upgrades_downgrades("NVDA")
    assert res.status == "failed" and res.error["error"]
