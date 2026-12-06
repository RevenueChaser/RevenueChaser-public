"""Preset graph positions for one focal company and its peers (#1760, v2 plan section 3 point 7).

The board job computes where each node sits, so the v2 screen draws a preset layout and never runs a force layout
when a company is opened (the main-thread budget A4b of the plan's acceptance table).

The shape is an ego graph: the focal company at the origin, each peer on a ray. A peer's distance from the centre
falls as its score rises, scaled within the focal's own list, so the closest peer sits nearest whatever the absolute
score range of that company is. The rays step by the golden angle in rank order, which spreads any number of peers
around the centre with no two on the same ray and needs no collision pass. Coordinates are in the unit disc; the
renderer scales them to its own box.
"""
from __future__ import annotations

import math

# Golden angle in radians: consecutive ranks land far apart, and no two ranks share a ray.
GOLDEN_ANGLE = math.pi * (3.0 - math.sqrt(5.0))
# The nearest peer's distance and the farthest one's. Above 0 so a peer never covers the focal node.
R_NEAR, R_FAR = 0.35, 1.0
DECIMALS = 4


def ego_layout(focal: str, peers: list[dict]) -> dict:
    """``{"nodes": [{id, x, y}], "edges": [{source, target, score}]}`` for ``focal`` and its ranked ``peers``.

    ``peers`` are the rows of the board's peer list (``peer``, ``score``), best first. The first node is the focal
    company at ``(0, 0)``. Equal scores (or one peer) put every peer at ``R_NEAR``.
    """
    rows = [p for p in peers or [] if p.get("peer")]
    scores = [float(p.get("score") or 0.0) for p in rows]
    hi, lo = (max(scores), min(scores)) if scores else (0.0, 0.0)
    span = hi - lo
    nodes = [{"id": focal, "x": 0.0, "y": 0.0}]
    edges = []
    for rank, (p, s) in enumerate(zip(rows, scores)):
        r = R_NEAR + (R_FAR - R_NEAR) * ((hi - s) / span if span > 0 else 0.0)
        a = rank * GOLDEN_ANGLE
        nodes.append({"id": p["peer"], "x": round(r * math.cos(a), DECIMALS), "y": round(r * math.sin(a), DECIMALS)})
        edges.append({"source": focal, "target": p["peer"], "score": s})
    return {"nodes": nodes, "edges": edges}
