"""``security.link``'s ``only_security`` rule never takes a security whose own ticker is another ticker of the SEC
file (#1334, 3 Dec 2026: WISeQey's OTC line WSKEF took ``321467:01``, Compustat's WQEY on Nasdaq)."""
from __future__ import annotations

from revenuechaser.rcdata.build.spine import security

SEC = {"321467": [{"gvkey": "321467", "iid": "01", "tic": "WQEY", "secstat": "A", "exchg": 14, "cusip": "G9724F105"}]}


def test_only_security_refuses_a_security_whose_ticker_is_the_same_issuers_other_sec_ticker():
    """One test: the two links that stay would pass on the merge base alone (``red_on_base``). The other ticker of the
    same issuer refuses; a ticker the SEC has given to another company, or none, does not."""
    gv, one = {"1738699": ["321467"]}, {"1738699": 1}
    same = security.link("WSKEF", "1738699", gv, SEC, one, {"WSKEF": "WISeQey Corp.", "WQEY": "WISeQey Corp."},
                         "WISeQey Corp.")
    other = security.link("WSKEF", "1738699", gv, SEC, one, {"WSKEF": "WISeQey Corp.", "WQEY": "New Wqey Holder Inc"},
                          "WISeQey Corp.")
    free = security.link("WSKEF", "1738699", gv, SEC, one, {"WSKEF": "WISeQey Corp."}, "WISeQey Corp.")
    assert same == (None, None, None)
    assert other[1] == free[1] == "only_security" and other[0]["iid"] == free[0]["iid"] == "01"
