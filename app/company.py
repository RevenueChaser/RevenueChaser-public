"""One company, as every board last stored it (``GET /api/company/v2``, the v2 ticker page of #1238 step 10).

Each board's own written file, or its live store read, is cut down to one ticker in that file's own shape, so the
board's own reader draws the card. Nothing is computed again, fetched or written; only the returns and the 52-week
range are worked out, from the stored daily bars with Watch lists' own arithmetic.

A card's ``state``: ``data``; ``absent`` (the board has data, not of this company); ``no_file`` (the board has written
nothing yet); ``unread`` (it could not be read now, ``words`` says why). One board's failure stays on its own card.
"""
from __future__ import annotations

import gzip
import json
import logging
from datetime import date, timedelta
from pathlib import Path

from revenuechaser.app import option_figures, runners
from revenuechaser.core import calendar, index_registry, ownership, rawstore, universe, v2_envelope, v2_parts
from revenuechaser.module_asymmetric_growth import v2_split as ag_split
from revenuechaser.module_comovement import report as comovement_report
from revenuechaser.module_comovement import v2_split as co_split
from revenuechaser.module_earnings_radar import store_reads as earnings_reads
from revenuechaser.module_leaps import board as leaps_board
from revenuechaser.module_relatedness import report as relatedness_report
from revenuechaser.module_relatedness import themes
from revenuechaser.module_sec_13f import v2_split as sec13f_split
from revenuechaser.module_swing_potential.head import KEY as SWING_HEAD
from revenuechaser.module_value_chain import layout as value_chain_layout
from revenuechaser.module_watchlists import board as watchlists_board
from revenuechaser.module_watchlists import indicators
from revenuechaser.rcdata import ops, read
from revenuechaser.rcdata.needs import catalog

logger = logging.getLogger(__name__)

RANGE_SESSIONS = 252
#: The shown figures of each screener's card, by the list the company stands in, in the order the card draws them.
COLUMNS = {
    "rows": ("period", "rev_growth_ttm", "fcf_margin", "roic", "ro40", "quality_score", "momentum_score"),
    "turnaround": ("fcf_turn", "margin_up3", "ro40_up10"),
    "reclaims": ("sma50", "above_sma50", "below_sessions", "change_1m", "rs_rating", "minervini", "weinstein", "qullamaggie"),
    "setups": ("quality", "change_1m", "rs_rating", "levels", "rr", "minervini", "weinstein", "qullamaggie"),
    "ag": ("total_points", "tier", "rev_growth", "gross_margin", "fcf", "runway_years", "growth", "survival", "momentum"),
}


class Unread(Exception):
    """The board's data is there and cannot be used now; the text is for the card."""


class OldFile(Unread):
    """The same until the board's next run, which writes another file: such an answer may be kept."""


class NoFile(Exception):
    """The board has written nothing yet; the text is for the card."""


def _load(path: Path) -> dict:
    return json.loads(gzip.decompress(path.read_bytes()))


def _envelope(latest: Path) -> dict:
    try:
        return _load(v2_envelope.envelope_path(latest))
    except FileNotFoundError:
        raise NoFile("No data yet: the board's job has not written its file.") from None


def _part(latest: Path, key: str, envelope: dict | None = None) -> dict | None:
    """The board's part ``key``, or None when it wrote none. Parts are written before the envelope, so a part of
    another run than ``envelope``'s means that the board is being written at this moment."""
    try:
        part = _load(v2_parts.part_path(latest, key))
    except FileNotFoundError:
        return None
    if envelope is not None and part.get("run_id") != envelope.get("run_id"):
        raise Unread("The board is being written: its parts are of two runs.")
    return part


def _expect(found, wanted) -> None:
    if found != wanted:
        raise OldFile("The board's file was written by another version; its next run writes a new one.")


def _found(source: dict, cut: dict | None) -> dict:
    return {"as_of": source.get("data_asof"), "run_id": source.get("run_id"), "slice": cut}


def _columns(envelope: dict, keys: tuple) -> list[dict]:
    """The column specs of ``keys`` out of the board's own layout, so a card names a figure as the board does."""
    specs = {c["key"]: c for panel in (envelope.get("layout") or {}).get("panels") or []
             for c in panel["body"].get("columns") or []}
    return [specs[k] for k in keys if k in specs]


