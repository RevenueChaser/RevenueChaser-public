"""Invented SPX Gamma days for v2's tests and its sample file: one of the Unusual Whales days with every panel filled, one of
the ThetaData chain with v1's "n/a" forms. No provider's row is in here."""
from __future__ import annotations

import json
import math
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from revenuechaser.core import calendar
from revenuechaser.module_spx_gamma import chain_day, run, store, v2_split
from revenuechaser.module_spx_gamma.normalize import normalize_snapshot

from .conftest import _chain_row, make_candles, make_raw

DAY, PREV, FRIDAY = "2026-08-14", "2026-08-13", "2026-08-21"
CHAIN_DAY = date(2026, 12, 10)
#: When the days are read: the morning in New York of the day the chain's next expiry goes.
MORNING = datetime(2026, 12, 11, 13, tzinfo=timezone.utc)

#: A few scored days and Friday closes: what v1 reads from the board's own tables while it draws a page.
HISTORY = {d: {"net_gex_oi": n, "net_dex": 9e8 + i * 1e7, "is_friday_close": True, "source": "uw", "net_vanna": 4e7 + i * 2e6,
               "charm_live_sum": None, "source_chip": "POSITIVE" if n > 0 else "NEGATIVE", "regime": "Long Gamma" if n > 0 else "Short Gamma"}
           for i, (d, n) in enumerate({"2026-07-24": 900.0, "2026-07-31": -1200.0, "2026-08-07": 400.0, PREV: 350.0}.items())}


def _book() -> list[dict]:
    """Strikes every 25 points, puts heavy below 7,750 and calls above, with two strikes past the chart's cap."""
    out = []
    for i, k in enumerate(range(7000, 8525, 25)):
        call = 40.0 + 260.0 * math.exp(-((k - 7900) / 120.0) ** 2) + (i % 4) * 9
        put = -(35.0 + 240.0 * math.exp(-((k - 7650) / 130.0) ** 2) + (i % 3) * 11)
        if k == 7600:
            put = -2400.0
        if k == 7900:
            call = 2600.0
        out.append({"strike": str(k), "call_gex": f"{call:.4f}", "put_gex": f"{put:.4f}",
                    "call_delta": str(2_000_000 + 1000 * i), "put_delta": str(-1_500_000 - 700 * i)})
    return out


def uw_raw() -> dict:
    book = _book()
    raw = make_raw()
    raw["strike_exposure"] = {"data": book}
    raw["strike_exposure_prev"] = {"data": [{**r, "call_gex": f"{float(r['call_gex']) * 0.93:.4f}"} for r in book]}
    raw["strike_expiry"][DAY] = {"data": [{"expiry": DAY, "strike": r["strike"], "call_gex": f"{float(r['call_gex']) / 3:.4f}",
                                          "put_gex": f"{float(r['put_gex']) / 4:.4f}", "call_charm": f"{90 * float(r['call_gex']):.2f}", "put_charm": "-900"}
                                         for r in book if 7600 <= float(r["strike"]) <= 7950]}
    raw["strike_expiry_all"][FRIDAY] = {"data": [{"expiry": FRIDAY, "strike": r["strike"], "dte": 7, "call_gex": r["call_gex"],
                                                 "put_gex": r["put_gex"]} for r in book if 7400 <= float(r["strike"]) <= 8150]}
    raw["target_chain"] = {"data": [_chain_row(FRIDAY, float(k), cp, *(p := max(1.0, 60.0 + (k - 7784) * (-0.4 if cp == "C" else 0.4)),
                                                                      p + 2.0), -3.0, 0.12)
                                    for k in range(7350, 8225, 25) for cp in "CP"]}
    # The stored window has closes only: Cboe's SPX file has one column.
    raw["ohlc"] = {"source": "Cboe SPX", "data": [{**c, "open": None, "high": None, "low": None} for c in make_candles()]}
    raw["_meta"] = {"effective_date": DAY, "api_snapshot_time": "2026-08-14T19:05:00Z"}
    raw["max_pain"] = {"data": [{"expiry": DAY, "max_pain": "7775"}, {"expiry": FRIDAY, "max_pain": "7700"},
                                {"expiry": "2026-09-18", "max_pain": "7850"}]}
    raw["iv_rank"] = {"data": [{"date": DAY, "iv_rank_1y": "18.4", "volatility": "0.121"}]}
    raw["options_volume"] = {"data": [{"date": DAY, "call_volume": "1200500", "put_volume": "1500300",
                                       "net_call_premium": "-15000000.0", "net_put_premium": "25300000.0"}]}
    raw["vol_term_structure"] = {"data": [{"expiry": FRIDAY, "dte": "7", "volatility": "0.118", "implied_move_perc": "0.0131"},
                                          {"expiry": "2026-09-18", "dte": "35", "volatility": "0.131", "implied_move_perc": "0.0324"}]}
    raw["variance_risk_premium"] = {"data": [{"date": DAY, "risk_premium": "0.0312", "rank": "0.62"}]}
    raw["realized_vol"] = {"data": [{"date": DAY, "implied_volatility": "0.121", "realized_volatility": "0.094"}]}
    raw["vix"] = {"tickers": {"^VIX": 14.6, "^VIX9D": 13.1, "^VIX3M": 17.2, "^VIX6M": 18.9, "^VIX1Y": 20.1, "^VVIX": 88.4}, "term_mode": "contango",
                  "history": [{"date": d, "close": v} for d, v in (("2026-08-05", 15.2), ("2026-08-06", 15.0), ("2026-08-07", 14.8),
                                                                   ("2026-08-10", 15.4), ("2026-08-11", 14.9), ("2026-08-12", 14.7))]}
    raw["cftc"] = {"report_date": "2026-08-11", "open_interest": 2_100_400,
                   **{k: {"long": 900_100 + 10 * i, "short": 300_200, "net": 599_900 * (1 if i != 1 else -1), "change": c}
                      for i, (k, c) in enumerate((("asset_manager", 12_300), ("leveraged_funds", -4_100), ("dealer", None)))}}
    raw["vix_greeks"] = {"data": [{"date": DAY, "expiry": FRIDAY, "call_vanna": "1200", "put_vanna": "-300", "call_charm": "80", "put_charm": "-40"}]}
    raw["economic_calendar"] = {"data": [{"event": "CPI", "time": "2026-08-19T12:30:00Z", "prev": "2.9%", "forecast": "2.8%", "type": "report"},
                                         {"event": "FOMC Minutes", "time": "2026-08-20T18:00:00Z", "prev": None, "forecast": None, "type": "fomc"}]}
    return raw


