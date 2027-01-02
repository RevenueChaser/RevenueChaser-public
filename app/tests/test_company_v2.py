"""What v2's ticker page reads (``/api/company/v2``, #1238 step 10): each board's own stored entry of one company, and
nothing of another; a board that cannot say anything says which of the three reasons it is."""
from __future__ import annotations

import gzip
import json
from datetime import date

import pytest

from revenuechaser.app import company, dashboard, runners
from revenuechaser.app.tests import company_rows as rows
from revenuechaser.app.tests.company_rows import TICKER
from revenuechaser.core import rawstore, spine_reads, v2_envelope, v2_parts
from revenuechaser.core.vol_metrics import clean_ohlc, yang_zhang
from revenuechaser.module_asymmetric_growth import report as ag_report
from revenuechaser.module_earnings_radar import pipeline
from revenuechaser.module_leaps import board as leaps_board
from revenuechaser.module_relatedness import themes
from revenuechaser.module_watchlists import board as watchlists_board
from revenuechaser.module_watchlists import indicators
from revenuechaser.rcdata import ops, read


@pytest.fixture
def served(tmp_path, monkeypatch):
    rows.install(tmp_path / "boards", monkeypatch)
    monkeypatch.setattr(themes, "themes_for_ticker", lambda t: ["AI chips"] if t == TICKER else [])
    for memo in (dashboard._COMPANY_MEMO, dashboard._EARNINGS_MEMO):
        memo.clear()
    yield tmp_path / "boards"
    for memo in (dashboard._COMPANY_MEMO, dashboard._EARNINGS_MEMO):
        memo.clear()


@pytest.fixture
def cuts(monkeypatch):
    """How often the whole answer was made."""
    made, real = [], company.answer
    monkeypatch.setattr(company, "answer", lambda t, e: made.append(t) or real(t, e))
    return made


def _get(query: str = f"?ticker={TICKER}", status: int = 200, **headers) -> dict:
    r = dashboard.app.test_client().get("/api/company/v2" + query, headers=headers)
    assert r.status_code == status
    return r.get_json()


def _cards(body: dict) -> dict[str, dict]:
    return {c["board"]: c for c in body["cards"]}


def _slice(board: str, query: str = f"?ticker={TICKER}") -> dict:
    card = _cards(_get(query))[board]
    assert card["state"] == "data", card["words"]
    return card["slice"]


def _known(ticker: str) -> None:
    """One more company on the spine."""
    rows.universe_store.put([{"ticker": ticker, "name": ticker, "sector": "Technology", "industry": "Chips"}])


def _unpacked(view: dict) -> list[dict]:
    """The cards of an ``ag`` view, read back by the board's own reader."""
    packed_rows = [None if str(i) in view["odd"] else list(row) for i, row in enumerate(zip(*view["columns"]))]
    return ag_report.unpack_cards({**view, "rows": packed_rows})


# ── each card is the board's own entry ───────────────────────────────────────────────────────────────────────────

def test_every_board_has_a_card_in_the_menus_order_under_its_menu_name(served):
    body = _get()
    assert {c["state"] for c in body["cards"]} == {"data"}, [(c["board"], c["words"]) for c in body["cards"]]
    menu = [(t["key"], t["label"]) for t in dashboard.TABS if t["type"] == "tab"]
    ours = [(c["board"], c["name"]) for c in body["cards"]]
    assert ours == [tab for tab in menu if tab in ours] and len(ours) == 9


def test_the_screeners_rows_are_the_boards_rows_untouched_with_the_boards_own_columns(served):
    runs = rows.boards()
    swing, fund = _slice("module_swing_potential"), _slice("module_fundamentals")
    assert swing["row"] == next(r for r in runs["module_swing_potential"]["data"]["rows"] if r["ticker"] == TICKER)
    assert swing["head"]["gate_spec"] == runs["module_swing_potential"]["parts"]["swing-head"]["gate_spec"]
    assert [c["key"] for c in swing["columns"]] == list(company.COLUMNS["setups"]) and swing["list"] == "rows"
    assert fund["row"] == runs["module_fundamentals"]["data"]["rows"][3] and fund["list"] == "rows"
    layout = runs["module_fundamentals"]["layout"]["panels"][0]["body"]["columns"]
    assert fund["columns"] == [c for c in layout if c["key"] in company.COLUMNS["rows"]]


def test_a_company_on_the_turnaround_list_only_is_found_there(served):
    _known("INTC")
    fund = _slice("module_fundamentals", "?ticker=INTC")
    assert fund["list"] == "turnaround" and fund["row"]["ticker"] == "INTC"
    assert [c["key"] for c in fund["columns"]] == list(company.COLUMNS["turnaround"])


