"""The Earnings board's one reader of the market store: the market-wide series it scores against.

The same shape as ``module_spx_gamma/store_reads.py`` (PR 3), and for the same reason: each reader is a thin mapping
over ``rcdata.read``, which opens the serving file read-only for the one call and closes it again. Nothing here keeps
a connection, runs SQL of its own, or calls a provider. A series the store does not hold comes back as a "not stored"
marker — never an exception, and never a live read.

Each function is named after the need the internal data API will serve it as, so the API later wraps this module
rather than the board:

- ``dgs10_map`` (``macro.dgs10``): the 10-year Treasury yield observations rule R6 pairs its reaction returns with.
  The series is ``market_series``'s own FRED row (``core.rotation_reference.MACRO_SERIES["US10Y"]["series"]``), the
  same row the Rotation board's macro map reads, so the two boards cannot disagree about a yield.
- ``estimates`` (``fundamentals.estimates``): the current-quarter EPS trend and revision counts rule R1 reads, from
  the fundamentals store's ``estimate_latest`` (``rcdata/build/fundamentals/estimates.py``, the same D14 value
  columns). The old nightly made one Yahoo request per ticker for these; the fundamentals build fetches them now.
- ``short_interest`` (``ownership.short_interest``): rule R5's squeeze inputs from FINRA's twice-monthly settlement short
  interest (``finra_short_interest``, the owner's B on #287): shares short over the float the prices store holds, FINRA's
  days to cover, and IBKR's borrow fee of the newest snapshot. The nightly D10 table of UW's daily figure and the live
  ``/short_screener`` call it fell back to are no longer read: the two series measure different things.
- ``company_names`` (``identity.security``): the company names, which the stored calendar does not carry (#2666).
- ``insider_buys`` (``ownership.insider``, ``ownership.periods_13f``): the 13F board's open-market insider buys of the last 90 days, a display
  column (#1867).
- ``reported_quarters`` (``fundamentals.earnings_reported``, ``fundamentals.companies``): the reported EPS series rule R2
  scores, one per company and found through its CIK (#2276).
- ``rule_financials`` (``fundamentals.companies``, ``fundamentals.statements``): the SEC quarters rules R3 and R7 score, through
  ``core.fundamentals_layer`` (which reads ``sec.read`` too) and ``financials.rule_records`` (#2350).
- ``earnings_options`` (``earnings.options``): rule R4's GEX levels, spot exposures by strike and term structure from
  the options store's earnings set, the evening before a report (avo's O1 = A). A name without one has no GEX for R4.
- ``evenings_before`` (``earnings.options``): the last evening before a report that has passed, for the card's GEX column
  only (#2819).

Before this module the board read the nightly ``macro_series`` table of ``raw.duckdb`` and called FRED itself when
that table was empty or stale (``stored_inputs.dgs10_map`` and ``macro_watch.fred_daily_map``). The market build
(``rcdata/build/market_series.py``) already fetches the same FRED series, so both of those are gone.
"""
from __future__ import annotations

import json
import logging
import math
from datetime import date, timedelta

from revenuechaser.core import calendar, fundamentals_layer, ownership, spine_reads
from revenuechaser.core.rotation_reference import MACRO_SERIES
from revenuechaser.module_earnings_radar import financials, results
from revenuechaser.rcdata import call_quarter, read
from revenuechaser.rcdata.needs.catalog import FromCatalog

from .rules import transcript_split

logger = logging.getLogger(__name__)

SERIES_SOURCE = "rcdata:market_series"
ESTIMATES_SOURCE = "rcdata:estimate_latest"
# Sessions an observation may lag the board's day by before it is not read. The limit the old stored reader had
# (``stored_inputs.MAX_LAG["macro_series"]``): FRED posts a day late, so a normal night reads 1 or 2, and 3 covers one
# missed night. Past that the series would silently pair fewer and fewer recent dates, so it is "not stored" instead.
# The catalog is the single owner of this number (avo, 29 Oct 2026). ``MAX_LAG`` stays readable as a mapping for the
# callers that have always used it; both it and the hash answer from ``macro.dgs10``.
_NEED_OF_LAG = {"dgs10": "macro.dgs10"}


def max_lag() -> dict[str, int]:
    """``{input: sessions it may lag by}``, read from the need catalog on every call."""
    from revenuechaser.rcdata import needs
    return {key: needs.catalog.NEEDS[need].max_lag for key, need in _NEED_OF_LAG.items()}


# One class for every board's limits map, in the needs layer since #330 (SPX Gamma reads its lags the same way).
_FromCatalog = FromCatalog


MAX_LAG = _FromCatalog(max_lag)
# The newest observations the board pairs (R6): the window the old reader asked for.
DGS10_LIMIT = 80
# Calendar days read back to find ``DGS10_LIMIT`` observations: 80 sessions is about 16 weeks, doubled for holidays
# and the days FRED has no value for.
_LOOKBACK_DAYS = 240
DGS10_SERIES = tuple(MACRO_SERIES["US10Y"]["series"])
# The dataset name the fundamentals estimates are checked under (``rcdata/build/fundamentals/estimates.NAME``, "yfinance/estimates").
ESTIMATES_DATASET = "yfinance/estimates"
# Calendar days a stored estimate may be old before it is not read. The fundamentals build asks each company
# in three rounds a week (``rcdata/build/fundamentals/estimates``), so a normal read is 0 to 4 days old and 14 covers
# the rounds of a whole missed week. Past that the build has stopped renewing it: R1 would score an old EPS trend
# without a word, so the row is "not stored" instead. The nightly table the board read before allowed 5 sessions, but it
# was asked every night. Default chosen in the PR 285 review; change it if avo prefers.
_NEED_OF_AGE = {"estimates": "fundamentals.estimates", "short_interest": "ownership.short_interest"}


