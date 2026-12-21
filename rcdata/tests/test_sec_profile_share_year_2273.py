"""#2273 item 21 (avo's card B, 21 Dec 2026): ``company.profile`` v3e states the fiscal year of a customer's share.

MU's answer gave 17% for its undisclosed customer off the 2026 filing, which was FY2025's figure: the concentration
note stated both years and the answer carried no year, so Value Chain served the old share as current.
"""
from __future__ import annotations

import json

from revenuechaser.rcdata import sec_profile


def _customers(*rows) -> list[dict]:
    return sec_profile.parse(json.dumps({"summary": "S.", "customers": list(rows)}))["customers"]


def test_the_prompt_asks_for_the_share_year_under_a_new_version():
    assert sec_profile.PROMPT_VERSION == "v3e"
    assert "share_year" in sec_profile.SYSTEM


def test_a_customer_share_keeps_its_fiscal_year():
    got = _customers({"name": "Acme", "share": 0.17, "share_year": 2025, "quote": "q"},
                     {"name": "Bolt", "share": "12%", "share_year": "fiscal 2026", "quote": "q"},
                     {"name": "Core", "share": 0.2, "share_year": "FY2024", "quote": "q"})
    assert [(c["name"], c["share"], c.get("share_year")) for c in got] == [
        ("Acme", 0.17, 2025), ("Bolt", 0.12, 2026), ("Core", 0.2, 2024)]


def test_no_year_or_no_share_leaves_no_share_year():
    got = _customers({"name": "Acme", "share": 0.17, "share_year": None},
                     {"name": "Bolt", "share": None, "share_year": 2025},
                     {"name": "Core", "share": 0.2, "share_year": "recent"},
                     {"name": "Dyne", "share": 0.2, "share_year": float("inf")},
                     {"name": "Echo", "share": 0.2, "share_year": True})
    assert all("share_year" not in c for c in got)


def test_the_chunk_merge_keeps_the_newest_years_share():
    def prof(share, year):
        return sec_profile.parse(json.dumps({"summary": "S.", "customers": [
            {"name": "Acme", "share": share, "share_year": year, "quote": ""}]}))

    merged, _ = sec_profile.merge_chunks([(prof(0.20, 2025), 10), (prof(0.17, 2026), 10)])
    assert (merged["customers"][0]["share"], merged["customers"][0]["share_year"]) == (0.17, 2026)
    merged, _ = sec_profile.merge_chunks([(prof(0.17, 2026), 10), (prof(0.20, 2025), 10)])
    assert (merged["customers"][0]["share"], merged["customers"][0]["share_year"]) == (0.17, 2026)
