"""Portfolio board (#1818): the owner's own positions, read-only, once a day from IBKR's Flex report.

The rows are private. They live in one file (``boards/portfolio.duckdb``), are written by one job (``portfolio``) and are
shown by one screen. A job note, an error, a log line, a metric and a Settings row carry a day, a count or a state and
never an amount, a ticker held or an account number. The tests use an invented report (``tests/flex_xml.py``).

- ``flex.py`` turns the report's XML into rows;
- ``store.py`` is the one reader and writer of the file;
- ``job.py`` is the run: ask, read, check, store;
- ``v2.py`` is what the screen draws, for the owner's login only.

The IBKR client is handed in by ``app/runners.py``: a board package imports no provider.
"""

#: What the screen joins to a holding: the next report day, whether it is a fund, its name and its sector.
READS = ("earnings.next", "fundamentals.earnings_event", "identity.etf", "identity.security")