@pytest.mark.parametrize("ticker", [TICKER, "CNTS", "WNGT"])       # WNGT's card stands whole in ``odd``
def test_an_asymmetric_growth_card_reads_back_as_the_boards(served, ticker):
    view = rows.boards()["module_asymmetric_growth"]["data"]
    whole = next(c for c in _unpacked(view) if c["ticker"] == ticker)
    _known(ticker)
    cut = _slice("module_asymmetric_growth", f"?ticker={ticker}")
    assert _unpacked(cut) == [whole]
    assert all(len(words) == 1 for words in cut["vocab"].values()) and len(cut["signal_shapes"]) <= 1
    assert cut["head"]["signal_names"]["growth"] == "Accelerated Growth"
    assert cut["hiring"].get(ticker) == view["hiring"].get(ticker)


def test_co_movement_says_the_groups_the_member_counts_and_the_co_movers(served):
    data = rows.boards()["module_comovement"]["data"]
    cut = _slice("module_comovement")
    assert cut["groups"] == {g: data["groups"][g] for g, at, _ in data["members"] if at == 0}
    assert cut["core"] == {g: core for g, at, core in data["members"] if at == 0}
    for group, fields in cut["groups"].items():
        assert fields["cluster_n"] == sum(g == group for g, _, _ in data["members"])
    assert cut["co"] == [["FBKM", 0.612], ["LTWR", 0.445], ["CNTS", 0.35]] and cut["co_run"] is True
    assert cut["name"]["name"] == "Northwind Semiconductor" and cut["name"]["sector"] == data["vocab"][0]
    assert cut["name"]["index"] == [data["vocab"][i] for i in data["names"][0][-1]]
    assert cut["head"]["cut_words"] == ["Coarse", "Medium", "Fine"] and cut["head"]["cuts"] == ["5", "15", "40"]
    _known("ADVW")
    assert _slice("module_comovement", "?ticker=ADVW")["co"] is None


def test_the_sharded_boards_give_this_companys_entry_in_the_parts_shape(served):
    runs = rows.boards()
    part = next(iter(runs["module_sec_13f"]["parts"].values()))
    sec = _slice("module_sec_13f")
    assert len(part["rows"]) == 2 and sec["data"] == {k: {TICKER: part[k][TICKER]} for k in ("rows", "series")}
    assert sec["cols"] == runs["module_sec_13f"]["data"]["parts"]["detail"]["cols"]
    head = runs["module_sec_13f"]["data"]["head"]
    assert sec["head"] == {k: head[k] for k in ("stats", "quarters", "arriving_mark")}
    peers = next(iter(runs["module_relatedness"]["parts"].values()))["tickers"][TICKER]["peers"]
    assert _slice("module_relatedness") == {"data": {"tickers": {TICKER: {"peers": peers}}}}
    chain = _slice("module_value_chain")
    assert [link["dst"] for link in chain["data"]["tickers"][TICKER]["links"]] == ["FBKM", "CNTS", "ADVW"]
    assert (chain["company"]["ticker"], chain["company"]["form"], chain["company"]["filed"]) == (TICKER, "10-K", "2026-02-20")


def test_earnings_radar_and_leaps_are_the_answers_their_own_screens_read(served):
    page = dashboard.app.test_client().get("/api/earnings/v2").get_json()
    section, row = next((s, r) for s in page["sections"] for r in s["rows"] if r["ticker"] == TICKER)
    assert _slice("module_earnings_radar") == {"name": row, "section": section["title"], "columns": page["columns"]}
    cut, board = _slice("module_leaps"), rows.leaps([TICKER])
    assert len(board["rows"]) == 3 and cut["rows"] == [[r[k] for k in cut["keys"]] for r in board["rows"]]
    assert cut["keys"] == ["side", "prem", "vol", "chg", "st"] and cut["largest"] == board["rows"][0]["con"]
    assert (cut["session"], cut["source"], cut["prints"]) == ("2026-12-22", board["source"], len(board["prints"]))


def test_a_fund_with_a_thousand_far_dated_contracts_stays_a_small_answer(served, monkeypatch):
    """SPY's contracts were 276 kB as the board's own rows (measured 25 Dec 2026); the page's limit is 150 kB."""
    row = max(rows.leaps([TICKER])["rows"], key=lambda r: len(json.dumps(r)))
    monkeypatch.setattr(leaps_board, "payload", lambda session_date=None, tickers=None: {**rows.leaps(tickers), "rows": [row] * 1000})
    assert len(json.dumps(_slice("module_leaps", "?ticker=NWND&refresh=1"))) < 60_000


