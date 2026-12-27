"""#1441 (mock approved by avo, 22 Nov 2026 21:34 Amsterdam): the 13F board's ETFs tab. One ETF's stock holdings
from its Form N-PORT report of a chosen quarter, the change in shares against the quarter before, and what it sold
out of; the rows are given here, the builder's own tests (``rcdata/tests/test_ownership_nport.py``) make them."""
from __future__ import annotations

from revenuechaser.core import ownership
from revenuechaser.module_sec_13f import report

Q3, Q2 = "2026q3", "2026q2"


def _h(ticker, name, shares, value, cusip=None, isin=None, country="US", weight=None, quarter=Q3):
    return {"quarter": quarter, "ticker": ticker, "name": name, "cusip": cusip, "isin": isin, "country": country,
            "shares": shares, "value": value, "weight": weight}


NOW = [_h(None, "Taiwan Semiconductor", 357_604_922, 26.5e9, isin="TW0002330008", country="TW", weight=4.1),
       _h("MSFT", "Microsoft Corp", 100, 40_000, cusip="594918104", weight=1.0),
       _h("NEWCO", "New Co", 10, 1_000, cusip="000000001", weight=0.1)]
BEFORE = [_h(None, "Taiwan Semiconductor", 355_970_748, 24.0e9, isin="TW0002330008", country="TW", quarter=Q2),
          _h("MSFT", "Microsoft Corp", 120, 45_000, cusip="594918104", quarter=Q2),
          _h(None, "Thomson Reuters Corp", 5, 189e6, isin="CA8849038085", country="CA", quarter=Q2),
          _h("GONE", "Gone Inc", 1, 10, cusip="000000002", quarter=Q2)]


def test_the_view_gives_the_change_in_shares_new_holdings_and_what_was_sold_out():
    """A foreign holding (no ticker) is matched across quarters by its ISIN, so TSMC reads +1,634,174 shares."""
    v = report.etf_holdings_view(NOW, BEFORE)
    assert [(h["ticker"] or h["name"], h["change"]) for h in v["holdings"]] == [
        ("Taiwan Semiconductor", 1_634_174), ("MSFT", -20), ("NEWCO", "new")]
    assert [e["name"] for e in v["exited"]] == ["Thomson Reuters Corp", "Gone Inc"]
    assert (v["positions"], v["no_ticker"], v["new"], v["exits"]) == (3, 1, 1, 2)


def test_a_new_cusip_under_the_same_name_is_the_same_holding_not_a_sale():
    """Live VTI, 2026q2 to 2026q3: Honeywell took a new CUSIP and read as sold out and bought new. Matched by its
    name it is one holding, with no share change given (DuPont's reverse split moved its count without a trade)."""
    now = [_h("HON", "Honeywell International Inc", 10_058_138, 2.1e9, cusip="438516205", isin="US4385162056")]
    before = [_h(None, "Honeywell  international inc", 20_184_572, 4.6e9, cusip="438516106", isin="US4385161066",
                 quarter=Q2)]
    v = report.etf_holdings_view(now, before)
    assert [h["change"] for h in v["holdings"]] == ["changed"]
    assert v["exited"] == [] and (v["new"], v["exits"]) == (0, 0)


def _view(now, before):
    v = report.etf_holdings_view(now, before)
    return [h["change"] for h in v["holdings"]], [e["name"] for e in v["exited"]], v["new"], v["exits"]


def test_one_isin_with_a_cusip_in_one_quarter_only_keeps_its_share_change():
    """#1749: a foreign holding reported by ISIN alone, then with its CINS too, read as sold and bought."""
    now = [_h("AAAA", "Acme Holding Limited", 12, 900.0, cusip="G00000001", isin="KYG000000011")]
    before = [_h("AAAA", "Acme Holding Ltd", 10, 800.0, isin="KYG000000011", quarter=Q2)]
    assert _view(now, before) == ([2], [], 0, 0)
    assert _view(now, [before[0] | {"ticker": "OLDT"}]) == ([2], [], 0, 0)       # the ticker changed, not the security
    # the old ISIN kept under a new CUSIP (a reverse split): the same holding, no share change
    assert _view(now, [before[0] | {"cusip": "000000010"}]) == (["changed"], [], 0, 0)


def test_a_new_cusip_and_a_new_name_of_one_ticker_is_the_same_holding():
    """#1749: a company that moved home (Carnival in VOO) took a new CUSIP and a new name, and read as sold and bought."""
    now = [_h("AAAA", "Acme Corp Ltd", 12, 900.0, cusip="G00000001", isin="BMG000000019")]
    before = [_h("AAAA", "Acme Corp", 10, 800.0, cusip="000000010", isin="US0000000100", quarter=Q2)]
    assert _view(now, before) == (["changed"], [], 0, 0)
    now[0]["ticker"] = "BBBB"
    assert _view(now, before) == (["new"], ["Acme Corp"], 1, 1)
    # two holdings of the ticker, one of them paired by its name: the unit is not the right that is gone
    now = [_h("AAAA", "Acme Corp", 12, 900.0, cusip="G00000001"), _h("AAAA", "Acme Unit", 1, 90.0, cusip="G00000002")]
    before += [_h("AAAA", "Acme Right", 1, 80.0, cusip="000000011", quarter=Q2)]
    assert _view(now, before) == (["changed", "new"], ["Acme Right"], 1, 1)


