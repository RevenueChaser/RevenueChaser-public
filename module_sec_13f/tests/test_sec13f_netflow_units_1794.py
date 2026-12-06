"""#1794: the Net flow column holds a percent of shares outstanding where the board knows that count, and a raw
share count where it does not. Before this fix both put their number in the cell's ``val``, so a descending sort
ranked 2,735 share counts (ABEV 359.78M, INFY 89.11M, ...) above every percent (live run ``0fd0a252ca79``).

The sort value is the percent only: a share-count cell keeps its text and sign colour, and sorts and filters as
missing. Offline, no store.
"""
from __future__ import annotations

from revenuechaser.module_sec_13f import report


def _q(shares, buy, sell):
    return {"shares": shares, "value": shares * 10.0, "holders": 2, "new_holders": 1, "exited_holders": 0,
            "top10_pct": 90.0, "hhi": 4000.0, "buy_flow": buy, "sell_flow": sell}


def _board():
    """PCT has shares outstanding (+50 of 2,000 = +2.50 %); RAW has none, and a net flow of 359.78M shares."""
    totals = {"PCT": {"2025-03-31": _q(100.0, None, None), "2025-06-30": _q(150.0, 60.0, 10.0)},
              "RAW": {"2025-03-31": _q(1e9, None, None), "2025-06-30": _q(1.36e9, 359_781_262.0, 0.0)}}
    meta = {"PCT": {"name": "Pct Co", "sector": "Technology"}, "RAW": {"name": "Raw Co", "sector": "Energy"}}
    enrich = {"PCT": {"price": {"2025-03-31": 10.0, "2025-06-30": 12.0}, "shares_outstanding": 2000.0}}
    payload = report.board_payload(totals, meta, enrich)
    return {row[0]: dict(zip(payload["cols"], row[3])) for row in payload["rows"]}


def test_a_share_count_cell_sorts_as_missing():
    raw = _board()["RAW"]["netflow"]
    assert raw[0] == "359.78M"          # the text still shows the share count
    assert raw[1] is None               # but the sort/filter value is missing, not 359,781,262
    assert raw[2] == "pos"              # and keeps its sign colour


def test_a_share_count_cell_says_why_it_does_not_sort():
    title = _board()["RAW"]["netflow"][3]
    assert "+359,781,262 shares" in title
    assert "no shares-outstanding count" in title


def test_the_percent_cell_keeps_its_sort_value():
    assert _board()["PCT"]["netflow"][:3] == ["+2.50%", 2.5, "pos"]


def test_every_numeric_netflow_value_is_a_percent():
    """The rule over the whole column: a cell with a sort value shows a percent, so no share count can outrank one."""
    for cells in _board().values():
        text, val = cells["netflow"][0], cells["netflow"][1]
        if val is not None:
            assert text.endswith("%"), (text, val)
