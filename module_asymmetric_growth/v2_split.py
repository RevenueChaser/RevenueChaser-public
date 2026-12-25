"""What the Asymmetric Growth board writes for v2 beside v1's page: the head part, and the envelope's default view with
the rail's fields in parts (claude-coordinator ``repos/revenuechaser/board_asymmetric_growth/plans/2026-12-23_1848_
claude-a_v2-asymmetric-growth-board-plan.md``, PR A). The payload file v1 reads is not touched: only the envelope is
split.

The payload's cards were 627 kB gzip on 23 Dec 2026 (3,773 cards), over the envelope's 300 kB line, and 463 kB without
the rail's fields: most of it is the last digits of a dozen figures a card, which no screen shows. So the view writes a
figure with the fewest digits that show and compare the same (:func:`short`), and packs the cards by column.
"""
from __future__ import annotations

import math

from revenuechaser.core import funnel as funnel_mod
from revenuechaser.core import universe as _universe
from revenuechaser.core.html_safe import plain as _plain
from revenuechaser.core.reporting_common import filters_meta
from revenuechaser.module_asymmetric_growth import engine, report

HEAD_PART = "ag-head"
#: The stem of the parts that hold a card's rail fields: ``ag-detail-000``, ``ag-detail-001``, …
DETAIL_PART = "ag-detail"
#: Cards a part. The largest was 19.4 kB gzip on 23 Dec 2026; a part's warn line is 50 kB (``core/v2_envelope``).
ROWS_A_PART = 300
#: The form of the view: 3 = packed as ``report.pack_cards`` does (2), with ``columns`` in place of ``rows``.
VIEW_SCHEMA = 3
#: The card fields only the detail rail reads, or none: they stay out of the view, whole and exact, in the parts.
#: ``tech_breakthrough`` and ``dilution_warning`` are recounted from the thresholds by every client, as on v1's page.
RAIL_FIELDS = frozenset({
    "anchor_fy", "basis", "dilution_warning", "dilution_yoy", "fiscal_year", "inst_buy_flow", "inst_exited",
    "inst_holders", "inst_new", "inst_ownership_pct", "inst_sell_flow", "inst_shares", "inst_shares_delta_pct",
    "model_version", "ownership", "period_ends", "prior_fy", "source", "tech_breakthrough", "us_listed"})

#: The card's dollar figures, shown as $131.91B: past a million their digits below it never show.
DOLLARS = frozenset({"market_cap", "fcf"})


def head_part(result: dict | None) -> dict:
    """``{"ag-head": ...}``: what v1's page shows outside the cards, its texts as plain text."""
    result = result or {}
    cards = result.get("cards") or []
    old_rows = engine.scored_before(cards)
    head = {k: v for k, v in result.items() if k != "cards"}
    steps = funnel_mod.from_dict(result.get("funnel_steps"))
    scored = None
    if not funnel_mod.validate(steps):          # the same three figures as v1's first tile
        start = steps[0]["count"]
        excluded = sum(st["count"] for st in steps if st["key"] == "excluded_types")
        scored = {"scored": steps[-1]["count"], "screened": start - excluded, "universe": start}
    head.update(
        filters=filters_meta("asymmetric_growth", earnings_mode="filter", themes=report._theme_catalog()),
        last_sync=report._fmt_date(result.get("asof") or ""),
        scored=scored,
        empty_message=result.get("no_data_message") or report._NO_SCORES_MESSAGE,
        old_rows=old_rows,
        old_rows_text=report.OLD_ROWS_TEXT if old_rows else None,
        selection_version=engine.SELECTION_VERSION,
        signal_names=engine.SIGNAL_NAMES,
        flag_text=report.FLAG_TEXT,
        help=_plain(report.HELP),
        methodology=[{"section": section, "signal": signal, "criteria": _plain(criteria)}
                     for section, signal, criteria in report.methodology()],
        methodology_note=_plain(report.METHODOLOGY_NOTE),
    )
    if (spine := _universe.spine_provenance()) is not None:
        head["universe_spine"] = {**spine, "market_caps": _universe.has_market_caps()}
    return {HEAD_PART: head}


