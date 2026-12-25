"""SPX Critical Thresholds — Unusual Whales ground-up build.

Self-contained module that renders the SPX critical thresholds report: an
8-week SPX daily candlestick window with option-positioning overlays, a
critical levels table, and concentration warnings.
"""

#: The needs this board reads (``rcdata.needs.boards``; #330), all through ``store_reads``.
#: The two option reads ask ``options.spx_chain`` (the evening ThetaData chain) first and the two UW datasets, kept as the
#: history of the days before it, when the chain does not hold the day (A5/M35).
#: ``options.chain``, ``options.daily`` and ``options.strikes`` are v2's single-stock view (#62).
READS = ("market.cot", "market.cot_release", "market.economic_calendar", "market.spx_close", "market.spx_expiry_strike",
         "market.spx_greek_expiry_strike", "market.vix", "options.chain", "options.daily", "options.spx_chain", "options.strikes")