def test_every_card_says_its_day_and_its_run(served):
    cards = _cards(_get())
    assert {b: c["as_of"] for b, c in cards.items() if b in rows.LATEST} == {
        **dict.fromkeys(rows.LATEST, "2026-12-22"), "module_sec_13f": "2026-09-30"}
    assert {c["run_id"] for b, c in cards.items() if b in rows.LATEST} == {"run1"}


def test_a_name_on_swings_reclaim_list_only_is_said_to_be_there(served):
    from revenuechaser.module_swing_potential import v2_layout
    swing = rows.boards()["module_swing_potential"]
    swing["data"]["reclaims"] = [{**r, "sma50": 1.0} for r in swing["data"]["rows"] if r["ticker"] == TICKER]
    swing["data"]["rows"] = [r for r in swing["data"]["rows"] if r["ticker"] != TICKER]
    swing["layout"]["panels"].append(v2_layout.RECLAIM_PANEL)
    rows.write("module_swing_potential", swing["data"], swing["parts"], layout=swing["layout"], run_id="later")
    cut = _slice("module_swing_potential")
    assert cut["list"] == "reclaims" and cut["row"] == swing["data"]["reclaims"][0]
    assert [c["key"] for c in cut["columns"]] == list(company.COLUMNS["reclaims"])


def test_a_listed_company_without_a_drawn_link_keeps_its_filing(served):
    chain = rows.boards()["module_value_chain"]
    rows.write("module_value_chain", chain["data"], run_id="later")
    for path in v2_parts.existing(runners.VALUE_CHAIN_LATEST).values():
        path.unlink()
    cut = _slice("module_value_chain")
    assert cut["data"] == {"tickers": {}} and cut["company"]["filed"] == "2026-02-20"


# ── who it is, and its price ─────────────────────────────────────────────────────────────────────────────────────

def test_the_header_is_the_spines(served):
    body = _get()
    assert (body["known"], body["name"], body["etf"]) == (True, "Northwind Semiconductor", False)
    assert body["identity"] == {"state": "data", "words": None, "exchange": "Nasdaq", "sector": "Technology",
                                "industry": "Semiconductors", "index": ["S&P 500", "Nasdaq Composite"], "themes": ["AI chips"]}


def test_one_company_is_answered_without_reading_every_listed_name(served, monkeypatch):
    monkeypatch.setattr(spine_reads, "universe", lambda *a: pytest.fail("every listed name was read"))
    assert _get()["identity"]["index"] == ["S&P 500", "Nasdaq Composite"]


def test_a_fund_the_company_list_lacks_is_known_by_the_fund_table(served, monkeypatch):
    monkeypatch.setattr(read, "etf_names", lambda tickers: [{"ticker": "FNDX", "name": "Invented Index Fund"}] if tickers == ["FNDX"] else [])
    rows.universe_store.membership("dow", ["FNDX"])
    body = _get("?ticker=FNDX")
    assert (body["known"], body["name"], body["etf"]) == (True, "Invented Index Fund", True)
    assert body["identity"]["sector"] is None and body["identity"]["exchange"] is None
    assert body["identity"]["index"] == ["Dow Jones"]            # its own membership rows, with no row in the company list


def test_a_fund_s_cap_is_its_own(served, monkeypatch):
    """A fund or a preferred share has no company cap of its own to show: the boards print its class's (#3008)."""
    monkeypatch.setattr(company.read, "identity", lambda tickers: [{"ticker": t, "security_type": "etp"} for t in tickers])
    days = [r["session_date"] for r in rows.caps([rows.SECURITY], start=rows.date(2026, 12, 8))]
    assert company._cap(TICKER, rows.SECURITY, [rows.date(2026, 12, 21), rows.date(2026, 12, 22)]) == {
        "market_cap": 4.1e11, "session_date": days[1]}
    # QQQ and TLT are no company list rows: only the fund table knows them, and their cap was gone (live read, 27 Dec 2026)
    monkeypatch.setattr(company.read, "identity", lambda tickers: [])
    monkeypatch.setattr(company.read, "etf_names", lambda tickers: [{"ticker": t, "name": "Invented Index Fund"} for t in tickers])
    assert company._cap(TICKER, rows.SECURITY, [rows.date(2026, 12, 21), rows.date(2026, 12, 22)])["market_cap"] == 4.1e11


def test_a_security_without_a_company_cap_keeps_its_own(served, monkeypatch):
    """The build sums the common classes only, so a security of an unknown type has a cap of its own and none of the
    company's: the page showed it before #3008 and still does."""
    real = company.read.market_cap
    monkeypatch.setattr(company.read, "market_cap", lambda ids, **k: [{**r, "issuer_market_cap": None} for r in real(ids, **k)])
    assert company._cap(TICKER, rows.SECURITY, [rows.date(2026, 12, 21), rows.date(2026, 12, 22)])["market_cap"] == 4.1e11


