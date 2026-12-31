"""The ownership store (build plan PR 16): its serving kind, its providers' day caps, and its datasets' registry
order (the sources first, ``ownership/serve`` last, every one started by hand)."""
from __future__ import annotations

from revenuechaser.rcdata import caps, serving


def test_ownership_is_a_serving_kind_of_version_15():
    """15: ``finra_short_volume`` (#3448); 14: ``sec13f_corrected``, the lines the 13F build corrected, as used and as filed (#3167); 13: ``fund_debt_holding.via_parent_usd``, debt named through a GLEIF parent (#1925); 12: a mixed N-PORT series split by its ETF class's dated share (#1891); 11: ``fund_debt_holding``, the debt registered funds hold per company and quarter (#1925); 10: ``etf_passive_ownership``, TickerInside's ETF ownership ledger (#1678); 9: ``fund_private_holding``, the private companies registered funds hold (#1674); 8: ``sec13f_filer_type``, UW's frozen tags and our own labels with their origin (#1653), and
    ``fund_swap_exposure``, N-PORT single-name swaps (#1448); 7: the 13F extras, option exposure, convertible par, reported-by and late reveals (#1447, #1449, #1450); 6: ``etf_holdings_nport_history`` and long equity only in ``etf_holdings_nport`` (#1441); 5: split-adjusted flows, ``sec13f_type_sector`` and ``sec13f_type_flow`` (#253, #788); 4:
    ``sec13f_type_holdings`` (#760); 3: ``uw_institution`` and ``uw_institution_succession`` (#775); 2: the
    continuing-filer flows (#732)."""
    assert serving.SERVING_SCHEMA_VERSION["ownership"] == 15
    assert "ownership" in serving.KINDS
    assert "sec13f_corrected" in serving.SHRINKS_BY_CHOICE       # an amendment or a better rule corrects fewer lines
    assert serving.live_path("ownership").name == "ownership.duckdb"


def test_the_ownership_providers_have_no_day_cap():
    """None of them publishes a day quota (master plan Order 5, rule 3): SEC and FINRA have a window, the rest none."""
    for provider in ("sec", "finra", "nasdaqtrader", "nyse", "ibkr"):
        assert caps.cap_for(provider) is None, provider
    assert caps.WINDOWS["sec"] == (10, 1.0) and caps.WINDOWS["finra"] == (1_200, 60.0)


def test_the_ownership_datasets_build_in_order_and_start_by_hand():
    from revenuechaser.rcdata.build import DATASETS
    names = [n for n, d in DATASETS.items() if d.kind == "ownership"]
    assert names == ["finra/short_interest", "finra/short_volume", "regsho/threshold", "ibkr/shortable", "sec/ftd", "sec/13f",
                     "sec/13f_sets_listed", "sec/13f_list", "sec/form4", "sec/13dg", "sec/nport",
                     "house/ptr", "senate/ptr", "lda/lobbying", "gleif/lei", "sec/adv", "tickerinside/ownership", "ownership/serve"]
    assert all(DATASETS[n].starts_by_hand for n in names)
