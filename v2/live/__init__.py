"""The v2 live-price lane (#1763, plan section 4): one ingest owns the IBKR market-data lines and keeps the latest
quote per symbol in Redis; the door (#1764) reads it, the web screen (#1765) paints it.

- ``ingest.py`` — the symbol set, reconnection, line-limit handling and the Redis writes. Takes a ``Source``.
- ``ibkr.py`` — the real source, on the Gateway's socket (``core/providers/ibkr_tws.py``). Market data only.
- ``flow.py`` — the option flow of the ticker avo opened.
- ``fake.py`` — the scriptable fake source the tests drive.
- ``wants.py`` — what the screens need live. ``__main__.py`` — the ``life-rc-live-ingest`` unit's entry point.

Nothing here writes to a store: Redis keeps the latest values with a TTL, and the nightly prices build stays the record.
"""
