"""``security.link``'s ``only_security`` rule never takes a security whose own ticker is another ticker of the SEC
file (#1334, 3 Dec 2026: WISeQey's OTC line WSKEF took ``321467:01``, Compustat's WQEY on Nasdaq)."""
from __future__ import annotations

from revenuechaser.rcdata.build.spine import security

SEC = {"321467": [{"gvkey": "321467", "iid": "01", "tic": "WQEY", "secstat": "A", "exchg": 14, "cusip": "G9724F105"}]}


def test_only_security_refuses_a_security_whose_ticker_is_another_sec_ticker_and_takes_an_unclaimed_one():
    """One test: the refusal alone would pass on the merge base for a file without WQEY (``red_on_base``)."""
    gv, one = {"1738699": ["321467"]}, {"1738699": 1}
    taken = security.link("WSKEF", "1738699", gv, SEC, one, frozenset({"WSKEF", "WQEY"}))
    free = security.link("WSKEF", "1738699", gv, SEC, one, frozenset({"WSKEF"}))
    assert taken == (None, None, None)
    assert free[1] == "only_security" and free[0]["iid"] == "01"
