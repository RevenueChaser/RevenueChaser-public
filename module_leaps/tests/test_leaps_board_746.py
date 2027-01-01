"""The LEAPS board (#746): one session of ``option_far_contract``, drawn from the read API with no fetch.

The store is filled the real way, by the ``uw/far_contracts`` dataset against UW mocked at the HTTP boundary (the
same helpers as ``rcdata/tests/test_options_far_contracts.py``): an evening sweep, then the next morning's chains.
"""
from __future__ import annotations

import json
import re
from datetime import date

import pytest

from revenuechaser.core import calendar
from revenuechaser.core.providers import unusual_whales
from revenuechaser.module_leaps import board
from revenuechaser.rcdata.tests.conftest import http_mock, market_roots  # noqa: F401
from revenuechaser.rcdata.tests.options_fixture import SESSION, UWOptions
from revenuechaser.rcdata.tests.test_options_far_contracts import (AFTER_CLOSE, MORNING, _swept, at, chain_row,
                                                                   contract)


@pytest.fixture(autouse=True)
def uw_env(monkeypatch):
    monkeypatch.setenv("UNUSUAL_WHALES_API_KEY", "test-key")
    monkeypatch.setattr(unusual_whales, "BASE", "https://uw.test/api")
    monkeypatch.setattr(unusual_whales, "_sleep", lambda s: None)
    at(monkeypatch, AFTER_CLOSE)


@pytest.fixture
def stored(http_mock, monkeypatch):
    """One session: NVDA's roll (closing C100 2027, opening C110 2029), a put, an ETF, an index and a stale call."""
    uw = UWOptions()
    http_mock.add("uw.test/api", uw)
    near = contract("NVDA", "C", 100, volume=3000, oi=15725, premium="900000.00", expiry=date(2027, 12, 17))
    far = contract("NVDA", "C", 110, volume=3000, oi=130, premium="2500000.00", expiry=date(2029, 1, 19))
    put = contract("AAA", "P", 40, volume=500, oi=1000, premium="60000.00")
    etf = contract("SPY", "C", 700, volume=800, oi=50, premium="400000.00", issue_type="ETF")
    idx = contract("SPX", "P", 5000, volume=100, oi=10, premium="1200000.00", issue_type="Index")
    stale = contract("BBB", "C", 50, volume=200, oi=10, premium="55000.00")
    _swept(uw, [near, far, put, etf, idx, stale])
    uw.far_chain = {"NVDA": [chain_row(near, oi=14567), chain_row(far, oi=3584)],
                    "AAA": [chain_row(put, oi=1300)], "SPY": [chain_row(etf, oi=850)],
                    "SPX": [chain_row(idx, oi=60)], "BBB": [chain_row(stale, oi=60, prev_oi=11)]}
    at(monkeypatch, MORNING)
    from revenuechaser.rcdata.build import base
    from revenuechaser.rcdata.build.options import uw_far_contracts as far_ds
    assert base.run_request({"dataset": far_ds.NAME, "params": {}})["result"] != "failed"
    return {"near": near, "far": far, "put": put, "etf": etf, "idx": idx, "stale": stale}


def _counts_of(page: str) -> str:
    """The server-drawn counts line (the page's JS redraws it from the rows listed, and carries the same words)."""
    return page.split('<div class="lp-counts" id="lp-counts">', 1)[1].split("</div>", 1)[0]


def _data_of(page: str) -> dict:
    m = re.search(r"var LP_DATA = (\{.*?\});\n", page, re.S)
    assert m, "the page carries its session as LP_DATA"
    return json.loads(m.group(1).replace("\\u003c", "<"))


# ── Pure helpers ───────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ticker, issue_type, want", [
    ("NVDA", "Common Stock", "stocks"), ("SPY", "ETF", "etfs"), ("SPX", "Index", "index"),
    ("SPXW", None, "index"), ("VIX", "Common Stock", "index"), ("ABC", None, "stocks"), ("QQQ", "etf", "etfs")])
def test_each_contract_falls_in_one_of_three_groups(ticker, issue_type, want):
    assert board.product_of(ticker, issue_type) == want


