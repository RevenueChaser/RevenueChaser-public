"""Tier rule v9 (#1334 K-B, avo 4 Dec 2026 "A"): the last untyped Tier A notes and preferreds go to Tier B, each by
a source of its own. Measured on the live spine (27 Nov 2026): 11 Tier A rows move -- by Compustat's tpci DUKU, PPLC,
SOMN, SONN (``4``) and GOOGM, GOOGN (``G``); by the Nasdaq fifth letter BANFP, BPOPM, BPYPM, OXSQG, AMPGZ. L is no rule: GOOGL is a common share class.
"""
from __future__ import annotations

from revenuechaser.rcdata.build.spine import tier


def test_the_new_tpci_codes_and_fifth_letters_type_an_untyped_name_out_of_tier_a():
    """One test: the cases that stay would pass on the merge base alone (``red_on_base``)."""
    assert tier.security_type("SOMN", "SOUTHERN CO", None, "4", "NYSE")[0] == "unit"
    assert tier.security_type("GOOGM", "Alphabet Inc.", None, "G", "Nasdaq")[0] in ("preferred", "etp")
    assert tier.security_type("BANFP", "BANCFIRST CORP /OK/", None, None, "Nasdaq") == (
        "preferred", "ticker_rule(Nasdaq fifth letter P)")
    assert tier.security_type("OXSQG", "Oxford Square Capital Corp.", None, None, "Nasdaq")[0] == "etp"
    assert tier.security_type("AMPGZ", "AmpliTech Group, Inc.", None, None, "Nasdaq")[0] == "etp"
    for typ in ("unit", "preferred", "etp"):
        assert tier.tier("Nasdaq", typ) == "B"
    # stays: L (GOOGL is a common class), a fifth letter on another venue, a four-letter Nasdaq name, a typed name, an unknown tpci
    assert tier.security_type("MFICL", "MidCap Financial Investment Corp", None, None, "Nasdaq")[0] in tier.UNTYPED
    assert tier.security_type("ABCDP", "X Corp", None, None, "NYSE")[0] in tier.UNTYPED
    assert tier.security_type("KPTI", "Karyopharm Therapeutics Inc.", None, None, "Nasdaq")[0] in tier.UNTYPED
    assert tier.security_type("ACHV", "ACHIEVE LIFE SCIENCES, INC.", None, "9", "Nasdaq")[0] in tier.UNTYPED
    assert tier.VERSION == 10
