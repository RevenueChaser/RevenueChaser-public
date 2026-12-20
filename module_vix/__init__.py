"""The v2 VIX board (options 8): positioning and term structure from the stored VIX and VIXW chain.

The board's reader functions live in ``rcdata.read`` (``vix_chain_expiry_strike``, ``vix_sessions``,
``vix_front_history``) over the ThetaData chain table; this package turns their rows into the v2 envelope payload.
It names no catalog need yet, so its declaration is the empty tuple (the same shape the other declared boards use).
"""
from __future__ import annotations

READS = ()