def test_a_roll_partner_is_named_short_enough_for_a_chip():
    assert board.partner_label("NVDA271217C00100000") == "C100 Dec 2027"
    assert board.partner_label("SPXW290119P05012500") == "P5,012.5 Jan 2029"
    assert board.partner_label("not-an-occ") == "not-an-occ"
    # #2244 xs2-29-I4: an impossible month is shown as filed, not as December or an IndexError
    assert board.partner_label("NVDA271317C00100000") == "NVDA271317C00100000"
    assert board.partner_label("NVDA270017C00100000") == "NVDA270017C00100000"


def test_a_session_parameter_is_a_date_or_nothing():
    assert board.parse_session("2026-10-26") == date(2026, 10, 26)
    assert board.parse_session("26 Oct") is None and board.parse_session(None) is None


# ── The payload, from the real table ───────────────────────────────────────────────────────────────────────────

def test_nothing_stored_is_no_payload():
    assert board.payload() is None


def test_one_stored_session_is_collecting_with_its_counts(stored):
    data = board.payload()
    assert data["session"] == SESSION.isoformat()
    # #746 step 6 (avo 5 Dec 2026): a UW session is shown but does not count toward the 20; only IBKR's do.
    assert (data["stored"], data["min_sessions"], data["collecting"]) == (0, 20, True)
    assert data["counts"] == {"contracts": 6, "names": 5, "matched": 5, "pending": 0, "no_own": 0, "stale": 1}
    assert [r["t"] for r in data["rows"]] == ["NVDA", "SPX", "NVDA", "SPY", "AAA", "BBB"], "premium, largest first"


def test_a_row_carries_what_the_card_draws(stored):
    rows = {r["sym"]: r for r in board.payload()["rows"]}
    far = rows[stored["far"]["option_symbol"]]
    assert far["con"] == "Call 110 · 19 Jan 2029" and far["side"] == "C" and far["prod"] == "stocks"
    assert (far["prem"], far["vol"], far["oi"], far["next"], far["chg"]) == (2_500_000.0, 3000, 130, 3584, 3454)
    assert far["st"] == "matched" and far["share"] == pytest.approx(1.1513, abs=1e-4) and far["out"] is True
    assert far["roll"] == "C100 Dec 2027"
    near = rows[stored["near"]["option_symbol"]]
    assert near["share"] == pytest.approx(-0.386, abs=1e-3) and near["out"] is False and near["roll"] == "C110 Jan 2029"
    assert rows[stored["stale"]["option_symbol"]]["st"] == "stale"
    assert rows[stored["stale"]["option_symbol"]]["share"] is None
    assert rows[stored["etf"]["option_symbol"]]["prod"] == "etfs"
    assert rows[stored["idx"]["option_symbol"]]["prod"] == "index"
    assert rows[stored["put"]["option_symbol"]]["con"].startswith("Put 40 · ")


def test_an_unknown_session_falls_back_to_the_newest(stored):
    assert board.payload(date(2020, 1, 2))["session"] == SESSION.isoformat()
    assert board.payload(SESSION)["session"] == SESSION.isoformat()


# ── The page ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_page_says_collecting_and_carries_the_session(stored):
    page = board.render_html(board.payload())
    assert "Collecting" in page and "0 / 20 sessions" in page, "a UW session does not count (#746 step 6)"
    assert f'<option value="{SESSION.isoformat()}" selected>' in page
    assert _data_of(page)["rows"][0]["t"] == "NVDA"
    assert 'rcWatchInit("leaps");' in page, "the shared watch-list pair, under the board's old panel name"
    assert "Sort: opened share" not in page, "while collecting nothing is ranked by the measure"
    for word in ("Accumulat", "conviction", "Tier"):
        assert word not in page, "a measurement, not a label"


def test_the_page_uses_the_theme_tokens_and_no_palette_of_its_own(stored):
    page = board.render_html(board.payload())
    css = page[page.index("<style>"):page.index("</style>")]
    own = css[css.index("body{margin:0"):]
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", own), "colours come from THEME_CSS by name"
    assert "var(--data-1" in own and "var(--accent" in own and "var(--amber" in own


def test_a_hostile_ticker_cannot_close_the_script(stored, monkeypatch):
    data = board.payload()
    data["rows"][0]["t"] = "</script><img src=x onerror=alert(1)>"
    page = board.render_html(data)
    assert "</script><img" not in page


