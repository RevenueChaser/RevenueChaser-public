"""#2051 item 2 (plan row N7): the hourly reading quotes a Finnhub market row as it quotes an IBKR one, and refuses a
quote that is not that row's own words. The row is built the way ``headlines.load_finnhub`` writes it. A regression
test for behaviour that already works (#1857): it is green on the merge-base by design."""
from __future__ import annotations

import json

from revenuechaser.module_news import headlines, reading

TEXT = "Fed Holds Rates Steady, Signals Two Cuts Next Year"
ROW = {"headline_id": headlines.story_id(TEXT), "provider": "finnhub", "published_at": 1797600000.0,
       "headline": TEXT, "source": "Reuters", "tickers": "[]"}


def _reply(quote: str) -> str:
    return json.dumps({"tone": {"value": "risk_on", "headline_id": ROW["headline_id"], "quote": quote}})


def test_a_finnhub_row_is_quoted_with_its_publisher():
    out, unsourced = reading.parse(_reply("Signals Two Cuts Next Year"), [ROW])
    assert unsourced == []
    assert [(f["field"], f["headline_id"], f["source"]) for f in out] == [("tone", ROW["headline_id"], "Reuters")]


def test_an_invented_quote_on_a_finnhub_row_is_refused():
    out, unsourced = reading.parse(_reply("Fed signals three cuts"), [ROW])
    assert out == [] and unsourced == ["tone: the quote is not that headline's own words"]