def max_age_days() -> dict[str, int]:
    """``{input: calendar days it may be old}``, read from the need catalog on every call."""
    from revenuechaser.rcdata import needs
    out = {}
    for key, name in _NEED_OF_AGE.items():
        need = needs.catalog.NEEDS[name]
        if need.max_lag_unit != "days":
            raise ValueError(f"{name}: this reader counts calendar days, the catalog says {need.max_lag_unit}")
        out[key] = need.max_lag
    return out


MAX_AGE_DAYS = _FromCatalog(max_age_days)


def _day(value) -> date | None:
    if value is None:
        return None
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _sessions_after(obs: date, day: date) -> int | None:
    """NYSE sessions after ``obs`` up to and including ``day`` (0 when ``obs >= day``); None past the calendar."""
    n, d = 0, obs
    while n <= 40:
        try:
            d = calendar.next_trading_day(d)
        except ValueError:
            return None
        if d > day:
            return n
        n += 1
    return None


def _missing(what: str, day, reason: str | None = None, source: str = SERIES_SOURCE,
             status: str | None = None) -> dict:
    """The "not stored" marker every reader here returns instead of raising or reading live."""
    label = f"{what} not stored" + (f" for {_iso(day)}" if day is not None else "") + \
            (f" ({reason})" if reason else "")
    return {"stored": False, "label": label, "source": source, "source_as_of": None,
            "status": status if status is not None else _status()}


def _iso(value) -> str | None:
    return None if value is None else str(value)[:10]


def _status(dataset: str = "market_series") -> str:
    try:
        return read.dataset_status(dataset)
    except Exception as exc:                                  # noqa: BLE001 - a status read must not fail a render
        logger.warning("earnings market-store status read failed: %s", exc)
        return "unknown"


def _estimates_status() -> str:
    return _status(ESTIMATES_DATASET)


def dgs10_map(latest: date | None = None) -> tuple[dict[str, float], dict]:
    """``({"YYYY-MM-DD": yield}, note)``: the newest ``DGS10_LIMIT`` stored 10-year yield observations.

    ``latest`` is the day the freshness is measured against (default the latest complete session). An empty map means
    the board has no yield series: either nothing is stored, or the newest observation lags ``latest`` by more than
    ``MAX_LAG["dgs10"]`` sessions. The note says which, and carries the dataset's own check result.
    """
    try:
        day = _day(latest) or calendar.latest_complete_session()
    except ValueError:
        return {}, _missing("the 10-year yield", latest, "outside the calendar")
    series_id, source = DGS10_SERIES
    try:
        rows = read.market_series([series_id], start=day - timedelta(days=_LOOKBACK_DAYS), end=day)
    except Exception as exc:                                  # noqa: BLE001 - a store error is "not stored"
        logger.warning("earnings market-store read failed: %s", exc)
        return {}, _missing("the 10-year yield", day, f"read failed: {type(exc).__name__}")
    out: dict[str, float] = {}
    for r in rows:
        if r.get("source") != source or r.get("value") is None:
            continue
        obs = _day(r.get("obs_date"))
        if obs is not None:
            out[obs.isoformat()] = float(r["value"])
    if not out:
        return {}, _missing("the 10-year yield", day)
    newest = max(out)
    lag = _sessions_after(date.fromisoformat(newest), day)
    if lag is None or lag > MAX_LAG["dgs10"]:
        return {}, _missing("the 10-year yield", day, f"stale: newest observation {newest}")
    kept = dict(sorted(out.items())[-DGS10_LIMIT:])
    return kept, {"stored": True, "label": f"the 10-year yield through {newest}", "source": SERIES_SOURCE,
                  "source_as_of": newest, "status": _status()}


# The nine columns rule R1 reads: the EPS trend and the 7/30-day revision counts. The names the fundamentals store
# serves are D14's own (``rcdata/build/fundamentals/estimates.value_columns``), so no renaming happens here.
ESTIMATE_FIELDS = ("eps_trend_current", "eps_trend_7d", "eps_trend_30d", "eps_trend_60d", "eps_trend_90d",
                   "eps_rev_up_7d", "eps_rev_up_30d", "eps_rev_down_7d", "eps_rev_down_30d")
#: The page's name of each source of ``estimate_latest``.
ESTIMATE_SOURCES = {"alphavantage/earnings_estimates": "Alpha Vantage", "yfinance/estimates": "Yahoo"}
ESTIMATE_PERIOD = "0q"               # the current quarter: the print R1 scores


