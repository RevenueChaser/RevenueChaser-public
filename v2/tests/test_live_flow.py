"""#1684: the option flow of the opened ticker: which contracts, what a tick adds up to, and how it shares the lines."""
from __future__ import annotations

import json
import os
import uuid
from datetime import date

import pytest

from revenuechaser.core.providers.ibkr_tws import CONTRACTS_ENV, OptionContract
from revenuechaser.v2.live import flow, ingest
from revenuechaser.v2.live.fake import FakeSource

T0 = 1_800_000_000.0         # a whole minute
TODAY = date(2027, 1, 15)
EXPIRIES = ["20270114", "20270115", "20270122", "20270129", "20270205", "20270212"]


def chain(sym: str = "NVDA") -> list[OptionContract]:
    out = []
    for expiry in EXPIRIES:
        for strike in range(50, 151, 5):
            for right in "CP":
                out.append(OptionContract(len(out) + 1, sym, expiry, float(strike), right, sym))
    return out


# ── which contracts ──
def test_the_nearest_strikes_of_the_nearest_expiries_that_have_not_passed():
    got = flow.pick(chain(), 101.0, TODAY).values()
    assert len(got) == flow.MAX_FLOW
    assert sorted({c.expiry for c in got}) == EXPIRIES[1:5]              # today's still trades, yesterday's does not
    assert sorted({c.strike for c in got}) == [80.0, 85.0, 90.0, 95.0, 100.0, 105.0, 110.0, 115.0, 120.0, 125.0]
    assert {c.right for c in got} == {"C", "P"}


def test_a_strike_listed_in_two_classes_is_held_once():
    rows = [OptionContract(1, "SPX", "20270115", 100.0, "C", "SPXW"), OptionContract(2, "SPX", "20270115", 100.0, "C", "SPX")]
    assert list(flow.pick(rows, 100.0, TODAY)) == [1] and list(flow.pick(rows[::-1], 100.0, TODAY)) == [1]


def test_the_stored_list_gives_a_tickers_standard_contracts(tmp_path, monkeypatch):
    path = tmp_path / "contracts_all.csv"
    path.write_text("conId,symbol,expiry,right,strike,tradingClass,multiplier\n"
                    "1,BRK B,20270115,C,500,BRKB,100\n2,BRK B,20270115,C,500,BRKB,10\n3,NVDA,20270115,C,100,NVDA,100\n"
                    "4,BRK B,20270115,C,505,2BRKB,100\n5,BRK B,20270115,C,510,B1BRKB,100\n")
    monkeypatch.setenv(CONTRACTS_ENV, str(path))
    assert flow.listed("BRK.B") == [OptionContract(1, "BRK B", "20270115", 500.0, "C", "BRKB")]
    assert flow.listed("ZZZZ") == []


# ── what a tick adds up to ──
def test_trades_add_up_and_split_at_the_midpoint():
    c = flow._Contract()
    c.quote.update(bid=2.0, ask=2.2)
    ms = int(T0 * 1000)
    c.trade(2.2, 10, ms, 110, 2.0)
    c.trade(2.0, 5, ms + 1000, 115, 2.0)
    c.trade(2.1, 1, ms + 2000, 116, 2.0)                                  # at the midpoint: neither side
    got = c.row(T0 + 3)
    assert (got["vol"], got["prem"]) == (116, pytest.approx(23_200))
    assert (got["vol5"], got["prem5"]) == (16, pytest.approx(2_200 + 1_000 + 210))
    assert (got["above5"], got["below5"]) == (pytest.approx(2_200), pytest.approx(1_000))


def test_a_total_that_starts_again_is_counted():
    c = flow._Contract()
    c.trade(2.0, 10, int(T0 * 1000), 5_000, 2.0)                           # yesterday's total, sent before the open
    c.trade(2.0, 3, int(T0 * 1000), 3, 2.0)
    assert (c.row(T0)["vol"], c.row(T0)["vol5"]) == (3, 13)


def test_a_repeated_total_and_an_old_trade_add_nothing_to_the_window():
    c = flow._Contract()
    ms = int(T0 * 1000)
    c.trade(2.0, 10, ms, 110, None)
    c.trade(2.0, 10, ms, 110, None)
    got = c.row(T0)
    assert got["vol5"] == 10 and got["prem"] is None and got["seen"] == 2_000    # no VWAP: only what was seen
    assert c.row(T0 + 5 * 60)["vol5"] == 0 and c.row(T0 + 5 * 60)["vol"] == 110


