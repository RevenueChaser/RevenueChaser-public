"""#2273 item 21 (avo's card B, 21 Dec 2026): a prior fiscal year's customer share is not served as the current one.

The ``company.profile`` answer (prompt v3e) states each share's fiscal year; the board compares it with the fiscal
year of the filing the corpus reads (its ``period_end``). Only a year that is surely earlier hides the share; the
edge itself stays.
"""
from __future__ import annotations

from revenuechaser.module_value_chain import engine


def _share(year, period_end: str):
    profile = {"customers": [{"name": "Acme Widgets", "share": 0.17, "share_year": year, "quote": "Acme 17%"}]}
    (edge,) = engine.profile_edges("MU", profile, "2026-10-03", period_end=period_end)
    return edge["share_pct"]


def test_a_prior_year_share_is_not_served_as_current():
    assert _share(2025, "2026-08-27") is None             # MU: FY2025's 17% off the FY2026 filing


def test_the_filings_own_year_is_served():
    assert _share(2026, "2026-08-27") == 17.0


def test_a_year_ending_early_in_the_calendar_may_carry_either_name():
    # A fiscal year ending 1 Feb 2025 is "fiscal 2024" at some filers and "fiscal 2025" at others.
    assert _share(2024, "2025-02-01") == 17.0
    assert _share(2025, "2025-02-01") == 17.0
    assert _share(2023, "2025-02-01") is None
    # From March on only the year the period ends in is current (NVDA's FY2026 ends 25 Jan 2026; ORCL's in May).
    assert _share(2024, "2025-05-31") is None


def test_no_year_or_no_period_end_keeps_the_share():
    assert _share(None, "2026-08-27") == 17.0             # a v3d answer
    assert _share(2020, "") == 17.0                        # an off-layer corpus row has no period end
