"""The ownership.fund_debt need: the N-PORT fund-held debt table the Credit Report's own count reads (#1753)."""
from __future__ import annotations


def test_fund_debt_is_a_need():
    from revenuechaser.rcdata.needs import catalog
    need = catalog.NEEDS["ownership.fund_debt"]
    assert need.table == "fund_debt_holding"
    assert need.key_column == "ticker"
    assert need.reader_name == "fund_debt"
