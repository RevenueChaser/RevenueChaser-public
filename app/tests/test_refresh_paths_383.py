"""The Refresh paths the dashboard serves, and the boards that must have none (C22, Common K2 #383 R1). Offline.

The result history this file was written for (``core/history.record_run``, the ``*_history`` tables of
``history.duckdb``) went with #860; the file was named ``test_refresh_never_records_383.py`` until #1593. What it holds today:
It lists every store-only renderer a Refresh or a missing artifact reaches (``dashboard._MODEL_ONLY_RENDERERS``, the
13F, SPX Gamma and Rotation self-heals, Co-movement by horizon) and checks two things: every board the manifest names
as a history writer has one (the manifest names none since #860, so that half holds for an empty set), and a board
with no renderer (LEAPS, #730) has no Refresh path.
"""
from __future__ import annotations

import pytest

from revenuechaser.app import dashboard, runners
from revenuechaser.core import rawstore




def _refresh_paths():
    paths = dict(dashboard._MODEL_ONLY_RENDERERS)
    paths["module_sec_13f"] = lambda: runners.run_sec_13f_latest(None)
    paths["module_spx_gamma"] = runners.run_spxgamma_cached
    paths["module_sector_rotation"] = dashboard._render_rotation_dashboard
    paths["module_comovement:horizon"] = lambda: runners.run_comovement(None, no_fetch=True, horizon=5)
    return paths




def test_every_board_that_records_has_a_refresh_path_here():
    """A board that writes history and has a store-only renderer is covered above."""
    covered = {k.split(":")[0] for k in _refresh_paths()}
    writers = {s["board"] for s in rawstore.MANIFEST.values() if s.get("db") == "history" and "board" in s}
    live_only = {"module_earnings_radar", "module_money_flow"}      # no store-only renderer: Fetch only
    # No measurement yet (#730): the tab serves one fixed page, so the board has no renderer at all --
    # neither a Fetch nor a Refresh can reach ``record_run``, which is more than this rule asks for.
    off = {"module_leaps"}
    assert writers - live_only - off <= covered
    assert off & covered == set(), "a board with no renderer must have no refresh path"
