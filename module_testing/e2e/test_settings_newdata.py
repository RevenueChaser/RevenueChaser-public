"""Fixtures for the Settings e2e tests: a real dashboard on its own market roots, a real browser, the phone size.

``test_settings_control.py`` imports them. This file held the old "New data system" section's tests; that section
went with the control board (design v28), so the tests and their helpers were removed (#2246 xs3-31-I2). The file
keeps its name because ``scripts/select_tests.py`` lists it.
"""
from __future__ import annotations

import os

import pytest

from .harness.cdp_browser import Page, find_chrome
from .harness.shared import ops_rows, running_dashboard

_APP = "module_settings"
PHONE = (390, 844)


@pytest.fixture
def market(tmp_path):
    return {"RC_MARKET_DIR": str(tmp_path / "market"), "RC_MARKET_RAW_DIR": str(tmp_path / "market_raw")}


@pytest.fixture
def dashboard(e2e_dirs, e2e_env, tmp_path, market):
    """A dashboard on its own market roots, so its queue is this test's alone."""
    store, cache = e2e_dirs
    with running_dashboard(tmp_path, store, cache, {**e2e_env, **market}) as dash:
        yield dash


@pytest.fixture(scope="module")
def chrome():
    path = find_chrome()
    if path is None:
        msg = "no Chrome/Chromium for the Settings phone check: set RC_CHROME or install chromium"
        if os.environ.get("CI", "").lower() == "true":
            pytest.fail(msg + " (a skip on CI would leave the check unenforced)")
        pytest.skip(msg)
    return path


@pytest.fixture
def browser(chrome):
    with Page(chrome) as page:
        yield page


def _requests(market) -> list[dict]:
    return ops_rows(market["RC_MARKET_DIR"], "build_requests")
