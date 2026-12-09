"""News board: today's US economic calendar, the FDA calendar, the day's highlighted release and the market
headlines.

Its results live in its own ``boards/news.duckdb`` (DECISIONS S9, S16), written only by this package, incrementally.
"""

#: The needs this board reads (``rcdata.needs.boards``). The calendars come from the builder's hourly
#: ``public/economic_calendar`` and ``public/fda_calendar`` (#643, #807; UW's calendars removed 5 Dec 2026): no
#: old table is read. The headlines
#: and the X lane are the board's own live tape (#673, #674, #681, #686) and are written into its board file, not
#: served by the builder, so they are not needs: the board keeps its IBKR and X calls by design, as the
#: Settings record says.
#: ``fundamentals.earnings_event`` joined on #886: the Alpha Vantage earnings calendar behind the
#: Earnings tab, read through ``rcdata.read.earnings_events`` and never fetched by the board.
#: The earnings call card (#1915) reads the call reads (``sec.read``, question ``earnings.call``), the company's CIK
#: (``fundamentals.companies``), which names have a stored call (``earnings.transcript``) and the spine's industry
#: for the peer note (``identity.security``).
#: ``market.ipo_calendar`` (#1855): the IPO tab, read through ``rcdata.read.ipo_calendar`` when the page is drawn.
READS = ("earnings.transcript", "fundamentals.companies", "fundamentals.earnings_event", "identity.security",
         "market.economic_calendar", "market.fda_calendar", "market.ipo_calendar", "sec.read")
