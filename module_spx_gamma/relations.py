"""Greek Relations engine — how the greeks interact, sign-aware and data-driven.

This module answers the "if X then Y" questions about gamma/greek mechanics that
the Northstar report makes concrete, using the current snapshot's actual signs
(not hardcoded claims):

- Gamma  : spot vs gamma-flip position -> dampening vs amplifying regime.
- Vanna  : sign of net vanna -> what dealer does when IV rises.
- Charm  : sign of net charm -> mechanical buy/sell pressure toward expiry.
- Vomma  : second-order vega-vs-IV sensitivity (always framed as a caveat).

Each greek yields a headline and an explanation, both in English (the board is
English; avo, 19 Nov 2026). The engine only reports what the data says;
unavailable values degrade to "unknown".
"""
from __future__ import annotations

from .charm_pin import MODE_DIRECTIONALIZED_VOLUME, charm_direction, charm_sign_caveat, net_charm, net_vanna


def _fmt_usd(v) -> str:
    if v is None:
        return "N/A"
    a = abs(v)
    sign = "+" if v >= 0 else "-"
    if a >= 1e12:
        return f"{sign}${a / 1e12:,.2f}T"
    if a >= 1e9:
        return f"{sign}${a / 1e9:,.2f}B"
    if a >= 1e6:
        return f"{sign}${a / 1e6:,.2f}M"
    if a >= 1e3:
        return f"{sign}${a / 1e3:,.1f}K"
    return f"{sign}${a:,.0f}"


def _band_value(envelope: dict | None, kind: str) -> dict | None:
    if not envelope:
        return None
    band = envelope.get(kind)
    if not band:
        return None
    return {
        "range": f"{band['lo']:,.0f}–{band['hi']:,.0f}",
        "net_gex": _fmt_usd(band["net_gex"]),
        "per_25pt": _fmt_usd(band["per_25pt"]).lstrip("+") if band.get("per_25pt") is not None else "N/A",
    }


