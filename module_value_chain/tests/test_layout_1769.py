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


def _filing(ticker, index=(), themes=()):
    return {"ticker": ticker, "name": f"{ticker} Inc", "sector": "Healthcare",
            "industry": "Semiconductors", "index": list(index), "theme_ids": list(themes)}


def test_board_payload_is_compact_and_validates_as_a_v2_envelope(tmp_path):
    import gzip
    import json
    from pathlib import Path

    from revenuechaser.core import reporting_common as rc
    from revenuechaser.core import v2_envelope as env
    from revenuechaser.module_value_chain import report
    from revenuechaser.v2 import validate

    run = "emb-2026-11-17T15:21:26+00:00"
    filings = [_filing("AAPL", ["S&P 500"], [f"{run}:c4"]), _filing("TSM", ["S&P 500"]), _filing("ZZZZ")]
    data = report.board_payload({"as_of": "2026-12-06", "edges": EDGES, "filings": filings})
    by = {c["ticker"]: c for c in data["companies"]}
    assert "ZZZZ" not in by                                   # no edge, no pick
    assert data["index_sets"][by["AAPL"]["index_set"]] == ["S&P 500"]
    assert by["AAPL"]["index_set"] == by["TSM"]["index_set"]
    assert data["theme_run"] == run and by["AAPL"]["theme_ids"] == ["c4"]
    assert "index" not in by["AAPL"] and "gics" not in by["AAPL"]
    assert data["graph_shards"] == layout.GRAPH_SHARDS

    html = tmp_path / f"{env.BOARDS['module_value_chain']}.html"
    rc.write_board(html, "", data, run_id="r1", extras=layout.graph_parts({"edges": EDGES}))
    written = json.loads(gzip.decompress(env.envelope_path(html).read_bytes()).decode("utf-8"))
    schema = json.loads((Path(validate.__file__).parent / "schemas" / "module_value_chain.schema.json").read_text())
    assert validate.errors(written, schema) == []
    assert v2_parts.existing(html).keys() == layout.graph_parts({"edges": EDGES}).keys()


def test_the_board_job_writes_the_envelope_and_the_graph_parts(monkeypatch):
    from revenuechaser.app import runners
    from revenuechaser.core import v2_envelope as env

    payload = {"as_of": "2026-12-06", "edges": EDGES, "filings": [_filing("AAPL")], "fetch": {}}
    monkeypatch.setattr(engine, "run", lambda no_fetch=False, **kw: payload)
    assert runners.run_value_chain(None, no_fetch=True) == runners.VALUE_CHAIN_LATEST
    assert env.envelope_path(runners.VALUE_CHAIN_LATEST).exists()
    # The graph parts, plus the head part (#2094).
    assert set(v2_parts.existing(runners.VALUE_CHAIN_LATEST)) == set(layout.graph_parts(payload)) | {"vc-head"}