# ── The tab ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_tab_serves_the_board_once_a_session_is_stored(stored):
    from revenuechaser.app import dashboard
    c = dashboard.app.test_client()
    body = c.get("/view/module_leaps").get_data(as_text=True)
    assert "No data yet" not in body and "0 / 20 sessions" in body
    assert _data_of(body)["session"] == SESSION.isoformat()
    picked = c.get("/view/module_leaps?session=not-a-date").get_data(as_text=True)
    assert _data_of(picked)["session"] == SESSION.isoformat(), "an unknown session shows the newest"


def test_after_twenty_tested_sessions_the_board_stops_collecting_and_offers_the_share_sort(stored):
    data = dict(board.payload(), stored=20, collecting=False, tested=True)
    page = board.render_html(data)
    assert "Collecting" not in page and "20 sessions stored." in page and "Sort: opened share" in page


def test_twenty_sessions_not_yet_tested_offer_no_share_sort(stored):
    """The measure is collected, not yet tested (#746 step 6): nothing is ranked by it."""
    assert board.TESTED is False and board.payload()["tested"] is False
    page = board.render_html(dict(board.payload(), stored=20, collecting=False))
    assert "Collecting" not in page and "Sort: opened share" not in page
    assert "20 sessions stored, not tested yet" in page, "stored is not tested: the banner keeps saying so"


def test_a_session_with_no_open_interest_read_does_not_count_as_stored(monkeypatch):
    """A sweep waiting for its open interest, or a read that all went stale, holds no opened share."""
    from datetime import date as d
    sessions = [dict(session_date=d(2026, 11, 17), contracts=3, tickers=2, matched=0, pending=3, stale=0, missing=0,
                     ibkr_matched=0),
                dict(session_date=d(2026, 11, 16), contracts=3, tickers=2, matched=0, pending=0, stale=3, missing=0,
                     ibkr_matched=0),
                dict(session_date=d(2026, 11, 13), contracts=3, tickers=2, matched=2, pending=0, stale=1, missing=0,
                     ibkr_matched=2)]
    monkeypatch.setattr(board.read, "far_contract_sessions", lambda: sessions)
    monkeypatch.setattr(board.read, "far_contracts", lambda *_a, **_k: [])
    data = board.payload()
    assert (data["stored"], data["collecting"], len(data["sessions"])) == (1, True, 3)


def test_the_counts_say_how_many_wait_for_their_open_interest(stored):
    data = board.payload()
    data["counts"] = dict(data["counts"], matched=0, pending=6, stale=0)
    line = _counts_of(board.render_html(data))
    assert "waiting for open interest" in line and "stale or missing" in line, "a partial read keeps both counts"
    assert "waiting for open interest" not in _counts_of(board.render_html(board.payload())), "shown only while some wait"


# ── Layout and sort rules (review round 2: F3, M4, M5) ─────────────────────────────────────────────────────────

def _wide_css() -> str:
    return board._CSS[board._CSS.index("@media (min-width:900px)"):]


def test_the_product_buttons_are_44_px_touch_targets():
    assert ".lp-seg button{min-height:var(--touch);" in board._CSS and ".lp-seg button{min-height:40px" not in board._CSS


def test_the_wide_row_aligns_each_cell_by_where_it_stands():
    """rules/ui-design.md cell grid: Watch (leftmost) left, the middle cells centred, Flags (rightmost) right."""
    wide = _wide_css()
    assert ".lp-head>:first-child{text-align:left}.lp-head>:last-child{text-align:right}" in wide
    assert "text-align:center}" in wide[wide.index(".lp-head{font-size"):wide.index(".lp-head>:first-child")]
    assert "justify-content:center" in wide[wide.index("  .c-n{flex-direction:row"):]
    assert ".c-p{text-align:center}" in wide and ".c-x div{align-items:center}" in wide
    assert ".c-f{grid-area:f;justify-content:flex-end}" in wide
    assert "align-items:flex-end" not in wide and ".lp-head .r{" not in wide


def test_the_wide_row_keeps_the_stat_names_for_screen_readers():
    """The header row is aria-hidden, so each cell's name is only hidden from sight, never display:none."""
    wide = _wide_css()
    assert "small{display:none}" not in wide and ".lab{display:none}" not in wide
    assert ".ct .sh .lab,.c-x small{position:absolute;width:1px;height:1px;" in wide