def test_a_trade_without_a_price_only_moves_the_days_volume():
    c = flow._Contract()
    c.trade(None, 0.0, int(T0 * 1000), 50, 1.0)
    got = c.row(T0)
    assert (got["vol"], got["vol5"], got["last"]) == (50, 0, None)


# ── on the ingest ──
needs_redis = pytest.mark.skipif(not os.getenv("RC_REDIS_URL"), reason="needs a Redis at RC_REDIS_URL (CI runs one)")


class Lane:
    def __init__(self, client, prefix):
        self.r, self.p, self.src = client, prefix, FakeSource()
        self.syms, self.want, self.is_open, self.reads = ["NVDA"], "NVDA", True, 0
        self.ing = ingest.Ingest(self.src, client, lambda: list(self.syms), prefix=prefix, flow=flow.OptionFlow(
            lambda: self.want, lambda: self.is_open, lambda: TODAY, self.contracts))

    def contracts(self, sym):
        self.reads += 1
        return chain(sym) if sym == "NVDA" else []

    def open(self, spot=101.0):
        """Step until the flow's lines are held: the ticker's own price comes first."""
        self.ing.step(T0)
        self.src.push(("quote", "NVDA", {"last": spot}))
        self.ing.step(T0 + 1)
        self.ing.step(T0 + 2)

    def doc(self, sym="NVDA"):
        raw = self.r.get(f"{self.p}:flow:{sym}")
        return raw and json.loads(raw)

    def feed(self):
        return self.r.hgetall(f"{self.p}:feed")


@pytest.fixture
def lane():
    import redis
    client = redis.Redis.from_url(os.environ["RC_REDIS_URL"], decode_responses=True)
    prefix = f"rc:test:flow:{uuid.uuid4().hex[:12]}"
    yield Lane(client, prefix)
    for key in client.scan_iter(f"{prefix}:*"):
        client.delete(key)


@needs_redis
def test_the_contracts_take_lines_from_the_end_of_the_list_and_give_them_back(lane):
    lane.syms = ["NVDA"] + [f"S{i:03d}" for i in range(95)]
    lane.open()
    assert len(lane.src.options) == flow.MAX_FLOW
    assert lane.src.subscribed == set(lane.syms[:ingest.MAX_LINES - flow.MAX_FLOW])
    assert lane.feed()["lines_used"] == str(ingest.MAX_LINES)
    assert "options flow" in json.loads(lane.feed()["not_live"])["S050"]
    lane.want = None
    lane.ing.step(T0 + 3)
    assert lane.src.options == set() and len(lane.src.subscribed) == ingest.MAX_LINES
    assert "101" not in lane.feed()["last_error"]                          # freed first, then asked: never over IBKR's 100
    assert lane.doc() is None and lane.reads == 1


@needs_redis
def test_a_trade_reaches_the_document_and_it_is_written_once_a_second(lane):
    lane.open()
    con_id = min(lane.src.options)
    lane.src.push(("option", con_id, {"bid": 2.0, "ask": 2.2}),
                  ("option", con_id, {"trade": (2.2, 10, int((T0 + 3) * 1000), 110, 2.0)}))
    lane.ing.step(T0 + 3)
    doc = lane.doc()
    row = next(x for x in doc["contracts"] if x["id"] == con_id)
    assert (row["vol"], row["vol5"], row["above5"], row["exp"]) == (110, 10, pytest.approx(2_200), "20270115")
    assert doc["open"] and doc["spot"] == 101.0 and len(doc["contracts"]) == flow.MAX_FLOW and "error" not in doc
    lane.ing.step(T0 + 3.5)
    assert lane.doc()["ts"] == T0 + 3
    assert not lane.r.exists(f"{lane.p}:quote:{con_id}")                  # an option is never one of the quotes


@needs_redis
def test_a_refused_contract_is_not_asked_again_and_all_refused_says_why(lane):
    lane.open()
    first, *rest = sorted(lane.src.options)
    lane.src.push(("option_error", first, 10090, "part not subscribed"), ("option_error", first, 200, "no definition"))
    lane.ing.step(T0 + 3)
    lane.ing.step(T0 + 4)
    assert lane.src.options == set(rest) and lane.src.subscribed == {"NVDA"}
    assert first not in {x["id"] for x in lane.doc()["contracts"]} and "error" not in lane.doc()
    lane.src.push(*(("option_error", i, 354, "not subscribed") for i in rest))
    lane.ing.step(T0 + 5)
    lane.ing.step(T0 + 6)
    assert lane.src.options == set() and lane.doc()["contracts"] == [] and "no definition" in lane.doc()["error"]


