"""What Asymmetric Growth writes for v2 (``v2_split``, ``v2_layout``): the head part, the default view with the rail's
fields in parts, the layout; that a shorter figure reads as the exact one; and that v1's payload file stays whole."""
from __future__ import annotations

import copy
import gzip
import html as _html
import json
from pathlib import Path
from random import Random

import pytest

from revenuechaser.app import runners
from revenuechaser.core import reporting_common, v2_envelope
from revenuechaser.module_asymmetric_growth import engine, report, v2_layout, v2_split
from revenuechaser.module_asymmetric_growth.tests.test_ag_cards_pack_1815 import _live_like
from revenuechaser.v2 import validate

RAIL = {"ownership": "13f", "anchor_fy": 2025, "prior_fy": 2024, "model_version": "14:abc", "fiscal_year": 2025}
SHORT = v2_split.short


def _payload(n=60, change=None):
    rnd = Random(1815)
    cards = [{**_live_like(f"T{i:03d}", rnd), **RAIL} for i in range(n)]
    if change:
        change(cards)
    return {"schema": report.PAYLOAD_SCHEMA, "asof": "2026-12-23T08:43:00+00:00", **report.pack_cards(cards),
            "hiring": {"T001": {"count": 9}}}


def _cards_of(view: dict) -> list[dict]:
    """The view's cards: the columns turned back into rows, a card of ``odd`` as null, then v1's own unpacking."""
    rows = [None if str(i) in view["odd"] else list(row) for i, row in enumerate(zip(*view["columns"]))]
    return report.unpack_cards({**view, "rows": rows})


def _close(exact, seen) -> bool:
    """The same value, or the same figure to six digits."""
    if isinstance(exact, dict):
        return list(exact) == list(seen) and all(_close(v, seen[k]) for k, v in exact.items())
    if isinstance(exact, list):
        return len(exact) == len(seen) and all(map(_close, exact, seen))
    if isinstance(exact, float) and isinstance(seen, float):
        return abs(exact - seen) <= abs(exact) * 5.1e-6
    return exact == seen and type(exact) is type(seen)


def test_view_and_parts_hold_every_card_exactly_once():
    payload = _payload(v2_split.ROWS_A_PART + 1)
    before = copy.deepcopy(payload)
    view, parts = v2_split.split(payload)
    assert payload == before, "the payload file's cards are never changed"
    assert [len(p["tickers"]) for p in parts.values()] == [v2_split.ROWS_A_PART, 1]
    assert (view["schema"], view["asof"], view["hiring"]) == (3, payload["asof"], payload["hiring"])
    assert "rows" not in view and view["odd"] == {}
    for card, seen in zip(report.payload_cards(payload), _cards_of(view), strict=True):
        rail = parts[seen.pop("detail_part")]["tickers"][card["ticker"]]
        assert rail == {k: card[k] for k in card if k in v2_split.RAIL_FIELDS}          # exact, in the part
        assert _close({k: v for k, v in card.items() if k not in rail}, seen)           # short, in the view


def test_the_view_names_no_rail_field_and_the_parts_hold_them():
    view, parts = v2_split.split(_payload(3))
    assert not v2_split.RAIL_FIELDS & set(view["keys"])
    [card, *_] = parts["ag-detail-000"]["tickers"].values()
    assert {"inst_holders", "period_ends", "anchor_fy", "dilution_yoy"} <= set(card)


def test_a_card_in_another_shape_stays_whole_and_keeps_its_place():
    def drop_a_key(cards):
        cards[1].pop("index")
    view, _ = v2_split.split(_payload(3, drop_a_key))
    assert list(view["odd"]) == ["1"] and all(column[1] is None for column in view["columns"])
    assert [c["ticker"] for c in _cards_of(view)] == ["T000", "T001", "T002"]


def test_a_card_with_signals_of_another_shape_stops_nothing():
    """The page and the store write come after the split in the job, so a strange card is kept whole, as in the payload."""
    def strange(cards):
        cards[0]["signals"] = ["not a group"]
        cards[1]["signals"][0]["subs"][0].pop("value")
        cards[2]["signals"] = None
    payload = _payload(4, strange)
    view, _ = v2_split.split(payload)
    assert sorted(view["odd"]) == sorted(payload["odd"]) == ["0", "1", "2"]
    assert view["odd"]["0"]["signals"] == ["not a group"]
    assert view["odd"]["0"]["fcf"] == report.payload_cards(payload)[0]["fcf"]


def test_an_earnings_moment_keeps_its_day():
    """Epoch seconds are no figure: 23:00 on 3 Apr 2027 in Amsterdam, cut to six digits, is the next day."""
    def dated(cards):
        cards[0]["earnings_date"] = 1806786000.0
    view, _ = v2_split.split(_payload(2, dated))
    assert _cards_of(view)[0]["earnings_date"] == 1806786000.0