def test_the_first_quarter_held_has_no_change_and_nothing_sold_out():
    v = report.etf_holdings_view(NOW, None)
    assert {h["change"] for h in v["holdings"]} == {None}
    assert v["exited"] == [] and v["new"] is None and v["exits"] is None


def _client(monkeypatch, data: dict, hits=None):
    from revenuechaser.app import dashboard
    asked = []
    monkeypatch.setattr(ownership, "nport_etf", lambda e, q=None: asked.append((e, q)) or data)
    monkeypatch.setattr(ownership, "nport_etf_search", lambda q, limit=20: hits or [])
    dashboard.app.config["TESTING"] = True
    return dashboard.app.test_client(), asked


def test_the_etf_route_answers_the_quarters_and_the_view(monkeypatch):
    data = {"quarters": [{"quarter": Q3, "report_date": "2026-07-31"}, {"quarter": Q2, "report_date": "2026-04-30"}],
            "quarter": Q3, "prev_quarter": Q2, "rows": NOW, "prev_rows": BEFORE}
    client, asked = _client(monkeypatch, data, hits=[{"ticker": "VXUS", "name": "Vanguard Total Intl", "aum": 1}])
    body = client.get("/api/sec_13f/etfs/vxus?quarter=2026Q3").get_json()
    assert asked == [("VXUS", "2026q3")] and body["ok"] and body["name"] == "Vanguard Total Intl"
    assert body["quarter"] == Q3 and body["view"]["holdings"][0]["change"] == 1_634_174


def test_a_split_between_the_reports_is_not_buying(monkeypatch):
    """#3036, live VOO: a 10-for-1 KLAC read as +17.84M shares bought, +0.69M in truth, and BKNG, sold across its split,
    as bought. The splits are those between the fund's report dates, under this quarter's ticker. VEU's SBS is the
    Brazilian line, which did not split with the ADR: its value a share stood, so its counts are compared as filed."""
    day, was = "2026-08-31", "2026-05-31"
    now = [_h("KLAC", "KLA Corp", 1_050, 21_000.0, cusip="1"), _h("BKNG", "Booking", 2_490, 9_960.0, cusip="2"),
           _h("SBS", "Sabesp", 1_020, 8_323.2, isin="BR"), _h("SCCO", "Southern Copper", 1_010_603, 90.0, cusip="4"),
           _h(None, "Foreign", 20, 6.0, isin="X")]
    before = [_h(None, "KLA Corp", 100, 10_000.0, cusip="1"), _h("BKNG", "Booking", 100, 10_000.0, cusip="2"),
              _h("SBS", "Sabesp", 1_000, 10_000.0, isin="BR"),
              _h("SCCO", "Southern Copper", 1_000_003, 90.0, cusip="4"), _h(None, "Foreign", 10, 6.0, isin="X")]
    data = {"quarters": [{"quarter": Q3}, {"quarter": Q2}], "quarter": Q3, "prev_quarter": Q2,
            "rows": [r | {"report_date": day} for r in now], "prev_rows": [r | {"report_date": was} for r in before]}
    client, _ = _client(monkeypatch, data)
    asked = []
    splits = {"KLAC": (10.0, 0.2), "BKNG": (25.0, 0.04), "SBS": (5.0, 0.163),
              "SCCO": (1.0106, 1.0)}                        # a stock dividend: the fraction of a share is no sale
    monkeypatch.setattr(ownership, "splits_between", lambda *a: asked.append(a) or splits, raising=False)
    holdings = client.get("/api/sec_13f/etfs/VOO").get_json()["view"]["holdings"]
    assert [(h["shares"], h["change"]) for h in holdings] == [(1_050, 50), (2_490, -10), (1_020, 20), (1_010_603, 0),
                                                              (20, 10)]
    assert asked == [({"KLAC", "BKNG", "SBS", "SCCO"}, was, day)]


def test_the_etf_route_refuses_a_bad_ticker_and_answers_404_without_a_quarter(monkeypatch):
    client, asked = _client(monkeypatch, {"quarters": [], "quarter": None, "rows": [], "prev_rows": []})
    assert client.get("/api/sec_13f/etfs/<script>").status_code == 400
    assert asked == [], "a refused ticker never reaches the store"
    assert client.get("/api/sec_13f/etfs/SPY").status_code == 404


def test_the_search_route_answers_ticker_name_and_aum(monkeypatch):
    client, _ = _client(monkeypatch, {}, hits=[{"ticker": "VTI", "name": "Vanguard Total Stock", "aum": 5e11}])
    assert client.get("/api/sec_13f/etfs?q=").get_json()["etfs"] == []
    assert client.get("/api/sec_13f/etfs?q=vt").get_json()["etfs"] == [
        {"ticker": "VTI", "name": "Vanguard Total Stock", "aum": 5e11}]


def test_the_readers_give_an_empty_view_when_the_store_cannot_be_read(monkeypatch):
    from revenuechaser.rcdata import read as rcread

    def broken(*a, **kw):
        raise OSError("no ownership store")
    for name in ("etf_nport_quarters", "etf_holdings_history", "etf_search"):
        monkeypatch.setattr(rcread, name, broken)
    assert ownership.nport_etf("VTI")["quarters"] == []
    assert ownership.nport_etf_search("vt") == []


def test_the_board_has_an_etfs_tab():
    page = report.render_sec13f_dashboard({}, {})
    assert 'data-tab="etfs"' in page and '<div id="pane-etfs" hidden>' in page
    assert "/api/sec_13f/etfs/" in page and 'var DEFAULT_ETF = "VTI"' in page
