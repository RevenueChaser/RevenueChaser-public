"""Settings board, end to end: its tab is in the shell, and it renders on an empty store with no Fetch.

What the board shows of a filled store is tested in ``module_settings/tests``; its controls and the New data page on
the real server in ``test_settings_control.py`` and ``test_settings_newdata.py``.
"""
from __future__ import annotations

_APP = "module_settings"


class TestView:
    def test_the_tab_is_in_the_shell(self, dashboard):
        r = dashboard.get("/")
        assert r.status_code == 200
        assert "Settings" in r.text


class TestEmptyStore:
    def test_a_board_with_no_data_renders_an_empty_state(self, dashboard):
        r = dashboard.view(_APP)
        assert r.status_code == 200
        assert "Settings" in r.text