def test_the_returns_are_watch_lists_and_the_rest_is_worked_out_from_the_same_closes(served, monkeypatch):
    price = _get()["price"]
    assert (price["last"], price["prev"], price["session"]) == (399.0, 398.0, "2026-12-22")
    # the company's over all its classes, as on the boards (#3008); of its newest session that has one, and never of a
    # newer carried-forward row
    assert (price["market_cap"], price["cap_session"]) == (5e11, "2026-12-21")
    found = watchlists_board._history([TICKER])[TICKER]
    performance = watchlists_board._performance(found["bars"], sum(d.year == 2026 for d in found["sessions"]))
    monkeypatch.setattr(company.calendar, "today_ny", lambda: found["sessions"][-1])
    price = _get("?ticker=NWND&refresh=1")["price"]
    assert {k: price["returns"][k] for k in performance} == performance
    assert price["returns"]["p6M"] == pytest.approx((399 / 273 - 1) * 100)
    assert price["returns"]["p3Y"] is None and price["returns"]["p5Y"] is None         # 300 sessions are stored
    assert price["range52"] == {"low": 148.0, "high": 399.0, "sessions": 252}
    assert len(price["closes"]["days"]) == len(price["closes"]["values"]) == 300 and price["closes"]["values"][-1] == 399.0
    assert indicators.WINDOWS["1Y"] == company.RANGE_SESSIONS


def test_the_analyst_counts_are_the_newest_month_with_its_name_and_no_trend(served, monkeypatch):
    assert _get()["analysts"] == {
        "state": "data", "words": None, "month": "2026-12-01", "as_of": "2026-12-09", "source": "Finnhub, analyst rating counts",
        "counts": {"strong_buy": 11, "buy": 23, "hold": 6, "sell": 1, "strong_sell": 0}}
    assert _get("?ticker=LONE")["analysts"] == {"state": "absent", "words": "No analyst rating counts stored."}
    assert _get("?ticker=ZZZZ")["analysts"] is None

    def broken(ticker):
        raise RuntimeError("gone")
    monkeypatch.setattr(read, "recommendation", broken)
    body = _get("?refresh=1&ticker=" + TICKER)
    assert body["analysts"]["state"] == "unread" and "gone" in body["analysts"]["words"]
    assert {c["state"] for c in body["cards"]} == {"data"}


def test_the_insider_trades_are_the_last_12_months_and_say_when_the_filings_were_read(served, monkeypatch):
    monkeypatch.setattr(company.calendar, "today_ny", lambda: date(2026, 12, 23))
    got = _get()["insiders"]
    assert (got["state"], got["words"], got["as_of"], got["source"]) == ("data", None, "2026-12-23", "SEC Form 4")
    assert [r["day"] for r in got["rows"]] == sorted((r["day"] for r in got["rows"]), reverse=True)
    assert got["rows"][0]["day"] == "2026-12-18" and got["rows"][-1]["day"] == "2026-01-09"       # the trade of Nov 2025 is out
    assert _get("?ticker=LONE")["insiders"] == {"state": "absent", "words": "No insider trade stored for the last 12 months."}
    assert _get("?ticker=ZZZZ")["insiders"] is None

    def broken(*a, **k):
        raise RuntimeError("gone")
    monkeypatch.setattr(ops, "latest_good_check", broken)                    # the rows stand without the day they were read
    body = _get("?refresh=1&ticker=" + TICKER)
    assert body["insiders"]["rows"] == got["rows"] and body["insiders"]["as_of"] is None
    monkeypatch.setattr(read, "company_insider_transactions", broken)
    body = _get("?refresh=1&ticker=" + TICKER)
    assert body["insiders"]["state"] == "unread" and "gone" in body["insiders"]["words"]
    assert {c["state"] for c in body["cards"]} == {"data"}


