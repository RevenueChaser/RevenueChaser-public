"""The X lane's option tweets checked against UW's prints of the contract (avo, 11 Nov 2026: "we need to show that
option flow from our sources"; card choice "Canlı UW kontrat akışı")."""
from __future__ import annotations

import json

from revenuechaser.core import rawstore
from revenuechaser.module_news import report, x_check, x_lane

TWEET = x_lane.status_time(2120251362529419593)          # @kiantrades, 10 Nov 2026 21:24 Amsterdam (15:24 New York)


def test_a_tweets_contract_becomes_its_occ_symbol():
    c = x_check.contract("SPY 759C 11/20exp $1.8M premium yön belirsiz", TWEET)
    assert c == {"ticker": "SPY", "strike": 759.0, "right": "C", "expiry": "2026-11-20", "occ": "SPY261120C00759000"}
    assert x_check.contract("$SPX 6800P 1/16", TWEET)["occ"] == "SPXW270116P06800000"      # past date: next year
    assert x_check.contract("NVDA 192.5c 12/19/26", TWEET)["occ"] == "NVDA261219C00192500"
    assert x_check.contract("SPY calls lots of them", TWEET) is None                      # no strike, no expiry
    assert x_check.contract("SPY 759C", TWEET) is None


def _store(**over):
    row = {"headline_id": "x:2120251362529419593", "provider": "x-follow", "published_at": TWEET,
           "headline": "$SPY 759C 11/20exp $1.8M premium", "source": "@kiantrades", "tickers": '["SPY"]',
           "url": "https://x.com/kiantrades/status/2120251362529419593", "kind": "option",
           "option": "SPY 759C 11/20exp $1.8M premium yön belirsiz", "fetched_at": TWEET, "run_id": "r",
           "run_at": TWEET, **over}
    rawstore.write_rows("news_headlines", [row])
    return row


def test_a_failed_check_says_so():
    assert x_check.facts({"status": "failed"}) == "Could not get the UW check"


def test_the_board_shows_the_check_and_one_card_for_a_print_two_accounts_tweeted(monkeypatch):
    seen = {"ticker": "SPY", "strike": 759.0, "right": "C", "expiry": "2026-11-20", "occ": "SPY261120C00759000",
            "session": "2026-11-10", "status": "seen", "trades": 3, "contracts": 6200, "premium": 1080000.0,
            "ask": 5000, "bid": 1000, "mid": 200, "first": TWEET - 120, "last": TWEET - 30}
    _store(x_check=json.dumps(seen))
    _store(headline_id="x:2120251362529419999", published_at=TWEET + 60, source="@CheddarFlow",
           x_check=json.dumps(seen))
    _store(headline_id="x:2120251362529410000", kind="other", headline="gm everyone", option="")
    page = report.render_html(now=TWEET + 3600)
    assert page.count('class="xo ok"') == 1 and "UW confirmed: 3 trades · 6,200 contracts" in page
    assert "@CheddarFlow, @kiantrades" in page and '<span class="tk">SPY 759C 20.11</span>' in page
    assert "gm everyone" not in page
    monkeypatch.setattr(report.time, "time", lambda: TWEET + 3600)
    polled = {r["headline_id"]: r for r in report.api_rows(0)}
    assert "x:2120251362529410000" not in polled
    assert polled["x:2120251362529419593"]["option"].startswith("UW confirmed:")
    assert polled["x:2120251362529419593"]["tickers"] == ["SPY 759C 20.11"]


def test_every_x_card_has_a_badge_and_each_ticker_a_group_with_its_price_line():
    bars = [[int(TWEET) - 3600 + i * 300, 710.0 + i] for i in range(16)]      # a bar starts at the tweet's second
    seen = {"ticker": "SPY", "strike": 759.0, "right": "C", "expiry": "2026-11-20", "occ": "SPY261120C00759000",
            "session": "2026-11-10", "status": "seen", "trades": 1, "contracts": 5000, "premium": 900000.0,
            "ask": 5000, "bid": 0, "mid": 0, "first": TWEET - 120, "last": TWEET - 120,
            "pts": [[TWEET - 120, 5000, 900000, "ask"]], "px": bars, "px_tk": "SPY"}
    _store(x_check=json.dumps(seen))
    _store(headline_id="x:2120245787716354207", published_at=TWEET - 1500, kind="level", option="",
           headline="Nice $SPY rejection", x_check=json.dumps({"status": "x_only", "px": bars, "px_tk": "SPY"}))
    _store(headline_id="x:2120217953778208847", published_at=TWEET - 7800, kind="option", tickers='["EL"]',
           headline="$EL 150C 6/17exp $450k", option="", x_check=json.dumps({"status": "not_seen", "ticker": "EL"}))
    page = report.render_html(now=TWEET + 3600)
    assert page.count('class="xg"') == 2 and page.index('data-grp="SPY"') < page.index('data-grp="EL"')
    assert page.count('<figure class="xp">') == 1 and page.count('<i class="tw" style=') == 2   # both SPY tweets
    assert "UW confirmed" in page and "not in UW" in page and "X id" in page
    assert all(f'class="ya" style="top:{t}px">{v}<' in page for t, v in (("8.0", "725.00"), ("48.0", "717.50"),
                                                                           ("88.0", "710.00")))   # price y axis
    assert '<span class="ya" style="top:3.0px">$900k</span>' in page                         # prints y axis
    assert '<div id="pg-x" role="tabpanel" hidden>' in page and 'aria-controls="pg-x"' in page   # own page tab
    assert page.count('<details class="xd"><summary>') == 2                     # both charts closed until clicked
    assert "1/1 UW confirmed" in page and "price 722.00 → 725.00 (+0.42%)" in page
    assert x_check.badge(None)[2] == "X id" and x_check.badge({"status": "pending"})[1] == "◷"


def test_the_pages_updated_time_is_its_newest_write():
    _store(run_at=TWEET + 1800, kind="news", option="")
    assert "Data updated at 21:54" in report.render_html(now=TWEET + 3600)    # no calendar run: the headline's


def test_the_news_pass_no_longer_asks_uw_for_option_posts():
    """UW's subscription ended on 6 Dec 2026: the News job must not start the option check (it would mark every post
    "UW failed"). The check comes back with the options lane's prints source."""
    from pathlib import Path
    from revenuechaser.app import runners
    assert "x_check.run(" not in Path(runners.__file__).read_text(encoding="utf-8")
