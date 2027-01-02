"""The option figures of one company, for v2's ticker page (#3255) and its Implied Probability screen (#3267, #3260).

Every formula is another module's own: IV rank is Earnings Radar's ``pipeline.iv_summary`` (``volatility`` says what it
asks beside it), realized volatility ``core.vol_metrics.yang_zhang``, the expected move Earnings Radar's ``_straddle_move``,
the levels are the ones the nightly chain stores and their "partial" mark follows SPX Gamma's single-stock page's rule. Here
they are only asked for one name, each with the session it is of. Nothing is fetched or written, and a store that cannot be
read raises.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from revenuechaser.core import calendar
from revenuechaser.core.vol_metrics import clean_ohlc, yang_zhang
from revenuechaser.module_earnings_radar import pipeline, stored_inputs
from revenuechaser.rcdata import read

logger = logging.getLogger(__name__)

#: The calendar days that hold a year of sessions, as ``pipeline.iv_from_store`` reads them.
IV_DAYS = 400
#: A rank is of a year, so a name needs about one: a few evenings without a quote are allowed, a few weeks of history are not.
RANK_LEAST = int(0.9 * pipeline.IV_RANK_SESSIONS)
#: The calendar days that hold the 31 sessions ``yang_zhang`` reads.
RV_DAYS = 75


def volatility(ticker: str, today: date) -> dict:
    """``{"session", "iv30", "iv_rank", "iv_rv"}`` in percent and points, or ``{}`` without a stored volatility. ``iv_rank``
    is None without about a year of the same source's sessions; ``iv_rv`` is the 30-day implied less the realized volatility of
    the last 30 sessions up to the same one, None when the bars do not reach it.

    The formula of the rank is Radar's, what goes into it is not quite: Radar also ranks a shorter history and counts a
    volatility over ``IV_MAX``, so a young name can have a rank there and none here, and one bad evening can part the two."""
    from revenuechaser.rcdata.build.options.thetadata_spx_chain import IV_MAX
    rows = [r for r in read.iv_history([ticker], start=today - timedelta(days=IV_DAYS))
            if r["volatility"] is not None and r["volatility"] <= IV_MAX]                   # #2993: no volatility at all
    found = pipeline.iv_summary(rows)
    if not found:
        return {}
    days = [read._day(r["session_date"]) for r in rows if r["source"] == found["iv_source"]]
    session = max(days)
    frame = read.ticker_bars([ticker], start=session - timedelta(days=RV_DAYS), end=session, basis="split")
    frame = frame.dropna(subset=["open", "high", "low", "close"])
    days_held = [str(d)[:10] for d in frame["session_date"]]
    bars = clean_ohlc([{**r, "date": d} for d, r in zip(days_held, frame.to_dict("records"))])
    realized = yang_zhang(bars) if session.isoformat() in days_held else None
    return {"session": session, "iv30": 100 * found["iv30"],
            "iv_rank": found["iv_rank"] if len(days) >= RANK_LEAST else None,
            "iv_rv": None if realized is None else 100 * (found["iv30"] - realized)}


def next_move(rows: list[dict], session: date) -> tuple[float, date] | None:
    """The move in percent that the first expiry after ``session`` prices, and that expiry; None when it lacks a part."""
    from revenuechaser.rcdata.build.options.ibkr_earnings_straddle import first_expiry
    by = {read._day(r["expiry"]).strftime("%Y%m%d"): r for r in rows}
    row = by.get(first_expiry(session, None, by))
    move = None if row is None else stored_inputs._straddle_move([row], session, None)
    return None if move is None else (100 * move, read._day(row["expiry"]))


def chain_day(ticker: str, today: date) -> dict:
    """``{"session", "move", "expiry", "put_call"}`` off the newest evening's chain of every expiry, or ``{}`` when it is older
    than Earnings Radar's gate takes (``stored_inputs.liquidity_rows``) or does not hold the name."""
    rows = read.expiry_liquidity([ticker])
    sums = stored_inputs.liquidity_rows([ticker], today=today).get(ticker) if rows else None
    if sums is None:
        return {}
    session = max(read._day(r["session_date"]) for r in rows)
    move, expiry = next_move(rows, session) or (None, None)
    return {"session": session, "move": move, "expiry": expiry,
            "put_call": sums["put_volume"] / sums["call_volume"] if sums["call_volume"] else None}


def levels(ticker: str, today: date) -> dict:
    """``{"session", "put_wall", "gamma_flip", "call_wall", "partial"}`` of the newest stored chain: the option watch list's, or
    the one an earnings report brought. ``partial``: part of the open interest behind them has no gamma; None when nobody can
    tell, since no contract is stored beside a report's levels. ``{}`` for a name with neither in the days the single-stock page
    calls recent."""
    from revenuechaser.module_spx_gamma import v2_stock      # brings the chart library: not before the first ask
    start = today - timedelta(days=v2_stock.RECENT_DAYS)
    listed = v2_stock.stock_levels([ticker], start=start)
    report = [r for r in read.earnings_options(start=start, tickers=[ticker]) if r["source"] == "thetadata"]
    row = max([*listed, *report], key=lambda r: read._day(r["session_date"]), default=None)
    if row is None:
        return {}
    day = read._day(row["session_date"])
    share = v2_stock.gamma_share(ticker, day) if row in listed else None
    return {"session": day, **{k: row[k] for k in ("put_wall", "gamma_flip", "call_wall")},
            "partial": None if share is None else share < v2_stock.WHOLE}


def beside_a_fit(answer: dict) -> dict:
    """What v2's Implied Probability screen says above its charts (#3267, #3260): the move each fitted expiry's straddle prices
    on the chain's own session and the range that is of the close, and the volatility figures, each with its session. Of the two
    reads, one that fails is named in ``unread`` and said in ``words``; the other and the fit stand."""
    dates = [e["date"] for e in answer["expiries"]]
    out = {"words": None, "unread": [], "moves": [{"date": d, "move": None, "low": None, "high": None} for d in dates],
           **{k: {"value": None, "as_of": None} for k in ("iv30", "iv_rank", "iv_rv")}}
    if not dates:
        return out
    ticker, session = answer["ticker"], date.fromisoformat(answer["asof"])

    def moves():
        # the session strictly before the day after it: the chain's own, or none
        rows = {str(r["expiry"])[:10]: r for r in read.straddles_before({ticker: session + timedelta(days=1)}, 1)}
        for m in out["moves"]:
            row = rows.get(m["date"])
            found = row and next_move([row], session)
            if found:
                share = found[0] / 100
                m.update(move=found[0], low=row["spot"] * (1 - share), high=row["spot"] * (1 + share))

    def volatilities():
        iv = volatility(ticker, calendar.today_ny())
        for k in ("iv30", "iv_rank", "iv_rv"):
            if iv.get(k) is not None:
                out[k] = {"value": iv[k], "as_of": iv["session"].isoformat()}

    said = []
    for part, name, ask in (("move", "expected move", moves), ("volatility", "volatility figures", volatilities)):
        try:
            ask()
        except Exception as exc:  # noqa: BLE001 - the fit took seconds and does not hang on these figures
            logger.warning("implied probability: the %s could not be read for %s", name, ticker, exc_info=True)
            out["unread"].append(part)
            said.append(f"The {name} could not be read ({type(exc).__name__}: {exc})"[:300] + ".")
    out["words"] = " ".join(said) or None
    return out
