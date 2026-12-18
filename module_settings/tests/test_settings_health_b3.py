"""RC-REPO lane B3: Settings and Data health fixes (#2131 #2132 #2133 #2145 #2181)."""
from __future__ import annotations

import ast
from datetime import datetime, timezone
from pathlib import Path

import pytest

from revenuechaser.module_settings import boards, newdata, report
from revenuechaser.rcdata.needs import screen

NOW = datetime(2026, 10, 29, 3, 0, tzinfo=timezone.utc)


def test_a_raising_sample_read_leaves_no_lock_behind():
    """#2131: the miss lock of a key whose read raises is dropped, so the dict cannot grow per table and hour."""
    newdata.clear_sample_cache()

    def boom(table):
        raise RuntimeError("store error")

    with pytest.raises(RuntimeError):
        newdata._cached_sample("t_2131", NOW, boom)
    assert newdata._MISS_LOCKS == {}


def test_the_spx_gamma_card_reads_its_day_as_as_of(monkeypatch):
    """#2132: the manifest names its day ``asof_date``; the card reads ``as_of``."""
    from revenuechaser.module_spx_gamma import store as spx_store
    monkeypatch.setattr(spx_store, "latest", lambda: {"asof_date": "2026-12-17", "spot": 1.0})
    assert boards._spx_latest()["as_of"] == "2026-12-17"
    monkeypatch.setattr(spx_store, "latest", lambda: None)
    assert boards._spx_latest() is None


def _form(overridden: bool) -> str:
    field = {"key": "MIN_SCORE", "label": "Min score", "value": 7, "default": 5, "overridden": overridden}
    return report._settings_form({"key": "module_fundamentals",
                                  "settings": {"board": "module_fundamentals", "inputs": [field], "fine": []}})


def test_the_form_caption_names_a_saved_override():
    """#2133: with a saved override the caption no longer says every field is a config default."""
    assert "went with the old store" not in _form(True) and "saved override" in _form(True)
    assert "went with the old store" in _form(False)


def test_tradingview_is_one_provider_naming_both_feeds():
    """#2145: one key; the float feed is named beside the economic calendar."""
    what = screen.PROVIDERS["tradingview"].what
    assert "float" in what and "economic calendar" in what
    tree = ast.parse(Path(screen.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
            assert len(keys) == len(set(keys)), sorted(k for k in keys if keys.count(k) > 1)


def test_a_failed_run_followed_by_skips_is_stale():
    """#2181: a failed build and then a skipped fetch-only pass is not "unchanged, within its cycle"."""
    last = {"result": "skipped", "note": "skipped: stage only"}
    base = {"result": "failed", "source_as_of": "2026-10-28", "checked_on": "2026-10-28"}
    status, why, row = newdata.status_of("uw/spot_expiry_strike", last, base, "daily", NOW)
    assert (status, row) == ("stale", base), why
