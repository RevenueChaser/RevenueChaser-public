"""#1760: the Relatedness default view is sparse, the rest are detail parts, and the job ships graph positions.

Measured on the Dell 6 Dec 2026 (a copy of the live ``relatedness_latest.json``, 5,036 companies): the default
envelope went from 362 kB gzip / 3.8 MB of JSON text to 151 kB / 1.16 MB; the page restores every row it read before.
"""
from __future__ import annotations

import math
import re

from revenuechaser.core.tests.board_js import run_board_js
from revenuechaser.module_relatedness import graph_layout, report

_PAGE_KEYS = ("ticker", "name", "sector", "industry", "market_cap", "earnings_date", "index", "gics", "stale",
              "also", "writer")


def _company(t, **over):
    c = {"ticker": t, "name": f"Name {t}", "sector": "Technology", "industry": "Software",
         "market_cap": 1999999999.6, "earnings_date": None, "index": ["S&P 500", "Russell 1000"],
         "gics": ["Technology", "Software", "451030", "45103010"], "theme_ids": ["c1", "m2"],
         "theme_coarse": "Cloud", "theme_medium": "SaaS", "theme_fine": "CRM", "stale": False, "also": [],
         "source": {"cik": "1", "form": "10-K"}, "writer": "w/main", "weights": {"x": 1.0}, "profile": {"p": ["x"]}}
    c.update(over)
    return c


def _payload():
    companies = [
        _company("AAA"),
        _company("BBB", index=[], market_cap=None, earnings_date=1767225600.0, stale=True, also=["BBB.B"],
                 writer="w/other"),
        _company("CCC", gics=["Energy", "Oil"], sector="Energy", industry="Oil", writer=None),
        _company("DDD", gics=[], index=["Russell 1000", "S&P 500"]),
        {k: v for k, v in _company("EEE").items() if k != "gics"},
    ]
    peers = {"AAA": [{"peer": "BBB", "score": 0.7}, {"peer": "CCC", "score": 0.4}, {"peer": "DDD", "score": 0.55}],
             "BBB": [{"peer": "AAA", "score": 0.7}]}
    return {"as_of": "2026-12-06T00:00:00+00:00", "n": 4, "companies": companies, "peers": peers,
            "theme_catalog": {"c1": {"label": "Cloud"}}}


def _expected(c):
    row = {k: c.get(k) for k in _PAGE_KEYS if k in c}       # a key the page leaves undefined is absent
    return row


def test_the_default_view_drops_the_profile_keys_and_shares_the_index_lists():
    _, data = report.render_relatedness_board(_payload())
    assert data["writer"] == "w/main"
    assert data["index_sets"] == [["S&P 500", "Russell 1000"], [], ["Russell 1000", "S&P 500"]]
    assert [c["index_set"] for c in data["companies"]] == [0, 1, 0, 2, 0]
    a, b, c, d, e = data["companies"]
    for key in ("source", "theme_ids", "theme_coarse", "weights", "profile", "index", "writer", "stale"):
        assert key not in a, key
    assert a["gics_codes"] == ["451030", "45103010"] and a["market_cap"] == 1999999999.6
    assert b["writer"] == "w/other" and b["stale"] is True and "market_cap" not in b
    assert c["gics_codes"] == [] and c["writer"] is None
    assert d["gics"] == [] and "gics_codes" not in d
    assert "gics" not in e and "gics_codes" not in e


def test_the_page_restores_every_row_it_reads(tmp_path):
    p = _payload()
    html, data = report.render_relatedness_board(p)
    got = run_board_js(html, "console.log(JSON.stringify(DATA));", tmp_path, payload=data)
    assert got == [_expected(c) for c in p["companies"]]


def test_the_detail_parts_hold_the_profiles_and_one_peer_list_per_focal_with_its_graph():
    p = _payload()
    parts = report.detail_parts(p)
    assert sorted(parts) == ["peers-aaa", "peers-bbb", "profiles"]
    prof = parts["profiles"]
    assert prof["companies"]["AAA"] == {"source": {"cik": "1", "form": "10-K"}, "theme_ids": ["c1", "m2"],
                                        "theme_coarse": "Cloud", "theme_medium": "SaaS", "theme_fine": "CRM"}
    assert prof["theme_catalog"] == {"c1": {"label": "Cloud"}}
    aaa = parts[report.peers_part_key("AAA")]
    assert aaa["peers"] == p["peers"]["AAA"]
    assert [n["id"] for n in aaa["graph"]["nodes"]] == ["AAA", "BBB", "CCC", "DDD"]
    assert report.detail_parts({"companies": [], "peers": {}}) == {}


def test_a_part_key_is_one_the_door_accepts_and_a_clash_drops_only_the_second():
    key = r"[a-z0-9][a-z0-9_-]{0,63}"                            # core/v2_parts.KEY (#1788)
    for t, want in (("BRK-B", "peers-brk-b"), ("BF.B", "peers-bf_b"), ("A", "peers-a")):
        assert report.peers_part_key(t) == want and re.fullmatch(key, want)
    p = _payload()
    p["peers"] = {"BF.B": [{"peer": "AAA", "score": 0.5}], "BF_B": [{"peer": "BBB", "score": 0.5}]}
    parts = report.detail_parts(p)
    assert parts["peers-bf_b"]["ticker"] == "BF.B" and len(parts) == 2


def test_the_layout_puts_the_focal_in_the_centre_and_a_better_peer_nearer():
    peers = [{"peer": f"P{i}", "score": 0.9 - 0.02 * i} for i in range(25)]
    g = graph_layout.ego_layout("F", peers)
    assert g["nodes"][0] == {"id": "F", "x": 0.0, "y": 0.0}
    dist = [math.hypot(n["x"], n["y"]) for n in g["nodes"][1:]]
    assert dist == sorted(dist)                                  # score falls, distance grows
    assert math.isclose(dist[0], graph_layout.R_NEAR, abs_tol=1e-3)
    assert math.isclose(dist[-1], graph_layout.R_FAR, abs_tol=1e-3)
    points = {(n["x"], n["y"]) for n in g["nodes"]}
    assert len(points) == 26                                     # no two nodes on one spot
    assert [e["target"] for e in g["edges"]] == [p["peer"] for p in peers]
    assert graph_layout.ego_layout("F", peers) == g              # the same run gives the same picture


def test_equal_scores_and_no_peers_still_lay_out():
    g = graph_layout.ego_layout("F", [{"peer": "A", "score": 0.5}, {"peer": "B", "score": 0.5}])
    assert all(math.isclose(math.hypot(n["x"], n["y"]), graph_layout.R_NEAR, abs_tol=1e-3) for n in g["nodes"][1:])
    assert graph_layout.ego_layout("F", []) == {"nodes": [{"id": "F", "x": 0.0, "y": 0.0}], "edges": []}
