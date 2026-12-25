"""RC-public #1238 step 17: a message when a name newly meets a condition on a board's own result."""
from __future__ import annotations

import gzip
import json

import pytest

from revenuechaser.app import board_alerts, runners
from revenuechaser.core import alert_store
from revenuechaser.core.reporting_common import payload_path
from revenuechaser.core.tests.panel_client import panel_test_client

FUND, SWING, AG = "module_fundamentals", "module_swing_potential", "module_asymmetric_growth"
LOGIN = {"Tailscale-User-Login": "avo@tailnet.invalid"}


def fund(ticker, ro40=True, quality=True, momentum=True):
    return {"ticker": ticker, "gates": {"rule_of_40": {"passed": ro40}, "quality": {"passed": quality}, "momentum": {"passed": momentum}}}


def write(page, payload):
    path = payload_path(page)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(payload).encode()))


@pytest.fixture(autouse=True)
def boards(monkeypatch, tmp_path):
    for name in ("FUNDAMENTALS_LATEST", "SWING_LATEST", "ASYMMETRIC_GROWTH_LATEST"):
        monkeypatch.setattr(runners, name, tmp_path / f"{name.lower()}.html")
    write(runners.FUNDAMENTALS_LATEST, {"rows": [fund("OLD"), fund("AAA", momentum=False), fund("BBB", quality=None)]})
    monkeypatch.setattr(alert_store, "_close", lambda t: (t != "NOPE", None, ""))


def run(*rows, day="2026-12-28"):
    board_alerts.after_run(FUND, list(rows), day)


def said():
    return [(m["title"], m["text"]) for m in alert_store.fired()]


def test_only_a_name_that_newly_meets_the_condition_is_said_and_once():
    alert = board_alerts.save(FUND, "all", note="look at it", by="avo")
    run(fund("OLD"), fund("AAA"), fund("BBB", quality=None))
    assert said() == [("AAA passes all three rules", "Fundamentals. Data of 2026-12-28")]
    [m] = alert_store.fired()
    assert (m["alert"], m["ticker"], m["tickers"], m["note"]) == (alert["id"], "AAA", ["AAA"], "look at it")
    run(fund("OLD"), fund("AAA"), fund("BBB", quality=None), day="2026-12-29")
    assert len(said()) == 1


def test_many_names_make_one_message():
    board_alerts.save(FUND, "all", by="avo")
    run(fund("OLD"), *(fund(f"N{i:02d}") for i in range(14)))
    [(title, text)] = said()
    assert title == "14 new names in Fundamentals"
    assert text.startswith("Each passes all three rules: N00, N01") and text.endswith("N11 and 2 more. Data of 2026-12-28")


def test_a_name_that_leaves_and_returns_within_a_week_is_not_said_again(monkeypatch):
    board_alerts.save(FUND, "all", by="avo")
    clock = [1_900_000_000.0]
    monkeypatch.setattr(board_alerts.time, "time", lambda: clock[0])
    on, off = [fund("OLD"), fund("AAA"), fund("BBB")], [fund("OLD"), fund("AAA", quality=False), fund("BBB")]
    run(*off)
    assert [t for t, _ in said()] == ["BBB passes all three rules"]
    for days, count in ((1, 2), (3, 2), (12, 3)):      # AAA comes, goes and comes again: said, silent, said
        clock[0] = 1_900_000_000.0 + days * 86400
        run(*on)
        assert len(said()) == count
        run(*off)


def test_an_alert_on_one_name_reads_only_that_name():
    write(runners.FUNDAMENTALS_LATEST, {"rows": [fund("AAA", quality=False), fund("CCC", quality=False)]})
    board_alerts.save(FUND, "quality", "aaa", by="avo")
    run(fund("AAA", quality=False), fund("CCC"))
    run(fund("AAA"), fund("CCC"), day="2026-12-29")
    assert [t for t, _ in said()] == ["AAA passes Quality"]


def test_a_thin_run_and_a_new_scoring_version_say_nothing(monkeypatch):
    write(runners.FUNDAMENTALS_LATEST, {"rows": [fund(f"X{i}", quality=False) for i in range(10)]})
    board_alerts.save(FUND, "all", by="avo")
    run(fund("AAA"), fund("BBB"))
    run(*(fund(f"X{i}", quality=False) for i in range(10)))
    assert said() == []
    run(fund("AAA"), *(fund(f"X{i}", quality=False) for i in range(9)), day="2026-12-29")      # the names from before the thin run stand
    assert len(said()) == 1
    monkeypatch.setattr(board_alerts, "_version", lambda b: "next")
    run(*(fund(f"X{i}") for i in range(10)), day="2026-12-30")
    assert len(said()) == 1
    run(fund("NEW"), *(fund(f"X{i}") for i in range(9)), day="2026-12-31")
    assert said()[1][0] == "NEW passes all three rules"


