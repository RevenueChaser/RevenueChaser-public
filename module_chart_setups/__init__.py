"""The Chart Setups list (#68): companies whose daily bars meet one of three written chart rules today.

Plan: claude-coordinator ``repos/revenuechaser/board_chart_setups/plans/2026-12-25_1350_claude-b_chart-setups-board-plan.md``.
``setups`` is the rules as pure functions, ``pipeline`` reads the store, ``build`` writes the v2 board. Nobody has measured yet whether a listed
company does better than the rest; the Backtest board is where that is tried.
"""
from __future__ import annotations

READS = ("earnings.next", "fundamentals.companies", "fundamentals.filings", "identity.security", "identity.universe", "prices.bars")
