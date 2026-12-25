"""The Lifecycle board (v2, #65): companies far below their peak that have stopped falling.

Plan: claude-coordinator ``repos/revenuechaser/board_lifecycle/plans/2026-12-25_0036_claude-a_lifecycle-board-plan.md``.
``engine`` is the rule as pure functions, ``pipeline`` reads the store and builds the payload. A screen, not a tested
signal: the prices it reads hold only companies still listed, so the board states no past result.
"""
from __future__ import annotations

READS = ("earnings.next", "fundamentals.companies", "fundamentals.earnings_event", "fundamentals.statements",
         "identity.security", "identity.universe", "prices.actions", "prices.bars", "sec.read")