def short(value, dollars: bool = False):
    """``value`` with the fewest digits that show and compare the same: six at least, and as many as reach the fourth
    decimal (``dollars`` of a million or more: the million).

    A result that ends in 0 or 5 gets one more digit. A rounding never moves a figure past a point on its own grid, only
    onto it, and every threshold a slider step or a filter bucket sets, and every half-way point between two shown
    texts, is a number that ends there: none of those comparisons and no shown text changes.
    """
    if not isinstance(value, float) or not math.isfinite(value) or value == 0:
        return value
    place = math.floor(math.log10(abs(value)))
    for digits in range(max(6, place - 5 if dollars and abs(value) >= 1e6 else place + 5), 17):
        text = f"{value:.{digits - 1}e}"
        if float(text) == value or text.split("e")[0][-1] not in "05":
            return float(text)
    return value


def _view_card(card: dict) -> dict:
    """The card without the rail's fields, its figures short (``earnings_date`` is a moment, not a figure). Exact when a
    short pair (this year's growth against last year's) would compare the other way, or when ``signals`` have a shape
    ``report.pack_cards`` keeps whole."""
    view = {k: v for k, v in card.items() if k not in RAIL_FIELDS}
    try:
        return _short_card(view)
    except (AttributeError, KeyError, TypeError):
        return view


def _short_card(view: dict) -> dict:
    out = {k: v if k in ("signals", "earnings_date") else short(v, k in DOLLARS) for k, v in view.items()}
    if "signals" not in view:
        return out
    groups = []
    for group in view["signals"]:
        subs = []
        for sub in group["subs"]:
            value = sub["value"]
            if isinstance(value, (list, tuple)):
                pair = [short(v) for v in value]
                if None not in pair and len(pair) == 2 and (pair[0] > pair[1]) != (value[0] > value[1]):
                    return view
                value = pair
            subs.append({**sub, "value": short(value, sub.get("param") in DOLLARS)})
        groups.append({**group, "subs": subs})
    return {**out, "signals": groups}


def split(payload: dict, cards: list[dict] | None = None) -> tuple[dict, dict]:
    """The envelope's default view of the board's payload, and its ``ag-detail-<nnn>`` parts.

    ``cards`` are the payload's, when the caller has them unpacked. A card's ``detail_part`` names the part with its
    :data:`RAIL_FIELDS`: ``{"tickers": {TICKER: {field: value}}}``, fetched on the first click of a row in it.
    ``columns[j][i]`` is card ``i``'s ``keys[j]``; a card kept whole in ``odd`` has null in every column.
    """
    cards = report.payload_cards(payload) if cards is None else cards
    parts: dict = {}
    views = []
    for i, card in enumerate(cards):
        key = f"{DETAIL_PART}-{i // ROWS_A_PART:03d}"
        parts.setdefault(key, {"tickers": {}})["tickers"][card["ticker"]] = {
            k: v for k, v in card.items() if k in RAIL_FIELDS}
        views.append({**_view_card(card), "detail_part": key})
    packed = report.pack_cards(views, vocab_fields=(*report.VOCAB_FIELDS, "detail_part"))
    blank = [None] * len(packed["keys"])
    columns = [list(column) for column in zip(*(row or blank for row in packed.pop("rows")))]
    rest = {k: v for k, v in payload.items() if k not in packed and k != "rows"}
    return {**rest, **packed, "schema": VIEW_SCHEMA, "columns": columns}, parts


def one(view: dict, ticker: str) -> dict | None:
    """One card out of :func:`split`'s view, in the same packed shape with one row, so the board's own reader unpacks it.
    Of ``vocab`` and ``signal_shapes`` only what the card points to stays. None when the view has no such card."""
    keys = view["keys"]
    tickers = view["columns"][keys.index("ticker")] if "ticker" in keys else []
    at = next((i for i, name in enumerate(tickers) if name == ticker), None)
    packed = {"schema": view["schema"], "keys": keys, "signal_copies": view["signal_copies"]}
    if "hiring" in view:
        packed["hiring"] = {ticker: view["hiring"][ticker]} if ticker in view["hiring"] else {}
    if at is None:
        odd = next((card for card in view["odd"].values() if card.get("ticker") == ticker), None)
        return odd and {**packed, "vocab": {}, "signal_shapes": [], "columns": [[None] for _ in keys], "odd": {"0": odd}}
    row = {key: column[at] for key, column in zip(keys, view["columns"])}
    vocab = {key: [words[row[key]]] for key, words in view["vocab"].items()}
    shapes = []
    if "signals" in row:
        shapes = [view["signal_shapes"][row["signals"][0]]]
        row["signals"] = [0, *row["signals"][1:]]
    return {**packed, "vocab": vocab, "signal_shapes": shapes, "odd": {},
            "columns": [[0] if key in vocab else [row[key]] for key in keys]}
