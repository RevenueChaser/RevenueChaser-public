"""RC-public #1238 step 17: avo's price alerts in the ops store, and their four dashboard routes."""
from __future__ import annotations

import pytest

from revenuechaser.core import alert_store
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.rcdata import ops

def fire(alert, price, at, text):
    alert_store.record(alert_store.fire_key(alert), {"title": alert_store.words(alert), "text": text, "price": price, "at": at},
                       by="live")


REAL_CLOSE = alert_store._close
LOGIN = {"Tailscale-User-Login": "avo@tailnet.invalid"}


@pytest.fixture(params=["configured", "sqlite"])
def backend(request):
    if request.param == "sqlite":
        request.getfixturevalue("sqlite_ops")
    return ops.backend()


@pytest.fixture(autouse=True)
def closes(monkeypatch):
    """NVDA and BRK-B are known with a close, NEWCO is known without one; nothing else is a ticker."""
    known = {"NVDA": (True, 140.0, "2026-12-24"), "BRK-B": (True, 500.0, "2026-12-24"), "NEWCO": (True, None, "")}
    monkeypatch.setattr(alert_store, "_close", lambda t: known.get(t, (False, None, "")))
    return known


def test_a_saved_alert_is_armed_until_it_fires_and_one_row_does_both(backend):
    alert = alert_store.save("nvda", "above", 150, " buy zone ", by="avo")
    [live] = alert_store.alerts()
    assert (live["ticker"], live["op"], live["price"], live["note"], live["armed"]) == ("NVDA", "above", 150.0, "buy zone", True)
    fire(alert, 150.02, 1000.0, "150.02 at 10:41")
    [off] = alert_store.alerts()
    assert off["armed"] is False and off["fired"]["price"] == 150.02
    assert off["fired"]["title"] == "NVDA at or above 150.00"
    assert len(ops.setting_changes(alert_store.BOARD)) == 1 and len(ops.setting_changes(alert_store.FIRED)) == 1


def test_a_firing_written_twice_is_one_firing_and_the_first_counts(backend):
    alert = alert_store.save("NVDA", "above", 150, by="avo")
    fire(alert, 150.02, 1000.0, "first")
    fire(alert, 151.0, 1002.0, "again")
    assert [f["text"] for f in alert_store.fired()] == ["first"]


def test_arming_again_lets_it_fire_once_more_and_keeps_the_history(backend):
    alert = alert_store.save("NVDA", "above", 150, by="avo")
    assert alert_store.arm(alert["id"], by="avo")["armed_at"] == alert["armed_at"]     # armed already: no new row
    fire(alert, 150.0, 1000.0, "one")
    again = alert_store.arm(alert["id"], by="avo")
    assert again["armed_at"] > alert["armed_at"] and alert_store.alerts()[0]["armed"] is True
    fire(again, 150.0, 2000.0, "two")
    assert [f["text"] for f in alert_store.payload()["fired"]] == ["two", "one"]
    assert alert_store.arm("nope", by="avo") is None


def test_a_deleted_alert_is_gone_while_its_rows_stay(backend):
    alert = alert_store.save("NVDA", "below", 100, by="avo")
    assert alert_store.delete(alert["id"], by="avo") is True
    assert alert_store.alerts() == [] and alert_store.delete(alert["id"], by="avo") is False
    rows = ops.setting_changes(alert_store.BOARD)
    assert len(rows) == 2 and rows[-1]["value_text"] is None


@pytest.mark.parametrize("ticker, op, price, note, word", [
    ("", "above", 1, "", "ticker"), (None, "above", 1, "", "ticker"), ("NV DA", "above", 1, "", "ticker"),
    ("NVDA\n", "above", 0, "", "price"), ("NVDA", "near", 1, "", "op"), ("NVDA", ["above"], 1, "", "op"),
    ("NVDA", "above", True, "", "price"), ("NVDA", "above", "150", "", "price"), ("NVDA", "above", -1, "", "price"),
    ("NVDA", "above", float("nan"), "", "price"), ("NVDA", "above", float("inf"), "", "price"), ("NVDA", "above", 10**400, "", "price"),
    ("NVDA", "above", 1, "x" * 81, "note"), ("NVDA", "above", 1, "a\nb", "note"), ("NVDA", "above", 1, "a\u2028b", "note"),
    ("NVDA", "above", 149.99999, "", "decimals"), ("NVDA", "above", 0.00001, "", "decimals"), ("NVDA", "above", 1, None, "note"),
    ("NOPE", "above", 1, "", "NOPE"),
])
def test_a_bad_alert_is_refused_by_name_and_nothing_is_written(ticker, op, price, note, word):
    with pytest.raises(alert_store.AlertError) as err:
        alert_store.save(ticker, op, price, note, by="avo")
    assert any(word in m for m in err.value.messages)
    assert ops.setting_changes(alert_store.BOARD) == []


def test_a_price_already_reached_is_asked_about_and_saved_only_when_sure():
    with pytest.raises(alert_store.AlreadyThere, match="closed at 140.00 on 2026-12-24"):
        alert_store.save("NVDA", "below", 140, by="avo")
    assert alert_store.alerts() == []
    assert alert_store.save("NVDA", "below", 140, by="avo", sure=True)["ticker"] == "NVDA"
    assert alert_store.save("NEWCO", "below", 5, by="avo")["ticker"] == "NEWCO"       # no close: nothing to ask about