def test_no_cards_give_an_empty_view_and_no_part():
    payload = {"schema": report.PAYLOAD_SCHEMA, "asof": "", **report.pack_cards([])}
    view, parts = v2_split.split(payload)
    assert (view["columns"], view["odd"], parts, _cards_of(view)) == ([], {}, {}, [])


@pytest.mark.parametrize("value, expected", [
    (0.654321987, 0.654322), (0.2, 0.2), (999.0, 999.0), (12345.678, 12345.678), (0.0, 0.0), (None, None), (7, 7),
    (True, True),
    (0.19999999996, 0.19999999996),        # 0.2 would pass a "≥ 20%" it does not reach
    (0.65449999973, 0.6544999997),         # 0.6545 would show 65.5% for 65.4%
    (2025931.9287, 2025931.9287),          # a ratio of two million still shows its two decimals
])
def test_a_figure_keeps_the_digits_that_show_and_compare(value, expected):
    assert SHORT(value) == expected


def test_ten_thousand_figures_show_and_compare_as_the_exact_ones():
    """Every slider step and cap bucket gives the same answer, and every shown text is the same."""
    rnd = Random(23)
    steps = [i * 5 / 100 for i in range(41)] + [i / 2 for i in range(21)] + [round(i * 0.1, 1) for i in range(51)]
    caps = [5e7, 3e8, 2e9, 1e10, 2e11]
    for _ in range(10_000):
        ratio = rnd.choice(steps) + rnd.choice([0, 1, -1]) * 10 ** rnd.uniform(-16, 1)
        near = SHORT(ratio)
        assert [ratio >= t for t in steps] == [near >= t for t in steps], ratio
        assert f"{ratio * 100:.1f}" == f"{near * 100:.1f}" and f"{ratio:.2f}" == f"{near:.2f}", ratio
        usd = rnd.choice([-1, 1]) * 10 ** rnd.uniform(6, 13)
        near = SHORT(usd, dollars=True)
        assert [usd >= t for t in caps] == [near >= t for t in caps], usd
        shown = [f"{v / 1e9:.2f}" if abs(v) >= 1e9 else f"{v / 1e6:.1f}" for v in (usd, near)]
        assert shown[0] == shown[1], usd


def test_a_growth_pair_too_close_to_shorten_keeps_its_order():
    def close(cards):
        subs = cards[0]["signals"][0]["subs"]
        cards[0]["rev_growth"] = subs[0]["value"] = 0.31234561
        subs[1].update(value=[0.31234561, 0.31234559], op="pair", passed=True)
    view, _ = v2_split.split(_payload(2, close))
    assert _cards_of(view)[0]["signals"][0]["subs"][1]["value"] == [0.31234561, 0.31234559]


def test_a_whole_scan_stays_under_the_envelope_and_part_lines():
    """4,000 cards at full precision (3,773 on 23 Dec 2026), so gzip finds as little as in a scan."""
    view, parts = v2_split.split(_payload(4000))
    text = json.dumps(view, **v2_envelope.JSON_ARGS).encode()
    size = len(gzip.compress(text))
    assert v2_envelope.size_verdict("module_asymmetric_growth", size, len(text)) == v2_envelope.OK, (size, len(text))
    assert len(parts) == 14
    for key, part in parts.items():
        size = len(gzip.compress(json.dumps(part, **v2_envelope.JSON_ARGS).encode()))
        assert v2_envelope.part_verdict(key, size) == v2_envelope.OK, (key, size)


def _result(**kw):
    return {"asof": "2026-12-23T08:43:00+00:00", "data_as_of": "2026-12-22", "summary": {"scanned": 2, "tier_3": 1},
            "cards": [], "thresholds": engine.THRESHOLDS, **kw}


def test_the_head_carries_what_v1_shows_outside_the_cards(monkeypatch):
    monkeypatch.setattr(report, "_theme_catalog", lambda: {"ai": "AI"})
    spine = {"built_at": "2026-12-23 04:10 UTC", "source_as_of": "2026-12-22"}
    monkeypatch.setattr(v2_split._universe, "spine_provenance", lambda: spine)
    monkeypatch.setattr(v2_split._universe, "has_market_caps", lambda: True)
    steps = [{"key": "universe", "label": "Universe", "kind": "start", "count": 10},
             {"key": "excluded_types", "label": "Not companies", "kind": "drop", "count": 3},
             {"key": "scored", "label": "Scored", "kind": "result", "count": 7}]
    head = v2_split.head_part(_result(funnel_steps=steps))["ag-head"]
    assert "cards" not in head
    assert (head["last_sync"], head["data_as_of"]) == ("Wednesday, December 23, 2026", "2026-12-22")
    assert (head["thresholds"], head["summary"]["tier_3"]) == (engine.THRESHOLDS, 1)
    assert head["scored"] == {"scored": 7, "screened": 7, "universe": 10}
    assert (head["filters"]["board"], head["filters"]["themes"]) == ("asymmetric_growth", {"ai": "AI"})
    assert (head["old_rows"], head["old_rows_text"]) == (False, None)
    assert head["universe_spine"] == {**spine, "market_caps": True}
    assert head["empty_message"] == report._NO_SCORES_MESSAGE
    json.dumps(head, allow_nan=False)


