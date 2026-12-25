"""#1818: the Flex client asks twice, waits while IBKR makes the report, and stops on anything final."""
from __future__ import annotations

import urllib.error
import urllib.parse

import pytest

from revenuechaser.core import credentials
from revenuechaser.core.providers import ibkr_flex, spend

KEY, QUERY = "invented" + "0" * 8, "1234"
REPORT = b"<FlexQueryResponse><FlexStatements/></FlexQueryResponse>"


def _said(code: str = "", reference: str = "") -> bytes:
    inside = f"<ErrorCode>{code}</ErrorCode>" if code else f"<ReferenceCode>{reference}</ReferenceCode>"
    return f"<FlexStatementResponse>{inside}</FlexStatementResponse>".encode()


@pytest.fixture
def ibkr(monkeypatch):
    """``ibkr(body, ...)`` sets the answers; it returns the asked ``(step, parameters)`` and the slept seconds."""
    monkeypatch.setenv(credentials.PROVIDERS["ibkr_flex"].env_var, KEY)
    monkeypatch.setenv(ibkr_flex.QUERY_ENV, QUERY)
    monkeypatch.delenv("RC_IBKR_FLEX_BASE", raising=False)
    counted, asked, now = [], [], [0.0]
    monkeypatch.setattr(spend, "count", lambda provider, calls=0, failures=0: counted.append((provider, calls, failures)))

    def set_up(*bodies):
        left = list(bodies)

        def read(url):
            parts = urllib.parse.urlsplit(url)
            assert f"{parts.scheme}://{parts.netloc}" == "https://ndcdyn.interactivebrokers.com"
            asked.append((parts.path.rsplit("/", 1)[1], dict(urllib.parse.parse_qsl(parts.query))))
            body = left.pop(0) if len(left) > 1 else left[0]
            if isinstance(body, Exception):
                raise body
            return body
        monkeypatch.setattr(ibkr_flex, "_read", read)
        return asked, counted

    def sleep(seconds):
        now[0] += seconds
    set_up.fetch = lambda: ibkr_flex.fetch(sleep=sleep, clock=lambda: now[0])
    set_up.now = now
    return set_up


def test_the_report_comes_in_two_requests_far_enough_apart(ibkr):
    asked, counted = ibkr(_said(reference="77"), REPORT)
    assert ibkr.fetch() == REPORT
    assert asked == [("SendRequest", {"t": KEY, "q": QUERY, "v": "3"}), ("GetStatement", {"t": KEY, "q": "77", "v": "3"})]
    assert counted == [("ibkr_flex", 1, 0)] * 2 and ibkr.now[0] >= 6, "at most ten requests a minute"


def test_a_report_still_being_made_is_asked_for_again(ibkr):
    asked, _ = ibkr(_said("1018"), _said(reference="77"), _said("1019"), _said("1019"), REPORT)
    assert ibkr.fetch() == REPORT
    assert [step for step, _ in asked] == ["SendRequest"] * 2 + ["GetStatement"] * 3


def test_the_wait_ends(ibkr):
    asked, _ = ibkr(_said(reference="77"), _said("1019"))
    with pytest.raises(ibkr_flex.FlexError) as caught:
        ibkr.fetch()
    assert caught.value.kind == "later" and ibkr.now[0] <= ibkr_flex.WAIT_S and len(asked) < 50


@pytest.mark.parametrize("code, kind", [("1012", "key"), ("1015", "key"), ("1025", "key"), ("1014", "query"),
                                        ("1003", "later"), ("9999", "later")])
def test_a_final_answer_ends_the_run_at_once(ibkr, code, kind):
    asked, _ = ibkr(_said(code))
    with pytest.raises(ibkr_flex.FlexError) as caught:
        ibkr.fetch()
    assert caught.value.kind == kind and len(asked) == 1


@pytest.mark.parametrize("body, kind", [
    (urllib.error.URLError("https://x.invalid/?t=" + KEY), "later"),
    (urllib.error.HTTPError("https://x.invalid/?t=" + KEY, 302, "moved", {}, None), "later"),
    (b"<html>", "later"), (b"<!DOCTYPE a><a/>", "later"), (_said(reference="7 7"), "later"),
    (b"x" * (ibkr_flex.MAX_BYTES + 1), "query"),
], ids=["no-line", "redirect", "no-xml", "doctype", "odd-reference", "too-big"])
def test_a_failure_carries_a_fixed_sentence_and_no_cause(ibkr, body, kind):
    ibkr(body)
    with pytest.raises(ibkr_flex.FlexError) as caught:
        ibkr.fetch()
    assert caught.value.kind == kind and KEY not in str(caught.value) and caught.value.__context__ is None


def test_a_report_in_another_format_is_a_mistake_in_the_query(ibkr):
    ibkr(_said(reference="77"), b'"ClientAccountID","Symbol"')
    with pytest.raises(ibkr_flex.FlexError, match="format to XML") as caught:
        ibkr.fetch()
    assert caught.value.kind == "query"


def test_a_redirect_is_not_followed():
    assert ibkr_flex._NoRedirect().redirect_request(None, None, 302, "moved", {}, "https://x.invalid") is None


def test_a_key_that_could_change_the_address_is_not_sent(ibkr, monkeypatch):
    asked, _ = ibkr(REPORT)
    monkeypatch.setenv(credentials.PROVIDERS["ibkr_flex"].env_var, "a&b=c")
    with pytest.raises(ibkr_flex.FlexError):
        ibkr.fetch()
    assert asked == []


def test_not_set_is_said_and_the_key_is_one_the_scrubber_knows(ibkr, monkeypatch):
    assert ibkr_flex.configured() and KEY not in credentials.redact(f"failed at ?t={KEY}")
    monkeypatch.delenv(ibkr_flex.QUERY_ENV)
    assert not ibkr_flex.configured()
    with pytest.raises(ibkr_flex.FlexError, match="Waiting"):
        ibkr.fetch()
