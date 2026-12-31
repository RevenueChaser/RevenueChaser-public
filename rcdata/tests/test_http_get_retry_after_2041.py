"""#2041: ``base.http_get`` honours the server's wait on an HTTP 429.

Before, a 429 got the fixed ladder (2 s, then 4 s) whatever the answer said, so a provider whose minute window was
full answered 429 to all three attempts and the hourly fetch pass went red. Now a usable ``Retry-After`` (seconds or
an HTTP date) or ``ratelimit-reset`` (seconds) sets the wait before the next attempt, never shorter than the ladder's
step and never longer than ``HTTP_RETRY_AFTER_CAP_S``.
"""
from __future__ import annotations

from email.utils import format_datetime
from datetime import datetime, timedelta, timezone

import pytest

from revenuechaser.rcdata.build import base


def _busy_then_ok(headers: dict):
    """A host that answers 429 with ``headers`` once, then 200."""
    seen = []

    def answer(request):
        seen.append(request)
        if len(seen) == 1:
            return 429, b"slow down", headers
        return 200, b"ok", {}
    return answer


def _ctx(waits: list):
    return base.RunContext(run_id="r", dataset="d", sleep=waits.append)


def test_a_429_with_retry_after_seconds_waits_that_long_then_succeeds(http_mock):
    http_mock.add("busy.test", _busy_then_ok({"Retry-After": "30"}))
    waits: list = []
    ctx = _ctx(waits)
    r = base.http_get(ctx, "alpaca", "https://busy.test/v2/stocks/bars")
    assert r.status_code == 200
    assert waits == [30.0]
    assert ctx.calls["alpaca"] == [2, 0, 1]


def test_a_429_with_retry_after_as_an_http_date_waits_until_then(http_mock):
    when = datetime.now(timezone.utc) + timedelta(seconds=20)
    http_mock.add("busy.test", _busy_then_ok({"Retry-After": format_datetime(when, usegmt=True)}))
    waits: list = []
    base.http_get(_ctx(waits), "cboe", "https://busy.test/x.csv")
    assert len(waits) == 1 and 15.0 <= waits[0] <= 21.0


def test_a_429_with_ratelimit_reset_waits_that_long(http_mock):
    http_mock.add("busy.test", _busy_then_ok({"ratelimit-reset": "12"}))
    waits: list = []
    base.http_get(_ctx(waits), "cboe", "https://busy.test/x.csv")
    assert waits == [12.0]


def test_a_server_wait_is_capped(http_mock):
    http_mock.add("busy.test", _busy_then_ok({"Retry-After": "3600"}))
    waits: list = []
    base.http_get(_ctx(waits), "cboe", "https://busy.test/x.csv")
    assert waits == [base.HTTP_RETRY_AFTER_CAP_S]


@pytest.mark.parametrize("value", ["", "soon", "-5", "nan", "inf", "0"])
def test_an_unusable_or_shorter_header_keeps_the_ladder_step(http_mock, value):
    http_mock.add("busy.test", _busy_then_ok({"Retry-After": value}))
    waits: list = []
    base.http_get(_ctx(waits), "cboe", "https://busy.test/x.csv")
    assert waits == [base.HTTP_BACKOFF_S]


def test_a_5xx_ignores_retry_after_and_keeps_the_ladder(http_mock):
    seen = []

    def answer(request):
        seen.append(request)
        return (503, b"down", {"Retry-After": "30"}) if len(seen) == 1 else (200, b"ok", {})
    http_mock.add("down.test", answer)
    waits: list = []
    base.http_get(_ctx(waits), "cboe", "https://down.test/x.csv")
    assert waits == [base.HTTP_BACKOFF_S]


def test_no_wait_after_the_last_attempt(http_mock):
    http_mock.add("busy.test", b"slow down", status=429, headers={"Retry-After": "30"})
    waits: list = []
    with pytest.raises(base.SourceError, match="HTTP 429"):
        base.http_get(_ctx(waits), "cboe", "https://busy.test/x.csv")
    assert waits == [30.0] * (base.HTTP_ATTEMPTS - 1)


def test_the_company_files_get_honours_the_server_s_wait_too(http_mock):
    """``fundamentals/common.get`` has its own loop and slept the ladder's step whatever a 429 asked (#2241)."""
    from revenuechaser.rcdata.build.fundamentals import common
    http_mock.add("busy.test", _busy_then_ok({"Retry-After": "30"}))
    waits: list = []
    r = common.get(_ctx(waits), "sec", "https://busy.test/x.json")
    assert r.status_code == 200 and waits == [30.0]


def test_a_post_honours_retry_after_when_the_answer_names_no_reset(http_mock):
    http_mock.add("busy.test", _busy_then_ok({"Retry-After": "30"}))
    waits: list = []
    r = base.http_post(_ctx(waits), "openfigi", "https://busy.test/v3/mapping", json=[])
    assert r.status_code == 200 and waits == [31.0]
