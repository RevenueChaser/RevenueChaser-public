"""One reader of ``Retry-After`` (#2244 xs2-35-I1): ``core.retry_after.seconds``, and what each client does with it."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from types import SimpleNamespace

import pytest

from revenuechaser.core.providers import deepseek, evren, fda_orphan, unusual_whales


def _busy(value: str | None):
    return SimpleNamespace(status_code=429, headers={} if value is None else {"Retry-After": value},
                           json=lambda: {"error": {"evren": {}}})


@pytest.fixture
def waits(monkeypatch):
    """``{client: its wait}`` after a 429 that says ``value``, every random part at 0; None: its own backoff."""
    for client in (deepseek, unusual_whales):
        monkeypatch.setattr(client, "_random", lambda: 0.0)

    def ask(value: str | None) -> dict:
        r = _busy(value)
        return {"deepseek": deepseek._retry_delay(r, 1), "evren": evren._capacity_wait(r),
                "fda": fda_orphan._retry_delay(r, 1), "uw": unusual_whales._retry_after(r)}
    return ask


def test_a_date_is_waited_for_as_a_number_of_seconds_is(waits):
    """Four clients read a number only, so a provider that answers with a date was asked again too early."""
    assert waits("20") == {"deepseek": 20, "evren": 20, "fda": 20, "uw": 20}
    soon = waits(format_datetime(datetime.now(timezone.utc) + timedelta(seconds=20), usegmt=True))
    assert all(15 <= wait <= 20 for wait in soon.values()), soon


def test_what_is_no_wait_leaves_each_client_its_own_backoff(waits):
    """``nan`` went through Unusual Whales' cap into ``time.sleep``, which refuses it: the call ended in an error."""
    own = {"deepseek": 0, "evren": evren.CAPACITY_WAIT_MIN_S, "fda": 2.0, "uw": None}
    for value in (None, "", "soon", "nan", "inf"):
        assert waits(value) == own, value
    assert waits("-5") == {**own, "fda": 0}


def test_each_client_keeps_its_own_cap(waits):
    late = format_datetime(datetime.now(timezone.utc) + timedelta(days=1), usegmt=True)
    for value in ("86400", late):
        assert waits(value) == {"deepseek": 30, "evren": 120, "fda": 60, "uw": 30}, value
