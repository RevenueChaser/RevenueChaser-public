"""#2137: the standalone Rotation CLI reads the prices store only, so it runs without a UW key."""
from revenuechaser.module_sector_rotation import __main__ as cli


def test_the_cli_runs_without_a_uw_key(monkeypatch, tmp_path):
    from revenuechaser.module_sector_rotation.models import ETFRotationSnapshot
    snap = ETFRotationSnapshot(as_of_date=None, ticker="XLK", group_name="sector", close_price=1.0, rs_1w=0, rs_1m=0,
                               rs_3m=0, rs_ratio=100, rs_momentum=100, rs_ratio_z=0, rs_momentum_z=0,
                               rrg_quadrant="LEADING")
    class _Inactive:
        active = False
    monkeypatch.setattr(cli, "UWClient", _Inactive, raising=False)     # base gated on it; the fix never asks
    monkeypatch.setattr(cli.RotationEngine, "process_all", lambda self: [snap])
    monkeypatch.setattr(cli, "fetch_all_holdings", lambda uw, snaps: {})
    monkeypatch.setattr(cli, "sector_etf_trees", lambda: {})
    page = tmp_path / "rotation.html"
    monkeypatch.setattr(cli, "export_rotation_dashboard", lambda *a, **k: page)
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: None)
    assert cli.run_rotation_map() == page