def uw_snapshot() -> dict:
    return {**normalize_snapshot(uw_raw(), DAY), "historical_live_files": []}


def later_snapshot() -> dict:
    """The session before, fetched after a later session opened: v1 writes n/a (historical) in the live panels."""
    from revenuechaser.module_spx_gamma.render import _PANEL_FILES
    files = {f for v in _PANEL_FILES.values() for f in ((v,) if isinstance(v, str) else v)}
    return {**uw_snapshot(), "asof_date": PREV, "historical_live_files": sorted(files)}


def _row(expiry: date, strike: float, call_oi: float, put_oi: float) -> dict:
    return {"session_date": CHAIN_DAY, "expiry": expiry, "strike": strike, "dte": 1, "dte_days": (expiry - CHAIN_DAY).days, "spot": 6800.0,
            "oi_date": date(2026, 12, 9), "call_oi": call_oi, "put_oi": put_oi, "call_volume": 7, "put_volume": 3, "call_iv": 0.2, "put_iv": 0.22,
            "call_gamma_oi": call_oi * 2e7, "put_gamma_oi": -put_oi * 2e7, "call_gex": call_oi * 2e3, "put_gex": -put_oi * 2e3,
            "call_delta": 50.0 * call_oi, "put_delta": -50.0 * put_oi, "call_charm": 10.0, "put_charm": 4.0, "call_vanna": 2.0, "put_vanna": 3.0}


def chain_rows() -> list[dict]:
    out = []
    for expiry in (date(2026, 12, 11), date(2027, 1, 15)):
        for i, k in enumerate(range(6400, 7225, 25)):
            out.append(_row(expiry, float(k), 60 + (400 if k == 6900 else 0) + max(0, k - 6700) / 5, 60 + (420 if k == 6700 else 0) + max(0, 6850 - k) / 5))
    return out


def chain_snapshot() -> dict:
    raw = chain_day.raw(CHAIN_DAY, chain_rows())
    sessions = [d for d in (CHAIN_DAY - timedelta(days=n) for n in range(20, -1, -1)) if d.weekday() < 5]
    raw["ohlc"] = {"source": "Cboe SPX", "data": [
        {"date": d.isoformat(), "open": None, "high": None, "low": None, "close": 6740.0 + 9 * i - (i % 3) * 14} for i, d in enumerate(sessions)]}
    raw["_meta"] = {"effective_date": CHAIN_DAY.isoformat(), "origin": chain_day.ORIGIN, "api_snapshot_time": chain_day.snapshot_time(CHAIN_DAY)}
    return {**normalize_snapshot(raw, CHAIN_DAY.isoformat()), "historical_live_files": []}


def before(snapshot: dict) -> dict:
    """The session before ``snapshot``: the same day with every level 25 points lower."""
    lower = {k: v - 25 if isinstance(v, (int, float)) else v for k, v in snapshot["levels"].items()}
    return {**snapshot, "asof_date": PREV, "levels": lower}


#: The invented days by name: the day asked for and the snapshot it answers with.
DAYS = {"uw": (DAY, uw_snapshot), "later": (PREV, later_snapshot), "chain": (CHAIN_DAY.isoformat(), chain_snapshot)}


@contextmanager
def served():
    """The invented days in place of the stored ones: what the cache folder and the board's own tables answer."""
    kept = {day: json.loads(json.dumps(build(), default=str)) for day, build in DAYS.values()}
    gex = {d: {**r, "is_friday_close": date.fromisoformat(d).weekday() == 4} for d, r in HISTORY.items()}
    with ExitStack() as stack:
        for where, name, stand_in in (
                (v2_split, "_stored_snapshot", kept.get), (v2_split, "_rebuilt", kept.__getitem__),
                (v2_split, "newest", lambda: DAY), (calendar, "_now", lambda: MORNING),
                (store, "has_day", kept.__contains__), (store, "stored_days", lambda: sorted(kept)), (store, "gex_days", lambda: gex),
                (run, "_load_history", lambda *a, **k: HISTORY),
                (run, "_load_prev_snapshot", lambda root, day, source: before(kept[DAY]) if day == DAY else None)):
            stack.enter_context(mock.patch.object(where, name, stand_in))
        yield kept


def sample_text() -> str:
    """The sample file of the web's and the phone's tests: the invented days as the two routes answer them."""
    with served():
        body = {name: v2_split.answer(day) for name, (day, _) in DAYS.items()}
        body["days"] = v2_split.days(date.fromisoformat(DAY))
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n"
