"""#278 Earnings Radar: the board has no Refresh, every run is a Fetch. Offline."""
from __future__ import annotations

BOARD = "module_earnings_radar"


def test_the_earnings_board_has_no_refresh_path():
    from revenuechaser.app import dashboard
    assert BOARD not in dashboard._STORE_REFRESHABLE
