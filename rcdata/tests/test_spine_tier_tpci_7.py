"""Tier rule v11: Compustat's issue type ``7`` is a closed-end fund, so Tier B (#3302). A spine build reads no SEC form, so a
fund OpenFIGI has not answered for stood in Tier A without a type. Every name is invented."""
from __future__ import annotations

from revenuechaser.rcdata.build.spine import tier


def test_compustat_issue_type_7_is_a_closed_end_fund():
    typ, source = tier.security_type("AAA", "Triple A Credit Strategies", None, "7", exchange="NYSE")
    assert (typ, source) == ("cef", "compustat_tpci(7)") and tier.tier("NYSE", typ) == "B"
    # the fund's own preferred share, and a share OpenFIGI knows, are typed before it
    assert tier.security_type("AAA-PA", "Triple A Credit Strategies", None, "7", exchange="NYSE")[0] == "preferred"
    common = {"security_type": "Common Stock", "security_type2": "Common Stock"}
    assert tier.security_type("BBB", "Triple B Inc", common, "7", exchange="NYSE")[0] == "common"
