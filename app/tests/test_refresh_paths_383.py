"""The Refresh paths the dashboard serves, and the boards that must have none (C22, Common K2 #383 R1). Offline.

The result history this file was written for (``core/history.record_run``, the ``*_history`` tables of
``history.duckdb``) went with #860; the file was named ``test_refresh_never_records_383.py`` until #1593. What it holds today:
It lists every store-only renderer a Refresh or a missing artifact reaches (``dashboard._MODEL_ONLY_RENDERERS``, the
13F, SPX Gamma and Rotation self-heals, Co-movement by horizon) and checks that a board with no renderer (LEAPS, #730)
has no Refresh path. The history-writer half went with B31 (xs3-24-I4): the manifest names no history writer since
#860, so it held for any set.
"""
from __future__ import annotations

from revenuechaser.app import dashboard, runners


def _refresh_paths():
    paths = dict(dashboard._MODEL_ONLY_RENDERERS)
    paths["module_sec_13f"] = lambda: runners.run_sec_13f_latest(None)
    paths["module_spx_gamma"] = runners.run_spxgamma_cached
    paths["module_sector_rotation"] = dashboard._render_rotation_dashboard
    paths["module_comovement:horizon"] = lambda: runners.run_comovement(None, no_fetch=True, horizon=5)
    return paths


def test_a_board_with_no_renderer_has_no_refresh_path():
    covered = {k.split(":")[0] for k in _refresh_paths()}
    # No measurement yet (#730): the tab serves one fixed page, so the board has no renderer at all.
    off = {"module_leaps"}
    assert off & covered == set(), "a board with no renderer must have no refresh path"