def _quarter_end(payload) -> date | None:
    """The day the row's quarter ends, as the provider gave it (``payload.period_end.endDate``, #2721); None where it gave none."""
    try:
        payload = json.loads(payload) if isinstance(payload, str) else payload
        return _day_or_none((payload["period_end"] or {}).get("endDate"))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def estimates(tickers, today: date | None = None) -> tuple[dict[str, dict], dict]:
    """``({ticker: current-quarter row}, note)`` from the fundamentals store's ``estimate_latest``.

    Only ``ESTIMATE_PERIOD`` is kept: that is the print R1 scores. A ticker the store has no row for is absent from
    the map, and R1 stays unavailable on its card (it is logged only, weight 0) — never a reason to call a provider.
    So is a ticker whose row has no as-of day or is more than ``MAX_AGE_DAYS["estimates"]`` days older than ``today``
    (default New York's today); the note counts those it left out. ``quarter_end`` is the day the row's quarter ends, or None;
    ``source`` the name of its provider.
    """
    try:
        today = _day(today) or calendar.today_ny()
    except ValueError:
        today = calendar.today_ny()
    oldest = today - timedelta(days=MAX_AGE_DAYS["estimates"])
    names = sorted({str(t).strip().upper() for t in (tickers or []) if str(t or "").strip()})
    if not names:
        return {}, _missing("the analyst estimates", None, "no ticker asked", source=ESTIMATES_SOURCE,
                            status=_estimates_status())
    try:
        rows = read.estimates(names)
    except Exception as exc:                                  # noqa: BLE001 - a store error is "not stored"
        logger.warning("earnings fundamentals-store read failed: %s", exc)
        return {}, _missing("the analyst estimates", None, f"read failed: {type(exc).__name__}",
                            source=ESTIMATES_SOURCE, status=_estimates_status())
    out: dict[str, dict] = {}
    as_of: list[str] = []
    stale: dict[str, str | None] = {}
    for r in rows:
        if str(r.get("period") or "") != ESTIMATE_PERIOD:
            continue
        ticker = str(r.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        day = _day(r.get("source_as_of"))
        if day is None or day < oldest:
            stale[ticker] = _iso(day)
            continue
        out[ticker] = {**{k: r.get(k) for k in ESTIMATE_FIELDS}, "quarter_end": _quarter_end(r.get("payload")),
                       "source": ESTIMATE_SOURCES.get(r.get("source"))}
        as_of.append(day.isoformat())
    left_out = f"{len(stale)} left out as older than {MAX_AGE_DAYS['estimates']} days" if stale else ""
    if not out:
        newest_stale = max((d for d in stale.values() if d), default=None)
        reason = (left_out + (f", newest {newest_stale}" if newest_stale else "")) if stale else None
        return {}, _missing("the analyst estimates", None, reason, source=ESTIMATES_SOURCE,
                            status=_estimates_status())
    return out, {"stored": True,
                 "label": f"{len(out)} of {len(names)} names have estimates" + (f"; {left_out}" if left_out else ""),
                 "source": ESTIMATES_SOURCE, "source_as_of": max(as_of), "status": _estimates_status()}


SHORT_SOURCE = "rcdata:finra_short_interest"
SHORT_DATASET = "finra/short_interest"
FEE_NEED = "ownership.shortable"
#: The main float; Yahoo's (``yfinance/float``) was its check (#1473), not read since 28 Dec 2026 (``due.SOURCE_ENDS``).
MAIN_FLOAT = "tradingview/float"


def _short_status() -> str:
    return _status(SHORT_DATASET)


def _float_factor(counts: list[tuple[date, float]], periods: list[dict]) -> float:
    """The split factor of the basis the newest of ``counts`` (``[(day, shares)]``, by day) is on; 1 is today's basis.

    A float's day is only its fetch day: TradingView kept serving FULC's old float after the split day, and changed
    BLNK's (22 Dec 2026). So the first count is on its own day's basis, and a later split is taken as applied only
    when a step between two counts is nearer to that split's ratio than to no change.

    shortcut: a history that starts after a split is taken as restated for it (nothing older to compare with).
    """
    first = counts[0][0]
    periods = sorted(periods, key=lambda p: _day(p.get("valid_to")) or date.max)   # the oldest came last
    factor = 1 / (read._adjust(1.0, first, periods) or 1.0)
    due = []                                                  # the ratio of each split after the first count
    for p, after in zip(periods, [*[q.get("split_factor") for q in periods[1:]], 1.0]):
        ends = _day(p.get("valid_to"))
        if ends is not None and ends > first and p.get("split_factor") and after:
            due.append(float(p["split_factor"]) / float(after))
    for (_, before), (_, now) in zip(counts, counts[1:]):
        step = math.log(before / now)
        for ratio in list(due):
            if abs(step - math.log(ratio)) < abs(step):
                due.remove(ratio)
                factor /= ratio
                step -= math.log(ratio)
    return factor


def _short_pct(shorts: dict[str, tuple[float, date]]) -> dict[str, tuple[float, str]]:
    """``{ticker: (percent short, "float" | "outstanding")}`` of ``{ticker: (shares short, settlement day)}``: over
    TradingView's newest float, else Yahoo's (#1413: Yahoo gave WATR 5,776 shares beside TradingView's 17.9 million),
    else, for a name with no float, over its newest shares outstanding (the SEC cover). A float is put on the
    settlement day's split basis first (``_float_factor``); the cover by ``core.ownership.short_pct``.

    When a split follows the settlement, the float is the last one from before it: FINRA's count is of that share basis
    too, and shares sold after the split are not in it (ABTS, 22 Dec 2026: a 1-for-22, the float fell 3.4 times; its
    new float with FINRA's old count read 35 % for about 10).

    A float that reads over 100 % short is taken as wrong and the next source is asked (GEF-B, 22 Dec 2026:
    TradingView 214,024 shares, 230 %; Yahoo 26.7 million). A name whose every float does so has no percentage.

    shortcut: no age limit on any count (they move slowly), so a name only Yahoo has keeps its float of 28 Dec 2026; add
    one if R5 ever reads a count that is years old.
    """
    ids = read.security_ids(shorts)
    series: dict[tuple, list[tuple[date, float]]] = {}
    for r in read.shares(ids.values()):                       # by day, then source
        day, value = _day(r.get("as_of")), r.get("value")
        if value and value > 0 and day is not None:
            main = r.get("measure") == "float" and r.get("source") == MAIN_FLOAT
            series.setdefault((r.get("security_id"), r.get("measure"), main), []).append((day, float(value)))
    periods = _extra(lambda sids: read._split_factors(set(sids)), list(ids.values()), "split factor")
    out, covers = {}, {}
    for t, sid in ids.items():
        short, settled = shorts[t]
        floats = [c for c in (series.get((sid, "float", main)) for main in (True, False)) if c]
        known = periods.get(sid, [])
        basis = read._adjust(1.0, settled, known)
        split = min((day for p in known if (day := _day(p.get("valid_to"))) and day > settled
                     and read._adjust(1.0, day, known) != basis), default=date.max)
        floats = [[c for c in counts if c[0] < split] or counts for counts in floats]
        for counts in floats:
            pct = 100.0 * short / counts[-1][1] * _float_factor(counts, known) * (basis or 1.0)
            if pct <= 100.0:
                out[t] = (pct, "float")
                break
        cover = series.get((sid, "outstanding", False))
        if cover and not floats:
            covers[t] = (short, settled, cover[-1][1], cover[-1][0])
    out.update({t: (pct, "outstanding") for t, pct in ownership.short_pct(covers).items()})
    return out


def _fees(names: list[str]) -> dict[str, float]:
    """``{ticker: borrow fee}`` from IBKR's newest snapshot, when it is inside ``ownership.shortable``'s session lag."""
    from revenuechaser.rcdata import needs
    lag_max = needs.catalog.NEEDS[FEE_NEED].max_lag
    latest = calendar.latest_complete_session()
    out: dict[str, float] = {}
    for r in read.shortable(names):
        day, fee = _day(r.get("session_date")), r.get("fee_rate")
        lag = None if day is None else _sessions_after(day, latest)
        if fee is not None and lag is not None and lag <= lag_max:
            out[str(r.get("ticker") or "").upper()] = float(fee)
    return out


def _extra(reader, names, what: str) -> dict:
    """The float and the fee are extras to FINRA's figures: a failed read leaves them out, never the row."""
    try:
        return reader(names)
    except Exception as exc:                                  # noqa: BLE001 - a store error is "not stored"
        logger.warning("earnings short interest: the %s read failed: %s", what, exc)
        return {}


def short_interest(tickers, today: date | None = None) -> tuple[dict[str, dict], dict]:
    """``({ticker: R5 squeeze inputs}, note)`` from FINRA's newest settlement of each name in the ownership store.

    A row is ``{"si_pct", "si_basis", "days_to_cover", "borrow_fee", "settlement_date"}``: shares short as a percent
    of the float, or of the shares outstanding when the prices store has no float (``si_basis`` says which; both None
    when it has neither, or only floats that read over 100 %), FINRA's days to cover, IBKR's borrow fee (None when
    its snapshot is older than ``ownership.shortable`` allows) and the settlement day the figure is as of. A name
    whose newest settlement is more than ``MAX_AGE_DAYS["short_interest"]`` calendar days before ``today`` (default
    New York's today) is absent, and so is one FINRA does not list: R5 then reads flow only. Never a provider call.
    """
    try:
        today = _day(today) or calendar.today_ny()
    except ValueError:
        today = calendar.today_ny()
    oldest = today - timedelta(days=MAX_AGE_DAYS["short_interest"])
    names = sorted({str(t).strip().upper() for t in (tickers or []) if str(t or "").strip()})
    if not names:
        return {}, _missing("the short interest", None, "no ticker asked", source=SHORT_SOURCE, status=_short_status())
    try:
        best = ownership.finra_short(names, oldest, today)   # newest settlement per name, the 13F board's reader too
    except Exception as exc:                                  # noqa: BLE001 - a store error is "not stored"
        logger.warning("earnings ownership-store read failed: %s", exc)
        return {}, _missing("the short interest", None, f"read failed: {type(exc).__name__}", source=SHORT_SOURCE,
                            status=_short_status())
    pcts = _extra(_short_pct, {t: (float(r["current_short"]), r["settlement_date"]) for t, r in best.items()
                               if r.get("current_short") is not None}, "float")
    fees = _extra(_fees, names, "borrow fee")
    out: dict[str, dict] = {}
    for ticker, r in best.items():
        dtc = r.get("days_to_cover")
        si, basis = pcts.get(ticker) or (None, None)
        out[ticker] = {"si_pct": si, "si_basis": basis,
                       "days_to_cover": None if dtc is None else float(dtc), "borrow_fee": fees.get(ticker),
                       "settlement_date": r["settlement_date"].isoformat()}
    if not out:
        return {}, _missing("the short interest", None, f"no settlement inside {MAX_AGE_DAYS['short_interest']} days",
                            source=SHORT_SOURCE, status=_short_status())
    newest = max(r["settlement_date"] for r in out.values())
    return out, {"stored": True,
                 "label": f"{len(out)} of {len(names)} names have FINRA short interest, settlement {newest}",
                 "source": SHORT_SOURCE, "source_as_of": newest, "status": _short_status()}


def company_names(tickers) -> dict[str, str]:
    """``{ticker: name}`` from the spine's ``security`` rows (#2666): the stored calendar carries no name. A ticker
    without a name has no key; ``{}`` when the spine cannot be read, and the board shows "—"."""
    try:
        return {r["ticker"]: r["name"] for r in read.identity(tickers) if r.get("name")}
    except Exception as exc:                                  # noqa: BLE001 - a display column; the cards stand
        logger.warning("earnings company names read failed: %s: %s", type(exc).__name__, exc)
        return {}


def market_caps(tickers) -> dict[str, float]:
    """``{ticker: market cap}`` from the prices store (#2915): the issuer's, every listed class together, as the
    universe has it (``core/universe.py``). A ticker without a current one has no key; ``{}`` when the store cannot be
    read, and the board shows "—". Display and ledger only, no score or gate reads it."""
    try:
        return {t: float(r["issuer_market_cap"]) for t, r in spine_reads.latest_market(tickers).items() if r.get("issuer_market_cap")}
    except Exception as exc:                                  # noqa: BLE001 - a display column; the cards stand
        logger.warning("earnings market caps read failed: %s: %s", type(exc).__name__, exc)
        return {}


def insider_buys(tickers) -> dict[str, dict] | None:
    """``{ticker: {usd, buys, buyers, cluster, newest, dropped}}``: the SEC 13F board's "Insider buys 90d" for these
    names, from the same reader and the same quarters' closes (#1867). The quarters are the 13F store's, not only
    these names', so the newest close is the one that board uses. A name with no buy has no key; None when the store
    is missing or cannot be read, so the board does not call that "no buy". Display only, no score reads it."""
    from revenuechaser.core import prices
    names = sorted({str(t).strip().upper() for t in (tickers or []) if str(t or "").strip()})
    if not names:
        return {}
    try:
        why = read.missing("ownership", "sec/form4")          # a missing file reads as no rows, it does not raise
        if why:
            logger.warning("earnings insider buys not read: %s", why)
            return None
        quarters = [p["period"].isoformat() for p in read.periods_13f()][-4:]
        return ownership.insider_buys_checked(names, prices.quarter_end_closes(names, quarters))
    except Exception as exc:                                  # noqa: BLE001 - a display column; the cards stand
        logger.warning("earnings insider buys read failed: %s: %s", type(exc).__name__, exc)
        return None


STATEMENT_CHUNK = 100     # names per read: a company's 16 quarters are hundreds of rows, a run scores up to 500 names


def rule_financials(report_days: dict[str, date | None]) -> dict[str, tuple[list[dict], str]]:
    """``{ticker: (rows, why)}`` for every ticker of ``{ticker: report day}``: the SEC quarters rules R3 and R7 score, or no rows
    and the reason (``financials.rule_records``, #2350). Only the rules' own rows are kept of each read."""
    names, out = list(report_days), {}
    unread = ([], financials.UNREADABLE)
    if names and not fundamentals_layer.reads_layer():        # a missing file reads as no rows, it does not raise
        logger.warning("earnings financials not read: %s", fundamentals_layer.source_state()["reason"])
        return dict.fromkeys(names, unread)
    for i in range(0, len(names), STATEMENT_CHUNK):
        chunk = names[i:i + STATEMENT_CHUNK]
        try:
            found = fundamentals_layer.records_many(chunk)
        except Exception as exc:                              # noqa: BLE001 - R3 and R7 say "no data"; the cards stand
            logger.warning("earnings financials read failed: %s: %s", type(exc).__name__, exc)
            out.update(dict.fromkeys(chunk, unread))
            continue
        for ticker in chunk:
            annual, quarterly, _meta = found.get(str(ticker).strip().upper()) or ([], [], {})
            try:
                out[ticker] = financials.rule_records(quarterly=quarterly, annual=annual, report_day=report_days[ticker])
            except Exception as exc:                          # noqa: BLE001 - one company's records cost only that company
                logger.warning("earnings financials of %s failed: %s: %s", ticker, type(exc).__name__, exc)
                out[ticker] = unread
    return out


OPTIONS_SOURCE = "rcdata:er_options"
OPTIONS_DATASET = "uw/option_screener"
#: The dataset whose status a name's stored evening carries, by the row's ``source`` (#2019: ThetaData's chain since
#: 17 Dec 2026; UW's screener rows end 2026-12-04).
OPTIONS_DATASET_OF_SOURCE = {"thetadata": "thetadata/option_chain", "uw": OPTIONS_DATASET}
OPTIONS_NEED = "earnings.options"
GEX_LEVEL_FIELDS = ("call_wall", "gamma_flip", "gamma_magnet", "put_wall")


def earnings_options(tickers, latest: date | None = None) -> tuple[dict[str, dict], dict]:
    """``({ticker: R4's option inputs}, note)`` from the options store's earnings set (avo's O1 = A, 10 Nov 2026).

    ``uw/option_screener`` fetches, on the evening before a report, the same UW answers R4 reads: the GEX levels
    (``er_options``), the spot exposures by strike (``option_strike``) and the term structure (``option_expiry``),
    set ``earnings``. A row is ``{"session_date", "report_date", "gex_levels", "strikes", "term"}``: ``strikes`` in
    the field names of UW's spot-exposure rows, ``term`` as ``{"date", "expiry", "dte", "volatility"}`` rows like
    UW's term structure (R4's ex-event curve reads the date and the expiry).
    Only each name's newest evening counts, and only when it lags ``latest`` (default the latest complete session)
    by no more than ``earnings.options`` allows. A name with no such row is absent, and R4 has no GEX for it.
    """
    from revenuechaser.rcdata import needs
    names = sorted({str(t).strip().upper() for t in (tickers or []) if str(t or "").strip()})
    status = _status(OPTIONS_DATASET_OF_SOURCE["thetadata"])     # the live provider, for the not-stored notes
    if not names:
        return {}, _missing("the earnings option set", None, "no ticker asked", source=OPTIONS_SOURCE, status=status)
    try:
        day = _day(latest) or calendar.latest_complete_session()
        lag_max = needs.catalog.NEEDS[OPTIONS_NEED].max_lag
        newest: dict[str, dict] = {}
        for r in read.earnings_options(start=day - timedelta(days=10), end=day, tickers=names):
            t, s = str(r.get("ticker") or "").upper(), _day(r.get("session_date"))
            lag = None if s is None else _sessions_after(s, day)
            if lag is not None and lag <= lag_max and (t not in newest or s > newest[t]["session_date"]):
                newest[t] = {"session_date": s, "report_date": _day(r.get("report_date")),
                             "gex_levels": {f: r.get(f) for f in GEX_LEVEL_FIELDS}, "source": r.get("source")}
        for t, row in newest.items():          # sequential on purpose: one read-only handle at a time
            row["strikes"] = read.option_strikes(t, row["session_date"], set_name="earnings")
            row["term"] = [{"date": row["session_date"].isoformat(), "expiry": str(e["expiry"]),
                            "dte": e["days_to_expiry"], "volatility": e["volatility"]}
                           for e in read.option_expiries(t, row["session_date"], set_name="earnings")
                           if e.get("volatility") is not None and e.get("days_to_expiry") is not None]
    except Exception as exc:                                  # noqa: BLE001 - a store error is "not stored"
        logger.warning("earnings options-store read failed: %s", exc)
        return {}, _missing("the earnings option set", latest, f"read failed: {type(exc).__name__}",
                            source=OPTIONS_SOURCE, status=status)
    if not newest:
        return {}, _missing("the earnings option set", day, source=OPTIONS_SOURCE, status=status)
    newest_row = max(newest.values(), key=lambda r: r["session_date"])
    as_of = newest_row["session_date"].isoformat()
    status = _status(OPTIONS_DATASET_OF_SOURCE.get(newest_row.get("source"), OPTIONS_DATASET))
    return newest, {"stored": True, "label": f"{len(newest)} of {len(names)} names have the evening's option set",
                    "source": OPTIONS_SOURCE, "source_as_of": as_of, "status": status}


#: The earnings set holds a name on the two evenings before its report: five calendar days back spans a long weekend.
EVENING_BEFORE_DAYS = 5


def evenings_before(report_days: dict[str, date | None], today: date | None = None) -> dict[str, dict]:
    """``{ticker: {"session_date", "gex_levels"}}``: the newest stored evening before a report day that is today or past.

    For the card's GEX column only (#2819); R4 reads :func:`earnings_options`. The evening is strictly before the report day
    of ``report_days``, so no level is from after the release, whatever its time of day. A coming report is not asked
    here, and a name without such an evening is absent."""
    today = today or calendar.today_ny()
    past = {str(t).strip().upper(): d for t, d in (report_days or {}).items() if d is not None and d <= today}
    if not past:
        return {}
    reach = timedelta(days=EVENING_BEFORE_DAYS)
    try:
        out: dict[str, dict] = {}
        for r in read.earnings_options(start=min(past.values()) - reach, end=max(past.values()) - timedelta(days=1),
                                       tickers=sorted(past)):
            ticker, evening = str(r.get("ticker") or "").upper(), _day(r.get("session_date"))
            levels = {f: r.get(f) for f in GEX_LEVEL_FIELDS}
            if ticker not in past or evening is None or all(v is None for v in levels.values()):
                continue
            if past[ticker] - reach <= evening < past[ticker] and (
                    ticker not in out or evening > out[ticker]["session_date"]):
                out[ticker] = {"session_date": evening, "gex_levels": levels}
    except Exception as exc:                                  # noqa: BLE001 - a display column; the cards stand
        logger.warning("earnings evenings read failed: %s: %s", type(exc).__name__, exc)
        return {}
    return out


RELEASE_SOURCE = "rcdata:filing_section"
RELEASE_DATASET = "sec/forms"
#: How old an earnings press release may be and still be the **last** quarter's. A company reports every ~91 days,
#: so a release older than this means the board is looking at a name that has skipped a report (or whose 8-K the
#: filing list has not caught), and its words are no longer about the quarter that is about to be reported.
RELEASE_MAX_AGE_DAYS = 200


def _day_or_none(value):
    """``_day`` for a value that came from a caller or from a store row: an unreadable one is ``None``.

    ``_day`` is ``date.fromisoformat(str(value)[:10])``, so it raises ``ValueError`` on ``""``, ``"N/A"`` or any
    other text that is not a date. This reader promises a store error is "not stored" and never an exception
    (#1240 review), and both a card's own report date and a stored ``filing_date`` reach it from outside, so
    neither may turn a board render into a traceback. A date that cannot be read is treated as no date: the row
    is skipped, or the name keeps its newest release, which is the same answer as a missing value.
    """
    try:
        return _day(value)
    except ValueError:
        return None


def release_texts(tickers, report_dates: dict | None = None,
                  today: date | None = None) -> tuple[dict[str, dict], dict]:
    """``({ticker: {text, filing_date, accession, document, chars}}, note)``: the newest earnings press release
    each name filed **before** the report the board is scoring (R8's text half, #1214).

    The text is the EX-99.1 exhibit of the newest 8-K carrying item 2.02, cut whole by ``sec/forms`` and served as
    ``filing_section``'s ``release`` row. The ticker is mapped to its filer through ``fundamental_company``, which
    is the same CIK the statements are filed under.

    **Strictly before the report date.** The board scores a card before its print, so the usable words are the
    previous quarter's. On the morning of a report the newest release *is* that print's, and reading it would hand
    the rule the answer it is meant to anticipate — so a release filed on or after the card's report date is
    dropped, and a name whose only release is that one is simply absent from the map. ``report_dates`` is
    ``{ticker: date}``; a name it does not name keeps its newest release.

    **One row per filer, so there is no release history.** ``read.form_release`` serves the newest ``release`` row
    for a CIK, and the cut rewrites a company's partition whole, so last quarter's release is gone from
    ``filing_section`` the moment a new 8-K item 2.02 arrives. Two things follow, and both are deliberate (#1240
    review, owner's call 21 Nov 2026 that R8's own source will be a provider transcript rather than an SEC
    document, so keeping SEC release history is out of scope): on the morning a company prints, the only stored
    row *is* that print's, it is dropped by the rule above, and the name is absent — R8 falls back rather than
    reading the answer; and a backtest over past quarters cannot be run from this table (#1250). The raw exhibits
    on disk do accumulate, so the history is recoverable if it is ever wanted; only the serving layer keeps one.

    A name with no release is absent and R8 falls back to the retail-call-share slot it has always had. A store
    error is "not stored", never an exception and never a live read.
    """
    names = sorted({str(t).strip().upper() for t in (tickers or []) if str(t or "").strip()})
    status = _status(RELEASE_DATASET)
    if not names:
        return {}, _missing("the earnings press releases", None, "no ticker asked", source=RELEASE_SOURCE,
                            status=status)
    try:
        today = _day(today) or calendar.today_ny()
    except ValueError:
        today = calendar.today_ny()
    oldest = today - timedelta(days=RELEASE_MAX_AGE_DAYS)
    wanted = {str(k).strip().upper(): _day_or_none(v) for k, v in (report_dates or {}).items()}
    try:
        of_cik: dict[str, list[str]] = {}
        for row in read.fundamental_companies(names):
            cik = str(row.get("cik") or "").strip()
            ticker = str(row.get("ticker") or "").strip().upper()
            if cik and ticker:
                of_cik.setdefault(cik, []).append(ticker)
        rows = read.form_release(sorted(of_cik)) if of_cik else []
    except Exception as exc:                                  # noqa: BLE001 - a store error is "not stored"
        logger.warning("earnings release-text read failed: %s", exc)
        return {}, _missing("the earnings press releases", None, f"read failed: {type(exc).__name__}",
                            source=RELEASE_SOURCE, status=status)
    out: dict[str, dict] = {}
    after, stale = 0, 0
    for r in rows:
        filed = _day_or_none(r.get("filing_date"))
        text = str(r.get("text") or "")
        if filed is None or not text:
            continue
        if filed < oldest:
            stale += 1
            continue
        for ticker in of_cik.get(str(r.get("cik") or "").strip(), []):
            report = wanted.get(ticker)
            if report is not None and filed >= report:
                after += 1
                continue
            out[ticker] = {"text": text, "filing_date": filed, "accession": str(r.get("accession") or ""),
                           "document": str(r.get("document") or ""), "chars": int(r.get("chars") or len(text))}
    left_out = ", ".join(part for part in (f"{after} not before the report" if after else "",
                                           f"{stale} older than {RELEASE_MAX_AGE_DAYS} days" if stale else "")
                         if part)
    if not out:
        return {}, _missing("the earnings press releases", None, left_out or None, source=RELEASE_SOURCE,
                            status=status)
    return out, {"stored": True,
                 "label": f"{len(out)} of {len(names)} names have last quarter's press release"
                          + (f"; {left_out}" if left_out else ""),
                 "source": RELEASE_SOURCE,
                 "source_as_of": max(r["filing_date"] for r in out.values()).isoformat(),
                 "status": status}


TRANSCRIPT_SOURCE = "rcdata:earnings_transcript"
TRANSCRIPT_DATASET = "alphavantage/earnings_transcripts"


def transcript_halves(tickers) -> tuple[dict[str, dict], dict]:
    """``({ticker: {prepared, qa, quarter, turns, split, boundary}}, note)``: each name's last reported earnings
    call, management's words before and from the Q&A boundary (R8's text half, #1214; management only since #1868).

    The provider sends a flat list of turns with no prepared-remarks / Q&A field, so the boundary is the first
    analyst turn or the operator's hand-over to the questions (``rules/transcript_split.management_halves``). A call
    with no boundary has no Q&A half and ``qa`` is None, never a ``tone_delta`` whose "Q&A" is more prepared remarks.

    **The stored call must be the company's last reported quarter, checked here** (#1872; avo, 7 Dec 2026 11:00
    Amsterdam: "dogru quarteri sectigimizden nasil emin oluyoruz ?"). ``fiscal_calendar`` holds Alpha Vantage's own
    label of that quarter (``latest_label``, from its ``EARNINGS`` answer). A stored call under another label is served
    only when the company's own words show it to be that quarter's (``rcdata/call_quarter.py``: Alpha Vantage has an
    old year end for ARQ, whose call of September 2026 stands as ``2026Q3`` beside a ``2026Q4``, #3315). Any other is
    an older call, or a fetch under a wrong label (the 20 of 56 of #1870), and the note counts it.
    A company with no ``fiscal_calendar`` row yet is served unchecked and counted as such. The call before it
    (``previous_label``), when stored, comes along as ``prev`` (its own halves) for the quarter-on-quarter figures.

    A name with no stored call is absent and R8 falls back to the retail-call-share slot it has always had: the
    free tier buys ~22 new transcripts a day, so partial coverage is the normal state of this map and not a fault.
    A store error is "not stored", never an exception and never a live read.
    """
    names = sorted({str(t).strip().upper() for t in (tickers or []) if str(t or "").strip()})
    status = _status(TRANSCRIPT_DATASET)
    if not names:
        return {}, _missing("the earnings call transcripts", None, "no ticker asked", source=TRANSCRIPT_SOURCE,
                            status=status)
    try:
        rows = read.earnings_transcript(names)
    except Exception as exc:                                  # noqa: BLE001 - a store error is "not stored"
        logger.warning("earnings transcript read failed: %s", exc)
        return {}, _missing("the earnings call transcripts", None, f"read failed: {type(exc).__name__}",
                            source=TRANSCRIPT_SOURCE, status=status)
    turns: dict[str, list[dict]] = {}
    quarters: dict[str, str] = {}
    for r in rows:
        ticker = str(r.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        turns.setdefault(ticker, []).append(r)
        quarters.setdefault(ticker, str(r.get("quarter") or ""))
    try:
        cal = {str(r.get("ticker") or "").upper(): r for r in read.fiscal_calendar(sorted(turns))}
    except Exception as exc:                                  # noqa: BLE001 - no calendar: served unchecked
        logger.warning("fiscal calendar read failed: %s", exc)
        cal = {}
    renamed = _under_their_own_name(turns, quarters, cal)
    out: dict[str, dict] = {}
    no_analyst = wrong = unchecked = 0
    for ticker, rows_of in turns.items():
        latest = str((cal.get(ticker) or {}).get("latest_label") or "")
        if latest and quarters.get(ticker) != latest and ticker not in renamed:
            wrong += 1                                        # not the last reported quarter's call
            continue
        unchecked += 0 if latest else 1
        halves = _halves(rows_of)
        if halves is None:
            continue
        if halves["qa"] is None:
            no_analyst += 1
        out[ticker] = {**halves, "quarter": quarters.get(ticker, ""), "checked": bool(latest)}
    # The calendar's name of the quarter before can be this very call's (ARQ), so a renamed one goes without.
    _previous(out, {t: c for t, c in cal.items() if t not in renamed})
    if not out:
        return {}, _missing("the earnings call transcripts", None,
                            f"{wrong} not the last reported quarter" if wrong else None,
                            source=TRANSCRIPT_SOURCE, status=status)
    return out, {"stored": True,
                 "label": f"{len(out)} of {len(names)} names have their last call"
                          + (f"; {no_analyst} with no Q&A half" if no_analyst else "")
                          + (f"; {wrong} not the last reported quarter, left out" if wrong else "")
                          + (f"; {unchecked} not checked (no fiscal calendar yet)" if unchecked else ""),
                 "source": TRANSCRIPT_SOURCE,
                 "status": status}


def _under_their_own_name(turns: dict[str, list[dict]], quarters: dict[str, str], cal: dict[str, dict]) -> set[str]:
    """The names whose stored call has another label than the calendar's newest quarter and is that quarter's all the
    same, by the company's own words (``call_quarter.calendar_label``)."""
    other = {t: cal[t] for t in turns if (cal.get(t) or {}).get("latest_label") not in (None, "", quarters.get(t))}
    if not other:
        return set()
    try:
        releases = {str(r.get("cik")).lstrip("0"): r for r in read.form_release([c["cik"] for c in other.values() if c.get("cik")])}
    except Exception as exc:                                  # noqa: BLE001 - no release: the stored label stands
        logger.warning("press release read failed: %s", exc)
        releases = {}
    return {t for t, c in other.items()
            if call_quarter.calendar_label(quarters[t], c, turns[t], releases.get(str(c.get("cik")).lstrip("0"))) == c["latest_label"]}


def _halves(rows_of: list[dict]) -> dict | None:
    """``{prepared, qa, turns, split, boundary}`` of one call's turns, or None when it has no management words."""
    ordered = sorted(rows_of, key=lambda r: int(r.get("seq") or 0))
    prepared, qa, meta = transcript_split.management_halves(ordered)
    if prepared is None and qa is None:
        return None
    return {"prepared": prepared, "qa": qa, "turns": len(ordered), "split": meta["split"],
            "boundary": meta["boundary"]}


def _previous(out: dict[str, dict], cal: dict[str, dict]) -> None:
    """Add ``prev`` (that call's halves) to each served name whose previous reported quarter is stored (#1872)."""
    by_label: dict[str, list[str]] = {}
    for ticker in out:
        label = str((cal.get(ticker) or {}).get("previous_label") or "")
        if label:
            by_label.setdefault(label, []).append(ticker)
    for label, names in by_label.items():
        try:
            rows = read.earnings_transcript(names, quarter=label)
        except Exception as exc:                              # noqa: BLE001 - no previous call: no QoQ figure
            logger.warning("previous transcript read failed: %s", exc)
            continue
        grouped: dict[str, list[dict]] = {}
        for r in rows:
            grouped.setdefault(str(r.get("ticker") or "").upper(), []).append(r)
        for ticker, rows_of in grouped.items():
            halves = _halves(rows_of)
            if ticker in out and halves is not None:
                out[ticker]["prev"] = {**halves, "quarter": label}


def reported_quarters(tickers) -> dict[str, list[dict]] | None:
    """``{ticker: earnings_reported rows}`` of the asked tickers, for rule R2; a ticker without rows is absent. ``None``:
    the series could not be read.

    A company has one series, stored under one of its tickers, so the rows are found through the CIK: GOOG and GOOGL
    read the same quarters (#2276). A ticker the company table lacks is matched to the series' newest ticker. A result that cannot
    be right is left out (``results.believable``, #2830)."""
    names = {str(t).strip().upper() for t in (tickers or []) if str(t or "").strip()}
    if not names:
        return {}
    try:
        by_cik: dict[str, list[dict]] = {}
        for r in read.earnings_reported():
            by_cik.setdefault(str(r.get("cik")), []).append(r)
    except Exception as exc:                                  # noqa: BLE001 - R2 says "no data"; the cards stand
        logger.warning("reported earnings read failed: %s: %s", type(exc).__name__, exc)
        return None
    try:
        cik_of = {str(r["ticker"]).upper(): str(r["cik"]) for r in read.fundamental_companies(names)
                  if r.get("ticker") and r.get("cik")}
    except Exception as exc:                                  # noqa: BLE001 - the series' own ticker still matches
        logger.warning("company read failed, second share classes have no R2: %s: %s", type(exc).__name__, exc)
        cik_of = {}
    for cik, rows in by_cik.items():
        newest = next((r["ticker"] for r in sorted(rows, key=lambda r: str(r.get("period_end")), reverse=True)
                       if r.get("ticker")), None)
        if newest:
            cik_of.setdefault(str(newest).upper(), cik)
    return {t: rows for t in names if cik_of.get(t) in by_cik and (rows := results.believable(by_cik[cik_of[t]]))}


#: Quarters of reported-EPS history a card shows (avo, 2 Dec 2026, the beat/miss mock).
BEAT_QUARTERS = 8


def beat_history(ticker: str) -> list[dict]:
    """The company's newest ``BEAT_QUARTERS`` reported quarters from ``earnings_reported``, newest first:
    ``[{"period_end", "report_date", "eps_reported", "eps_estimate", "surprise_pct", "source"}]``. The surprise is the source's own
    ratio; the EPS is usually the company's adjusted (non-GAAP) figure, never the SEC's. ``doubt`` says why a quarter has no
    estimate, and a result that cannot be right is left out (``results.believable``). [] for an unknown ticker."""
    rows = read.fundamental_companies([ticker])
    cik = next((r.get("cik") for r in rows if r.get("cik")), None)
    if cik is None:
        return []
    got = sorted(results.believable(read.earnings_reported(cik)), key=lambda r: str(r.get("period_end")), reverse=True)
    return [{"period_end": _iso(r.get("period_end")), "report_date": _iso(r.get("report_date")), "eps_reported": r.get("eps_reported"),
             "eps_estimate": r.get("eps_estimate"), "surprise_pct": r.get("surprise_pct"),
             "source": r.get("source"), **({"doubt": r["doubt"]} if r.get("doubt") else {})} for r in got[:BEAT_QUARTERS]]
