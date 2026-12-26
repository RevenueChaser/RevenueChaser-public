"""The single-stock view of v2's SPX Gamma (#62): the stored levels as they are, in the shape of the SPX page, and no claim
about what price does there."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from revenuechaser.app import dashboard
from revenuechaser.core import calendar
from revenuechaser.module_spx_gamma import v2_stock
from revenuechaser.rcdata import read

from . import stock_rows

DAY, BEFORE = date(2026, 10, 26), date(2026, 10, 23)
DATA_TS = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "spxgamma" / "data.ts"


def _level(ticker, day=DAY, source="thetadata", **over):
    return {"ticker": ticker, "session_date": day, "source": source, "status": "changed", "close": 100.0, "call_wall": 110.0,
            "put_wall": 95.0, "gamma_flip": 97.256, "call_open_interest": 3000, "put_open_interest": 1000, "expiries": 4,
            "contracts": 200, **over}


def _contract(oi, gamma=0.01):
    return {"open_interest": oi, "gamma": gamma, "status": "changed"}


LEVELS = [
    _level("FULL", BEFORE, call_wall=120.0), _level("FULL"),
    _level("NOFLIP", gamma_flip=None), _level("BARE", call_wall=None, put_wall=None, gamma_flip=None),
    _level("THIN"), _level("FAR", call_wall=130.0), _level("LATE", BEFORE),
    _level("OLDUW", source="uw"), _level("NOCOUNT", call_open_interest=None),
]
CHAINS = {"THIN": [_contract(80), _contract(20, None)], "BARE": [], "FULL": [_contract(90), _contract(10, None)]}


@pytest.fixture
def stored(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc))
    monkeypatch.setattr(dashboard, "_memo_render", lambda name, key, render: render())
    monkeypatch.setattr(read, "watched", lambda kind: {r["ticker"] for r in LEVELS} | {"SPX", "NEW"})
    monkeypatch.setattr(read, "option_daily", lambda tickers, start=None, end=None: [
        r for r in LEVELS if r["ticker"] in tickers and (start is None or r["session_date"] >= start)])
    monkeypatch.setattr(read, "option_chain", lambda ticker, session_date=None: CHAINS.get(ticker, [_contract(100)]))
    monkeypatch.setattr(read, "option_strikes", lambda ticker, session_date, set_name="list": [] if ticker == "BARE" else [
        {"strike": k, "call_gamma_oi": c, "put_gamma_oi": p, "session_date": session_date, "ticker": ticker, "status": "changed"}
        for k, c, p in ((80.0, 9e9, 0.0), (92.5, 1e6, -5e6), (95.0, None, -8e6), (110.0, 9e6, -1e6))])


def _get(query="", status=200, **headers):
    r = dashboard.app.test_client().get("/api/spxgamma/v2/stock" + query, headers=headers)
    assert r.status_code == status
    return r.get_json()


def _tiles(page):
    return page["groups"][0]["blocks"][0]["tiles"]


def _strings(x):
    if isinstance(x, dict):
        return [s for v in x.values() for s in _strings(v)]
    return [s for v in x for s in _strings(v)] if isinstance(x, list) else [x] if isinstance(x, str) else []


def test_the_four_levels_are_the_stored_ones_in_a_fixed_order_with_their_distance(stored):
    page = _get("?ticker=full")
    assert [(t["label"], t["value"], t["note"]) for t in _tiles(page)] == [
        ("Close", "100.00", "session of 2026-10-26"), ("Call wall", "110.00", "+10.0% from the close"),
        ("Put wall", "95.00", "-5.0% from the close"), ("Gamma flip", "97.26", "-2.7% from the close")]
    assert {t["tone"] for t in _tiles(page)} == {""}
    assert page["banners"] == [v2_stock.UNTESTED] and [c["t"] for c in page["chips"]] == ["Untested"]
    assert "Close of 2026-10-26 · Open interest: close of 2026-10-23" in page["line"]


def test_a_missing_level_keeps_its_place_and_says_why(stored):
    assert [(t["label"], t["value"]) for t in _tiles(_get("?ticker=NOFLIP"))][3] == ("Gamma flip", "—")
    assert _tiles(_get("?ticker=NOFLIP"))[3]["note"] == "no sign change within 10% of the close"
    bare = _get("?ticker=BARE")
    assert [t["value"] for t in _tiles(bare)] == ["100.00", "—", "—", "—"]
    assert "is not known" in bare["banners"][1] and [c["t"] for c in bare["chips"]] == ["Untested"]
    assert [b["kind"] for b in bare["groups"][1]["blocks"]] == ["note"]


def test_the_chart_holds_the_net_of_each_strike_near_the_close_and_names_a_level_outside_it(stored):
    chart, *notes = _get("?ticker=FULL")["groups"][1]["blocks"]
    assert (chart["kind"], chart["strikes"], chart["values"]) == ("tornado", [92.5, 95.0, 110.0], [-4e6, -8e6, 8e6])
    assert [m["label"] for m in chart["levels"]] == ["Close", "Call wall", "Put wall", "Gamma flip"] and notes == []
    chart, note = _get("?ticker=FAR")["groups"][1]["blocks"]
    assert "Call wall" not in [m["label"] for m in chart["levels"]]
    assert note["text"] == "Call wall 130.00 lies outside the strikes drawn."


def test_a_name_with_under_nine_tenths_of_its_open_interest_behind_it_is_marked_partial(stored):
    thin = _get("?ticker=THIN")
    assert thin["banners"][1].startswith("Partial: 20%") and [c["t"] for c in thin["chips"]] == ["Untested", "Partial"]
    assert [t["label"] for t in _tiles(thin)] == ["Close", "Call wall*", "Put wall*", "Gamma flip*"]
    assert len(_get("?ticker=FULL")["banners"]) == 1          # exactly nine tenths is whole


def test_an_older_session_says_so_and_an_unknown_one_is_404(stored):
    assert _get("?ticker=LATE")["banners"][1] == "These levels are from 2026-10-23; the newest stored session is 2026-10-26."
    asked = _get("?ticker=FULL&day=2026-10-23")
    assert asked["day"] == "2026-10-23" and _tiles(asked)[1]["value"] == "120.00"
    assert _get("?ticker=FULL&day=2026-10-20", 404)["ok"] is False


def test_what_has_no_levels_says_what_happens_next(stored):
    names = {n["t"]: n["day"] for n in _get()["names"]}
    assert "SPX" not in names and names["FULL"] == "2026-10-26" and names["NEW"] is None
    assert names["OLDUW"] is None                              # UW's flip was made by another rule
    assert _get()["day"] is None and _get()["message"] == v2_stock.PICK
    assert "No option chain is stored for NEW yet" in _get("?ticker=NEW")["message"]
    assert "is not on the option watch list" in _get("?ticker=NOTHERE")["message"]
    assert _get("?ticker=SPX")["message"] == "SPX has its own view: press SPX above."


def test_a_bad_ask_is_refused_and_an_unreadable_list_is_said(stored, monkeypatch):
    assert _get("?ticker=%3Cb%3E", 400)["ok"] is False
    assert _get("?ticker=FULL&day=2026-02-30", 400)["ok"] is False
    assert _get("?ticker=FULL", 403, **{"Sec-Fetch-Site": "cross-site"})["ok"] is False

    def locked(kind):
        raise read.JobListUnreadable("locked")
    monkeypatch.setattr(read, "watched", locked)
    assert "could not be read" in _get("?ticker=FULL", 503)["error"]


def test_nothing_says_what_a_level_will_do(stored):
    kinds = set(re.findall(r"kind: '(\w+)'", DATA_TS.read_text(encoding="utf-8")))
    for ticker in ("FULL", "NOFLIP", "BARE", "THIN", "FAR", "LATE", "NEW", "SPX"):
        page = _get(f"?ticker={ticker}")
        said = " ".join(_strings(page)).lower()
        for word in ("holds", "resistance", "support", "magnet", "ceiling", "floor"):
            assert not re.search(rf"\b{word}\b", said), (ticker, word)
        assert said.replace("not a forecast", "").count("forecast") == 0
        if page["day"]:
            assert page["banners"][0] == v2_stock.UNTESTED
            assert {b["kind"] for g in page["groups"] for b in g["blocks"]} <= kinds
        json.dumps(page, allow_nan=False)


def test_an_unknown_open_interest_is_a_dash_and_the_chart_names_its_unit_once(stored):
    page = _get("?ticker=NOCOUNT")
    assert page["groups"][0]["blocks"][1]["rows"][0]["v"] == "— / 1,000"
    chart = page["groups"][1]["blocks"][0]
    assert chart["unit"] == "$ per 1% move" and "$" not in chart["title"]


def test_the_sample_of_the_screens_is_what_the_route_answers():
    sample = DATA_TS.with_name("stock.sample.json")
    assert sample.read_text(encoding="utf-8") == stock_rows.sample_text(), "write stock_rows.sample_text() to the file"