def test_the_open_interest_sort_puts_the_largest_rise_first(stored):
    assert "-r.chg;" in board._JS and "Math.abs(r.chg)" not in board._JS, "signed change, not its size"
    page = board.render_html(board.payload())
    assert '<option value="change">Sort: open interest rise</option>' in page


# ── Review 18 Nov 2026: R3, R6/R11, R8 and the "Possible roll" chip (D4 B) ───────────────────────────────────

def test_the_help_gives_the_builder_s_causes_for_beyond_one():
    """R3: the builder names an exercise, an adjustment or a data error; the help no longer guesses a cause."""
    assert "an exercise, an adjustment or a data error" in board.HELP
    assert "settled into it" not in board.HELP


def test_the_roll_chip_says_possible_roll_and_the_rule_stays():
    """D4 B (avo, 18 Nov 09:23): the chip is renamed, the builder's rule is unchanged."""
    assert "'<span class=\"chip\">Possible roll ↔ '" in board._JS and "\">Roll ↔ " not in board._JS
    assert "<b>possible roll</b>" in board.HELP


def test_a_matched_row_with_no_next_open_interest_says_not_read_not_no_volume():
    """R8: "No volume" only when the next open interest was read; an unread one has its own note."""
    assert "Open interest not read" in board._JS
    assert "r.next == null ? 'unread' : 'noshare'" in board._JS


def test_the_counts_follow_the_rows_listed(stored):
    """R6/R11: the counts line and the product counts are redrawn from the rows of the picked product and side."""
    page = board.render_html(board.payload())
    assert '<div class="lp-counts" id="lp-counts">' in page
    assert "lpCounts(rows);" in board._JS and "if(!lpSided(r) || (LP.view === 'names'" in board._JS


# ── Step 3 (avo's D1 A, D2 A, D5 A; mock approved 18 Nov 13:33) ─────────────────────────────────────────────────

def test_a_row_carries_its_bid_share_beside_its_ask_share(stored):
    """D5 A: bid_side_volume / volume, raw, from the stored row (the fixture puts a quarter of the volume at the bid)."""
    rows = {r["sym"]: r for r in board.payload()["rows"]}
    far = rows[stored["far"]["option_symbol"]]
    assert far["bid"] == pytest.approx(0.25) and far["ask"] == pytest.approx(0.5)
    assert board._bid_share({"bid_side_volume": None, "volume": 10}) is None
    assert board._bid_share({"bid_side_volume": 3, "volume": 0}) is None
    assert "['At bid', lpPct(r.bid), '']" in board._JS and "<span>At bid</span>" in board.render_html(board.payload())


def test_the_page_offers_a_names_view_a_ticker_search_and_a_my_lists_filter(stored):
    """D1 A (contract list stays the default, names show sums only) and D2 A (display filters only)."""
    page = board.render_html(board.payload())
    assert '<button type="button" data-view="contracts" aria-pressed="true">Contracts</button>' in page
    assert '<button type="button" data-view="names" aria-pressed="false">Names</button>' in page
    assert 'id="lp-q"' in page and 'id="lp-list"' in page and "On any of my lists" in page
    assert "view: 'contracts'" in board._JS, "the contract list is the default"
    for word in ("score", "rank", "Accumulat"):
        assert word not in board._JS[board._JS.index("function lpNames"):board._JS.index("function lpNameCard")]


def test_the_spine_says_what_is_a_fund_and_a_leveraged_one_is_marked_for_the_switch(stored, monkeypatch):
    from revenuechaser.rcdata import read
    plain = board.payload()["rows"]
    assert all("lev" not in r for r in plain), "no spine row: UW's group stands and nothing is marked"
    some = next(r["t"] for r in plain if r["prod"] == "stocks")
    monkeypatch.setattr(read, "etf_class", lambda etfs: [{"ticker": some, "hidden_by_default": True}])
    rows = [r for r in board.payload()["rows"] if r["t"] == some]
    assert rows and all(r["prod"] == "etfs" and r["lev"] is True for r in rows)
    page = board.render_html(board.payload())
    assert 'id="lp-lev"' in page and "Leveraged funds hidden" in page and "!r.lev" in page