@needs_redis
def test_the_document_counts_the_refused_and_the_delayed_contracts(lane):
    lane.open()
    assert (lane.doc()["refused"], lane.doc()["delayed"]) == (0, 0)
    a, b, c, *_ = sorted(lane.src.options)
    late = "Requested market data is not subscribed. Displaying delayed market data."
    lane.src.push(*(("option_error", i, 10167, late) for i in (a, b, c)), ("option_error", a, 200, "no definition"),
                  ("option_error", a, 10167, late))
    lane.ing.step(T0 + 3)
    assert (lane.doc()["refused"], lane.doc()["delayed"]) == (1, 2)
    assert len(lane.doc()["contracts"]) == flow.MAX_FLOW - 1 and {b, c} <= lane.src.options
    lane.src.push(("option", b, {"bid": None}))                            # no value: proves nothing
    lane.ing.step(T0 + 4)
    assert lane.doc()["delayed"] == 2
    lane.src.push(("option", b, {"bid": 2.0}))                             # a live tick after all
    lane.ing.step(T0 + 5)
    assert lane.doc()["delayed"] == 1


@needs_redis
def test_a_competing_session_pauses_the_feed_and_a_new_session_brings_the_contracts_back(lane):
    lane.open()
    held = set(lane.src.options)
    lane.src.push(("option_error", min(held), 10197, "No market data during competing live session"))
    lane.ing.step(T0 + 3)
    assert lane.feed()["state"] == "down" and lane.src.options == held
    lane.ing.step(T0 + 3.5)
    assert lane.doc()["ts"] == T0 + 2                                      # old figures are not stamped as new
    lane.src.options.clear()
    lane.src.push(("error", None, ingest.DATA_LOST, "Connectivity restored - data lost"))
    lane.ing.step(T0 + 4)
    assert lane.src.options == held
    lane.src.drop("gateway restart")
    for t in range(5, 12):
        lane.ing.step(T0 + t)
    assert lane.src.connects == 2 and lane.src.options == held


@needs_redis
@pytest.mark.parametrize("back", [("error", None, 2104, "Market data farm connection is OK:usopt"), "tick"])
def test_a_broken_option_farm_stops_the_flows_clock_and_not_the_prices(lane, back):
    lane.open()
    lane.src.push(("error", None, 2103, "Market data farm connection is broken:usopt"))
    for t in range(3, 10):
        lane.ing.step(T0 + t)
    assert lane.doc()["ts"] == T0 + 2 and lane.feed()["state"] == "up"      # frozen figures are not stamped as new
    lane.src.push(("option", min(lane.src.options), {"bid": 2.0}) if back == "tick" else back)
    lane.ing.step(T0 + 10)
    lane.ing.step(T0 + 11)
    assert lane.doc()["ts"] >= T0 + 10


@needs_redis
def test_figures_an_earlier_process_left_are_removed(lane):
    lane.r.set(f"{lane.p}:flow:AMD", json.dumps({"ts": T0 - 9_000, "open": True, "contracts": []}))
    lane.open()
    assert lane.doc("AMD") is None and lane.doc()["open"]


@needs_redis
def test_new_strikes_are_chosen_only_after_two_strikes_and_a_minute(lane):
    lane.open()
    held = set(lane.src.options)
    lane.src.push(("quote", "NVDA", {"last": 106.0}))                      # one strike away
    lane.ing.step(T0 + 100)
    lane.ing.step(T0 + 101)
    assert lane.src.options == held
    lane.src.push(("quote", "NVDA", {"last": 111.0}))                      # two
    lane.ing.step(T0 + 102)
    lane.ing.step(T0 + 103)
    moved = set(lane.src.options)
    assert moved != held and moved & held and len(moved) == flow.MAX_FLOW
    lane.src.push(("quote", "NVDA", {"last": 101.0}))                      # back at once: not before a minute
    lane.ing.step(T0 + 104)
    lane.ing.step(T0 + 105)
    assert lane.src.options == moved


# ── an index: no live price on the account ──
def index_lane(lane):
    """SPX opened: its own quote is refused, as on the account."""
    lane.syms, lane.want = ["SPX"], "SPX"
    lane.ing.flow.contracts = chain
    lane.ing.step(T0)
    lane.src.push(("error", "SPX", 354, "Requested market data is not subscribed"))
    lane.ing.step(T0 + 1)