def _row(data: dict, lists: tuple, ticker: str) -> tuple[str | None, dict | None]:
    """The first of ``lists`` that holds the company, and its row."""
    return next(((name, row) for name in lists for row in data.get(name) or [] if row.get("ticker") == ticker),
                (None, None))


# ── one cut per board ────────────────────────────────────────────────────────────────────────────────────────────

def _comovement(ticker: str) -> dict:
    envelope = _envelope(runners.COMOVEMENT_LATEST)
    data = envelope["data"]
    _expect((data.get("schema"), (data.get("head") or {}).get("head_version")),
            (comovement_report.PAYLOAD_SCHEMA, co_split.HEAD_VERSION))
    return _found(envelope, co_split.one(data, ticker))


def _value_chain(ticker: str) -> dict:
    envelope = _envelope(runners.VALUE_CHAIN_LATEST)
    part = _part(runners.VALUE_CHAIN_LATEST, value_chain_layout.graph_part_key(ticker), envelope)
    graph = ((part or {}).get("data") or {}).get("tickers", {}).get(ticker)
    _, company = _row(envelope["data"] or {}, ("companies",), ticker)
    if graph is None and company is None:
        return _found(envelope, None)
    # A listed company without a drawn link still has its filing, and the customers the filing leaves unnamed.
    return _found(envelope, {"data": {"tickers": {ticker: graph} if graph else {}}, "company": company})


def _relatedness(ticker: str) -> dict:
    latest = runners.RELATEDNESS_LATEST
    part = _part(latest, relatedness_report.peers_part_key(ticker))
    if part is None:                                   # no company of the run falls into this shard, or no run at all
        return _found(_envelope(latest), None)
    peers = (part["data"]["tickers"].get(ticker) or {}).get("peers")
    return _found(part, {"data": {"tickers": {ticker: {"peers": peers}}}} if peers else None)


def _asymmetric_growth(ticker: str) -> dict:
    envelope = _envelope(runners.ASYMMETRIC_GROWTH_LATEST)
    _expect((envelope["data"] or {}).get("schema"), ag_split.VIEW_SCHEMA)
    card = ag_split.one(envelope["data"], ticker)
    if card is None:
        return _found(envelope, None)
    head = _part(runners.ASYMMETRIC_GROWTH_LATEST, ag_split.HEAD_PART, envelope) or {"data": {}}
    return _found(envelope, {**card, "columns_shown": _columns(envelope, COLUMNS["ag"]),
                             "head": {"signal_names": head["data"].get("signal_names")}})


def _swing(ticker: str) -> dict:
    envelope = _envelope(runners.SWING_LATEST)
    where, row = _row(envelope["data"] or {}, ("rows", "reclaims"), ticker)
    if row is None:
        return _found(envelope, None)
    head = _part(runners.SWING_LATEST, SWING_HEAD, envelope) or {"data": {}}
    return _found(envelope, {"list": where, "row": row,
                             "columns": _columns(envelope, COLUMNS["setups" if where == "rows" else "reclaims"]),
                             "head": {"gate_spec": head["data"].get("gate_spec")}})


def _fundamentals(ticker: str) -> dict:
    envelope = _envelope(runners.FUNDAMENTALS_LATEST)
    where, row = _row(envelope["data"] or {}, ("rows", "turnaround", "turnaround_pool"), ticker)
    if row is None:
        return _found(envelope, None)
    return _found(envelope, {"list": where, "row": row,
                             "columns": _columns(envelope, COLUMNS["rows" if where == "rows" else "turnaround"])})


