"""The Watch lists board's drag and drop and the "+" on a section heading, in a real browser.

Watchlists overhaul plan v6, PR 1 step 2 and PR 5 step 22 (A21).

A1: a row dropped above another row of its own section takes that place. A2: a row dropped into another section
moves there, at the place of the line. A3: a sorted view shows no grip (it is not avo's order), and a third click on
the sorted column gives his order and the grips back. The drag is the page's own HTML5 events (dragstart, dragover, drop) fired on
the grip and the rows, so what is checked is the board's script, and the order is read back from the store.

Until 11 Dec 2026 the dragover handler read an undefined ``COLS`` and threw, so no drop line was drawn and every
drop did nothing; these tests were pushed red before the fix.
"""
from __future__ import annotations

import os

import pytest

from .harness.cdp_browser import Page, find_chrome
from .harness.shared import store_of

CLI = {"X-RC-Panel": "cli"}


@pytest.fixture(scope="module")
def chrome():
    path = find_chrome()
    if path is None:
        msg = "no Chrome/Chromium for the watch-list drag: set RC_CHROME or install chromium"
        if os.environ.get("CI", "").lower() == "true":
            pytest.fail(msg + " (a skip on CI would leave the check unenforced)")
        pytest.skip(msg)
    return path


@pytest.fixture
def browser(chrome):
    with Page(chrome) as page:
        yield page


def _seed(dashboard) -> str:
    """A list "Growth" with two headings: Chips (NVDA, AMD, AVGO) and Cloud (MSFT, AMZN)."""
    c = dashboard.client
    r = c.post("/api/watchlists/new", json={"name": "Growth"}, headers=CLI)
    assert r.status_code == 200, r.text
    list_id = r.json()["list_id"]
    for name in ("Chips", "Cloud"):
        assert c.post(f"/api/watchlists/{list_id}/section/add", json={"name": name}, headers=CLI).status_code == 200
    for section, syms in (("chips", ["NASDAQ:NVDA", "NASDAQ:AMD", "NASDAQ:AVGO"]),
                          ("cloud", ["NASDAQ:MSFT", "NASDAQ:AMZN"])):
        for sym in syms:
            r = c.post(f"/api/watchlists/{list_id}/symbol/add", json={"symbol": sym, "section_id": section},
                       headers=CLI)
            assert r.status_code == 200, r.text
    return list_id


def _order(dashboard, list_id: str) -> dict[str, list[str]]:
    from revenuechaser.module_watchlists import store
    with store_of(dashboard):
        out: dict[str, list[str]] = {}
        for item in store.items(list_id):
            out.setdefault(item["section_id"], []).append(item["symbol"])
        return out


def _drag(browser, sym: str, onto: str) -> None:
    """Lift ``sym`` by its grip, hold it over the upper half of ``onto``'s row and drop it there. An error a
    handler throws is kept on ``window.__wlErr``, since a listener's throw never reaches dispatchEvent's caller."""
    browser.eval("""(function(sym, onto){
      window.__wlErr = null;
      window.addEventListener('error', function(e){ window.__wlErr = String(e.message); });
      var grip = document.querySelector('tr.wl-row[data-sym="' + sym + '"] .wl-grip');
      var row = document.querySelector('tr.wl-row[data-sym="' + onto + '"]');
      var dt = new DataTransfer(), box = row.getBoundingClientRect();
      function fire(el, type){
        el.dispatchEvent(new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: dt,
                                              clientX: box.left + 8, clientY: box.top + 2}));
      }
      fire(grip, 'dragstart');
      fire(row.cells[0], 'dragover');
      var line = document.querySelector('tr.dropline');
      fire(line || row.cells[0], 'drop');
      fire(grip, 'dragend');
    })(%r, %r)""" % (sym, onto))


def _open(dashboard, browser, list_id: str) -> None:
    browser.emulate(1187, 900, scheme="dark")
    browser.open(f"{dashboard.url}/view/module_watchlists?list={list_id}",
                 ready="!!document.querySelector('tr.wl-row .wl-grip')")


def test_a1_a_row_dropped_above_another_in_its_section_takes_its_place(dashboard, browser):
    list_id = _seed(dashboard)
    _open(dashboard, browser, list_id)
    _drag(browser, "NASDAQ:AVGO", "NASDAQ:NVDA")
    browser.wait_for("document.querySelector('tr.wl-row').getAttribute('data-sym') === 'NASDAQ:AVGO'")
    assert browser.eval("window.__wlErr") is None
    assert _order(dashboard, list_id) == {"chips": ["NASDAQ:AVGO", "NASDAQ:NVDA", "NASDAQ:AMD"],
                                          "cloud": ["NASDAQ:MSFT", "NASDAQ:AMZN"]}


def test_a2_a_row_dropped_into_another_section_moves_there(dashboard, browser):
    list_id = _seed(dashboard)
    _open(dashboard, browser, list_id)
    _drag(browser, "NASDAQ:AMD", "NASDAQ:MSFT")
    browser.wait_for("document.querySelector('tr.wl-row[data-sym=\"NASDAQ:AMD\"]').getAttribute('data-sec')"
                     " === 'cloud'")
    assert browser.eval("window.__wlErr") is None
    assert _order(dashboard, list_id) == {"chips": ["NASDAQ:NVDA", "NASDAQ:AVGO"],
                                          "cloud": ["NASDAQ:AMD", "NASDAQ:MSFT", "NASDAQ:AMZN"]}


def test_a3_a_sorted_view_has_no_grip_and_the_third_click_gives_the_order_back(dashboard, browser):
    list_id = _seed(dashboard)
    _open(dashboard, browser, list_id)
    click = "document.querySelector('#wl-head th[data-col=\"t\"] button').click()"
    grips = "document.querySelectorAll('tr.wl-row .wl-grip').length"
    browser.eval(click)
    assert browser.eval(grips) == 0
    browser.eval(click)
    assert browser.eval(grips) == 0
    browser.eval(click)
    assert browser.eval(grips) == 5
    assert browser.eval("document.querySelectorAll('#wl-head th[aria-sort]').length") == 0


def test_a21_the_plus_on_a_section_heading_points_the_add_box_at_that_section(dashboard, browser):
    """Plan v6 step 22: before it, every add landed in the first section."""
    list_id = _seed(dashboard)
    _open(dashboard, browser, list_id)
    browser.eval("document.querySelector('tr.wl-sec[data-sec=\"cloud\"] [data-sec-into]').click()")
    assert browser.eval("document.getElementById('wl-into').textContent") == "Cloud"
    browser.eval("""(function(){
      var box = document.getElementById('wl-q');
      box.value = 'NASDAQ:GOOGL';
      box.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    })()""")
    browser.wait_for("!!document.querySelector('tr.wl-row[data-sym=\"NASDAQ:GOOGL\"]')")
    assert _order(dashboard, list_id)["cloud"] == ["NASDAQ:MSFT", "NASDAQ:AMZN", "NASDAQ:GOOGL"]
