"""Shared fixtures of the Earnings Radar tests."""
import pytest

from revenuechaser.module_earnings_radar.rules import lm_dictionary

#: A few real Master Dictionary words per category, in the file's own layout (a year added; a negative year = removed).
LM_ROWS = [
    ("Word", "Negative", "Positive", "Uncertainty", "Litigious", "Strong_Modal", "Weak_Modal", "Constraining"),
    ("UNCERTAIN", 0, 0, 2009, 0, 0, 0, 0),
    ("UNCERTAINTY", 0, 0, 2009, 0, 0, 0, 0),
    ("MAY", 0, 0, 2009, 0, 0, 2009, 0),
    ("COULD", 0, 0, 2009, 0, 0, 2009, 0),
    ("APPROXIMATE", 0, 0, 2009, 0, 0, 0, 0),
    ("RISK", 0, 0, 2009, 0, 0, 0, 0),
    ("LOSS", 2009, 0, 0, 0, 0, 0, 0),
    ("DECLINE", 2009, 0, 0, 0, 0, 0, 0),
    ("WEAK", 2009, 0, 0, 0, 0, 0, 0),
    ("STRONG", 0, 2009, 0, 0, 0, 0, 0),
    ("ACHIEVE", 0, 2009, 0, 0, 0, 0, 0),
    ("LITIGATION", 0, 0, 0, 2009, 0, 0, 0),
    ("REQUIRED", 0, 0, 0, 0, 0, 0, 2009),
    ("DROPPED", -2020, 0, 0, 0, 0, 0, 0),
]


@pytest.fixture(autouse=True)
def no_lm_dictionary(tmp_path, monkeypatch):
    """No test reads a Master Dictionary file that happens to sit on the box running it."""
    monkeypatch.setenv(lm_dictionary.ENV, str(tmp_path / "absent.csv"))
    lm_dictionary._load.cache_clear()
    yield
    lm_dictionary._load.cache_clear()


@pytest.fixture
def lm_lists(tmp_path, monkeypatch):
    """The small Master Dictionary above, on disk where ``lm_dictionary`` reads it."""
    f = tmp_path / "master_dictionary.csv"
    f.write_text("\n".join(",".join(str(c) for c in row) for row in LM_ROWS) + "\n", encoding="utf-8")
    monkeypatch.setenv(lm_dictionary.ENV, str(f))
    lm_dictionary._load.cache_clear()
    return lm_dictionary.lists()