def test_old_rows_and_an_empty_scan_say_so_in_v1s_words(rawstore_tmp_db):
    old = _result(cards=[{"ticker": "AAA", "model_version": "3:old"}])
    head = v2_split.head_part(old)["ag-head"]
    assert head["old_rows"] is True and head["scored"] is None              # no funnel: v1's universe tile
    assert _html.escape(head["old_rows_text"]) in report.render_asymmetric_growth_hunter_html(old)
    assert v2_split.head_part(_result(no_data_message="No scan yet."))["ag-head"]["empty_message"] == "No scan yet."


def test_the_texts_are_the_pages_own(rawstore_tmp_db):
    page = report.render_asymmetric_growth_hunter_html(_result())
    head = v2_split.head_part(_result())["ag-head"]
    assert [r["signal"] for r in head["methodology"]][:5] == ["—", "Accelerated Growth", "Survival / Runway",
                                                              "Momentum / Volume", "—"]
    assert [r["section"] for r in head["methodology"]][:5] == ["Universe", "Signal 1", None, None, "Scoring"]
    for text in (head["help"], head["methodology_note"], *(r["criteria"] for r in head["methodology"])):
        assert "&" not in text.replace("R&D", "") and "<" not in text
        assert text in v2_split._plain(page)
    for key, text in head["flag_text"].items():
        assert f'  {key}: "{text}"' in page
    # Three pieces as v1 wrote them before the texts moved out of the page, so a changed byte is seen.
    for old in ('<tr><td rowspan="3">Signal 1</td><td>Accelerated Growth</td><td>Revenue growth of at least 20% · ',
                "        <tr><td>Survival / Runway</td><td>Positive free cash flow (FCF) · net debt divided by total ",
                '  inst_pct_over_100: "13F shares above 100% of shares outstanding: the share bases do not match, '
                'held % unknown"\n};'):
        assert old in page


def test_a_dollar_figure_drops_what_never_shows():
    assert SHORT(131_912_345_678.9, dollars=True) == 131_912_000_000.0
    assert SHORT(131_914_999_999.7, dollars=True) == 131_914_999_999.7      # 131.915 would show $131.92B


def test_the_layout_is_one_table_over_the_cards():
    lay = v2_layout.layout()
    [panel] = lay["panels"]
    body = panel["body"]
    assert (lay["head"], body["rowsFrom"], body["rows"]) == ("ag-head", "rows", [])
    assert body["detail"] == {"part": "ag-detail"}
    assert [c["key"] for c in body["columns"]] == [
        "ticker", "total_points", "tier", "price", "market_cap", "rev_growth", "gross_margin", "fcf", "runway_years",
        "growth", "survival", "momentum"]
    assert [c["label"] for c in body["columns"]][-3:] == ["A", "S", "M"]


def test_the_runner_writes_the_payload_whole_and_the_envelope_as_the_view(rawstore_tmp_db, monkeypatch, tmp_path):
    seen, payload = {}, _payload(3)
    monkeypatch.setattr(runners, "ASYMMETRIC_GROWTH_LATEST", tmp_path / "asymmetric_growth_latest.html")
    monkeypatch.setattr(runners, "_write_output", lambda *a, **k: None)
    monkeypatch.setattr(engine, "stored_result", lambda header: _result())
    monkeypatch.setattr(report, "board_payload", lambda result: payload)
    monkeypatch.setattr(reporting_common, "write_board",
                        lambda path, html, data, **kw: seen.update(payload=data, html=html, **kw))
    runners.run_asymmetric_growth(None, no_fetch=True)
    assert seen["payload"] is payload and "rows" in payload
    assert seen["layout"]["title"] == "Asymmetric Growth"
    assert set(seen["extras"]) == {"ag-top", "ag-head", "ag-detail-000"}
    assert "module_asymmetric_growth" in v2_envelope.DEFAULT_VIEW_BOARDS
    schema = json.loads((Path(v2_envelope.__file__).parents[1] / "v2" / "schemas"
                         / "module_asymmetric_growth.schema.json").read_text(encoding="utf-8"))
    assert validate.errors(seen["envelope_data"], schema["properties"]["data"]) == []
