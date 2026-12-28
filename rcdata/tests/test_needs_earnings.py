"""``earnings.next`` (step B): the options layer's earnings calendar as a need, with no source beside it."""
from __future__ import annotations

from revenuechaser.rcdata import needs


def test_the_catalog_holds_the_need():
    need = needs.catalog.NEEDS["earnings.next"]
    assert need.reader_name == "option_screener" and need.dataset == "uw/option_screener"
    assert need.fallbacks == () and need.key_column == "ticker"      # the D26 calendar went with #860
