"""#1815: the Asymmetric Growth payload packs its cards (rows + vocabularies), and both restores give the cards back.

The live 3,530 cards were 10.4 MB of JSON text, 59 % of it the same nine rule rows repeated on every card. Packed,
a rule's label, unit, threshold, op and param sit once in ``signal_shapes``; a row value that copies a card field is
not written twice; repeated lists (``index``, ``gics``, ``theme_ids`` ...) sit once in ``vocab``. Every card must come
back equal, in Python (``unpack_cards``) and on the page (``rcAgCards``), or the board would show something else.
"""
from __future__ import annotations

import json
import random

from revenuechaser.core.tests.board_js import run_board_js
from revenuechaser.module_asymmetric_growth import report
from revenuechaser.module_asymmetric_growth.tests.test_ag_payload_route_380 import _card, _result


def _live_like(ticker, rnd):
    """A card shaped like the live ones: copied values, a pair, null passes, the two optional rule keys."""
    card = _card(ticker, rnd=rnd, flags=rnd.choice([[], ["debt_inferred_none"]]),
                 period_ends={"basis": "TTM", "revenue": ["2026-10-31", "2025-10-31"], "inst_13f": ["2026 Q2"]},
                 gics=["Technology", "Software & Services"], theme_ids=["emb-1:c24"] if rnd.random() < 0.5 else [])
    growth, survival, momentum = card["signals"]
    rev, acc, gm = growth["subs"]
    rev.update(value=card["rev_growth"], suspicious=rnd.random() < 0.2, passed=rnd.choice([True, False, None]))
    acc.update(value=[card["rev_growth"], rnd.uniform(-1, 1)], op="pair", passed=rnd.choice([True, False]))
    gm.update(value=card["gross_margin"])
    fcf, nda, runway = survival["subs"]
    fcf.update(value=card["fcf"])
    nda.update(value=None, passed=None)                         # an unknown input: no value, not passed, not known
    runway.update(value=card["runway_years"], not_needed=True, passed=None)
    momentum["subs"][2].update(value=True, op="bool", passed=True)
    for g in card["signals"]:
        g["passed"] = sum(1 for s in g["subs"] if s["passed"] is True)
        g["known"] = sum(1 for s in g["subs"] if s["passed"] is not None)
    return card


def _cards(n=60):
    rnd = random.Random(1815)
    return [_live_like(f"T{i:03d}", rnd) for i in range(n)]


def test_pack_then_unpack_gives_every_card_back():
    cards = _cards()
    packed = report.pack_cards(cards)
    assert packed["odd"] == {}                                   # all in the usual shape: none kept whole
    assert report.unpack_cards(packed) == cards
    assert json.loads(json.dumps(packed)) == packed               # JSON-ready, as the gzip file stores it


def test_rule_text_and_copied_values_are_written_once():
    cards = _cards()
    text = json.dumps(report.pack_cards(cards), ensure_ascii=False)
    assert text.count('"rev_growth rule"') == 1                  # the rule's label: once, in signal_shapes
    assert text.count('"S&P 500"') == 1                          # a repeated list: once, in vocab
    plain = json.dumps(cards, ensure_ascii=False)
    assert len(text) < len(plain) / 2
    # A copied value is not in the signals part of a row (the card's own field holds it).
    packed = report.pack_cards(cards)
    at = packed["keys"].index("signals")
    assert all(cards[i]["fcf"] not in row[at][2:] for i, row in enumerate(packed["rows"]))


def test_a_card_in_another_shape_is_kept_whole():
    cards = _cards(4)
    odd_keys = dict(cards[1])
    odd_keys.pop("index")                                          # other keys than the first card
    wrong_count = json.loads(json.dumps(cards[2]))
    wrong_count["signals"][0]["passed"] = 0 if wrong_count["signals"][0]["passed"] else 1
    bool_count = json.loads(json.dumps(cards[3]))
    bool_count["signals"][1]["known"] = float(bool_count["signals"][1]["known"])   # equal in Python, not the same JSON
    cards = [cards[0], odd_keys, wrong_count, bool_count]
    packed = report.pack_cards(cards)
    assert sorted(packed["odd"]) == ["1", "2", "3"] and packed["rows"][0] is not None
    assert report.unpack_cards(packed) == cards


def test_no_cards_packs_to_no_rows():
    packed = report.board_payload(_result([]))
    assert packed["schema"] == report.PAYLOAD_SCHEMA and packed["rows"] == []
    assert report.payload_cards(packed) == []
    assert report.payload_cards({"asof": "", "cards": [{"ticker": "OLD"}]}) == [{"ticker": "OLD"}]   # schema 1


def test_the_page_restores_the_same_cards(tmp_path, rawstore_tmp_db):
    cards = _cards(25)
    result = _result(cards)
    payload = report.board_payload(result)
    want = report.payload_cards(payload)
    assert [c["ticker"] for c in want] == [c["ticker"] for c in cards]
    html = report.render_asymmetric_growth_hunter_html(result)
    log = run_board_js(html, "console.log(JSON.stringify({data: DATA}));", tmp_path, payload=payload)
    assert log["data"] == want


def test_the_page_draws_the_same_grid_from_both_forms(tmp_path, rawstore_tmp_db):
    """The v1 page looks the same: its grid HTML from the packed payload equals the one from the old ``cards``."""
    result = _result(_cards(25))
    html = report.render_asymmetric_growth_hunter_html(result)
    packed = report.board_payload(result)
    old = {"asof": packed["asof"], "cards": report.payload_cards(packed)}
    tail = "setTier('all');\nconsole.log(JSON.stringify({grid: _els['grid'].innerHTML, count: _els['count'].textContent}));"
    assert run_board_js(html, tail, tmp_path, payload=packed) == run_board_js(html, tail, tmp_path, payload=old)