def _sec_13f(ticker: str) -> dict:
    envelope = _envelope(runners.SEC_13F_LATEST)
    data = envelope["data"]
    head = data.get("head") or {}
    _expect(head.get("head_version"), sec13f_split.HEAD_VERSION)
    part = _part(runners.SEC_13F_LATEST, sec13f_split.bucket_key(ticker), envelope)
    entry = ((part or {}).get("data") or {}).get("rows", {}).get(ticker)
    found = _found(envelope, entry and {
        "data": {"rows": {ticker: entry}, "series": {ticker: part["data"]["series"].get(ticker)}},
        "cols": data["parts"]["detail"]["cols"], "head": {k: head[k] for k in ("stats", "quarters", "arriving_mark")}})
    # The board's file carries no day of its own: its newest settled quarter, the one it sorts by, is what it is of.
    sort = str(head.get("default_sort") or "")
    return found if found["as_of"] or not sort.startswith("sh_") else {**found, "as_of": sort.removeprefix("sh_")}


#: The figures of a far-dated contract that the card sums. An index fund has about a thousand of them (SPY, 23 Dec 2026:
#: 276 kB as the board's own rows), so they go without their names, and only the largest one's text goes along.
LEAPS_KEYS = ("side", "prem", "vol", "chg", "st")


def _leaps(ticker: str) -> dict:
    data = leaps_board.payload(tickers=[ticker])
    if data is None:
        raise NoFile(leaps_board.EMPTY_MESSAGE)
    rows = data["rows"]                                 # the largest first, by the source's own measure
    cut = {**{k: data[k] for k in ("session", "source", "source_line")}, "keys": LEAPS_KEYS,
           "rows": [[r[k] for k in LEAPS_KEYS] for r in rows], "largest": rows[0]["con"] if rows else None,
           "prints": len(data["prints"])}
    return {"as_of": data["session"], "run_id": None, "slice": cut if rows or data["prints"] else None}


def _earnings_radar(ticker: str, answer: dict) -> dict:
    if answer["state"] == "none":
        raise NoFile(answer["message"])
    if answer["state"] == "old":
        raise OldFile(answer["message"])
    cut = next(({"name": row, "section": section["title"], "columns": answer["columns"]}
                for section in answer.get("sections") or [] for row in section["rows"] if row["ticker"] == ticker), None)
    return {"as_of": answer["asof"], "run_id": None, "slice": cut}


#: The boards in the menu's order: name, source, how to cut it, and what a company that is not on it is told.
BOARDS = (
    ("module_earnings_radar", "Earnings Radar", "Earnings Radar's last run", _earnings_radar,
     "does not report in the days of the last run"),
    ("module_comovement", "Co-movement", "Daily closes · Co-movement job", _comovement, "in no group of the last run"),
    ("module_value_chain", "Value Chain", "SEC filings, Compustat · Value Chain job", _value_chain,
     "no supplier or customer found in the filings"),
    ("module_relatedness", "Relatedness", "SEC annual reports · Relatedness job", _relatedness,
     "no related company in the last run"),
    ("module_asymmetric_growth", "Asymmetric Growth", "Asymmetric Growth's last scan", _asymmetric_growth,
     "not scored in the last scan"),
    ("module_swing_potential", "Swing Potential", "Swing Potential's last scan", _swing, "not in the last scan's list"),
    ("module_fundamentals", "Fundamentals", "Fundamentals' last scan", _fundamentals, "not in the last scan's lists"),
    ("module_sec_13f", "SEC 13F", "SEC EDGAR bulk data", _sec_13f, "no 13F holdings stored"),
    ("module_leaps", "LEAPS", "Far-dated contracts, read live", _leaps, "no far-dated contract in the newest session"),
)


def _why(exc: Exception) -> str:
    return str(exc) if isinstance(exc, Unread) else f"Could not be read: {type(exc).__name__}: {exc}"[:300]


def _card(board: tuple, ticker: str, earnings) -> tuple[dict, bool]:
    """The card, and whether asking again in a moment could say more."""
    key, name, source, cut, absent = board
    card = {"board": key, "name": name, "source": source, "as_of": None, "run_id": None, "slice": None, "words": None}
    try:
        card.update(cut(ticker, earnings()) if cut is _earnings_radar else cut(ticker))
    except NoFile as exc:
        return {**card, "state": "no_file", "words": str(exc)}, False
    except Exception as exc:  # noqa: BLE001 - one board that cannot be read must not take the page with it
        if not isinstance(exc, Unread):
            logger.warning("company page: %s could not be read for %s", key, ticker, exc_info=True)
        return {**card, "state": "unread", "words": _why(exc)}, not isinstance(exc, OldFile)
    if card["slice"]:
        return {**card, "state": "data"}, False
    return {**card, "slice": None, "state": "absent", "words": absent}, False


