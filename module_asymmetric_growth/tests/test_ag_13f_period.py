"""The 13F block names its quarter, and "QoQ" compares two adjacent quarters only (AG review SF-3, PR 6).

The card's institutional block showed holders, flows and "Shares QoQ" with no period; when the stored totals skip a
quarter (a 13F quarter not ingested), "QoQ" compared quarters six months apart. ``_institutional`` now carries the
quarter it read and the one it compared, and gives no QoQ change when they are not adjacent.
"""
from __future__ import annotations

from revenuechaser.module_asymmetric_growth import engine


def _p(shares: float) -> dict:
    return {"holders": 10, "new_holders": 2, "exited_holders": 1, "buy_flow": 5.0, "sell_flow": 1.0, "shares": shares}


def _flat(*periods):
    return {p: 1.0 for p in periods}


def test_the_block_names_its_quarter_and_compares_the_one_before():
    out = engine._institutional("AAA", {"AAA": {"2025-12-31": _p(100.0), "2026-03-31": _p(110.0)}},
                                factors=_flat("2025-12-31", "2026-03-31"))
    assert out["inst_quarter"] == "2026 Q1" and out["inst_prev_quarter"] == "2025 Q4"
    assert abs(out["inst_shares_delta_pct"] - 0.10) < 1e-12


def test_a_skipped_quarter_gives_no_qoq_change():
    out = engine._institutional("AAA", {"AAA": {"2025-09-30": _p(100.0), "2026-03-31": _p(150.0)}},
                                factors=_flat("2025-09-30", "2026-03-31"))
    assert out["inst_quarter"] == "2026 Q1" and out["inst_prev_quarter"] is None
    assert out["inst_shares_delta_pct"] is None


def test_the_year_boundary_is_adjacent():
    out = engine._institutional("AAA", {"AAA": {"2025-09-30": _p(100.0), "2025-12-31": _p(90.0)}},
                                factors=_flat("2025-09-30", "2025-12-31"))
    assert out["inst_prev_quarter"] == "2025 Q3" and abs(out["inst_shares_delta_pct"] + 0.10) < 1e-12


def test_the_quarters_ride_with_the_stored_card_so_a_refresh_shows_them(rawstore_tmp_db, tmp_path):
    from revenuechaser.core import ticker_store
    card = {"ticker": "AAA", "period_ends": {"revenue": [None, None, None]}}
    inst = engine._institutional("AAA", {"AAA": {"2025-12-31": _p(100.0), "2026-03-31": _p(110.0)}},
                                 factors=_flat("2025-12-31", "2026-03-31"))
    card["period_ends"]["inst_13f"] = [inst.pop("inst_quarter"), inst.pop("inst_prev_quarter")]
    card.update(inst)
    ticker_store.write_from_cards([card], asof="2026-10-28")
    stored = ticker_store.all_cards()[0]["period_ends"]["inst_13f"]
    assert stored == ["2026 Q1", "2025 Q4"]
    from revenuechaser.module_asymmetric_growth.tests.test_ag_card_face_380 import _grid
    from revenuechaser.module_asymmetric_growth.tests.test_ag_payload_route_380 import _card
    grid = _grid([_card("AAA", period_ends={"inst_13f": stored})], tmp_path)
    assert "(13F 2026 Q1)" in grid and "(vs 2025 Q4)" in grid


def test_a_quarter_with_no_known_flow_gives_no_qoq_change():
    """#2664: the share became reportable in the quarter, so its flow is unknown; "Shares QoQ" read +4,900%."""
    unknown = {**_p(5000.0), "new_holders": None, "exited_holders": None, "buy_flow": None, "sell_flow": None}
    out = engine._institutional("AAA", {"AAA": {"2025-12-31": _p(100.0), "2026-03-31": unknown}},
                                factors=_flat("2025-12-31", "2026-03-31"))
    assert out["inst_shares_delta_pct"] is None and out["inst_shares"] == 5000.0
