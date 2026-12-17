"""#2106 step 2: each Market and Stocks headline carries its sentiment dot (the hourly LLM pass's label in
``news_sentiment``); an X post and a headline not scored yet carry none, and the poll's rows carry the label so the
page's script draws the same dot."""
from __future__ import annotations

import time

from revenuechaser.core import rawstore
from revenuechaser.module_news import report


def _head(hid, text, tickers="[]", provider="ibkr", at=None):
    at = time.time() - 600 if at is None else at
    return {"headline_id": hid, "provider": provider, "published_at": at, "headline": text, "source": "Dow Jones",
            "tickers": tickers, "url": None, "fetched_at": at, "run_id": "t", "run_at": at, "kind": None,
            "option": None, "x_check": None}


def _sent(hid, label):
    return {"headline_id": hid, "label": label, "p_pos": None, "p_neu": None, "p_neg": None,
            "model_version": "llm-p1/m", "scored_at": time.time(), "run_id": "t"}


def _seed():
    rawstore.write_rows("news_headlines", [_head("ibkr:a", "Fed holds rates"),
                                           _head("ibkr:b", "Apple beats", tickers='["AAPL"]'),
                                           _head("ibkr:c", "Oil slips")])
    rawstore.write_rows("news_sentiment", [_sent("ibkr:a", "positive"), _sent("ibkr:b", "Negative"),
                                           _sent("ibkr:zz", "neutral")])


def test_a_scored_headline_shows_its_dot_and_an_unscored_one_none():
    _seed()
    page = report.render_html(now=time.time())
    assert page.count('class="sd pos"') == 1 and page.count('class="sd neg"') == 1
    assert 'aria-label="Sentiment: positive"' in page and 'aria-label="Sentiment: negative"' in page
    oil = page[page.index('data-hid="ibkr:c"'):]
    assert 'class="sd' not in oil[:oil.index("</li>")], "a headline not scored yet has no dot"


def test_the_poll_rows_carry_the_label_and_the_script_draws_the_dot():
    _seed()
    got = {r["headline_id"]: r["sentiment"] for r in report.api_rows(0)}
    assert got == {"ibkr:a": "positive", "ibkr:b": "negative", "ibkr:c": ""}
    assert "'sd ' + sw" in report._JS               # "Negative" is sent as the page's own word, as drawn


def test_an_unknown_label_draws_nothing():
    assert report._sent_html("bullish") == "" and report._sent_html(None) == ""
    assert report._sent_html("Neutral").startswith('<span class="sd neu"')