# ── who it is, and its price ─────────────────────────────────────────────────────────────────────────────────────

def _who(ticker: str) -> dict:
    """``known`` is the identity spine's word. A missing spine file reads as no rows, so no universe at all is said as
    ``null``, not as an unknown company."""
    found = next(iter(read.identity([ticker])), None)
    fund = next(iter(read.etf_names([ticker])), None)
    known = True if found or fund else (False if universe.has_universe() else None)
    return {"known": known, "name": (found or fund or {}).get("name") or ticker, "etf": fund is not None,
            "words": "The ticker list is not built yet." if known is None else None}


def _identity(ticker: str) -> dict:
    row = next(iter(read.identity([ticker])), None) or {}
    path = universe.spine_gics([ticker]).get(ticker)
    return {"state": "data", "words": None, "exchange": row.get("exchange"), "sector": path and path.sector,
            "industry": path and path.industry, "index": index_registry.labels_of(row or {"ticker": ticker}),
            "themes": themes.themes_for_ticker(ticker)}


def _cap(ticker: str, security_id: str, sessions: list) -> dict:
    """The newest market cap of the company the bars are of, on one of the security's own ``sessions`` near the last:
    the issuer's over all its common classes, a fund's or a preferred's its own, as the boards' universe rows (#3008,
    avo 27 Dec 2026). Not ``read.latest_market``: that one looks through every security for the ticker's, half a second for this one name."""
    traded = set(sessions)                              # a carried-forward row is no session, so its cap is none either
    rows = read.market_cap([security_id], start=sessions[-1] - timedelta(days=read.LATEST_WITHIN_DAYS))
    own = ((next(iter(read.identity([ticker])), None) or {}).get("security_type") in universe.EXCLUDED_TYPES
           or bool(read.etf_names([ticker])))           # QQQ and TLT stand only in the fund table
    newest = next((r for r in reversed(rows) if r["market_cap"] is not None and r["session_date"] in traded), None)
    # no company cap: the build knows no common class of this security, so its own is the one there is
    return {} if newest is None else {"market_cap": newest[
        "market_cap" if own or newest["issuer_market_cap"] is None else "issuer_market_cap"],
                                      "session_date": newest["session_date"]}


def _price(ticker: str) -> dict:
    """The last close, the returns and the closes of five years, from one read of the stored bars (today's share
    basis), and the company's market cap. A name with no bars is ``absent``."""
    start = date.today() - timedelta(days=watchlists_board.HISTORY_DAYS)
    frame = read.ticker_bars([ticker], start=start, basis="split")
    stored = watchlists_board._series(frame).get(ticker) or {"bars": [], "sessions": []}
    bars, sessions = stored["bars"], stored["sessions"]
    if not bars:
        return {"state": "absent", "words": f"No daily bars stored for {ticker}."}
    cap = _cap(ticker, str(frame["security_id"].iloc[-1]), sessions)
    year = calendar.today_ny().year                     # the sessions are New York dates, as on Watch lists
    returns = watchlists_board._performance(bars, sum(d.year == year for d in sessions))
    returns |= {"p6M": indicators.performance(bars, 126), "p3Y": indicators.performance(bars, 756)}
    closes = [b.close for b in bars]
    span = closes[-RANGE_SESSIONS:]
    return {
        "state": "data", "words": None, "last": closes[-1], "session": sessions[-1].isoformat(),
        "prev": closes[-2] if len(closes) > 1 else None,
        "market_cap": cap.get("market_cap"), "cap_session": cap["session_date"].isoformat() if cap else None,
        "returns": {k: returns[k] for k in ("p1W", "p1M", "p3M", "p6M", "pYTD", "p1Y", "p3Y", "p5Y")},
        "range52": {"low": min(span), "high": max(span), "sessions": len(span)},
        # five digits draw the same line at about half the bytes, as Watch lists' trend line
        "closes": {"days": [d.isoformat() for d in sessions], "values": [float(f"{c:.5g}") for c in closes]},
        "source": "Stored daily bars, on today's share basis",
    }