def greek_relations(snapshot: dict) -> list[dict]:
    """Return per-greek relation cards (headline and explanation)."""
    spot = snapshot.get("current_level")
    detail = snapshot.get("regime_detail") or {}
    flip = (snapshot.get("levels") or {}).get("regime_threshold")
    # The regime wording quotes spot and flip, so it is only said when both exist (G2).
    state = detail.get("state") if (spot is not None and flip is not None) else "unknown"
    flip_pct = ((flip - spot) / spot * 100) if (flip is not None and spot) else None

    spot_expo = snapshot.get("spot_exposures", [])
    # The day's mode: a chain day has OI fields only, so volume would read 0.0 "Long vanna" (M3 5-A).
    v_mode = snapshot.get("vanna_mode") or MODE_DIRECTIONALIZED_VOLUME
    c_mode = snapshot.get("charm_mode") or MODE_DIRECTIONALIZED_VOLUME
    # Rows without a vanna value are no data, not a zero, as the charm sum below (#2259 F6).
    vanna_vals = [v for v in (net_vanna(r, v_mode) for r in spot_expo) if v is not None]
    net_v = sum(vanna_vals) if vanna_vals else None
    # Rows without a charm value are no data, not a zero (review N1). On a UW day this is the Charm card's Live
    # charm; on a chain day it is the OI sum (the card's Positioning), the card's Live leg being absent.
    charm_vals = [v for v in (net_charm(r, c_mode) for r in spot_expo) if v is not None]
    net_c = sum(charm_vals) if charm_vals else None

    strike_rows = snapshot.get("strike_exposures", [])
    # Rows without a delta are no data, not a zero, as the Charm sum (M3 5-B, 12.2-F7).
    delta_vals = [r["net_delta"] for r in strike_rows if r.get("net_delta") is not None]
    net_delta = sum(delta_vals) if delta_vals else None

    envelope = snapshot.get("gex_envelope")

    cards = []

    # ── Gamma ──
    if state == "long":
        gamma_head = "Positive gamma — dampening regime"
        gamma_effect_en = (
            f"Spot {spot:,.0f} sits above the gamma flip {flip:,.0f} "
            f"({flip_pct:+.1f}%). Dealers trade AGAINST the move: they sell rallies "
            "and buy dips, which damps volatility."
        )
    elif state == "short":
        gamma_head = "Negative gamma — amplifying regime"
        gamma_effect_en = (
            f"Spot {spot:,.0f} sits below the gamma flip {flip:,.0f} "
            f"({flip_pct:+.1f}%). Dealers trade WITH the move: they sell into weakness "
            "and buy into strength, which accelerates moves."
        )
    elif state == "at_flip":
        gamma_head = "Gamma — spot is at the flip"
        gamma_effect_en = (f"Spot {spot:,.0f} sits on the gamma flip {flip:,.0f}: dealer hedging "
                           "changes sign here, so neither damping nor amplifying dominates.")
    else:
        gamma_head = "Gamma — regime unknown"
        gamma_effect_en = "Insufficient data to determine the gamma regime."
    cards.append({
        "greek": "Gamma",
        "symbol": "Γ",
        "headline": gamma_head,
        "english": gamma_effect_en,
        # The UW greek-exposure sum, not dollars (#2259 F1, owner's A 18 Dec 2026: keep the unit, name it).
        "row": [("Net dealer Γ (UW units)", _fmt_usd(snapshot.get("net_gamma_total")).replace("$", ""),
                 {"long": "Long", "short": "Short"}.get(state, "N/A"))],
    })

    # ── Vanna ──
    if net_v is None:
        vanna_head = "Vanna — unknown"
        vanna_en = "No net vanna data available."
        vanna_row = ("Net Vanna", "N/A", "N/A")
    elif net_v < 0:
        vanna_head = "Short vanna — IV spikes cushion downside"
        vanna_en = (
            f"Net vanna is {_fmt_usd(net_v)}. If IV jumps, dealer delta FALLS, so "
            "dealers BUY stock to re-hedge — an IV spike puts a cushion under the move."
        )
        vanna_row = ("Net Vanna", _fmt_usd(net_v), "Short")
    else:
        vanna_head = "Long vanna — IV spikes pressure lower"
        vanna_en = (
            f"Net vanna is {_fmt_usd(net_v)}. If IV jumps, dealer delta RISES, so "
            "dealers SELL stock to re-hedge — an IV spike adds fuel to the downside."
        )
        vanna_row = ("Net Vanna", _fmt_usd(net_v), "Long")
    cards.append({
        "greek": "Vanna",
        "symbol": "Vanna",
        "headline": vanna_head,
        "english": vanna_en,
        "row": [vanna_row],
    })

    # ── Charm ──
    from .normalize import day_source   # as summary.build_summary: normalize imports summary
    chain = day_source(snapshot) == "chain"
    charm_sign = "Positive" if (net_c or 0) > 0 else "Negative"
    charm_way = charm_direction(net_c, chain)
    if net_c is None:
        charm_head = "Charm — unknown"
        charm_en = "No net charm data available."
        charm_row = ("Net Charm", "N/A", "N/A")
    elif charm_way == "Buy pressure":
        charm_head = f"{charm_sign} charm — mechanical buying into the close"
        charm_en = (
            f"Net charm is {_fmt_usd(net_c)}. As expiry approaches, dealer delta decays; "
            "dealers mechanically BUY back toward the close (pin-side pressure)."
        )
        charm_row = ("Net Charm", _fmt_usd(net_c), charm_way)
    elif net_c == 0:
        charm_head = "Flat charm — no mechanical pressure into the close"
        charm_en = "Net charm sums to zero: time decay leaves dealer delta unchanged, so it forces no hedge either way."
        charm_row = ("Net Charm", _fmt_usd(net_c), charm_way)
    else:
        charm_head = f"{charm_sign} charm — mechanical selling into the close"
        charm_en = (
            f"Net charm is {_fmt_usd(net_c)}. As expiry approaches, dealer delta builds; "
            "dealers mechanically SELL toward the close."
        )
        charm_row = ("Net Charm", _fmt_usd(net_c), charm_way)
    if net_c is not None:
        charm_en = f"{charm_en} {charm_sign_caveat(chain)}"
    cq = snapshot.get("charm_qualification") or {}
    cards.append({
        "greek": "Charm",
        "symbol": "Charm",
        "headline": charm_head,
        "english": charm_en,
        "row": [
            charm_row,
            (cq.get("label", "Charm Peak"), f"${cq.get('strike'):,.0f}" if cq.get("strike") else "N/A",
             f"{cq.get('distance_pct_from_spot', 0) * 100:+.1f}% from spot" if cq.get("distance_pct_from_spot") is not None else ""),
        ],
    })

    # ── Delta / DEX ──
    if net_delta is None:
        dex_head = "Net Delta — unknown"
        dex_en = "No net delta data available."
    elif net_delta == 0:
        # Neutral, as the Delta summary card (summary.py delta_card) (M3 5-B, 12.2-F7).
        dex_head = "Net delta neutral"
        dex_en = f"Net dealer delta is {_fmt_usd(net_delta)} — no structural lean."
    else:
        dex_head = "Net delta " + ("bullish lean" if net_delta > 0 else "bearish lean")
        dex_en = f"Net dealer delta is {_fmt_usd(net_delta)} — a {'bullish' if net_delta > 0 else 'bearish'} structural lean."
    cards.append({
        "greek": "Delta",
        "symbol": "Δ",
        "headline": dex_head,
        "english": dex_en,
        "row": [("Net DEX", _fmt_usd(net_delta), "All strikes")],
    })

    # ── Vol / VIX (A9: the reports' fifth relation) ──
    vix = snapshot.get("vix") or {}
    v_spot, v3m, mode = vix.get("vix"), vix.get("vix3m"), vix.get("term_mode")
    if v_spot is None:
        vol_head, vol_en = "Vol / VIX — unknown", "No VIX family stored for this day."
    else:
        vol_head = {"contango": "VIX in contango — calm term structure",
                    "backwardation": "VIX in backwardation — vol stress",
                    "front backwardation": "VIX in front backwardation — first sign of near-term stress",
                    "flat": "VIX term structure is flat"}.get(mode, "VIX term structure — no data")
        vol_en = (f"VIX {v_spot:.2f} against VIX3M {v3m:.2f}: the term structure is {'flat' if mode == 'flat' else f'in {mode}'}. "
                  if v3m is not None else f"VIX {v_spot:.2f}; term structure {mode or 'n/a'}. ")
        # The vanna side is the Vanna card's: short vanna buys on a vol spike, long vanna sells.
        rise = ("No net vanna data, so the hedge side of a VIX rise is unknown." if net_v is None else
                f"With {'short' if net_v < 0 else 'long'} vanna a rising VIX makes dealers "
                f"{'buy, a cushion under' if net_v < 0 else 'sell into'} the drop.")
        calm = ("No net vanna data, so the hedge side of a calm curve is unknown." if net_v is None else
                f"With {'short' if net_v < 0 else 'long'} vanna a slowly falling VIX makes dealers "
                f"{'sell, a slow headwind' if net_v < 0 else 'buy, a slow tailwind'}; a VIX jump would turn that around.")
        vol_en += {"contango": calm,
                   "backwardation": rise,
                   "front backwardation": f"The next nine days are priced above the month. {rise}",
                   "flat": "The month and the quarter are priced alike: neither calm nor stress."}.get(mode, "")
        vol_en = vol_en.rstrip()
    cards.append({"greek": "Vol / VIX", "symbol": "VIX", "headline": vol_head, "english": vol_en,
                  "row": [("VIX", f"{v_spot:.2f}" if v_spot is not None else "N/A", mode or "")]})

    # ── Flow (A9: the reports' sixth relation) ──
    vf = snapshot.get("vega_flow") or {}
    if not vf:
        flow_head, flow_en = "Flow — unknown", "No flow data for this day."
    else:
        flow_head = f"Flow — {vf.get('verdict') or 'no vega-flow reading'}"
        flow_en = ("Directional vega flow tells who paid for volatility today; it confirms the vanna reading only "
                   "when the side holds without the largest minute.")
    cards.append({"greek": "Flow", "symbol": "Flow", "headline": flow_head, "english": flow_en,
                  "row": [("Dir. vega flow", _fmt_usd(vf.get("dir_vega_flow")).replace("$", ""), vf.get("side") or "")]})

    # ── Vomma (2nd order) ──
    cards.append({
        "greek": "Vomma",
        "symbol": "Vomma",
        "headline": "Vomma — vega's sensitivity to IV (2nd order)",
        "english": (
            "Vomma measures how vega itself changes as IV moves. When vega is large and "
            "Vomma is positive, an IV spike makes the book's vol exposure grow, which can "
            "force accelerated re-hedging. It is a second-order effect on top of Vanna."
        ),
        "row": [("Order", "2nd", "above Vanna")],
    })

    return cards


