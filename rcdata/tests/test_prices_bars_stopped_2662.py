"""#2662: a universe stock with no bar in 30 days is an open issue, found by its security id."""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build.prices import serving as prices_serving

from .prices_incremental_world import (  # noqa: F401 (the shared world and its fixtures)
    AAPL, _aapl_day, _q, _secd_rows, _serve, _write_secd, env, fake, live
)

BRK, GAPX = "072726:02", "cik:4000001:GAPX"


def test_a_stock_whose_bars_stopped_is_named_and_a_renamed_one_is_not(live):
    """BRK-B last traded eight weeks before the newest session (a carried close since is no trade) and GAPX has none. AAPL's bars all carry another symbol,
    as after a rename (LAB's read TRLN): it is priced to the newest session under its id, so it is not named."""
    rows = [{**r, "tic": "NEWT"} if r["gvkey"] == "001690" else r for r in _secd_rows(2026)]
    brk = {"gvkey": "072726", "iid": "02", "tic": "BRK.B", "cusip": None}
    _write_secd(2026, rows + [{**_aapl_day(date(2026, 9, 1), 500.0), **brk},
                              {**_aapl_day(date(2026, 10, 26), 500.0, prcod=None, cshtrd=None), **brk}])
    _serve()
    assert {r["symbol"] for r in _q("SELECT symbol FROM price_bar_daily WHERE security_id = ? "
                                    "AND session_date >= '2026-01-01'", [AAPL])} == {"NEWT"}
    found = {r["key"]: r["detail"] for r in ops.open_issues(prices_serving.NAME, 1_000_000)[1]
             if r["kind"] == "stock_bars_stopped"}
    # Still open though it has a bar now (its detail is the fixture's first build's: an open issue's is not rewritten).
    assert [str(r["d"]) for r in _q("SELECT session_date AS d FROM price_bar_daily WHERE security_id = ? "
                                    "ORDER BY 1", [BRK])] == ["2026-09-01", "2026-10-26"]    # the second: carried
    assert BRK in found
    assert found[GAPX] == "GAPX: no bar"
    assert AAPL not in found
