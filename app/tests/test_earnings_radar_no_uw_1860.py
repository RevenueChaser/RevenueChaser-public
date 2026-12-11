"""#1860 (avo, 9 Dec 2026: "Earnings radardan UW baglantilarini kaldir oyleyse, kodu da sil"): a Radar Fetch builds
no ``UWClient`` and sends no request to Unusual Whales, and its job is not gated on the UW key.

Offline: every ``httpx`` transport is patched (``rcdata/tests/conftest.http_mock``), the served calendar is patched to
one event, and every other input comes from the empty temp stores.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.app import jobs, runners
from revenuechaser.rcdata.tests.conftest import http_mock  # noqa: F401  (fixture)

DAY = date(2026, 12, 10)


def test_the_earnings_job_does_not_require_uw():
    from revenuechaser.app import dashboard  # noqa: F401  (registers the jobs)
    assert jobs._REQUIRES_UW["earnings"] is False


def test_a_radar_fetch_builds_no_uw_client_and_sends_no_request(http_mock, rawstore_tmp_db, monkeypatch):
    from revenuechaser.core.providers import unusual_whales
    from revenuechaser.module_earnings_radar import freeze, stored_inputs

    built = []
    real_init = unusual_whales.UWClient.__init__

    def counting_init(self, *a, **k):
        built.append(1)
        real_init(self, *a, **k)

    monkeypatch.setattr(unusual_whales.UWClient, "__init__", counting_init)
    monkeypatch.setattr(stored_inputs, "av_calendar_items", lambda days, today=None: (
        {(DAY, "premarket"): [{"symbol": "AAA", "street_mean_est": 1.0, "source": "Finnhub"}],
         (DAY, "afterhours"): []}, date(2026, 12, 9)))
    monkeypatch.setattr(freeze, "freeze_cards", lambda cards, **kw: None)
    http_mock.fallback("", b"{}")             # anything that did go out would be answered, then caught below

    out = runners.run_earnings_range(None, DAY, DAY)

    assert out["counts"]["cards"] == 1
    assert built == [], "the Radar Fetch built a UWClient"
    assert [str(r.url) for r in http_mock.calls("unusualwhales")] == []
    assert http_mock.requests == [], "the Radar Fetch sent a request; every input must come from the store"
