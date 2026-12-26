"""#1819: the words of the "Fed & CPI" view. Every contract here is invented: Kalshi's permission keeps its data on one
machine, so nothing read from Kalshi may stand in this public repository."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from revenuechaser.app import dashboard
from revenuechaser.module_oipd import odds
from revenuechaser.rcdata import read

NOW = datetime(2031, 3, 10, 12, 0, tzinfo=timezone.utc)
DAY = date(2031, 3, 10)
#: What the screens' own tests draw.
SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "oipd" / "odds.sample.json"


def row(ticker: str, bid, ask, *, day=DAY, days=7.0, level=None, **more) -> dict:
    series, event = ticker.split("-")[0], "-".join(ticker.split("-")[:2])
    return {"snapshot_date": day, "series_ticker": series, "event_ticker": event, "market_ticker": ticker,
            "event_title": f"Invented {event}", "label": f"Label {ticker.split('-')[-1]}",
            "strike_type": "custom" if level is None else "greater", "floor_strike": level, "yes_bid": bid,
            "yes_ask": ask, "volume": 1234.0, "open_interest": 56.0,
            "closes_at": (NOW + timedelta(days=days)).timestamp(), "market_status": "active",
            "fetched_at": (NOW - timedelta(hours=2)).timestamp(), **more}


def ladder(series: str, *quotes, first=1.0, **more) -> list[dict]:
    return [row(f"{series}-A-T{i}", bid, ask, level=round(first + i / 10, 1), **more) for i, (bid, ask) in enumerate(quotes)]


@pytest.fixture
def stored(monkeypatch):
    """Serves the given rows by snapshot day, the newest without one, as ``read.prediction_odds`` does."""
    def put(*rows: dict) -> None:
        def reader(snapshot_date=None):
            day = snapshot_date or max((r["snapshot_date"] for r in rows), default=None)
            return [r for r in rows if r["snapshot_date"] == day]
        monkeypatch.setattr(read, "prediction_odds", reader)
    return put


def _chances(block: dict) -> dict[str, str]:
    return {r[0]: r[1] for r in block["rows"]}


def test_the_next_two_meetings_from_the_largest_cut_to_the_largest_hike(stored):
    stored(*(row(f"KXFEDDECISION-{m}-{move}", 0.2, 0.22, days=days) for m, days in (("C", 90), ("A", 7), ("B", 50))
             for move in ("H25", "C26", "H0", "C25", "H26")))
    fed = odds.answer(NOW)["fed"]
    assert [b["title"] for b in fed] == ["Fed decision · closes 17 Mar 13:00", "Fed decision · closes 29 Apr 14:00"]
    assert [b["about"] for b in fed] == ["Invented KXFEDDECISION-A", "Invented KXFEDDECISION-B"]
    assert [r[0] for r in fed[0]["rows"]] == ["Label C26", "Label C25", "Label H0", "Label H25", "Label H26"]


@pytest.mark.parametrize("bid, ask, want", [
    (0.41, 0.44, ("43%", "41¢", "44¢")), (0.56, 0.57, ("57%", "56¢", "57¢")), (0.40, 0.50, ("45%", "40¢", "50¢")), (0.40, 0.51, ("—", "40¢", "51¢")),
    (0.0, 0.03, ("under 3%", "—", "3¢")), (0.0, 0.10, ("under 10%", "—", "10¢")), (0.0, 0.11, ("—", "—", "11¢")),
    (0.97, 1.0, ("over 97%", "97¢", "—")), (0.89, 1.0, ("—", "89¢", "—")), (0.0, 1.0, ("—", "—", "—")),
    (None, None, ("—", "—", "—")), (0.004, 0.008, ("under 1%", "0.4¢", "0.8¢")), (0.99, 0.996, ("over 99%", "99¢", "99.6¢")),
])
def test_the_chance_is_the_middle_of_two_near_quotes_or_the_bound_of_one(stored, bid, ask, want):
    stored(row("KXFEDDECISION-A-H0", bid, ask, last_price=0.77))
    assert odds.answer(NOW)["fed"][0]["rows"] == [["Label H0", *want, "—", "1,234", "56"]]


def test_a_ladder_draws_the_open_part_and_names_the_two_levels_around_one_half(stored):
    stored(*ladder("KXCPIYOY", (0.98, 1.0), (0.98, 0.99), (0.9, 0.92), (0.55, 0.57), (0.45, 0.47), (0.03, 0.05), (0.0, 0.02), (0.0, 0.01)))
    cpi, core = odds.answer(NOW)["inflation"]
    assert cpi["line"] == "Even odds between 1.3% and 1.4%"
    assert _chances(cpi) == {"above 1.1%": "99%", "above 1.2%": "91%", "above 1.3%": "56%", "above 1.4%": "46%",
                             "above 1.5%": "4%", "above 1.6%": "under 2%"}
    assert core == {"title": "Core CPI, 12 months", "about": None, "line": "No open contract for this release", "rows": []}


@pytest.mark.parametrize("quotes", [
    ((0.55, 0.57), (0.2, 0.6), (0.3, 0.32)),                   # the neighbour above has no chance
    ((0.3, 0.32), (0.55, 0.57), (0.4, 0.42)),                  # it rises before it falls
    ((0.6, 0.62), (0.4, 0.42), (0.55, 0.57)),                  # and after
    ((0.4, 0.42), (0.3, 0.32)),                                # every level is under one half
])
def test_no_even_odds_line_where_the_ladder_does_not_cross_one_half_once(stored, quotes):
    stored(*ladder("KXCPIYOY", *quotes))
    block = odds.answer(NOW)["inflation"][0]
    assert block["line"] == odds.NO_EVEN and len(block["rows"]) == len(quotes)


def test_levels_of_another_kind_keep_their_own_words_and_get_no_even_odds_line(stored):
    stored(*ladder("KXCPIYOY", (0.6, 0.62), (0.4, 0.42), strike_type="between"))
    block = odds.answer(NOW)["inflation"][0]
    assert block["line"] == odds.NO_EVEN and [r[0] for r in block["rows"]] == ["Label T0", "Label T1"]


def test_a_ladder_with_no_chance_in_the_drawn_range_is_drawn_whole(stored):
    stored(*ladder("KXCPIYOY", (0.98, 0.99), (0.0, 0.01)))
    assert len(odds.answer(NOW)["inflation"][0]["rows"]) == 2


def test_only_open_contracts_are_drawn_and_the_nearest_release_is_the_one(stored):
    stored(row("KXCPIYOY-OLD-T1", 0.4, 0.42, level=1.0, days=-1), row("KXCPIYOY-A-T1", 0.4, 0.42, level=2.0),
           row("KXCPIYOY-A-T2", 0.3, 0.32, level=2.1, market_status="closed"), row("KXCPIYOY-A-T3", 0.3, 0.32, level=2.2, closes_at=None),
           row("KXCPIYOY-B-T1", 0.4, 0.42, level=3.0, days=30))
    assert _chances(odds.answer(NOW)["inflation"][0]) == {"above 2.0%": "41%"}


def test_seven_days_ago_is_the_same_contract_then(stored):
    week = DAY - timedelta(days=7)
    stored(row("KXFEDDECISION-A-H0", 0.6, 0.62), row("KXFEDDECISION-A-H25", 0.1, 0.12),
           row("KXFEDDECISION-A-H0", 0.5, 0.52, day=week), row("KXFEDDECISION-A-H25", 0.1, 0.12, day=week - timedelta(days=1)))
    assert [r[4] for r in odds.answer(NOW)["fed"][0]["rows"]] == ["51%", "—"]


def test_the_read_time_turns_old_after_26_hours_and_nothing_stored_is_said(stored):
    stored(row("KXFEDDECISION-A-H0", 0.6, 0.62))
    got = odds.answer(NOW)
    assert (got["read"], got["old"]) == ("Kalshi · read 10 Mar 11:00", False)
    assert [odds.answer(NOW + timedelta(hours=h))["old"] for h in (23.9, 24.1)] == [False, True]
    stored()
    assert {k: odds.answer(NOW)[k] for k in ("read", "fed", "inflation")} == {"read": "Not read yet", "fed": [], "inflation": []}


OWNER = "owner@tailnet.invalid"


def test_the_route_answers_the_owner_alone_and_refuses_another_site(stored, monkeypatch):
    monkeypatch.setenv("RC_OWNER_LOGIN", OWNER)
    stored(row("KXFEDDECISION-A-H0", 0.6, 0.62, closes_at=datetime.now(timezone.utc).timestamp() + 86_400))
    client = dashboard.app.test_client()
    ask = lambda login=OWNER, **headers: client.get("/api/oipd/odds", headers={"Tailscale-User-Login": login, **headers})  # noqa: E731
    answer = ask()
    body = answer.get_json()
    assert answer.headers["Cache-Control"] == "no-store" and "ETag" not in answer.headers
    assert body["ok"] is True and body["fed"][0]["rows"][0][:2] == ["Label H0", "61%"]
    assert len(body["columns"]) == len(body["fed"][0]["rows"][0])
    for site in ("cross-site", "same-site"):
        assert ask(**{"Sec-Fetch-Site": site}).status_code == 403
    for refused in (client.get("/api/oipd/odds"), ask(""), ask("other@tailnet.invalid")):
        assert refused.status_code == 403 and set(refused.get_json()) == {"ok", "error"}
    monkeypatch.delenv("RC_OWNER_LOGIN")
    assert ask().status_code == 403


def test_the_sample_of_the_screens_has_the_shape_of_the_answer(stored):
    stored(row("KXFEDDECISION-A-H0", 0.6, 0.62), *ladder("KXCPIYOY", (0.6, 0.62), (0.4, 0.42)))
    sample, body = json.loads(SAMPLE.read_text(encoding="utf-8")), json.loads(json.dumps(odds.answer(NOW)))
    assert sorted(sample) == sorted(body) and (sample["columns"], sample["note"]) == (body["columns"], body["note"])
    for block in [*sample["fed"], *sample["inflation"]]:
        assert sorted(block) == sorted(body["fed"][0]) and {len(r) for r in block["rows"]} == {len(body["columns"])}