def test_the_short_interest_has_a_day_per_figure_and_drops_one_that_is_too_old(served, monkeypatch):
    monkeypatch.setattr(company.calendar, "today_ny", lambda: date(2026, 12, 23))
    got = _get()["short"]
    assert (got["state"], got["words"], got["as_of"]) == ("data", None, "2026-12-15")
    figures = got["figures"]
    assert figures["percent"]["of"] == "float" and figures["percent"]["value"] == pytest.approx(100 * 12.84 / 306)
    assert {k: (f["value"], f["as_of"]) for k, f in figures.items() if k != "percent"} == {
        "shares": (12840000, "2026-12-15"), "change": (6.1, "2026-12-15"), "days_to_cover": (2.9, "2026-12-15"),
        "borrow_fee": (0.25, "2026-12-22"), "available": (10_000_000, "2026-12-22"),
        "fails": (48310, "2026-11-27")}                                       # the day stands twice in the file: not summed
    assert figures["available"]["capped"] is True
    assert _get("?ticker=LONE")["short"] == {"state": "absent", "words": "No short interest stored."}
    assert _get("?ticker=ZZZZ")["short"] is None

    # a split between two settlements: FINRA's change is of two share bases. IBKR's snapshot two sessions back is too old.
    settled = rows.short_interest([TICKER])[-1]
    monkeypatch.setattr(read, "finra_short_interest", lambda tickers, start=None, end=None: [{**settled, "split_flag": "S"}])
    monkeypatch.setattr(company.calendar, "today_ny", lambda: date(2026, 12, 28))
    figures = _get("?refresh=1&ticker=" + TICKER)["short"]["figures"]
    assert {k for k, f in figures.items() if f["value"] is None} == {"change", "borrow_fee", "available"}
    assert figures["change"]["as_of"] is None and figures["shares"]["value"] == 12840000


