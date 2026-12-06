"""Preset node positions for one company's Value Chain graph (#1769, v2 plan B-b addition 7, acceptance A4b).

The board job computes where each node sits, so the v2 screen draws a ``preset`` layout and never runs a force
layout on open. The layout is layered, like the chain it shows: the focal company in column 0, its suppliers to
the left (-1), its customers to the right (+1), and a second-hop company one column further out from the company
that names it. Rows in a column follow the order of ``links``, which is the order the evidence list reads, and are
centred on row 0; the focal company keeps row 0 of column 0.

Input is ``engine.focal_graph``'s dict. Output is ``{node: {"x": column, "y": row}}`` in grid units; the screen
scales them to pixels. A node is placed once, where it first appears.
"""
from __future__ import annotations

_SIDE = {"supplier": -1, "customer": 1}


def positions(graph: dict) -> dict[str, dict[str, float]]:
    """Grid positions for every node of ``graph`` (``{"ticker", "links"}``); same input, same output."""
    focal = (graph.get("ticker") or "").upper()
    column: dict[str, int] = {focal: 0}
    for link in graph.get("links") or []:
        if link.get("hop") == 1:
            # On an incoming link the filer (src) is the node; ``focal_relation`` is its role seen from the focal
            # company. On an outgoing link the named company (dst) is the node.
            node = link["src"] if link.get("incoming") else link["dst"]
            col = _SIDE.get(link.get("focal_relation"))
        else:
            # Hop 2: ``src`` is a hop-1 company and ``relation`` is what its own filing calls ``dst``.
            node, parent = link["dst"], link["src"]
            side = _SIDE.get(link.get("relation"))
            col = None if side is None or parent not in column else column[parent] + side
        if col is not None and node not in column:
            column[node] = col

    rows: dict[int, list[str]] = {}
    for node, col in column.items():
        if node != focal:
            rows.setdefault(col, []).append(node)
    out = {focal: {"x": 0, "y": 0.0}}
    for col, nodes in rows.items():
        if col == 0:
            # Others in the focal column sit above and below it, alternating, so row 0 stays the focal company's.
            for i, node in enumerate(nodes):
                k = i // 2 + 1
                out[node] = {"x": 0, "y": float(-k if i % 2 == 0 else k)}
            continue
        mid = (len(nodes) - 1) / 2
        for i, node in enumerate(nodes):
            out[node] = {"x": col, "y": i - mid}
    return out


# Board parts (#1769 on #1788's ``write_board(..., extras=...)``): every company's graph with its positions, so the
# v2 screen reads a stored part instead of the per-request ``/api/value_chain/graph/<ticker>``. Sharded like
# Relatedness's peers (#1760): one part per ticker made the write step 8x slower there (5,037 files, 3.3 -> 26.7 s).
# Measured on a copy of the live payload (Dell, 6 Dec 2026, 3,906 companies with edges): 256 parts, 8.3 kB gzip
# median, 22.9 kB max, 2.25 MB in all; the graphs and positions take 0.21 s to build.
GRAPH_PART_PREFIX = "graph-"
GRAPH_SHARDS = 256


def graph_shard(ticker: str) -> int:
    """32-bit FNV-1a of the ticker's UTF-8 bytes modulo ``GRAPH_SHARDS``: the screen computes the same number.

    shortcut: the same hash as ``module_relatedness.report.peers_shard`` (#1760), kept here until both are merged;
    then one shared helper.
    """
    h = 0x811C9DC5
    for byte in ticker.encode("utf-8"):
        h = ((h ^ byte) * 0x01000193) & 0xFFFFFFFF
    return h % GRAPH_SHARDS


def graph_part_key(ticker: str) -> str:
    """The part key that holds ``ticker``'s graph: ``graph-`` and its shard as two hex digits (``graph-3f``)."""
    return f"{GRAPH_PART_PREFIX}{graph_shard(ticker):02x}"


def graph_parts(payload: dict) -> dict[str, dict]:
    """``{key: {"tickers": {TICKER: {"links": [...], "positions": {...}}}}}`` for every company with an edge.

    A company with no supplier or customer edge has no entry: the screen draws it alone at (0, 0). A shard no
    ticker falls into has no part.
    """
    from . import engine
    # Only the edges a graph draws (``focal_graph`` follows nothing else); this also skips a malformed row.
    edges = [e for e in (payload or {}).get("edges") or [] if e.get("relation") in ("supplier", "customer")]
    index = engine.edge_index(edges)
    tickers = {e["src"] for e in edges} | {e["dst_ticker"] for e in edges if e.get("dst_ticker")}
    parts: dict[str, dict] = {}
    for ticker in sorted(tickers):
        graph = engine.focal_graph(edges, ticker, index=index)
        if not graph["links"]:
            continue
        shard = parts.setdefault(graph_part_key(graph["ticker"]), {"tickers": {}})   # the key the screen hashes
        shard["tickers"][graph["ticker"]] = {"links": graph["links"], "positions": positions(graph)}
    return parts