#: The five counts, from the best to the worst, as the store names them.
RATINGS = ("strong_buy", "buy", "hold", "sell", "strong_sell")


def _analysts(ticker: str) -> dict:
    """How many analysts say what, in the newest month stored. No trend: the store has too few months of its own (#1856)."""
    row = read.recommendation(ticker)
    if row is None:
        return {"state": "absent", "words": "No analyst rating counts stored."}
    asked = row["source_as_of"]
    return {"state": "data", "words": None, "month": row["period"].isoformat(), "as_of": asked and asked.isoformat(),
            "counts": {k: row[k] for k in RATINGS}, "source": "Finnhub, analyst rating counts"}


def _insiders(ticker: str) -> dict:
    """The insiders' own trades in the company's shares, from their Form 4 filings (#3259). ``as_of`` is the day the filings
    were last read, not the newest trade's: a company whose insiders are quiet is not out of date."""
    rows = ownership.insider_trades(ticker, calendar.today_ny())
    if not rows:
        return {"state": "absent", "words": "No insider trade stored for the last 12 months."}
    try:
        check = ops.latest_good_check(read.DATASET_OF_TABLE["insider_transactions"])
    except Exception:  # noqa: BLE001 - a locked ops store must not blank rows already read
        logger.warning("the newest Form 4 check could not be read", exc_info=True)
        check = None
    return {"state": "data", "words": None, "as_of": check and check["checked_on"], "rows": rows, "source": "SEC Form 4"}


def _figure(value, day, **more) -> dict:
    """One figure with its own day; a figure that is not there has no day either."""
    return {"value": value, "as_of": None if value is None or day is None else day.isoformat(), **more}


def _in_todays_shares(ticker: str, count: float, day: date, today: date) -> int:
    """A count of shares of ``day`` on today's share basis: ``ownership.short_pct`` of a round hundred shares of today."""
    return round(ownership.short_pct({ticker: (count, day, 100.0, today)})[ticker])


def _short(ticker: str) -> dict:
    """What is sold short, what a borrowed share costs, and the last fails to deliver (#3262), each figure with its own day:
    FINRA settles twice a month, IBKR's snapshot is nightly, the SEC is about two weeks late. Each is left out once it is
    older than its own need allows (``rcdata/needs/catalog.py``). FINRA's count and the SEC's are of the shares of their day:
    after a later split they are put on today's."""
    today, needs = calendar.today_ny(), catalog.NEEDS
    finra = ownership.finra_short_recent([ticker], today).get(ticker) or {}
    settled, short = finra.get("settlement_date"), finra.get("current_short")
    percent, basis = (earnings_reads._short_pct({ticker: (float(short), settled)}).get(ticker) or (None, None)
                      if short is not None else (None, None))
    loan = next(iter(read.shortable([ticker])[-1:]), {})
    seen = read._day(loan.get("session_date"))
    late = None if seen is None else earnings_reads._sessions_after(seen, calendar.previous_trading_day(today))
    if late is None or late > needs["ownership.shortable"].max_lag:
        loan = {}
    fails = read.fails_to_deliver([ticker], start=today - timedelta(days=needs["ownership.ftd"].max_lag), end=today)
    failed = max((read._day(r["settlement_date"]) for r in fails), default=None)
    # the SEC's file can name one day twice: the same count again, not more of it
    lost = max((r["quantity"] for r in fails if read._day(r["settlement_date"]) == failed), default=None)
    figures = {
        "shares": _figure(None if short is None else _in_todays_shares(ticker, short, settled, today), settled),
        "percent": _figure(percent, settled, of=basis),
        # FINRA's count before a split is of the old shares, so its change over one says nothing
        "change": _figure(None if finra.get("split_flag") else finra.get("change_pct"), settled),
        "days_to_cover": _figure(finra.get("days_to_cover"), settled),
        "borrow_fee": _figure(loan.get("fee_rate"), seen),
        "available": _figure(loan.get("available"), seen, capped=bool(loan.get("available_capped"))),
        "fails": _figure(None if lost is None else _in_todays_shares(ticker, lost, failed, today), failed),
    }
    days = [f["as_of"] for f in figures.values() if f["as_of"]]
    if not days:
        return {"state": "absent", "words": "No short interest stored."}
    return {"state": "data", "words": None, "as_of": figures["shares"]["as_of"] or max(days), "figures": figures,
            "source": "FINRA, IBKR, SEC"}