def test_a_small_price_keeps_its_decimals():
    assert [alert_store.money(p) for p in (150.0, 1234.5, 0.0532, 12.125)] == ["150.00", "1,234.50", "0.0532", "12.125"]


def test_a_share_class_is_stored_in_our_own_spelling_and_the_same_alert_is_not_set_twice():
    assert alert_store.save("brk.b", "above", 600, by="avo")["ticker"] == "BRK-B"
    with pytest.raises(alert_store.AlertError, match="already set"):
        alert_store.save("BRK-B", "above", 600.0, by="avo")


def test_the_armed_cap_holds_for_a_new_alert_and_for_arming_an_old_one(monkeypatch):
    monkeypatch.setattr(alert_store, "ARMED_MAX", 2)
    first = alert_store.save("NVDA", "above", 150, by="avo")
    alert_store.save("NVDA", "above", 151, by="avo")
    with pytest.raises(alert_store.AlertError, match="at most 2"):
        alert_store.save("NVDA", "above", 152, by="avo")
    fire(first, 150.0, 1.0, "")
    alert_store.save("NVDA", "above", 152, by="avo")
    with pytest.raises(alert_store.AlertError, match="at most 2"):
        alert_store.arm(first["id"], by="avo")


def test_a_row_this_code_cannot_read_leaves_the_others_in_place():
    ops.setting_change(alert_store.BOARD, {
        "bad": "not json", "old": "{}", "list": "[1]", "bare": '{"kind":"price","armed_at":1}',
        "text": '{"kind":"price","ticker":"X","op":"above","price":1,"armed_at":"now"}',
        "board": '{"kind":"board","ticker":"X","op":"above","price":1,"armed_at":1}'}, by="x")
    ops.setting_change(alert_store.FIRED, {"k": "not json", "l": "{}", "m": '{"at":"now"}'}, by="x")
    alert_store.save("NVDA", "above", 150, by="avo")
    assert [a["ticker"] for a in alert_store.payload()["alerts"]] == ["NVDA"] and alert_store.fired() == []


# ── the routes ──
@pytest.fixture
def client(rawstore_tmp_db):
    from revenuechaser.app import dashboard
    dashboard.app.config["TESTING"] = True
    return panel_test_client(dashboard.app)


def test_the_routes_set_list_arm_and_delete_and_record_who(client):
    base = "/api/settings/alerts"
    empty = client.get(base).get_json()
    # The board half of the same answer: its options are read in app/tests/test_board_alerts.py.
    assert empty.pop("board_options") and empty.pop("points_max") == 8
    assert empty == {"ok": True, "alerts": [], "fired": [], "armed": 0, "armed_max": 30, "boards": []}
    r = client.post(f"{base}/save", json={"ticker": "NVDA", "op": "above", "price": 150}, headers=LOGIN)
    alert = r.get_json()["alerts"][0]
    assert r.status_code == 200 and r.get_json()["armed"] == 1
    assert ops.setting_changes(alert_store.BOARD)[-1]["by"] == "avo@tailnet.invalid"
    fire(alert, 150.0, 1.0, "")
    assert client.get(base).get_json()["armed"] == 0
    assert client.post(f"{base}/arm", json={"id": alert["id"]}).get_json()["armed"] == 1
    assert client.post(f"{base}/delete", json={"id": alert["id"]}).get_json()["alerts"] == []


def test_the_routes_say_what_is_wrong_and_ask_before_an_alert_that_fires_at_once(client):
    base = "/api/settings/alerts"
    r = client.post(f"{base}/save", json={"ticker": "", "op": "x", "price": None})
    assert r.status_code == 400 and len(r.get_json()["errors"]) == 3
    for press in ("save", "arm", "delete"):
        assert client.post(f"{base}/{press}", json=["x"]).status_code == 400
    assert client.post(f"{base}/arm", json={"id": "nope"}).status_code == 404
    assert client.post(f"{base}/delete", json={"id": ["nope"]}).status_code == 404
    late = {"ticker": "NVDA", "op": "above", "price": 100}
    r = client.post(f"{base}/save", json=late)
    assert r.status_code == 409 and "already true" in r.get_json()["ask"]
    assert client.post(f"{base}/save", json={**late, "sure": "yes"}).status_code == 409      # only a real true
    assert client.post(f"{base}/save", json={**late, "sure": True}).status_code == 200


def test_the_close_comes_from_the_served_prices(monkeypatch):
    from revenuechaser.core import spine_reads
    from revenuechaser.rcdata import read
    monkeypatch.setattr(spine_reads, "latest_market", lambda ts: {"NVDA": {"price": 140.0, "price_session": "2026-12-24"}})
    monkeypatch.setattr(read, "identity", lambda ts: [{"ticker": "NEWCO"}] if ts == ["NEWCO"] else [])
    assert REAL_CLOSE("NVDA") == (True, 140.0, "2026-12-24")
    assert REAL_CLOSE("NEWCO") == (True, None, "") and REAL_CLOSE("NOPE") == (False, None, "")
