"""#2770 (avo, 23 Dec 2026): a press that says neither Fetch nor Refresh starts nothing and names the two choices."""
from __future__ import annotations

import pytest

from revenuechaser.app import dashboard
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.scripts import board_fetch

UNIVERSE = ("module_asymmetric_growth", "swing", "module_fundamentals")
OWN_REFRESH = ("module_comovement", "module_value_chain", "module_relatedness")
CLI = {"X-RC-Panel": "cli"}


@pytest.fixture
def sent(monkeypatch):
    seen: list = []
    monkeypatch.setattr(dashboard, "_submit", lambda module, params: seen.append((module, params)) or ("", 202))
    monkeypatch.setattr(dashboard, "_busy", lambda *a: None)
    return seen


@pytest.fixture
def client():
    return panel_test_client(dashboard.app)


@pytest.mark.parametrize("body", [{}, {"mode": ""}, {"mode": "refresh"}, {"no_fetch": ""}])
@pytest.mark.parametrize("route", UNIVERSE + OWN_REFRESH)
def test_an_unnamed_press_starts_nothing_and_names_both_presses(client, sent, route, body):
    r = client.post(f"/run/{route}", headers=CLI, data=body)
    assert (r.status_code, sent) == (400, [])
    other = "no_fetch=1" if route in UNIVERSE else f"/run/{route}/refresh"
    assert "mode=fetch" in r.get_json()["error"] and other in r.get_json()["error"]


@pytest.mark.parametrize("route", UNIVERSE + OWN_REFRESH)
def test_mode_fetch_is_the_fetch_the_empty_press_was(client, sent, route):
    assert client.post(f"/run/{route}", headers=CLI).status_code == 400
    assert client.post(f"/run/{route}", headers=CLI, data={"mode": "fetch"}).status_code == 202
    assert sent == [(route, {})]


@pytest.mark.parametrize("flag", ["no_fetch", "refresh_universe"])
@pytest.mark.parametrize("route", UNIVERSE)
def test_a_universe_boards_own_flags_still_name_the_press(client, sent, route, flag):
    assert client.post(f"/run/{route}", data={flag: ""}).status_code == 400
    assert client.post(f"/run/{route}", data={flag: "1"}).status_code == 202
    assert sent == [(route, {flag: True})]


@pytest.mark.parametrize("route", OWN_REFRESH)
def test_a_refresh_flag_on_a_fetch_address_is_no_fetch(client, sent, route):
    """These three have a Refresh address of their own; before, ``no_fetch=1`` here was read past and Fetched."""
    assert client.post(f"/run/{route}", headers=CLI, data={"no_fetch": "1"}).status_code == 400
    assert client.post(f"/run/{route}/refresh", headers=CLI).status_code == 202
    assert sent == [(route, {"no_fetch": True})]


def test_the_nightly_timers_say_fetch_and_are_let_through(client, sent, monkeypatch):
    """What ``board_fetch`` really posts, handed to the real routes."""
    class Answer:
        status_code, text = 400, ""

        def json(self):
            return {"error": "stop here"}

    def post(url, data=None, headers=None, timeout=None):
        assert data["mode"] == "fetch"
        assert client.post(url.removeprefix(board_fetch.DASHBOARD), headers=headers, data=data).status_code == 202
        return Answer()

    monkeypatch.setattr(board_fetch.httpx, "post", post)
    monkeypatch.setattr(board_fetch, "_wait_idle", lambda deadline: [])
    monkeypatch.setattr(board_fetch.ledger, "d01_has_session", lambda *a: True)
    boards = [b for b, route in board_fetch.ROUTES.items() if route in UNIVERSE + OWN_REFRESH]
    for board in boards:
        board_fetch.run(board)
    assert [m for m, _ in sent] == [board_fetch.ROUTES[b] for b in boards] and len(boards) == 5


def test_the_shells_fetch_button_says_fetch(client):
    html = client.get("/").get_data(as_text=True)
    handler = html[html.index("document.getElementById('btn-fetch').addEventListener"):]
    handler = handler[:handler.index("fetchTab(url, body);")]
    assert "new URLSearchParams({mode: 'fetch'})" in handler
    assert handler.count("new URLSearchParams(") == 1, "a second body would drop the mode"
