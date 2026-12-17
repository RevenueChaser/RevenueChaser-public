"""The Settings board's Stock filter card (#2191 PR 2): one switch per board, all off until turned on, each saying
how many stocks it hides today and — for a board whose stored result needs a rebuild — that it takes effect at the
next run."""
from __future__ import annotations

import re

from revenuechaser.core.tests.board_js import assert_scripts_parse
from revenuechaser.core.tests.test_one_escaper_175 import check_page
from revenuechaser.module_settings import control, control_render, report
from revenuechaser.module_settings.tests.test_control_view import NOW, control_nd
from revenuechaser.rcdata import ops, serving
from revenuechaser.rcdata.tests import universe_store

CARD_TEXT = ("Hides small, illiquid stocks: a stock is shown when its market cap is at least $50M or its "
             "20-day average dollar volume is at least $1M (it stays until both fall under $40M / $0.8M). ETFs and "
             "trusts are never hidden. Off on every board until you turn it on.")


def _seed():
    """Two caught stocks (one typed ``etp`` so an operating-only board's filter leaves it out), one kept stock."""
    universe_store.replace([
        {"ticker": "CAUGHT", "name": "Caught Co", "market_cap": 2.0e9, "price": 10.0,
         "security_type": "common"},
        {"ticker": "FUNDISH", "name": "Fundish Co", "market_cap": 2.0e9, "price": 10.0,
         "security_type": "etp"},
        {"ticker": "KEPT", "name": "Kept Inc", "market_cap": 2.0e9, "price": 10.0,
         "security_type": "common"},
    ])
    universe_store.my_list([
        {"ticker": "CAUGHT", "kind": "stock", "name": "Caught Co", "stock_filter_pass": False},
        {"ticker": "FUNDISH", "kind": "stock", "name": "Fundish Co", "stock_filter_pass": False},
        {"ticker": "KEPT", "kind": "stock", "name": "Kept Inc", "stock_filter_pass": True},
    ])


def _card(html: str) -> str:
    start = html.index('id="sec-stock-filter"')
    return html[start:html.index('id="ffilter"', start)]


def _button(card: str, board: str) -> str:
    m = re.search(rf'<button[^>]*data-board="{board}"[^>]*>.*?</button>', card, re.S)
    assert m is not None, board
    return m.group(0)


def test_build_has_ten_stock_filter_rows_all_off_by_default(rawstore_tmp_db):
    view = control.build(control_nd(), now=NOW, switches=lambda: {})
    rows = view["stock_filter"]
    assert [r["board"] for r in rows] == list(ops.STOCK_FILTER_BOARDS)
    assert [r["name"] for r in rows] == [f"stock-filter-{b}" for b in ops.STOCK_FILTER_BOARDS]
    assert [r["label"] for r in rows] == [
        "Asymmetric Growth", "Co-movement", "Financials", "Fundamentals", "Relatedness",
        "Sector Rotation", "Swing Potential", "Value Chain", "Welcome", "News"]
    assert len(rows) == 10 and all(r["on"] is False for r in rows)
    assert {r["board"] for r in rows if r["next_run"]} == {"comovement", "relatedness", "value_chain"}
    assert all(r["hides"] == 0 for r in rows), "no spine: zero hidden, never a crash"


def test_stock_filter_card_has_ten_off_toggles_with_today_counts_and_next_run(rawstore_tmp_db):
    _seed()
    view = control.build(control_nd(), now=NOW)
    rows = {r["board"]: r for r in view["stock_filter"]}
    # Caught: CAUGHT (common) and FUNDISH (etp). Operating-only boards screen the etp out; Co-movement's stock view and
    # the all-types boards see both.
    op_only = {"asymmetric_growth", "financials", "fundamentals", "relatedness", "swing_potential", "value_chain",
               "welcome"}
    for board in ops.STOCK_FILTER_BOARDS:
        assert rows[board]["hides"] == (1 if board in op_only else 2), board
    card = _card(control_render.render_fetch(view))
    assert CARD_TEXT in card
    assert re.findall(r'data-board="([^"]+)"', card) == list(ops.STOCK_FILTER_BOARDS)
    assert card.count('data-job="stockfilter"') == 10
    assert card.count('data-on="0"') == 10 and 'data-on="1"' not in card
    assert card.count('aria-pressed="false"') == 10 and 'aria-pressed="true"' not in card
    assert card.count("hides 1 today") == 7 and card.count("hides 2 today") == 3
    assert card.count("takes effect at the next run") == 3
    for board in ops.STOCK_FILTER_BOARDS:
        button = _button(card, board)
        assert f'data-name="stock-filter-{board}"' in button
        assert (board in ("comovement", "relatedness", "value_chain")) == (
            "takes effect at the next run" in button), board


def test_stock_filter_card_shows_a_switch_that_is_on(rawstore_tmp_db):
    _seed()
    ops.switch_set("stock-filter-news", True, by="avo")
    view = control.build(control_nd(), now=NOW)
    assert next(r for r in view["stock_filter"] if r["board"] == "news")["on"] is True
    card = _card(control_render.render_fetch(view))
    button = _button(card, "news")
    assert 'data-on="1"' in button and 'aria-pressed="true"' in button
    assert "<b>News: on</b>" in button and "hides 2 today" in button
    assert card.count('data-on="0"') == 9 and card.count('data-on="1"') == 1


def test_stock_filter_view_shows_zero_hidden_when_the_spine_cannot_be_read(monkeypatch):
    def refuse(*a, **k):
        raise RuntimeError("no spine")
    monkeypatch.setattr(serving, "open_read", refuse)
    rows = control.stock_filter_view({})
    assert len(rows) == 10 and all(r["hides"] == 0 and r["on"] is False for r in rows)


def test_the_page_with_the_stock_filter_card_keeps_its_one_escaper_and_scripts(tmp_path, rawstore_tmp_db):
    _seed()
    html = report.render_settings_dashboard({"newdata": control_nd()})
    assert CARD_TEXT in html
    check_page(html)
    assert_scripts_parse(html, tmp_path)


def test_an_unreadable_switch_store_shows_the_state_as_not_known():
    rows = control.stock_filter_view(None)
    assert all(r["on"] is None for r in rows)
    card = control_render._stock_filter({"stock_filter": rows})
    assert card.count(" disabled ") == 10 and card.count(": not known</b>") == 10
