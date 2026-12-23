"""Welcome board: the opening screen. Its rows live in its own ``boards/welcome.duckdb`` (DECISIONS S9, S16)."""

#: The needs this board reads (``rcdata.needs.boards``). #643 PR 5: the four market tiles; PR 5b and PR 6: the
#: earnings card (``earnings.next`` for the calendar row, ``identity.security`` for a name the row does not carry)
#: and the freshness card, which reads the builder's own run ledger in ops (``job_runs2``) and no served need.
#: #64: the cross-asset stress block (``stress.py``) reads ``market.cot_stress``. #1860: while the screener is not
#: fresh, the earnings card reads the served calendars (``fundamentals.earnings_event``: Finnhub, then Alpha Vantage).
#: #1855: the calendar card's IPO line reads ``market.ipo_calendar`` (the News board's reader of it).
#: #1820 step 6: the risk score (``risk.py``) reads ``market.risk_score``.
READS = ("earnings.next", "fundamentals.earnings_event", "identity.security", "macro.dgs10", "market.cot_stress",
         "market.ipo_calendar", "market.risk_score", "market.series", "market.spx_close", "market.vix")