def test_a_board_that_stays_small_becomes_the_new_measure():
    write(runners.FUNDAMENTALS_LATEST, {"rows": [fund(f"X{i}") for i in range(10)]})
    board_alerts.save(FUND, "all", by="avo")
    run(fund("X0"), day="2026-12-28")
    run(fund("X0"), day="2026-12-29")
    run(fund("X0"), fund("AAA"), day="2026-12-30")
    assert [t for t, _ in said()] == ["AAA passes all three rules"]


def test_swing_and_asymmetric_growth_conditions():
    write(runners.SWING_LATEST, {"rows": [{"ticker": "OLD", "gates": {"minervini": {"passed": True}}}]})
    write(runners.ASYMMETRIC_GROWTH_LATEST, {"cards": [{"ticker": "OLD", "tier": 2, "total_points": 6}, {"ticker": "AAA", "tier": None, "total_points": 6}]})
    board_alerts.save(SWING, "weinstein", by="avo")
    board_alerts.save(AG, "strong", by="avo")
    board_alerts.save(AG, "points", level=7, by="avo")
    board_alerts.after_run(SWING, [{"ticker": "OLD", "gates": {"minervini": {"passed": True}, "weinstein": {"passed": True}}}], "2026-12-28")
    board_alerts.after_run(AG, [{"ticker": "OLD", "tier": 3, "total_points": 6}, {"ticker": "AAA", "tier": 2, "total_points": 7}], "2026-12-28T21:00:00+00:00")
    assert sorted(t for t, _ in said()) == ["AAA has 7 points or more", "AAA is Strong or Balanced", "OLD passes Weinstein"]
    assert ("AAA is Strong or Balanced", "Asymmetric Growth. Data of 2026-12-28") in said()


def test_a_fault_never_reaches_the_job(monkeypatch):
    monkeypatch.setattr(board_alerts, "_check", lambda *a: 1 / 0)
    run(fund("AAA"))
    monkeypatch.undo()
    board_alerts.after_run(FUND, None, None)       # a scan without rows


@pytest.mark.parametrize("ask, word", [
    ({"board": "module_vix", "cond": "all"}, "board must be"), ({"board": FUND, "cond": "momentum"}, "condition must be"),
    ({"board": AG, "cond": "points", "level": 10}, "points must be"), ({"board": AG, "cond": "points", "level": True}, "points must be"),
    ({"board": FUND, "cond": "all", "ticker": "a b"}, "ticker must be"), ({"board": FUND, "cond": "all", "ticker": "NOPE"}, "NOPE is not"),
    ({"board": SWING, "cond": "minervini"}, "no result yet"), ({"board": FUND, "cond": "all", "note": "a\nb"}, "note must be"),
])
def test_a_bad_board_alert_is_refused_by_name(ask, word):
    with pytest.raises(alert_store.AlertError, match=word):
        board_alerts.save(**ask, by="avo")
    assert board_alerts.alerts() == []


@pytest.fixture
def client(rawstore_tmp_db):
    from revenuechaser.app.dashboard import app
    return panel_test_client(app)


def test_the_routes_save_list_ask_and_delete_a_board_alert(client):
    base = "/api/settings/alerts"
    body = client.post(f"{base}/save", json={"board": FUND, "cond": "all"}, headers=LOGIN).get_json()
    [row] = body["boards"]
    assert (row["name"], row["words"], row["true_now"], row["ticker"]) == ("Fundamentals", "passes all three rules", 1, "")
    assert body["alerts"] == [] and body["armed"] == 0
    assert {o["name"] for o in body["board_options"]} == {"Fundamentals", "Swing Potential", "Asymmetric Growth"}
    assert client.post(f"{base}/save", json={"board": FUND, "cond": "all"}).status_code == 400
    asked = client.post(f"{base}/save", json={"board": FUND, "cond": "all", "ticker": "OLD"})
    assert asked.status_code == 409 and asked.get_json()["ask"].startswith("OLD passes all three rules already")
    assert client.post(f"{base}/save", json={"board": FUND, "cond": "all", "ticker": "OLD", "sure": True}).status_code == 200
    assert client.post(f"{base}/delete", json={"id": row["id"]}).status_code == 200
    assert [b["ticker"] for b in client.get(base).get_json()["boards"]] == ["OLD"]