def test_the_prints_view_lists_the_sessions_large_far_prints(stored, monkeypatch):
    """#746 Prints (avo 4 Dec 2026, "Onay"): ``option_far_print`` of the session, $100k and up, largest first; the
    page starts at $250k and the side is UW's tag, an estimate."""
    from revenuechaser.rcdata import read
    asked = {}

    def far_prints(session_date=None, *, start=None, end=None, tickers=None, min_premium=None):
        asked.update(session=session_date, floor=min_premium)
        return [{"ticker": "SPX", "option_type": "put", "strike": 7150.0, "expiry": date(2027, 12, 17),
                 "premium": 53_765_775.0, "size": 1575, "side": "ask", "implied_volatility": 0.205,
                 "executed_at": "2026-12-03T20:36:14Z"},
                {"ticker": "AXON", "option_type": "put", "strike": 300.0, "expiry": date(2027, 6, 17),
                 "premium": 20_700_000.0, "size": 5750, "side": "bid", "implied_volatility": 0.68,
                 "executed_at": "2026-12-03T20:39:24Z"}]
    monkeypatch.setattr(read, "far_prints", far_prints)
    data = board.payload()
    assert asked["floor"] == board.PRINT_FLOOR and asked["session"] == date.fromisoformat(data["session"])
    spx, axon = data["prints"]
    assert spx["prod"] == "index" and axon["prod"] == "stocks" and axon["at"] == "bid" and axon["time"] == "15:39"
    assert axon["con"] == "Put 300 · 17 Jun 2027" and data["print_default"] == board.PRINT_DEFAULT
    page = board.render_html(data)
    assert '<button type="button" data-view="prints" aria-pressed="false">Prints</button>' in page
    assert 'id="lp-min"' in page and '<option value="250000" selected>Prints: $250k and up</option>' in page
    assert "Source: Unusual Whales" in board._JS and "an estimate" in page


def test_only_ibkr_sessions_count_toward_the_twenty(monkeypatch):
    """#746 step 6 (avo 5 Dec 2026 15:02, "Tamam, hepsi ibkr den olsun"): the count restarts on IBKR; a UW session
    with matched rows stays on the board but is not one of the 20."""
    from datetime import date as d
    sessions = [dict(session_date=d(2026, 12, 8), contracts=3, tickers=2, matched=3, pending=0, stale=0, missing=0,
                     ibkr_matched=3),
                dict(session_date=d(2026, 12, 7), contracts=3, tickers=2, matched=1, pending=0, stale=2, missing=0,
                     ibkr_matched=1),
                dict(session_date=d(2026, 11, 30), contracts=3, tickers=2, matched=3, pending=0, stale=0, missing=0,
                     ibkr_matched=0)]
    monkeypatch.setattr(board.read, "far_contract_sessions", lambda: sessions)
    monkeypatch.setattr(board.read, "far_contracts", lambda *_a, **_k: [])
    data = board.payload()
    assert (data["stored"], data["collecting"], len(data["sessions"])) == (2, True, 3)
    assert "2 / 20" in board.render_html(data)


# ── #1779: the board names each session's source ──────────────────────────────────────────────────────────────

def _two_sources(monkeypatch):
    """An IBKR session (7 Dec 2026, no premium) and a UW one before it; rows have volume only, as IBKR's do."""
    from datetime import date as d
    sessions = [dict(session_date=d(2026, 12, 7), source="ibkr", contracts=2, tickers=2, matched=0, pending=2,
                     stale=0, missing=0, ibkr_matched=0),
                dict(session_date=d(2026, 11, 30), source="uw", contracts=2, tickers=2, matched=2, pending=0,
                     stale=0, missing=0, ibkr_matched=0)]
    rows = [dict(ticker="AAA", option_symbol="AAA280121C00010000", option_type="call", expiry=d(2028, 1, 21),
                 strike=10.0, volume=50, open_interest=5, oi_status="pending", premium=None),
            dict(ticker="ZZZ", option_symbol="ZZZ280121P00010000", option_type="put", expiry=d(2028, 1, 21),
                 strike=10.0, volume=900, open_interest=5, oi_status="pending", premium=None)]
    monkeypatch.setattr(board.read, "far_contract_sessions", lambda: sessions)
    monkeypatch.setattr(board.read, "far_contracts", lambda *_a, **_k: rows)
    monkeypatch.setattr(board.read, "far_prints", lambda *_a, **_k: [])
    monkeypatch.setattr(board.read, "etf_class", lambda *_a, **_k: [])
    monkeypatch.setattr(board.read, "etf_tickers", lambda *_a, **_k: set())