def causal_chain(snapshot: dict) -> list[dict]:
    """The IV -> Vanna -> Delta -> hedge chain with the current signs applied."""
    cards = {c["greek"]: c for c in greek_relations(snapshot)}
    vanna = next((c for c in cards.values() if c["greek"] == "Vanna"), None)
    short_vanna = vanna is not None and "Short vanna" in vanna["headline"]

    steps = [
        {
            "step": 1,
            "label": "IV rises",
            "icon": "↑IV",
            "english": "Implied volatility spikes (fear event or vol buying flow).",
        },
        {
            "step": 2,
            "label": "Vanna moves delta",
            "icon": "Vanna",
            "english": ("Vanna translates the IV shock into dealer delta. With net vanna "
                        "SHORT, delta falls; with LONG vanna, delta rises."),
        },
        {
            "step": 3,
            "label": "Dealer re-hedges",
            "icon": "BUY/SELL",
            "english": ("Dealer buys stock to restore flat delta when delta fell (short vanna), "
                        "or sells when delta rose (long vanna)."),
        },
        {
            "step": 4,
            "label": "Move damped / amplified",
            "icon": "Effect",
            "english": ("Short vanna + positive gamma = the buying cushions the move (double "
                        "buffer on the downside). Long vanna or negative gamma adds fuel."),
        },
    ]

    # The gamma half of the wording follows the regime state; short vanna alone does not make gamma positive
    # (M3 5-B, 12.2-F5).
    state = (snapshot.get("regime_detail") or {}).get("state")
    if short_vanna and state == "long":
        steps[2]["english"] = ("Dealer buys stock to restore flat delta — the cushion side. "
                               "Positive gamma reinforces this: both books damp the fall.")
        steps[3]["english"] = ("Downside cushioned: an IV spike finds a buyer on the other side "
                               "(short vanna) and a dampening dealer book (positive gamma).")
    elif short_vanna and state == "short":
        steps[2]["english"] = ("Dealer buys stock to restore flat delta — the cushion side. "
                               "Negative gamma works against it: that book sells into weakness.")
        steps[3]["english"] = ("Cushion against fuel: the IV spike's buying (short vanna) meets an amplifying "
                               "dealer book (negative gamma), so the move can still run.")
    return steps
