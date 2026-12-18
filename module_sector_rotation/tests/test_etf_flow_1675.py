"""#1675: net creations from the daily share count, dated one session back, with the agreed null rules."""
from datetime import date, timedelta

from revenuechaser.module_sector_rotation import etf_flow
from revenuechaser.module_sector_rotation.report import _flow_cells

DAYS = [date(2026, 1, 1) + timedelta(days=i) for i in range(30)]


def _rows(shares, close=10.0, split=None):
    split = split or {}
    return [{"session_date": d, "shares_outstanding": s, "close": close, "split_factor": split.get(i, 1.0)}
            for i, (d, s) in enumerate(zip(DAYS, shares))]


def test_flow_of_d_is_next_count_minus_this_count_times_close_of_d():
    flows = etf_flow.daily_flows(_rows([100, 110, 105]), DAYS[:3])
    assert [(d, f) for d, f, _ in flows] == [(DAYS[0], 100.0), (DAYS[1], -50.0)]
    assert flows[0][2] == 1000.0


def test_missing_session_breaks_the_flow():
    rows = [r for r in _rows([100, 110, 120]) if r["session_date"] != DAYS[1]]
    assert etf_flow.daily_flows(rows, DAYS[:3]) == [(DAYS[0], None, 1000.0), (DAYS[1], None, None)]


def test_missing_session_does_not_stretch_the_window():
    # #2139: a fund lacking day 4 still gets a 5-session window over the last 5 calendar sessions (days 2-6)
    rows = [r for r in _rows([1000 + i for i in range(8)]) if r["session_date"] != DAYS[4]]
    flows = etf_flow.daily_flows(rows, DAYS[:8])
    assert [d for d, _, _ in flows] == DAYS[:7]
    w = etf_flow.window_pct(flows, 5)
    assert (w["start"], w["end"], w["days"], w["of"]) == (DAYS[2], DAYS[6], 3, 5)


def test_split_day_null_and_jump_next_to_split_null():
    # split between day 1 and day 2 (factor changes), and a 2x jump the session after it
    rows = _rows([100, 100, 200, 400, 400], split={0: 2.0, 1: 2.0})
    flows = {d: f for d, f, _ in etf_flow.daily_flows(rows, DAYS[:5])}
    assert flows[DAYS[1]] is None                     # the split session
    assert flows[DAYS[2]] is None                     # |Δln| > 0.3 within one session of the split
    assert flows[DAYS[3]] == 0.0


def test_round_trip_null_but_one_way_jump_kept():
    trip = {d: f for d, f, _ in etf_flow.daily_flows(_rows([100, 200, 100, 100]), DAYS[:4])}
    assert trip[DAYS[0]] is None and trip[DAYS[1]] is None
    one_way = {d: f for d, f, _ in etf_flow.daily_flows(_rows([100, 200, 200]), DAYS[:3])}
    assert one_way[DAYS[0]] == 1000.0


def test_zero_count_is_null():
    flows = {d: f for d, f, _ in etf_flow.daily_flows(_rows([100, 0, 100]), DAYS[:3])}
    assert flows[DAYS[0]] is None and flows[DAYS[1]] is None


def test_window_pct_over_aum_at_window_start():
    flows = etf_flow.daily_flows(_rows([1000 + i for i in range(7)]), DAYS[:7])
    w = etf_flow.window_pct(flows, 5)
    # last 5 flow days start on day 1 (count 1001): 5 creations of 1 share at 10 = 50 $ on 10,010 $ AUM
    assert w["days"] == 5 and abs(w["pct"] - 100 * 50 / 10010) < 1e-9
    assert etf_flow.window_pct(flows, 21) is None


def test_sparse_fund_shows_no_number(monkeypatch):
    monkeypatch.setattr(etf_flow, "SPARSE_CHANGES", 3)
    out = etf_flow.fund_flows({"FLAT": _rows([100] * 10), "MOVES": _rows([100 + i for i in range(10)])})
    assert out["FLAT"] == {"sparse": True}
    assert out["MOVES"]["sparse"] is False and out["MOVES"]["1w"]["pct"] > 0
    assert "sparse" in _flow_cells(out["FLAT"]) and "%" not in _flow_cells(out["FLAT"])
    assert _flow_cells(None).count("—") == 2


def test_read_skips_non_equity_groups_without_reading(monkeypatch):
    from revenuechaser.rcdata import read
    asked = []      # read_fund_flows swallows any raise, so a raising stub would not fail the test
    monkeypatch.setattr(read, "security_ids", lambda t: asked.append(list(t)) or {})
    assert etf_flow.read_fund_flows(["TLT", "EEM"], {"TLT": "bond", "EEM": "region"}) == {}
    assert asked == []


def test_issuer_count_dates_the_flow_on_the_day_the_issuer_booked_it():
    # #1908: SSGA's count dated D is the count after D's close; the flow of D is (ssga[D] - ssga[D-1]) x close[D]
    stored = _rows([999, 999, 999, 999])                  # a stale stored count: no flow without the issuer's
    ssga = {DAYS[0]: 100, DAYS[1]: 110, DAYS[2]: 105, DAYS[3]: 105}
    rows = etf_flow.with_issuer_counts(stored, ssga, DAYS[:4])
    assert [r["shares_outstanding"] for r in rows] == [None, 100, 110, 105]
    flows = {d: f for d, f, _ in etf_flow.daily_flows(rows, DAYS[:4])}
    assert flows[DAYS[1]] == 100.0 and flows[DAYS[2]] == -50.0 and flows[DAYS[0]] is None


def test_issuer_counts_replace_only_their_funds_and_name_the_source(monkeypatch):
    monkeypatch.setattr(etf_flow, "SPARSE_CHANGES", 3)
    moves = _rows([100 + i for i in range(10)])
    ssga = {d: 1000 + 2 * i for i, d in enumerate(DAYS[:10])}
    out = etf_flow.fund_flows({"XLK": moves, "SMH": moves}, {"XLK": ssga})
    assert out["XLK"]["source"] == "ssga" and "source" not in out["SMH"]
    assert out["XLK"]["1w"]["usd"] == 5 * 2 * 10.0       # 2 shares a day at 10, five days
    assert out["SMH"]["1w"]["usd"] == 5 * 1 * 10.0       # the stored count, as before
    assert "SSGA" in _flow_cells(out["XLK"]) and "SSGA" not in _flow_cells(out["SMH"])
