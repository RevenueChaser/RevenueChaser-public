"""#1750: a security Compustat renamed, whose new ticker the SEC file lists beside the old one under one CIK, is
linked to the new ticker (RLYB -> AVZO, BKHA -> VESI: Compustat opened the new ``TIC`` period on 23 Nov 2026 while
``comp.security.tic`` still said the old one, and the spine kept the gvkey on the old row)."""
from __future__ import annotations

import pytest

from . import spine_fixture as fx
from .test_spine_identity_1334 import (ARMED_DAY, _co, _issues, _sec, _security, _with, _wrds_snapshot,  # noqa: F401
                                       built)


def _tic(gvkey, value, efffrom, effthru):
    return {"gvkey": gvkey, "iid": "01", "item": "TIC", "itemvalue": value, "efffrom": efffrom, "effthru": effthru}


@pytest.mark.parametrize("open_end", [None, "2900-01-01"])          # the fixture's open end, and WRDS's
def test_the_link_follows_the_newest_compustat_ticker_only_when_the_sec_file_lists_it(built, monkeypatch, open_end):
    _with(monkeypatch,
          [[4000031, "RENAMED BIO INC", "RNMO", "Nasdaq"], [4000031, "RENAMED BIO INC", "RNMN", "Nasdaq"],
           [4000032, "SECLATE CORP", "SLTO", "Nasdaq"]],
          [_co("050031", "RENAMED BIO", "0004000031"), _co("050032", "SECLATE", "0004000032")],
          [_security("050031", "RNMO", "75500X101"), _security("050032", "SLTO", "75500X102")])
    monkeypatch.setattr(fx, "IDHIST", fx.IDHIST + [
        _tic("050031", "RNMO", "2021-07-29", "2026-11-22"), _tic("050031", "RNMN", "2026-11-23", open_end),
        # renamed in Compustat, but the SEC file still lists only the old ticker: the old row keeps its link
        _tic("050032", "SLTO", "2020-01-01", "2026-11-22"), _tic("050032", "SLTN", "2026-11-23", open_end)])
    _wrds_snapshot(ARMED_DAY)

    new, old = _sec("RNMN"), _sec("RNMO")
    assert (new["gvkey"], new["iid"], new["link_source"], new["cusip"]) == ("050031", "01", "tic", "75500X101")
    assert new["tier"] == "A" and new["security_type"] != "unknown"
    assert old["gvkey"] is None and old["cusip"] is None
    assert ("compustat_renamed", "RNMO") in _issues() and ("tier_a_no_wrds_link", "RNMN") not in _issues()

    late = _sec("SLTO")
    assert (late["gvkey"], late["link_source"]) == ("050032", "tic")
    assert ("compustat_renamed", "SLTO") not in _issues()
    assert _sec("MSFT")["gvkey"] == "012141" and ("compustat_renamed", "MSFT") not in _issues()
