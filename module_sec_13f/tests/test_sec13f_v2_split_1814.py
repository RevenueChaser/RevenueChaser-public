"""SEC 13F v2 split (#1814): the default view holds the top rows by value, the detail parts hold every row in full."""
from __future__ import annotations

from revenuechaser.module_sec_13f import report, v2_split


def _payload(n=5):
    totals = {f"T{i}": {"2025-03-31": {"shares": 100.0 * (i + 1), "value": 1000.0 * (i + 1), "holders": 2,
                                       "new_holders": 1, "exited_holders": 0, "top10_pct": 90.0, "hhi": 4000.0,
                                       "buy_flow": 1.0, "sell_flow": 0.0},
                        "2025-06-30": {"shares": 50.0 * (i + 2), "value": 1500.0 * (i + 1), "holders": 3,
                                       "new_holders": 1, "exited_holders": 0, "top10_pct": 90.0, "hhi": 4000.0,
                                       "buy_flow": 1.0, "sell_flow": 0.0}}
              for i in range(n)}
    meta = {t: {"name": f"Name {t}", "sector": "Energy"} for t in totals}
    payload = report.board_payload(totals, meta, fields=[{"ticker": t, "name": meta[t]["name"]} for t in totals])
    assert len(payload["rows"]) == n
    return payload


def test_fnv1a32_known_vectors():
    assert v2_split.fnv1a32("") == 0x811C9DC5
    assert v2_split.fnv1a32("a") == 0xE40C292C
    assert v2_split.fnv1a32("foobar") == 0xBF9CF968


def test_default_view_keeps_the_top_rows_by_value_in_order():
    payload = _payload(5)
    view = v2_split.default_view(payload, top=3)
    at = payload["cols"].index("value")
    values = [r[3][at][1] for r in view["rows"]]
    assert values == sorted(values, reverse=True)
    full = sorted((r[3][at][1] for r in payload["rows"]), reverse=True)
    assert values == full[:3]
    assert view["row_count"] == 5
    assert view["cols"] == payload["cols"]
    assert view["parts"]["buckets"] == v2_split.BUCKETS


def test_default_view_cells_drop_the_tooltip_and_a_zero_tone():
    payload = _payload(2)
    by_ticker = {r[0]: r for r in payload["rows"]}
    for row in v2_split.default_view(payload)["rows"]:
        for slim, cell in zip(row[3], by_ticker[row[0]][3]):
            assert slim[:2] == cell[:2]
            assert slim[2:] == ([] if cell[2] == "zero" else [cell[2]])
        assert "fields" not in row and len(row) == 5


def test_detail_parts_hold_every_row_and_filter_row_once_in_its_bucket():
    payload = _payload(40)
    parts = v2_split.detail_parts(payload)
    assert len(parts) == v2_split.BUCKETS
    seen = {}
    for key, part in parts.items():
        for ticker, row in part["rows"].items():
            assert v2_split.bucket_key(ticker) == key
            assert ticker not in seen
            seen[ticker] = row
    assert seen == {r[0]: r for r in payload["rows"]}
    for ticker, field in payload["fields"].items():
        assert parts[v2_split.bucket_key(ticker)]["fields"][ticker] == field