def test_a_short_interest_store_that_cannot_be_read_costs_its_own_card_and_the_answer_is_not_kept(served, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("gone")
    monkeypatch.setattr(read, "finra_short_interest", broken)
    body = _get()
    assert body["short"]["state"] == "unread" and "gone" in body["short"]["words"]
    assert {c["state"] for c in body["cards"]} == {"data"} and not dashboard._COMPANY_MEMO


# ── the two parts that look back (#3542, #3547) ──────────────────────────────────────────────────────────────────

@pytest.fixture
def at_christmas(served, monkeypatch):
    for clock in (company.calendar, pipeline):
        monkeypatch.setattr(clock, "today_ny", lambda: date(2026, 12, 23))


def _look(part: str, ticker: str = TICKER) -> dict:
    return _get(f"?refresh=1&ticker={ticker}")[part]


def test_the_price_targets_are_each_firms_newest_and_none_from_before_the_split(at_christmas):
    got = _look("targets")
    assert (got["state"], got["as_of"], got["split"]) == ("data", "2026-12-16", "2026-03-09")
    newest = {"Alder Research": 480.0, "Dunlin Capital": 340.0, "Cedar Bank": 460.0, "Birch Securities": 400.0, "Elm Street Research": 410.0}
    assert (got["firms"], got["average"], got["high"], got["low"]) == (5, pytest.approx(sum(newest.values()) / 5), 480.0, 340.0)
    assert [r["day"] for r in got["rows"]] == sorted((r["day"] for r in got["rows"]), reverse=True) and len(got["rows"]) == 13
    old = [(r["firm"], r["target"]) for r in got["rows"] if r["old"]]
    assert old == [("Quill & Partners", 1400.0), ("Alder Research", 1600.0)]             # in the list, in no figure
    assert {r["firm"]: r["move"] for r in got["rows"] if r["move"]} == {
        "Fenland Advisers": "down", "Elm Street Research": "new", "Cedar Bank": "up", "Quill & Partners": "down"}
    assert next(r["day"] for r in got["rows"] if r["target"] == 480.0) == "2026-11-19"   # 20 Nov 01:05 UTC, still the 19th in New York


def test_a_firm_without_a_target_and_a_split_our_prices_never_saw_change_nothing(at_christmas, monkeypatch):
    graded = [{**r, "target": None} for r in rows.analyst_actions([TICKER]) if r["firm"] != "Birch Securities"]
    monkeypatch.setattr(read, "analyst_actions", lambda tickers, start=None: [*graded, {**graded[-1], "firm": "Zero & Co", "target": 0.0}])
    got = _look("targets")
    assert (got["firms"], got["average"], got["high"], got["low"]) == (0, None, None, None)
    assert got["split"] == "2026-03-09"                                                 # not the unapplied one of 1 June
    assert _look("targets", "LONE") == {"state": "absent", "words": "No analyst action stored for the last 12 months."}
    assert _look("targets", "ZZZZ") is None


def test_the_returns_by_month_are_the_closes_own_and_the_running_month_is_in_no_average(at_christmas):
    got = _look("months")
    closes = rows.long_bars([TICKER]).assign(m=lambda f: f["session_date"].dt.to_period("M")).groupby("m")["close"].last()
    change = 100 * (closes / closes.shift(1) - 1)
    years = {y["year"]: y for y in got["years"]}
    assert list(years) == list(range(2026, 2018, -1)) and (got["running"], got["as_of"]) == (12, "2026-12-22")
    for period, value in change.dropna().items():
        assert years[period.year]["months"][period.month - 1] == pytest.approx(value, abs=0.006)
    assert years[2019]["months"][:11] == [None] * 11 and years[2019]["total"] is None    # November is the first stored month
    assert years[2024]["total"] == pytest.approx(100 * (closes["2024-12"] / closes["2023-12"] - 1), abs=0.006)
    decembers = [years[y]["months"][11] for y in range(2019, 2026)]
    assert got["by_month"][11] == {"n": 7, "up": sum(v > 0 for v in decembers), "median": sorted(decembers)[3],
                                   "average": pytest.approx(sum(decembers) / 7, abs=0.006)}


def test_a_month_that_has_ended_counts_and_one_after_a_gap_has_no_return(at_christmas, monkeypatch):
    frame = rows.long_bars([TICKER])
    days = frame["session_date"]
    monkeypatch.setattr(read, "ticker_bars", lambda *a, **k: frame[days <= "2026-10-30"][~days.dt.strftime("%Y-%m").isin(["2024-05"])])
    got = _look("months")
    assert got["running"] is None and got["by_month"][9]["n"] == 7                       # 30 October 2026 is its last session
    year = next(y for y in got["years"] if y["year"] == 2024)
    assert year["months"][4] is None and year["months"][5] is None and year["months"][6] is not None


def test_a_company_listed_this_month_has_no_return_by_month(at_christmas, monkeypatch):
    monkeypatch.setattr(read, "ticker_bars", lambda *a, **k: rows.bars([TICKER])[-5:])
    assert _look("months")["state"] == "absent" and "too short a time" in _look("months")["words"]
    assert _look("months", "ZZZZ") is None


@pytest.mark.parametrize("part, reader", [("targets", "analyst_actions"), ("months", "ticker_bars")])
def test_a_look_back_that_cannot_be_read_costs_its_own_card_and_the_answer_is_not_kept(at_christmas, monkeypatch, part, reader):
    def broken(*a, **k):
        raise RuntimeError("gone")
    monkeypatch.setattr(read, reader, broken)
    body = _get()
    assert body[part]["state"] == "unread" and "gone" in body[part]["words"] and body["short"]["state"] == "data"
    assert not dashboard._COMPANY_MEMO


# ── the option figures (#3255) ───────────────────────────────────────────────────────────────────────────────────

def _options(ticker: str = TICKER) -> dict:
    return _get(f"?refresh=1&ticker={ticker}")["options"]


def _values(figures: dict) -> dict:
    return {k: f["value"] for k, f in figures.items()}


def test_the_option_figures_are_the_other_boards_own_each_with_its_session(at_christmas):
    got = _options()
    assert (got["state"], got["words"], got["as_of"]) == ("data", None, "2026-12-22")
    figures = got["figures"]
    assert {f["as_of"] for f in figures.values()} == {"2026-12-22"}
    radar = pipeline.iv_from_store([TICKER])[TICKER]
    assert figures["iv30"]["value"] == pytest.approx(42.0) == 100 * radar["iv30"] and figures["iv_rank"]["value"] == radar["iv_rank"]
    bars = rows.bars([TICKER]).assign(date=lambda f: f["session_date"].astype(str)).to_dict("records")
    assert figures["iv_rv"]["value"] == pytest.approx(42.0 - 100 * yang_zhang(clean_ohlc(bars)))
    # the next expiry after the session, never the one that closed with it
    assert figures["move"]["expiry"] == "2026-12-24" and figures["move"]["value"] == pytest.approx(85 * 15.5 / 399)
    assert figures["put_call"]["value"] == pytest.approx(52000 / 60000)
    assert [figures[k]["value"] for k in ("put_wall", "gamma_flip", "call_wall")] == [380.0, 388.4, 420.0]
    assert _options("LONE") == {"state": "absent", "words": "No option figures stored."} and _options("ZZZZ") is None


def test_a_name_without_a_year_of_history_or_a_chain_has_its_volatility_and_nothing_made_up(at_christmas, monkeypatch):
    monkeypatch.setattr(read, "iv_history", lambda *a, **k: rows.iv([TICKER])[240:260])             # 20 sessions of one source
    monkeypatch.setattr(read, "expiry_liquidity", lambda tickers=None: [])
    monkeypatch.setattr(read, "option_daily", lambda *a, **k: [r for r in rows.option_daily([TICKER]) if r["source"] == "uw"])
    monkeypatch.setattr(read, "ticker_bars", lambda *a, **k: rows.bars([TICKER])[:-1])                  # the bars end a session earlier
    figures = _options()["figures"]
    assert figures["iv30"]["value"] == pytest.approx(42.0)
    assert {k for k, v in _values(figures).items() if v is None} == set(figures) - {"iv30"}
    assert {f["as_of"] for k, f in figures.items() if k != "iv30"} == {None}


def test_a_volatility_over_the_builders_bound_is_none_and_a_stale_chain_prices_no_move(at_christmas, monkeypatch):
    spoilt = [{**r, "volatility": 9.9} if r["session_date"] == date(2026, 12, 22) else r for r in rows.iv([TICKER])]
    monkeypatch.setattr(read, "iv_history", lambda *a, **k: spoilt)
    old = [{**r, "session_date": date(2026, 12, 17)} for r in rows.liquidity([TICKER])]
    monkeypatch.setattr(read, "expiry_liquidity", lambda tickers=None: old)
    figures = _options()["figures"]
    assert figures["iv30"]["value"] < 50 and figures["iv30"]["as_of"] == figures["iv_rv"]["as_of"] == "2026-12-21"
    assert figures["move"]["value"] is None and figures["put_call"]["value"] is None


def test_the_levels_are_the_newest_chains_and_say_when_part_of_it_has_no_gamma(at_christmas, monkeypatch):
    monkeypatch.setattr(read, "option_chain", rows.contracts(0.6))
    assert [_options()["figures"][k]["partial"] for k in ("put_wall", "gamma_flip", "call_wall")] == [True] * 3
    report = {"ticker": TICKER, "session_date": date(2026, 12, 18), "put_wall": 350.0, "gamma_flip": None, "call_wall": 410.0, "source": "thetadata"}
    monkeypatch.setattr(read, "earnings_options", lambda start=None, end=None, tickers=None: [{**report, "source": "uw"}, report])
    assert _options()["figures"]["call_wall"]["value"] == 420.0                       # the watch list's is the newer one
    monkeypatch.setattr(read, "option_daily", lambda *a, **k: [])
    figures = _options()["figures"]
    assert (figures["call_wall"]["value"], figures["call_wall"]["as_of"], figures["gamma_flip"]["value"]) == (410.0, "2026-12-18", None)


def test_an_option_store_that_cannot_be_read_costs_its_own_card_and_the_answer_is_not_kept(at_christmas, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("gone")
    monkeypatch.setattr(read, "expiry_liquidity", broken)
    body = _get()
    assert body["options"]["state"] == "unread" and "gone" in body["options"]["words"] and body["short"]["state"] == "data"
    assert not dashboard._COMPANY_MEMO


def test_a_known_company_on_no_board_is_absent_from_each_in_the_boards_words(served):
    body = _get("?ticker=LONE")
    assert body["known"] is True and body["price"]["state"] == "absent" and "LONE" in body["price"]["words"]
    assert {c["state"] for c in body["cards"]} == {"absent"} and all(c["slice"] is None for c in body["cards"])
    assert {c["board"]: c["words"] for c in body["cards"]} == {b[0]: b[4] for b in company.BOARDS}


def test_an_unknown_ticker_is_said_so_and_reads_no_board(served, monkeypatch):
    monkeypatch.setattr(company, "_card", lambda *a: pytest.fail("no board is read for an unknown ticker"))
    body = _get("?ticker=ZZZZ")
    assert (body["ok"], body["known"], body["cards"], body["price"]) == (True, False, [], None)


# ── what is missing says why (C3) ────────────────────────────────────────────────────────────────────────────────

def test_nothing_stored_at_all_is_not_an_unknown_company(tmp_path, monkeypatch):
    for name in (*rows.LATEST.values(), "EARNINGS_LATEST"):
        monkeypatch.setattr(runners, name, tmp_path / "none" / getattr(runners, name).name)
    dashboard._COMPANY_MEMO.clear()
    body = _get()
    assert body["known"] is None and body["words"] == "The ticker list is not built yet."
    assert {c["board"]: c["state"] for c in body["cards"]} == {b[0]: "no_file" for b in company.BOARDS}
    assert _cards(body)["module_leaps"]["words"] == leaps_board.EMPTY_MESSAGE
    assert not dashboard._COMPANY_MEMO


def test_a_board_being_written_or_of_another_version_is_unread_and_the_others_stand(served, cuts):
    runs = rows.boards()
    sec, ag, co = (runs[b] for b in ("module_sec_13f", "module_asymmetric_growth", "module_comovement"))
    rows.write("module_sec_13f", sec["data"], sec["parts"], part_run="run2")
    rows.write("module_asymmetric_growth", {**ag["data"], "schema": 2}, ag["parts"])
    rows.write("module_comovement", {**co["data"], "head": {**co["data"]["head"], "head_version": 9}})
    v2_envelope.envelope_path(runners.SWING_LATEST).write_bytes(b"cut short")
    cards = _cards(_get())
    unread = {b: c["words"] for b, c in cards.items() if c["state"] == "unread"}
    assert "two runs" in unread.pop("module_sec_13f") and "Could not be read" in unread.pop("module_swing_potential")
    assert set(unread) == {"module_asymmetric_growth", "module_comovement"} and all("another version" in w for w in unread.values())
    assert sum(c["state"] == "data" for c in cards.values()) == 5
    _get()
    assert len(cuts) == 2 and not dashboard._COMPANY_MEMO           # given once, not kept


def test_a_file_of_another_version_stays_so_until_the_next_run_and_the_answer_is_kept(served, cuts):
    ag = rows.boards()["module_asymmetric_growth"]
    rows.write("module_asymmetric_growth", {**ag["data"], "schema": 2}, ag["parts"])
    assert _get() == _get() and len(cuts) == 1
    rows.write("module_asymmetric_growth", ag["data"], ag["parts"], run_id="next")
    assert _cards(_get())["module_asymmetric_growth"]["state"] == "data" and len(cuts) == 2


def test_an_empty_shard_is_absent_and_a_dropped_board_has_no_file(served):
    from revenuechaser.core import reporting_common
    for path in v2_parts.existing(runners.RELATEDNESS_LATEST).values():
        path.unlink()
    reporting_common.drop_board_data(runners.VALUE_CHAIN_LATEST)
    cards = _cards(_get())
    assert (cards["module_relatedness"]["state"], cards["module_value_chain"]["state"]) == ("absent", "no_file")


def test_a_run_that_clustered_nothing_holds_no_company(served):
    rows.write("module_comovement", rows.sample("comovement/comovement")["runs"]["empty"])
    assert _cards(_get())["module_comovement"]["state"] == "absent"


def test_a_locked_store_costs_its_own_card_only_and_is_waited_for_briefly(served, monkeypatch):
    waits = []

    def locked(session_date=None, tickers=None):
        waits.append(rawstore._LOCAL.brief)
        raise rawstore.StoreLockedError("leaps.duckdb", 7, "python", "", "Could not set lock on file")
    monkeypatch.setattr(leaps_board, "payload", locked)
    cards = _cards(_get())
    assert cards["module_leaps"]["state"] == "unread" and "PID 7" in cards["module_leaps"]["words"] and waits == [True]
    assert sum(c["state"] == "data" for c in cards.values()) == 8


def test_a_price_or_a_theme_that_cannot_be_read_leaves_the_cards(served, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("gone")
    monkeypatch.setattr(read, "ticker_bars", broken)
    monkeypatch.setattr(themes, "themes_for_ticker", broken)
    body = _get()
    assert (body["known"], body["name"]) == (True, "Northwind Semiconductor")
    assert body["price"]["state"] == body["identity"]["state"] == "unread" and "gone" in body["price"]["words"]
    assert {c["state"] for c in body["cards"]} == {"data"}


# ── the route ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_answer_is_kept_until_a_file_changes_or_a_refresh_and_no_file_is_written(served, cuts):
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in served.rglob("*")}
    assert _get() == _get() and len(cuts) == 1
    assert _get(f"?ticker={TICKER.lower()}&refresh=1") == _get() and len(cuts) == 2
    assert {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in served.rglob("*")} == before
    swing = rows.boards()["module_swing_potential"]
    swing["data"]["rows"] = [r for r in swing["data"]["rows"] if r["ticker"] != TICKER]
    rows.write("module_swing_potential", swing["data"], swing["parts"], layout=swing["layout"], run_id="later")
    assert _cards(_get())["module_swing_potential"]["state"] == "absent" and len(cuts) == 3


def test_only_the_last_eight_companies_are_kept(served):
    for i in range(10):
        _known(f"T{i}")
    for i in range(10):
        _get(f"?ticker=T{i}")
    assert [k[0] for k in dashboard._COMPANY_MEMO] == [f"T{i}" for i in range(2, 10)]


def test_a_bad_ticker_and_another_site_get_nothing(served):
    assert _get("?ticker=../x", status=400)["ok"] is False and _get("", status=400)["ok"] is False
    assert _get(status=403, **{"Sec-Fetch-Site": "cross-site"})["ok"] is False


def test_the_answer_of_one_company_is_small(served):
    assert len(gzip.compress(json.dumps(_get()).encode())) < 30_000


def test_the_web_pages_sample_is_what_the_route_answers(tmp_path, monkeypatch):
    """``v2/web`` draws and tests its page on this file; when the answer changes shape, write it again from here."""
    assert rows.sample_text(rows.web_sample(tmp_path, monkeypatch)) == rows.SAMPLE.read_text(encoding="utf-8")