def _options(ticker: str) -> dict:
    """What the stored option chains say of the company (#3255), each figure with the session it is of. The walls and the flip
    are stored for the names of the option watch list and those near a report only."""
    today = calendar.today_ny()
    iv, chain, levels = (read_(ticker, today) for read_ in (option_figures.volatility, option_figures.chain_day, option_figures.levels))
    if not iv and not chain and not levels:
        return {"state": "absent", "words": "No option figures stored."}
    expiry, partial = chain.get("expiry"), levels.get("partial")
    return {"state": "data", "words": None, "as_of": max(p["session"] for p in (iv, chain, levels) if p).isoformat(), "figures": {
        **{k: _figure(iv.get(k), iv.get("session")) for k in ("iv30", "iv_rank", "iv_rv")},
        "move": _figure(chain.get("move"), chain.get("session"), expiry=expiry and expiry.isoformat()),
        "put_call": _figure(chain.get("put_call"), chain.get("session")),
        **{k: _figure(levels.get(k), levels.get("session"), partial=partial) for k in ("put_wall", "gamma_flip", "call_wall")}},
        "source": "Option chains, daily bars"}


def _safely(what: str, ticker: str, make, failed: dict) -> dict:
    try:
        return make(ticker)
    except Exception as exc:  # noqa: BLE001 - as a card
        logger.warning("company page: the %s could not be read for %s", what, ticker, exc_info=True)
        return {**failed, "words": _why(exc)}


def answer(ticker: str, earnings) -> tuple[dict, bool]:
    """Everything stored of ``ticker`` (upper case), and whether the answer may be kept: one with a part that could not
    be read at this moment may not. ``earnings()`` gives Earnings Radar's page as its own route has it."""
    # A lock another process holds is waited for briefly: a card that says so beats a page that hangs for 29 s.
    with rawstore.brief_wait():
        who = _safely("name", ticker, _who, {"known": None, "name": ticker, "etf": False})
        body = {"ok": True, "ticker": ticker, **who, "identity": None, "price": None, "analysts": None, "insiders": None,
                "short": None, "options": None, "cards": []}
        if who["known"] is False:
            return body, True
        body["identity"] = _safely("identity", ticker, _identity, {"state": "unread"})
        body["price"] = _safely("price", ticker, _price, {"state": "unread"})
        body["analysts"] = _safely("analyst counts", ticker, _analysts, {"state": "unread"})
        body["insiders"] = _safely("insider trades", ticker, _insiders, {"state": "unread"})
        body["short"] = _safely("short interest", ticker, _short, {"state": "unread"})
        body["options"] = _safely("option figures", ticker, _options, {"state": "unread"})
        cards = [_card(board, ticker, earnings) for board in BOARDS]
    body["cards"] = [card for card, _ in cards]
    again = who["known"] is None or any(
        body[part]["state"] == "unread" for part in ("identity", "price", "analysts", "insiders", "short", "options"))
    return body, not again and not any(moment for _, moment in cards)


def files(ticker: str) -> tuple:
    """The written files the answer is cut from, by time and size: with the stores' own stamp, the answer's key."""
    envelopes = [runners.COMOVEMENT_LATEST, runners.VALUE_CHAIN_LATEST, runners.RELATEDNESS_LATEST,
                 runners.ASYMMETRIC_GROWTH_LATEST, runners.SWING_LATEST, runners.FUNDAMENTALS_LATEST, runners.SEC_13F_LATEST]
    stamps = []
    for path in (runners.EARNINGS_LATEST, *map(v2_envelope.envelope_path, envelopes),
                 v2_parts.part_path(runners.RELATEDNESS_LATEST, relatedness_report.peers_part_key(ticker))):
        try:
            st = path.stat()
            stamps.append((st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            stamps.append(None)
    return tuple(stamps)
