"""#1769: the job's preset positions for a focal graph, from ``engine.focal_graph`` output."""
from __future__ import annotations

from revenuechaser.core import v2_parts
from revenuechaser.module_value_chain import engine, layout


def _edge(src, dst, relation):
    return {"src": src, "dst_ticker": dst, "dst_name": dst, "relation": relation, "snippet": ""}


EDGES = [
    _edge("AAPL", "TSM", "supplier"),
    _edge("AAPL", "BBY", "customer"),
    _edge("AAPL", "QCOM", "supplier"),
    _edge("NXPI", "AAPL", "customer"),      # incoming: NXPI's filing names AAPL as a customer -> AAPL's supplier
    _edge("TSM", "ASML", "supplier"),       # hop 2, upstream of TSM
    _edge("BBY", "SAMSUNG", "supplier"),    # hop 2, BBY's supplier: back in the focal column
]


def test_layered_columns_and_rows():
    pos = layout.positions(engine.focal_graph(EDGES, "AAPL"))
    assert pos["AAPL"] == {"x": 0, "y": 0.0}
    assert {n: p["x"] for n, p in pos.items()} == {
        "AAPL": 0, "TSM": -1, "QCOM": -1, "NXPI": -1, "BBY": 1, "ASML": -2, "SAMSUNG": 0}
    # Column -1 in link order (outgoing first, then incoming), centred on 0.
    assert [pos[n]["y"] for n in ("TSM", "QCOM", "NXPI")] == [-1.0, 0.0, 1.0]
    assert pos["SAMSUNG"]["y"] != 0.0                       # row 0 of column 0 stays the focal company's


def test_every_node_once_no_overlap_and_deterministic():
    graph = engine.focal_graph(EDGES, "AAPL")
    pos = layout.positions(graph)
    nodes = {graph["ticker"]} | {l["dst"] for l in graph["links"]} | {l["src"] for l in graph["links"]}
    assert set(pos) == nodes
    assert len({(p["x"], p["y"]) for p in pos.values()}) == len(pos)
    assert layout.positions(engine.focal_graph(EDGES, "AAPL")) == pos


def test_company_with_no_edges_is_alone():
    assert layout.positions(engine.focal_graph(EDGES, "ZZZZ")) == {"ZZZZ": {"x": 0, "y": 0.0}}


def test_graph_parts_shard_every_company_with_an_edge():
    parts = layout.graph_parts({"edges": EDGES})
    held = {t: key for key, part in parts.items() for t in part["tickers"]}
    assert set(held) == {"AAPL", "TSM", "BBY", "QCOM", "NXPI", "ASML", "SAMSUNG"}
    for ticker, key in held.items():
        assert key == layout.graph_part_key(ticker)
        assert v2_parts.KEY.fullmatch(key)
    aapl = parts[layout.graph_part_key("AAPL")]["tickers"]["AAPL"]
    assert aapl["positions"] == layout.positions(engine.focal_graph(EDGES, "AAPL"))
    assert layout.graph_parts({"edges": []}) == {}


def test_graph_shard_is_fnv1a():
    # Reference values of 32-bit FNV-1a, so the screen's copy of the hash can be checked against the same numbers.
    assert layout.graph_shard("") == 0x811C9DC5 % 256
    assert layout.graph_shard("a") == 0xE40C292C % 256
