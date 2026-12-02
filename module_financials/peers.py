"""Comps peers from the fundamentals layer's ``peer_group`` (avo, 2 Dec 2026: "eski methodu silip peer_group
kullanalim"). The spine ladder that stood here (industry at the nearest market cap, then sector, inside a 0.1x-10x
cap band; #385 FIN-3, #90, #91) is gone: it could not tell a chip maker from the makers of its machines, because
the spine's industry label is "Semiconductors & Semiconductor Equipment" for both (MU, 2 Dec 2026: AMAT, LRCX and
KLAC were three of its eight peers).

``peer_group`` is built by ``rcdata/build/fundamentals/tables.py`` (``_peers``): each company's ten nearest
companies by newest annual SEC revenue on the GICS ladder, narrowest first (sub-industry, industry, group,
sector). ``level`` says which rung a peer came from, and the board marks one wider than the sub-industry.
"""
from __future__ import annotations

from revenuechaser.rcdata import read

#: The rung that is the target's own sub-industry; a peer from any wider rung is marked on the board.
OWN_LEVEL = "gsubind"
#: What the board prints for a wider rung.
LEVEL_LABEL = {"gind": "industry", "ggroup": "group", "gsector": "sector"}


def peer_set(ticker: str) -> list[dict]:
    """``[{"ticker", "rank", "rung", "revenue"}]``, nearest first: ``ticker``'s ``peer_group`` rows, ``rung`` its
    GICS level. [] for a ticker the fundamentals layer does not carry."""
    wanted = (ticker or "").strip().upper()
    if not wanted:
        return []
    cik = next((r.get("cik") for r in read.fundamental_companies([wanted]) if r.get("cik")), None)
    if cik is None:
        return []
    return [{"ticker": r["peer_ticker"], "rank": r.get("rank"), "rung": r.get("level"),
             "revenue": r.get("peer_revenue")} for r in read.peers(cik) if r.get("peer_ticker")]
