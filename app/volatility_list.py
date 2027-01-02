"""Every company with a stored option volatility, by where it stands in its own year (#3545): the 30-day implied volatility, its
rank, what the stock really moved over the last 30 sessions, and the gap between the two.

The names are the ones whose chain is read every evening: the option watch list and the companies that report soon. The
figures are the ones of the ticker page's Options card (``option_figures.volatility``), here asked for all names in one read.
A name whose newest volatility is older than a trading week is counted and not listed: it is none of today (#3527).
"""
from __future__ import annotations

from datetime import date, timedelta

from revenuechaser.app import live_list, option_figures
from revenuechaser.core import calendar
from revenuechaser.core.vol_metrics import clean_ohlc, yang_zhang
from revenuechaser.module_earnings_radar import pipeline, store_reads
from revenuechaser.rcdata import read

MOST_LAG = 5        # sessions behind the newest stored one
HIGH, LOW = 80, 20  # IV rank
REPORT_DAYS = 30    # the days the 30-day volatility looks ahead
HELP = [
    "Implied volatility (IV) is the yearly move the options of the next 30 days price. IV rank says where it stands between its own "
    "lowest (0) and highest (100) of the last 252 sessions.",
    "Realized is what the stock moved over the last 30 sessions, as a yearly figure (Yang-Zhang). IV less realized is in points: "
    "above zero, the options price more than the stock has moved.",
    "A report within 30 days lifts the implied volatility by itself, so a high rank before a report is normal. \"No report in 30 days\" "
    "leaves those companies out.",
    "A dash under IV rank: less than about a year of sessions is stored. A dash under Realized: the daily prices do not reach the "
    "same session.",
]


def _newest() -> list[dict]:
    """One row per name: of its sources the one with the newest session, and Unusual Whales' on a tie, as ``pipeline.iv_summary``."""
    from revenuechaser.rcdata.build.options.thetadata_spx_chain import IV_MAX
    best: dict[str, dict] = {}
    for r in read.iv_year(calendar.today_ny() - timedelta(days=option_figures.IV_DAYS), pipeline.IV_RANK_SESSIONS, IV_MAX):
        r["session_date"] = read._day(r["session_date"])
        was = best.get(r["ticker"])
        if was is None or (r["session_date"], r["source"] == "uw") > (was["session_date"], was["source"] == "uw"):
            best[r["ticker"]] = r
    return list(best.values())


def _realized(sessions: dict[str, date]) -> dict[str, float]:
    """The realized volatility of each name up to its own session; a name whose bars do not hold that session has none."""
    if not sessions:
        return {}
    back = timedelta(days=option_figures.RV_DAYS)
    frame = read.ticker_bars(list(sessions), start=min(sessions.values()) - back, end=max(sessions.values()), basis="split")
    frame = frame.dropna(subset=["open", "high", "low", "close"])
    out = {}
    for ticker, mine in frame.groupby("ticker"):
        session = sessions[ticker]
        bars = [{**r, "date": str(r["session_date"])[:10]} for r in mine[["session_date", "open", "high", "low", "close"]].to_dict("records")
                if session - back <= r["session_date"].date() <= session]
        if bars and bars[-1]["date"] == session.isoformat() and (found := yang_zhang(clean_ohlc(bars))) is not None:
            out[ticker] = found
    return out


def answer() -> dict:
    found = _newest()
    newest = max((r["session_date"] for r in found), default=None)
    lag = {r["ticker"]: store_reads._sessions_after(r["session_date"], newest) for r in found}
    kept = [r for r in found if lag[r["ticker"]] is not None and lag[r["ticker"]] <= MOST_LAG]
    about = live_list.who(r["ticker"] for r in kept)
    realized = _realized({r["ticker"]: r["session_date"] for r in kept})
    rows, unranked = [], 0
    for r in kept:
        ticker, iv, rv = r["ticker"], 100 * r["iv"], realized.get(r["ticker"])
        rank = (round(100 * (r["iv"] - r["low"]) / (r["high"] - r["low"]), 4)
                if r["stored"] >= option_figures.RANK_LEAST and r["high"] > r["low"] else None)
        unranked += rank is None
        rv = None if rv is None else 100 * rv
        gap = None if rv is None else iv - rv
        old = live_list.day_words(r["session_date"]) if r["session_date"] != newest else None
        rows.append(live_list.row(ticker, about[ticker], {
            # "mark" is the rank as it is shown, so that "80 or more" holds every 80 on the page
            "rank": rank, "mark": None if rank is None else round(rank), "iv": iv, "rv": rv, "gap": gap, "day": old}, {
            "rank": live_list.MISSING if rank is None else f"{rank:.0f}", "iv": f"{iv:.1f}%",
            "rv": live_list.MISSING if rv is None else f"{rv:.1f}%",
            "gap": live_list.MISSING if gap is None else f"{gap:+.1f}".replace("-", "\u2212")}))
    rows.sort(key=lambda r: (-(-1 if r["cells"]["rank"] is None else r["cells"]["rank"]), r["t"]))
    ranks = [r["cells"]["mark"] for r in rows if r["cells"]["mark"] is not None]

    def line(label: str, value: int, note: str | None = None, warn: bool = False) -> dict:
        return {"label": label, "value": f"{value:,}", "note": note, "warn": warn}

    strip = [line("Companies and funds", len(rows), "watch list and coming reports"),
             line(f"IV rank {HIGH} or more", sum(v >= HIGH for v in ranks)), line(f"IV rank {LOW} or less", sum(v <= LOW for v in ranks))]
    if unranked:
        strip.append(line("No rank", unranked, "less than a year stored"))
    if len(found) > len(kept):
        strip.append(line("Left out", len(found) - len(kept), "no volatility for over a week"))
    return {
        "ok": True, "title": "Volatility", "asof": newest and newest.isoformat(),
        "scope": "option volatility against its own year",
        "caution": "These figures describe the options; none of them has been tested as a signal.",
        "message": None if rows else "No option volatility is stored yet.",
        "strip": strip if rows else [],
        "columns": [
            live_list.column("t", "Company", detailKey="name"),
            live_list.column("rank", "IV rank", kind="number", firm=True),
            live_list.column("iv", "IV, 30 days", kind="number", detailKey="day"),
            live_list.column("rv", "Realized", kind="number"),
            live_list.column("gap", "IV less realized", kind="number"),
            *live_list.TAIL,
        ],
        "scale": "rank",
        "sort": {"key": "rank", "direction": "desc"},
        "picks": [
            {"key": "tab", "label": "IV rank", "options": [
                live_list.choice("all", "All"), live_list.choice("high", f"Rank {HIGH} or more", {"key": "mark", "min": HIGH}),
                live_list.choice("low", f"Rank {LOW} or less", {"key": "mark", "max": LOW})]},
            {"key": "page", "label": "Report", "options": [
                live_list.choice("all", "All"),
                live_list.choice("none", f"No report in {REPORT_DAYS} days", {"key": "report", "min": REPORT_DAYS + 1, "none": True})]},
        ],
        "rows": rows, "help": HELP, "source": "ThetaData evening chains (IV) \u00b7 daily prices (realized)",
    }


def files() -> tuple:
    return live_list.files("options", "prices", "spine", "fundamentals")
