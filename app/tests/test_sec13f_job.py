"""The 13F Fetch after G9: it renders the builder's numbers (``ownership.duckdb``) and asks no provider (#206, G9).

The CUSIPs the newest stored quarter could not name are a board note (DF89), counted by the builder.
"""
import gzip
import json

import pytest

from revenuechaser.app import runners
from revenuechaser.rcdata.tests.ownership_fixture import serve_13f

Q = "2026-03-31"
AAPL = {"AAPL": {Q: {"shares": 300.0, "value": 3000.0, "holders": 2, "top10_pct": 100.0, "hhi": 5000.0,
                     "new_holders": None, "exited_holders": None, "buy_flow": None, "sell_flow": None,
                     "breadth": None, "breadth_chg": None}}}


def _serve(totals=None, *, cusips=None, **kw):
    """The builder's served tables, as a finished build leaves them."""
    totals = AAPL if totals is None else totals
    serve_13f(totals, cusips=cusips if cusips is not None else {"AAPL": ["111111111"]}, **kw)
    runners.SEC_13F_LATEST.unlink(missing_ok=True)


@pytest.fixture
def store(rawstore_tmp_db):
    """The dashboard's own store, empty, beside a served ownership file holding one name."""
    _serve()
    return rawstore_tmp_db


def _payload() -> dict:
    """The board's rows from the payload route (#429): the page is chrome and scripts now."""
    from revenuechaser.core.reporting_common import payload_path
    return json.loads(gzip.decompress(payload_path(runners.SEC_13F_LATEST).read_bytes()).decode("utf-8"))


def _tickers() -> set:
    return {row[0] for row in _payload()["rows"]}


def test_the_fetch_renders_the_served_names_and_asks_no_provider(store):
    """#2248 xs3-24-I8: the build takes no client any more; what it must do is render the served totals."""
    try:
        runners.build_sec13f()
    except runners.JobMessage:
        pass                                      # a coverage note still renders the board first
    assert _tickers() == {"AAPL"}
