"""Tests for the macro series map (``core.rotation_reference.MACRO_SERIES``).

The file kept its name when ``macro_watch``, the orphan FRED request it also tested, was removed (#2244 xs2-28-I7).

The weekly FRED/yfinance reads the RRG once used are gone: both boards read the market store now
(``module_sector_rotation/engine.macro_points``, ``module_earnings_radar/store_reads.dgs10_map``).
"""
from revenuechaser.core.rotation_reference import MACRO_SERIES, SEED_ROTATION_ETFS as ROTATION_ETFS


class TestSeriesMapping:
    def test_all_rrg_macro_symbols_mapped(self):
        for sym, info in ROTATION_ETFS.items():
            if info["group"] in ("yield", "commodity"):
                assert sym in MACRO_SERIES, f"{sym} must be in MACRO_SERIES"

    def test_each_has_source(self):
        for sym in MACRO_SERIES:
            src = MACRO_SERIES[sym]
            assert src.get("fred") or src.get("yf"), f"{sym} has no data source"


class TestVvixIsNotTheVix:
    def test_the_vvix_row_is_cboes_not_a_fred_series(self):
        """FRED's VIXCLS is the VIX itself and FRED has no VVIX series, so the row the boards read must be Cboe's.

        The rule used to be enforced on the live weekly read; since the boards read ``market_series`` it is the
        series mapping that has to carry it.
        """
        assert tuple(MACRO_SERIES["VVIX"]["series"]) == ("VVIX", "cboe")
        assert MACRO_SERIES["VVIX"]["fred"] is None
