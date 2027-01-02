"""The single-stock view of v2's SPX Gamma screen (#62; claude-coordinator ``repos/revenuechaser/board_spx_gamma/plans/
2026-12-25_1330_claude-b_single-stock-gamma-view-plan.md``): the levels the nightly option chain already stores for the names
of the option watch list, in the shape of the SPX page. It computes no level, writes nothing and asks no provider.

Whether price reacts at these levels is not tested (GX03), so nothing here says what a level will do.
"""
from __future__ import annotations

from datetime import date, timedelta

from revenuechaser.core import calendar
from revenuechaser.core.gex import FLIP_RANGE
from revenuechaser.rcdata import read

from .charts import tornado
from .config import TORNADO_WINDOW_PCT
from .store_reads import stock_chain, stock_levels, stock_strikes
from .v2_split import _note, _pairs, bars

#: Only a result of GX03 may change this sentence.
UNTESTED = "Untested: we have not checked whether price reacts at these levels. Not a forecast."
PICK = "Pick a name of the option watch list above."
#: A name with less of its open interest behind the levels than this is marked as partial.
WHOLE = 0.90
#: A name with no stored session in this many days is greyed in the picker.
RECENT_DAYS = 14
HELP = [
    "Call wall: the strike above the close with the largest call gamma exposure, over all expiries. Put wall: the same below the "
    "close, with puts.",
    f"Gamma flip: the price within {FLIP_RANGE:.0%} of the close where the summed gamma changes sign, if dealers are long the calls and "
    "short the puts. For a single stock nobody knows whether they are.",
    "Exposure: gamma x open interest x close squared, in dollars per 1% move of the stock. Calls count as positive, puts as negative.",
    "Test GX03 (does price react at these levels?): not run yet.",
]


def names() -> list[dict]:
    """The names the picker offers, in ticker order, each with its newest stored session; ``day`` is None for a name without one
    in the last ``RECENT_DAYS``."""
    listed = sorted(read.watched("option") - {"SPX"})
    start = calendar.latest_complete_session() - timedelta(days=RECENT_DAYS)
    last = {r["ticker"]: str(r["session_date"]) for r in (stock_levels(listed, start=start) if listed else [])}
    return [{"t": t, "day": last.get(t)} for t in listed]


def _tile(label: str, value: float | None, close: float, missing: str, mark: str) -> dict:
    return {"label": label + mark, "value": "—" if value is None else f"{value:,.2f}", "tone": "",
            "note": missing if value is None else f"{value / close - 1:+.1%} from the close"}


def _exposure(ticker: str, day: date, close: float, levels: list[tuple[str, float | None]]) -> list[dict]:
    rows = tornado.tornado_rows({"current_level": close, "strike_exposures": [
        {"strike": r["strike"], "net_gamma": (r["call_gamma_oi"] or 0) + (r["put_gamma_oi"] or 0)} for r in stock_strikes(ticker, day)]})
    if not rows:
        return [_note(f"No strike within {TORNADO_WINDOW_PCT:.0%} of the close has open interest with a gamma.")]
    lo, hi = rows[0]["strike"], rows[-1]["strike"]
    known = [{"label": label, "value": v} for label, v in levels if v is not None]
    inside = [e for e in known if lo <= e["value"] <= hi]
    outside = [_note(f"{e['label']} {e['value']:,.2f} lies outside the strikes drawn.", "foot") for e in known if e not in inside]
    return [bars(f"Net gamma exposure by strike — {ticker}, {day}", rows, inside, unit="$ per 1% move"), *outside]


def gamma_share(ticker: str, on: date) -> float | None:
    """How much of the open interest of ``on`` has a gamma, 0 to 1; None when no contract is served for that day: they are
    served for a window of sessions, the levels for all of them."""
    chain = [r for r in stock_chain(ticker, on) if r["open_interest"]]
    whole = sum(r["open_interest"] for r in chain)
    return sum(r["open_interest"] for r in chain if r["gamma"] is not None) / whole if whole else None


def answer(ticker: str | None, day: str | None, offered: list[dict]) -> dict | None:
    """The page of one name of ``offered`` (:func:`names`) on ``day`` (its newest session without one), or ``day`` None with the sentence that says why there
    is none; None for a day that is not stored."""
    if ticker is None:
        return {"day": None, "message": PICK}
    if ticker == "SPX":
        return {"day": None, "message": "SPX has its own view: press SPX above."}
    if ticker not in {n["t"] for n in offered}:
        return {"day": None, "message": f"{ticker} is not on the option watch list. Add it on the Watch lists board; its levels come with the next nightly run."}
    stored = stock_levels([ticker])
    if not stored:
        return {"day": None, "message": f"No option chain is stored for {ticker} yet. The nightly run stores each watch-list name's levels."}
    row = stored[-1] if day is None else next((r for r in stored if str(r["session_date"]) == day), None)
    if row is None:
        return None
    on, close = row["session_date"], row["close"]
    if not close:
        return {"day": None, "message": f"The stored chain of {ticker} on {on} has no close, so it has no levels. The next nightly run stores a new one."}
    share = gamma_share(ticker, on)
    partial = share is not None and share < WHOLE
    newest = max([n["day"] for n in offered if n["day"]], default=str(on))
    levels = [("Call wall", row["call_wall"], "no strike with open interest above the close"),
              ("Put wall", row["put_wall"], "no strike with open interest below the close"),
              ("Gamma flip", row["gamma_flip"], f"no sign change within {FLIP_RANGE:.0%} of the close")]
    mark = "*" if partial else ""
    return {
        "day": str(on), "newest": str(stored[-1]["session_date"]), "built_from": "live read", "builder": "", "title": ticker,
        "banners": [UNTESTED,
                    *([f"Partial: {1 - share:.0%} of this name's open interest has no gamma, so the levels marked * can be off."] if partial else []),
                    *([f"No open interest per contract is served for {on}, so how much of it is behind these levels is not known."] if share is None else []),
                    *([f"These levels are from {on}; the newest stored session is {newest}."] if str(on) < newest else [])],
        "chips": [{"t": t, "tone": "amber"} for t in ("Untested", *(["Partial"] if partial else []))],
        "line": (f"{ticker} · Close of {on} · Open interest: close of {calendar.previous_trading_day(on - timedelta(days=1))} · "
                 "ThetaData chain, our rule"),
        "help": HELP,
        "groups": [
            {"id": "levels", "title": "Levels, $", "label": "", "fold": False, "blocks": [
                {"kind": "tiles", "tiles": [{"label": "Close", "value": f"{close:,.2f}", "note": f"session of {on}", "tone": ""},
                                            *(_tile(label, v, close, missing, mark) for label, v, missing in levels)]},
                _pairs(("Open interest, calls / puts", " / ".join("—" if row[k] is None else f"{row[k]:,}" for k in ("call_open_interest", "put_open_interest")), ""),
                       ("Expiries · contracts", f"{row['expiries']:,} · {row['contracts']:,}", ""))]},
            {"id": "strikes", "title": "Exposure by strike", "label": "", "fold": False,
             "blocks": _exposure(ticker, on, close, [("Close", close), *((label, v) for label, v, _ in levels)])},
        ],
        "footer": "Stored levels of the nightly option chain. No provider is asked.", "source": "ThetaData chain",
    }