@needs_redis
def test_an_index_gets_its_strikes_from_the_late_price(lane):
    index_lane(lane)
    assert lane.src.late == {"SPX"} and lane.src.options == set() and "no price for SPX" in lane.doc("SPX")["error"]
    lane.src.push(("late_error", "SPX", 10167, "Displaying delayed market data"), ("late", "SPX", {"close": 60.0}),
                  ("late", "SPX", {"last": 101.0}))
    for t in (2, 3, 4):
        lane.ing.step(T0 + t)
    assert len(lane.src.options) == flow.MAX_FLOW and lane.src.late == {"SPX"}
    assert lane.doc("SPX")["spot"] == 101.0 and "error" not in lane.doc("SPX")
    assert lane.feed()["lines_used"] == str(flow.MAX_FLOW + 1)
    assert not lane.r.exists(f"{lane.p}:quote:SPX") and "SPX" in json.loads(lane.feed()["not_live"])     # never shown as live
    lane.src.drop("gateway restart")
    for t in range(5, 12):
        lane.ing.step(T0 + t)
    assert lane.src.late == {"SPX"} and len(lane.src.options) == flow.MAX_FLOW
    lane.want = None
    lane.ing.step(T0 + 20)
    assert lane.src.late == set() and lane.src.options == set()


@needs_redis
def test_an_indexs_own_options_move_the_strikes_before_the_late_price_does(lane):
    index_lane(lane)
    lane.src.push(("late", "SPX", {"last": 101.0}))
    for t in (2, 3, 4):
        lane.ing.step(T0 + t)
    held = dict(lane.ing.options)
    for i, c in held.items():                                               # the level is 111: call - put = 111 - strike
        if c.expiry == "20270115":
            mid = 20 + (111 - c.strike if c.right == "C" else 0)
            lane.src.push(("option", i, {"bid": mid - 0.1, "ask": mid + 0.1}))
    lane.ing.step(T0 + 100)
    lane.ing.step(T0 + 101)
    assert lane.doc("SPX")["spot"] == pytest.approx(111.0)
    assert set(lane.ing.options) != set(held)


@needs_redis
def test_a_refused_late_price_says_why_and_is_asked_again_later(lane):
    index_lane(lane)
    lane.src.push(("late_error", "SPX", 354, "no permissions"))
    lane.ing.step(T0 + 2)
    lane.ing.step(T0 + 3)
    assert lane.src.late == set() and lane.doc("SPX")["error"] == "354 no permissions"
    lane.ing.step(T0 + 2 + flow.LATE_RETRY_S - 1)
    assert lane.src.late == set()
    lane.ing.step(T0 + 2 + flow.LATE_RETRY_S)
    assert lane.src.late == {"SPX"}
    lane.src.push(("late_error", "SPX", 354, "no permissions"))
    lane.ing.step(T0 + 10)
    lane.ing.step(T0 + 10 + 2 * flow.LATE_RETRY_S - 1)
    assert lane.src.late == set()                                           # each wait twice as long
    lane.ing.step(T0 + 10 + 2 * flow.LATE_RETRY_S)
    assert lane.src.late == {"SPX"}


@needs_redis
def test_a_refused_late_price_is_given_back_at_once(lane):
    """The next step may come after the retry time: the line held until then was neither given back nor asked again."""
    index_lane(lane)
    asked = []
    subscribe = lane.src.subscribe_late
    lane.src.subscribe_late = lambda sym: (asked.append(sym), subscribe(sym))
    lane.src.push(("late_error", "SPX", 354, "no permissions"))
    lane.ing.step(T0 + 2)
    assert lane.src.late == set() and lane.feed()["lines_used"] == "0"
    lane.ing.step(T0 + 2 + flow.LATE_RETRY_S + 1)
    assert asked == ["SPX"] and lane.src.late == {"SPX"}


@needs_redis
def test_after_an_answer_the_wait_for_the_late_price_is_short_again(lane):
    index_lane(lane)
    now = T0 + 2
    for wait in (flow.LATE_RETRY_S, 2 * flow.LATE_RETRY_S):
        lane.src.push(("late_error", "SPX", 354, "no permissions"))
        lane.ing.step(now)
        now += wait
        lane.ing.step(now)
        now += 1
    lane.src.push(("late", "SPX", {"last": 101.0}))
    lane.ing.step(now)
    lane.src.push(("late_error", "SPX", 354, "no permissions"))
    lane.ing.step(now + 1)
    lane.ing.step(now + 2)
    assert lane.src.late == set()
    lane.ing.step(now + 1 + flow.LATE_RETRY_S)
    assert lane.src.late == {"SPX"}