def test_an_ibkr_session_says_ibkr_its_evening_read_and_lists_by_volume(monkeypatch):
    _two_sources(monkeypatch)
    data = board.payload(date(2026, 12, 7))
    assert data["source"] == "ibkr" and data["source_line"] == "Source: IBKR, read each evening"
    assert [r["t"] for r in data["rows"]] == ["ZZZ", "AAA"], "no premium from IBKR: the largest volume first"
    page = board.render_html(data)
    assert "every contract with volume" in page and "$50k+ premium" not in page.split("</header>")[0]
    assert "Mon 7 Dec 2026 · 2 contracts · IBKR</option>" in page and "Mon 30 Nov 2026 · 2 contracts · UW</option>" in page
    assert "Source: IBKR, read each evening" in _counts_of(page)
    assert '<option value="volume" selected>Sort: volume</option>' in page
    assert "From 7 Dec 2026, ThetaData" in page and "17:20 New York" in page, "the help names the evening read (#3075)"
    assert "IBKR" not in board.HELP_TEXT + board.EMPTY_HINT and "16:15" not in board.HELP_TEXT
    assert "'Read next evening'" in board._JS and "IBKR, from 16:15 New York" in board._JS
    assert "ThetaData, from 17:20 New York" in board._JS and "LP_DATA.source !== 'uw'" in board._JS


def test_a_contract_without_open_interest_that_day_is_not_counted_as_stale(monkeypatch):
    """#3063: its next session may not even have taken place, so "not read in time" is not true."""
    _two_sources(monkeypatch)
    sessions = board.read.far_contract_sessions()
    sessions[0].update(pending=0, stale=2, no_own=1)
    data = board.payload(date(2026, 12, 7))
    assert (data["counts"]["no_own"], data["counts"]["stale"]) == (1, 1)
    counts = _counts_of(board.render_html(data))
    assert "<b>1</b> without open interest that day" in counts and "<b>1</b> stale or missing" in counts


def test_a_name_without_a_premium_shows_a_dash_and_the_prints_say_what_is_stored():
    """#3075: every name showed "$0" on a ThetaData session. #3063: the store has only the end of a session's prints."""
    assert "prem: null" in board._JS and "g.prem += r.prem || 0" not in board._JS
    assert "No prints are stored for this session." in board._JS
    assert "from the end of the session" in board.HELP_TEXT


def test_a_uw_session_keeps_its_premium_floor_and_says_uw_ended(monkeypatch):
    _two_sources(monkeypatch)
    data = board.payload(date(2026, 11, 30))
    page = board.render_html(data)
    assert data["source"] == "uw" and "183+ days · $50k+ premium · every name" in page
    assert "Source: Unusual Whales (ended 6 Dec 2026)" in _counts_of(page)
    assert '<option value="volume">Sort: volume</option>' in page, "UW's sessions still start on premium"
    assert "Source: Unusual Whales (ended 6 Dec 2026)" in board._JS, "the Prints view's footer"


def test_the_help_no_longer_calls_every_session_unusual_whales(monkeypatch):
    _two_sources(monkeypatch)
    page = board.render_html(board.payload())
    assert "every name, from Unusual Whales. Open interest is read the next trading morning" not in page


# ── #1998: the spine's whole ``etf`` table says what is a fund (IBKR rows carry no issue_type) ──────────────────

def _far_row(ticker, symbol, volume, right="call"):
    from datetime import date as d
    return dict(ticker=ticker, option_symbol=symbol, option_type=right, expiry=d(2028, 1, 21), strike=10.0,
                volume=volume, open_interest=5, oi_status="pending", premium=None, issue_type=None)


def test_an_ibkr_session_lists_a_spine_fund_under_etfs_and_an_index_root_under_index(monkeypatch):
    """IBKR stores no issue_type: a ticker of the spine's ``etf`` table is an ETF, in ``my_universe`` or not; an
    index root stays Index even if the spine lists it; only ``etf_class`` marks a leveraged fund."""
    _two_sources(monkeypatch)
    rows = [_far_row("AAA", "AAA280121C00010000", 50), _far_row("SPY", "SPY280121C00010000", 900),
            _far_row("TQQQ", "TQQQ280121C00010000", 400), _far_row("SPX", "SPXW280121P00010000", 100, "put"),
            _far_row("NDX", "NDX280121C00010000", 70)]
    asked = {}

    def etf_tickers(tickers):
        asked["tickers"] = set(tickers)
        return {"SPY", "TQQQ", "SPX"} & set(tickers)
    monkeypatch.setattr(board.read, "far_contracts", lambda *_a, **_k: rows)
    monkeypatch.setattr(board.read, "etf_tickers", etf_tickers)
    monkeypatch.setattr(board.read, "etf_class", lambda *_a, **_k: [{"ticker": "TQQQ", "hidden_by_default": True}])
    data = board.payload(date(2026, 12, 7))
    by = {r["t"]: r for r in data["rows"]}
    assert asked["tickers"] == {"AAA", "SPY", "TQQQ", "SPX", "NDX"}, "one read, for every name of the session"
    assert {t: r["prod"] for t, r in by.items()} == {"AAA": "stocks", "SPY": "etfs", "TQQQ": "etfs", "SPX": "index",
                                                     "NDX": "index"}
    assert by["TQQQ"]["lev"] is True, "etf_class marks the leveraged fund"
    assert all("lev" not in by[t] for t in ("AAA", "SPY", "SPX", "NDX")), "no etf_class row: nothing is marked"


def test_a_uw_row_the_spine_lists_as_a_fund_is_an_etf_whatever_uw_says(stored, monkeypatch):
    """UW sent NVDA as Common Stock; the spine's ``etf`` table wins, and the other groups stand."""
    monkeypatch.setattr(board.read, "etf_tickers", lambda tickers: {"NVDA"} & set(tickers))
    rows = {r["sym"]: r for r in board.payload()["rows"]}
    for key in ("near", "far"):
        assert rows[stored[key]["option_symbol"]]["prod"] == "etfs"
        assert "lev" not in rows[stored[key]["option_symbol"]]
    assert rows[stored["etf"]["option_symbol"]]["prod"] == "etfs", "UW's own ETF stays one"
    assert rows[stored["idx"]["option_symbol"]]["prod"] == "index"
    assert rows[stored["put"]["option_symbol"]]["prod"] == "stocks"


def test_a_print_of_a_spine_fund_is_listed_under_etfs(monkeypatch):
    """A print carries no issue_type either (``print_of``): the same spine read groups it."""
    _two_sources(monkeypatch)
    one = dict(option_type="call", strike=600.0, expiry=date(2028, 1, 21), size=10, side="ask",
               implied_volatility=0.2, executed_at="2026-11-30T20:36:14Z")
    monkeypatch.setattr(board.read, "far_prints", lambda *_a, **_k: [
        dict(one, ticker="QQQ", premium=900_000.0), dict(one, ticker="AXON", premium=500_000.0),
        dict(one, ticker="SPX", premium=300_000.0)])
    monkeypatch.setattr(board.read, "etf_tickers", lambda tickers: {"QQQ", "SPX"} & set(tickers))
    data = board.payload(date(2026, 11, 30))
    assert {p["t"]: p["prod"] for p in data["prints"]} == {"QQQ": "etfs", "AXON": "stocks", "SPX": "index"}


def test_an_ibkr_session_offers_no_premium_sort_and_no_side_columns(monkeypatch):
    """#2268 UXV1B-F8: a session with no premium and no side split shows neither the sort nor the dash columns."""
    _two_sources(monkeypatch)
    page = board.render_html(board.payload(date(2026, 12, 7)))
    assert 'value="premium"' not in page.split('id="lp-sort"')[1].split("</select>")[0]
    assert "<span>At ask</span>" not in page and '<span class="x two"><span>Volume</span>' in page
    assert "if(LP_IBKR) stats = stats.slice(0, 2);" in board._JS
    uw = board.render_html(board.payload(date(2026, 11, 30)))
    assert '<option value="premium">Sort: premium</option>' in uw and "<span>At ask</span>" in uw