@needs_redis
def test_the_last_level_stands_before_the_late_price_while_it_is_the_newer_one(lane):
    index_lane(lane)
    lane.src.push(("late", "SPX", {"last": 101.0}))
    for t in (2, 3, 4):
        lane.ing.step(T0 + t)

    def quote(bid_of):
        for i, c in lane.ing.options.items():
            if c.expiry == "20270115":
                lane.src.push(("option", i, bid_of(20 + (111 - c.strike if c.right == "C" else 0))))
    quote(lambda mid: {"bid": mid - 0.1, "ask": mid + 0.1})
    lane.ing.step(T0 + 100)
    lane.ing.step(T0 + 101)
    assert lane.doc("SPX")["spot"] == pytest.approx(111.0)
    quote(lambda mid: {"bid": None})                                        # nobody bids for a moment
    lane.ing.step(T0 + 102)                                                 # the last step that still sees the level
    lane.ing.step(T0 + 102 + 15 * 60)
    assert lane.doc("SPX")["spot"] == pytest.approx(111.0)
    lane.ing.step(T0 + 103 + 15 * 60)
    assert lane.doc("SPX")["spot"] == 101.0


@needs_redis
def test_a_level_from_before_an_outage_does_not_hold_the_strikes(lane):
    index_lane(lane)
    lane.src.push(("late", "SPX", {"last": 101.0}))
    for t in (2, 3, 4):
        lane.ing.step(T0 + t)
    for i, c in lane.ing.options.items():
        if c.expiry == "20270115":
            mid = 20 + (101 - c.strike if c.right == "C" else 0)
            lane.src.push(("option", i, {"bid": mid - 0.1, "ask": mid + 0.1}))
    lane.ing.step(T0 + 5)
    lane.src.drop("gateway restart")
    lane.ing.step(T0 + 6)
    lane.ing.step(T0 + 3600)                                                # back an hour later, no option quotes yet
    assert lane.src.connects == 2 and lane.doc("SPX")["spot"] == pytest.approx(101.0)
    lane.src.push(("late", "SPX", {"last": 130.0}))
    lane.ing.step(T0 + 3601)
    lane.ing.step(T0 + 3602)
    assert lane.doc("SPX")["spot"] == 130.0
    assert max(c.strike for c in lane.ing.options.values()) == 150.0


@needs_redis
def test_a_stock_asks_for_no_late_price(lane):
    lane.ing.step(T0)
    assert lane.src.late == set()
    lane.open()
    assert lane.src.late == set()


@needs_redis
def test_outside_option_hours_no_line_is_held_and_the_last_figures_stay(lane):
    lane.open()
    lane.is_open = False
    lane.ing.step(T0 + 3)
    lane.ing.step(T0 + 10)
    assert lane.src.options == set()
    assert lane.doc()["open"] is False and len(lane.doc()["contracts"]) == flow.MAX_FLOW and lane.doc()["ts"] == T0 + 3


@needs_redis
def test_a_ticker_outside_the_list_and_an_unreadable_list_say_so(lane):
    lane.syms, lane.want = ["ZZZZ"], "ZZZZ"
    lane.ing.step(T0)
    assert "no option list" in lane.doc("ZZZZ")["error"] and lane.src.options == set()

    def gone(sym):
        raise FileNotFoundError("contracts_all.csv")
    lane.ing.flow.contracts = gone
    lane.want = "NVDA"
    lane.ing.step(T0 + 1)
    assert "unreadable" in lane.doc()["error"] and lane.doc("ZZZZ") is None and lane.feed()["state"] == "up"


@needs_redis
def test_without_a_price_or_an_expiry_it_says_what_is_missing(lane):
    lane.ing.step(T0)
    assert "no price for NVDA" in lane.doc()["error"]
    lane.ing.flow.today = lambda: date(2028, 1, 1)
    lane.src.push(("quote", "NVDA", {"last": 101.0}))
    lane.ing.step(T0 + 1)
    lane.ing.step(T0 + 2)
    assert "no expiry left" in lane.doc()["error"] and lane.src.options == set()


def test_option_hours(monkeypatch):
    from datetime import datetime

    from revenuechaser.core import calendar
    from revenuechaser.v2.live import __main__ as unit
    for at, is_open in (((22, 9, 29), False), ((22, 9, 30), True), ((22, 16, 14), True), ((22, 16, 15), False),
                        ((24, 13, 14), True), ((24, 13, 15), False),        # a half day: 13:00 and the same quarter
                        ((25, 12, 0), False), ((26, 12, 0), False)):
        monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, *at, tzinfo=calendar.NY))
        assert unit.options_open() is is_open, at
