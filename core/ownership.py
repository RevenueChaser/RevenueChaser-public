"""The shared reader of the served 13F numbers (#16): the builder writes them (``rcdata/build/ownership``); this
reads them, so a screener whose score includes institutional ownership reads rows instead of importing the 13F board's
engine.

The old ``ownership_snapshot`` table (shares outstanding and insider % per session, in ``raw.duckdb``) and its two
writers went with the old store (#860).
"""
from __future__ import annotations

import logging
import math
import re
from datetime import date, timedelta

from revenuechaser.core import spine_reads

logger = logging.getLogger(__name__)

# The metrics a 13F cell carries, in the shape the retired derive wrote: ``rcdata/build/ownership/serve.py``
# ``METRICS``, pinned by ``module_sec_13f/tests/test_sec13f_board_store_g9.py``.
SEC13F_METRICS = ("shares", "value", "holders", "top10_pct", "hhi", "new_holders", "exited_holders", "buy_flow",
                  "sell_flow", "breadth", "breadth_chg")


def sec13f_totals(tickers=None) -> dict[str, dict]:
    """The served 13F per-ticker totals, ``{ticker: {"YYYY-MM-DD": metrics + ``complete``}}`` — nothing recomputed,
    no network. ``complete`` says the SEC has published the data set that covers the period's filing deadline
    (``closed``, #732), or, where the store cannot say that yet, that the deadline has passed; before it the quarter
    is still arriving and its numbers are a part of themselves (#514, #2251 M3).

    The builder owns these numbers (``rcdata/build/ownership``, PR 16: ``sec13f_ticker_period`` in
    ``ownership.duckdb``), and since G9 nothing else writes them: the dashboard's own derive and the
    ``sec13f_totals`` rows it kept in ``raw.duckdb`` are gone.

    Read by the 13F board (``module_sec_13f.engine.load_totals``) and by the Asymmetric Growth scan, whose
    institutional block is part of the score (owner, 5 Nov 2026). It lives here so the screener reads rows
    rather than importing the 13F engine for them (#16): a store both sides read is the contract, while an
    engine call makes one board's run depend on the other board's module being present.
    """
    from revenuechaser.rcdata import read as rcread

    out: dict[str, dict] = {}
    for r in rcread.holders_13f(tickers):       # every ticker when None; the chart route asks for one (#732)
        # ``complete`` is not one of the store's metrics, and it is not optional either: a period whose filing
        # deadline has not passed holds a part of itself, so a reader that cannot tell shows a quarter still
        # arriving as a collapse (#514). ``rcdata.read._completed`` computes it (``closed`` first, else the deadline);
        # this used to drop it.
        # ``closed`` (#732): the SEC data set covering the period's deadline is published, so the quarter takes no
        # more change. Left out when the store cannot say (nothing listed yet, or a store built before the column).
        cell = {**{m: r[m] for m in SEC13F_METRICS}, "complete": r["complete"]}
        if r.get("closed") is not None:
            cell["closed"] = bool(r["closed"])
        out.setdefault(r["ticker"], {})[r["period"].isoformat()] = cell
    return out


def etf_13f(tickers) -> dict[str, dict]:
    """ETF rows' ownership (#1436; avo S5, 2 Dec 2026): of each of ``tickers`` that is a spine ETF, the newest
    settled 13F quarter's ``holders`` (institutions) and ``value`` ($ held), with ``holders_chg`` (a count) and
    ``value_chg_pct`` against the settled quarter before, and that quarter as ``period``. No % of shares
    outstanding: a fund's unit count changes every day, so a share of it misleads. Read by the 13F, Sector Rotation
    and Swing boards; a fund with no settled quarter is ``{}``, a ticker that is no fund has no key."""
    from revenuechaser.rcdata import read as rcread
    etfs = sorted(rcread.etf_tickers(tickers))
    out: dict[str, dict] = {}
    # A fund that became reportable in its newest quarter has no quarter before to compare with (#2664).
    marks = sec13f_filer_breaks(etfs, kind="reportable")
    for t, periods in (sec13f_totals(etfs) if etfs else {}).items():
        settled = [(p, periods[p]) for p in sorted(periods) if periods[p].get("complete")]
        if not settled:
            out[t] = {}
            continue
        period, cur = settled[-1]
        prev = settled[-2][1] if len(settled) > 1 else {}
        if any(b["period"] == period for b in marks.get(t, ())):
            prev = {}
        holders, value = cur.get("holders"), cur.get("value")
        out[t] = {"period": period, "holders": holders, "value": value,
                  "holders_chg": holders - prev["holders"] if holders is not None and prev.get("holders") is not None
                  else None,
                  "value_chg_pct": (value / prev["value"] - 1) * 100.0 if value is not None and prev.get("value")
                  else None}
    return out


def etf_13f_text(row: dict | None) -> tuple[str, str]:
    """``(holders, $ held)`` of an :func:`etf_13f` row as the boards print them: ``1,204 (+31)``, ``$694.6B
    (+3.1%)``; a dash for what is missing."""
    if not row:
        return "—", "—"
    h, v = row.get("holders"), row.get("value")
    holders = "—" if h is None else f"{h:,.0f}" + ("" if row.get("holders_chg") is None
                                                    else f" ({row['holders_chg']:+,.0f})")
    if v is None:
        return holders, "—"
    money = next((f"${v / d:.1f}{u}" for d, u in ((1e12, "T"), (1e9, "B"), (1e6, "M")) if abs(v) >= d), f"${v:,.0f}")
    return holders, money + ("" if row.get("value_chg_pct") is None else f" ({row['value_chg_pct']:+.1f}%)")


def sec13f_filer_breaks(tickers, strict: bool = False, periods=None, kind: str | None = None) -> dict[str, list[dict]]:
    """``{ticker: [{"period", "kind", "shares", "cik", "filer_name"}]}``: where each ticker's 13F flow breaks, the
    filers that started (``started``) or stopped (``stopped``) reporting it in a settled quarter (#732). The flows
    leave these filers out, so the board marks the ticker and lists them. Kind ``reportable`` (#2664) has no filer: the
    ticker's share entered the 13(f) list in the quarter, so its flow is unknown. ``periods`` and ``kind`` read only
    those (None: every one). A store that cannot be read gives ``{}`` and a warning, never a failed board; with
    ``strict`` (the 13F board file's write, #2180) it raises instead, so a failed read is never written as "no
    breaks"."""
    from revenuechaser.rcdata import read as rcread

    wanted = sorted({str(t).strip().upper() for t in tickers if t})
    if not wanted:
        return {}
    out: dict[str, list[dict]] = {}
    try:
        rows = rcread.filer_breaks_13f(wanted, periods, kind)
    except Exception as exc:                      # noqa: BLE001 - a missing mark, never a failed board
        if strict:
            raise
        logger.warning("13F filer breaks unreadable, no break marks: %s", exc)
        return {}
    for r in rows:
        out.setdefault(r["ticker"], []).append({"period": r["period"].isoformat(), "kind": r["kind"],
                                                "shares": r["shares"], "cik": r["cik"],
                                                "filer_name": r.get("filer_name")})
    return out


#: The investor types the 13F board offers, in the order of the owner's screenshot (12 Nov 2026), as Unusual Whales'
#: institution tags (``docs/openapi.yaml`` ``Institution Tag``) with the board's label; ``all`` is every filer (#760).
SEC13F_TYPES = (("all", "All"), ("activist", "Activist"), ("13d_activist", "13D Activist"), ("biotech", "Biotech"),
                ("credit", "Credit"), ("energy", "Energy"), ("esg", "ESG"), ("event", "Event-driven"),
                ("real_estate", "Real Estate"), ("small_cap", "Small Cap"), ("tiger_club", "Tiger Cub"),
                ("value_investor", "Value"), ("public_companies", "Public Non-Finance"))


def sec13f_type_holdings(tag: str) -> list[dict]:
    """One investor type's ``sec13f_type_holdings`` rows (#760): per quarter its largest tickers with their ``share``
    (%) of the type's portfolio and the rest as one row whose ``ticker`` is None, periods as ISO dates. A store that
    cannot be read gives ``[]`` and a warning, never a failed board."""
    from revenuechaser.rcdata import read as rcread

    try:
        rows = rcread.type_holdings_13f([tag])
    except Exception as exc:                      # noqa: BLE001 - an empty chart, never a failed board
        logger.warning("13F investor-type holdings unreadable: %s", exc)
        return []
    return [{**r, "period": r["period"].isoformat(),
             "snapshot_date": r["snapshot_date"].isoformat() if r.get("snapshot_date") else None} for r in rows]


def sec13f_type_sector(tag: str) -> list[dict]:
    """One investor type's ``sec13f_type_sector`` rows (#788 A1): per quarter and sector its value and ``share`` (%)
    of the type's portfolio, periods as ISO dates. ``[]`` and a warning when the store cannot be read (or was built
    before the table, ownership version 5)."""
    from revenuechaser.rcdata import read as rcread

    try:
        rows = rcread.type_sector_13f([tag])
    except Exception as exc:                      # noqa: BLE001 - an empty chart, never a failed board
        logger.warning("13F investor-type sectors unreadable: %s", exc)
        return []
    return [{**r, "period": r["period"].isoformat()} for r in rows]


def sec13f_type_flow(tag: str) -> list[dict]:
    """One investor type's ``sec13f_type_flow`` rows (#788 A2): per quarter the dollars its continuing filers bought
    and sold and the net, periods as ISO dates. ``[]`` and a warning when the store cannot be read."""
    from revenuechaser.rcdata import read as rcread

    try:
        rows = rcread.type_flow_13f([tag])
    except Exception as exc:                      # noqa: BLE001 - an empty chart, never a failed board
        logger.warning("13F investor-type flows unreadable: %s", exc)
        return []
    return [{**r, "period": r["period"].isoformat()} for r in rows]


def sec13f_type_filers() -> dict[str, int]:
    """``{tag: filers}``: each investor type's 13F filers in its newest stored quarter (#760), for the board's picker
    to show how thin a type is (13 Nov 2026: 4 energy investors, no ESG one). ``{}`` when the store cannot be read."""
    from revenuechaser.rcdata import read as rcread

    try:
        rows = rcread.type_holdings_13f()
    except Exception as exc:                      # noqa: BLE001 - no counts, never a failed board
        logger.warning("13F investor-type counts unreadable: %s", exc)
        return {}
    newest: dict[str, tuple] = {}
    for r in rows:
        if r["tag"] not in newest or r["period"] > newest[r["tag"]][0]:
            newest[r["tag"]] = (r["period"], int(r.get("type_filers") or 0))
    return {tag: filers for tag, (_, filers) in newest.items()}


def _iso_row(r: dict) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()}


def sec13f_filer_search(query: str, limit: int = 20) -> list[dict]:
    """The filers whose name holds ``query`` (or whose CIK it is), largest book first, for the board's filer picker
    (#928): their ``sec13f_filer_style`` rows, periods as ISO dates. ``[]`` and a warning when the store cannot be
    read."""
    from revenuechaser.rcdata import read as rcread

    try:
        return [_iso_row(r) for r in rcread.filer_style_13f(query, limit=limit)]
    except Exception as exc:                      # noqa: BLE001 - no matches, never a failed board
        logger.warning("13F filer search unreadable: %s", exc)
        return []


def sec13f_filer(cik: str) -> dict:
    """One 13F filer for the board's Investors view (#928, #779): ``holdings`` (its ``sec13f_filer_holdings`` rows),
    ``style`` (its ``sec13f_filer_style`` row, None without one), ``tags`` (Unusual Whales' tags) and ``corrected`` (its
    ``sec13f_corrected`` rows, #3167), periods as ISO dates. A part the store cannot give is empty, with a warning, never a failed board."""
    from revenuechaser.rcdata import read as rcread

    out: dict = {"holdings": [], "style": None, "tags": [], "corrected": []}
    try:
        out["holdings"] = [_iso_row(r) for r in rcread.filer_holdings_13f(cik)]
        style = rcread.filer_style_13f(ciks=[cik], limit=1)
        out["style"] = _iso_row(style[0]) if style else None
        out["tags"] = rcread.institution_tags(cik)
        out["corrected"] = [_iso_row(r) for r in rcread.corrected_13f(cik=cik)]
    except Exception as exc:                      # noqa: BLE001 - an empty view, never a failed board
        logger.warning("13F filer %s unreadable: %s", cik, exc)
    return out


def sec13f_corrected(tickers, start: str) -> dict[str, list[dict]]:
    """``{ticker: [row]}``: the ``sec13f_corrected`` rows of ``tickers`` (#3167) from the quarter ``start`` on, periods as
    ISO dates."""
    from revenuechaser.rcdata import read as rcread

    out: dict[str, list[dict]] = {}
    for r in rcread.corrected_13f(tickers, start=start):
        out.setdefault(r["ticker"], []).append(_iso_row(r))
    return out


OWNERS_DAYS = 3 * 365     # a Schedule 13D/G older than this says nothing about who holds 5 % today


def sec13f_ticker_extras(ticker: str) -> dict:
    """What one ticker's 13F lines say beside the long book, for the row's detail (#1447, #1450): ``options`` (its
    ``sec13f_option_holders`` rows) and ``prn`` (its ``sec13f_prn_holders`` rows), each in its newest quarter, and
    ``owners``, its Schedule 13D/13G rows of the last ``OWNERS_DAYS`` (avo 2 Dec 2026, #1423), and ``swaps``, the
    registered funds' single-name swaps on it in the newest N-PORT quarter (#1448), dates as ISO strings.
    Empty lists and a warning when the store cannot be read."""
    from revenuechaser.rcdata import read as rcread

    from datetime import timedelta

    out: dict = {"options": [], "prn": [], "owners": [], "swaps": []}
    try:
        out["options"] = [_iso_row(r) for r in rcread.option_holders_13f(ticker)]
        out["prn"] = [_iso_row(r) for r in rcread.prn_holders_13f(ticker)]
        out["owners"] = [_iso_row(r) for r in rcread.beneficial_ownership(
            [ticker], start=date.today() - timedelta(days=OWNERS_DAYS))]
        out["swaps"] = [_iso_row(r) for r in rcread.fund_swap_exposure([ticker])]
    except Exception as exc:                      # noqa: BLE001 - an empty detail, never a failed board
        logger.warning("13F extras of %s unreadable: %s", ticker, exc)
    return out


SHORT_PRESSURE_DAYS = 183   # six months of fails to deliver and Reg SHO list days for the row's detail (#1423)


def short_pressure(ticker: str, today: date | None = None) -> dict:
    """One ticker's Reg SHO threshold days and fails to deliver of the last ``SHORT_PRESSURE_DAYS``, with its shares
    outstanding (the shared reader, the count % Out divides by), for the 13F row's detail (avo 2 Dec 2026, #1423):
    ``{list_days, every_list_day, ftd, shares}``, dates as ISO strings. Empty and a warning when a store cannot be
    read, never a failed board."""
    from datetime import timedelta

    from revenuechaser.rcdata import read as rcread
    today = today or date.today()
    start = today - timedelta(days=SHORT_PRESSURE_DAYS)
    out: dict = {"list_days": [], "every_list_day": [], "ftd": [], "shares": None}
    try:
        days, every = rcread.threshold_days(ticker, start)
        out["list_days"] = [d.isoformat() for d in days]
        out["every_list_day"] = [d.isoformat() for d in every]
        out["ftd"] = [_iso_row(r) for r in rcread.fails_to_deliver([ticker], start=start, end=today)]
        out["shares"] = (shares_outstanding([ticker], today).get(ticker.upper()) or {}).get("shares")
    except Exception as exc:                      # noqa: BLE001 - an empty section, never a failed board
        logger.warning("short pressure of %s unreadable: %s", ticker, exc)
    return out


def sec13f_reported_by(query: str = "") -> list[dict]:
    """``sec13f_reported_by`` rows of the newest quarter whose filer or manager name holds ``query`` (#1449), dates
    as ISO strings; ``[]`` and a warning when the store cannot be read."""
    from revenuechaser.rcdata import read as rcread

    try:
        return [_iso_row(r) for r in rcread.reported_by_13f(query)]
    except Exception as exc:                      # noqa: BLE001 - an empty card, never a failed board
        logger.warning("13F reported-by unreadable: %s", exc)
        return []


def sec13f_late_reveals(limit: int = 20) -> list[dict]:
    """``sec13f_late_reveals``, newest first (#1450), dates as ISO strings; ``[]`` and a warning when the store
    cannot be read."""
    from revenuechaser.rcdata import read as rcread

    try:
        return [_iso_row(r) for r in rcread.late_reveals_13f(limit)]
    except Exception as exc:                      # noqa: BLE001 - an empty card, never a failed board
        logger.warning("13F late reveals unreadable: %s", exc)
        return []


def lobbying(ticker: str) -> list[dict]:
    """The lobbying reports that name ``ticker``'s company (#1864), whichever of its share classes the store named,
    dates as ISO strings; ``[]`` and a warning when the store cannot be read."""
    from revenuechaser.rcdata import read as rcread

    try:
        return [_iso_row(r) for r in rcread.lobbying_filings(rcread.company_tickers(ticker))]
    except Exception as exc:                      # noqa: BLE001 - an empty detail, never a failed board
        logger.warning("lobbying of %s unreadable: %s", ticker, exc)
        return []


def lobbying_whole_quarters() -> set[str] | None:
    """The quarters whose lobbying reports are all fetched (#1864); None and a warning when the store cannot
    be read."""
    from revenuechaser.rcdata import read as rcread

    try:
        return rcread.lobbying_whole_quarters()
    except Exception as exc:                      # noqa: BLE001 - an empty detail, never a failed board
        logger.warning("lobbying quarters unreadable: %s", exc)
        return None


CONGRESS_DAYS = 365


def congress_reports(days: int = CONGRESS_DAYS) -> list[dict] | None:
    """The Congress transaction reports filed in the last ``days`` days (#1864), dates as ISO strings; None and a
    warning when the store cannot be read, so the board does not show a broken read as "no trades"."""
    from revenuechaser.core import calendar
    from revenuechaser.rcdata import read as rcread

    try:
        return [_iso_row(r) for r in rcread.congress_reports(calendar.today_ny() - timedelta(days=days))]
    except Exception as exc:                      # noqa: BLE001 - the tab says so, never a failed board
        logger.warning("Congress trades unreadable: %s", exc)
        return None


def nport_etf_search(query: str, limit: int = 20) -> list[dict]:
    """The ETFs the 13F board's ETFs view can open (#1441): spine ETFs that file N-PORT whose ticker or name holds
    ``query``. ``[]`` and a warning when the store cannot be read."""
    from revenuechaser.rcdata import read as rcread

    try:
        return rcread.etf_search(query, limit=limit)
    except Exception as exc:                      # noqa: BLE001 - no matches, never a failed board
        logger.warning("N-PORT ETF search unreadable: %s", exc)
        return []


def nport_etf(etf: str, quarter: str | None = None) -> dict:
    """One ETF for the 13F board's ETFs view (#1441): ``quarters`` (its held N-PORT quarters, newest first),
    ``quarter`` (the one asked, else the newest), ``rows`` (that quarter's holdings) and ``prev_rows`` (the quarter
    before's, for the change), dates as ISO strings. Empty parts and a warning when the store cannot be read."""
    from revenuechaser.rcdata import read as rcread

    out: dict = {"quarters": [], "quarter": None, "rows": [], "prev_rows": []}
    try:
        qs = [_iso_row(r) for r in rcread.etf_nport_quarters(etf)]
        names = [q["quarter"] for q in qs]
        if not names:
            return out
        now = quarter if quarter in names else names[0]
        i = names.index(now)
        before = names[i + 1] if i + 1 < len(names) else None
        rows = [_iso_row(r) for r in rcread.etf_holdings_history(etf, [now] + ([before] if before else []))]
        out.update(quarters=qs, quarter=now, rows=[r for r in rows if r["quarter"] == now],
                   prev_rows=[r for r in rows if before and r["quarter"] == before], prev_quarter=before)
    except Exception as exc:                      # noqa: BLE001 - an empty view, never a failed board
        logger.warning("N-PORT ETF %s unreadable: %s", etf, exc)
    return out


def sec13f_open_periods() -> set[str]:
    """The 13F report periods still arriving (their filing deadline not passed, nor their data set published), as
    ISO dates; ``set()`` when the store cannot be read."""
    from revenuechaser.rcdata import read as rcread

    try:
        return {r["period"].isoformat() for r in rcread.periods_13f() if not r.get("complete")}
    except Exception as exc:                      # noqa: BLE001 - no mark, never a failed board
        logger.warning("13F periods unreadable, no still-arriving mark: %s", exc)
        return set()


def misdated_splits(periods: dict[str, list[dict]], strict: bool = False) -> dict[str, list[tuple]]:
    """``{security_id: [(ex-date, ratio, day)]}``: the recorded splits of ``periods`` (``read._split_factors``) the
    closes did not show on their ex-date. ``day`` is the session they did, or None: postponed, or never done.

    The rule is the prices build's own, ``split_days.decide``. That build has already moved or held back every split it
    may, so what is left here is a Compustat or CRSP split it names and leaves on the recorded day (INLF: recorded
    6 Apr 2026, traded 10 Mar, with a 13F quarter end between them). Closes that cannot be read give ``{}`` and a
    warning: the record then stands; ``strict`` raises instead, for an answer that is kept."""
    from datetime import timedelta

    from revenuechaser.rcdata import read
    closes: dict[str, dict[date, float]] = {}

    def read_closes(ids: set[str], start: date, end: date) -> None:
        for b in read.bars(ids, start=start, end=end):
            if b.get("close") and b["close"] > 0 and not (b.get("open") is None and b.get("volume") is None):
                closes.setdefault(b["security_id"], {})[read._day(b["session_date"])] = float(b["close"])

    try:
        from revenuechaser.rcdata.build.prices import split_days      # here: ``rcdata.build`` imports every dataset
        slip, halt = timedelta(days=split_days.SLIP_DAYS), timedelta(days=split_days.HALT_DAYS)
        units: list[tuple[str, date, float]] = []
        others: list[tuple[str, date, float]] = []
        for sid, rows in periods.items():
            starts = {read._day(p.get("valid_from")): p.get("split_factor") for p in rows}
            for p in rows:
                ex = read._day(p.get("valid_to"))
                ratio = float(p.get("split_factor") or 1.0) / float(starts.get(ex) or 1.0)
                if ex and not math.isclose(ratio, 1.0):
                    judged = ex >= split_days.CHECK_FROM and abs(math.log(ratio)) >= math.log(split_days.CHECK_RATIO)
                    (units if judged else others).append((sid, ex, ratio))
        if not units:
            return {}
        names = {sid for sid, _, _ in units}
        paid: dict[str, list[tuple[date, float]]] = {}
        for act in read.actions(names, start=split_days.CHECK_FROM - slip - halt):
            # Applied, or refused only for its size (NVRI: 45 of 20.75), as ``serving._split_days`` takes it.
            if (act.get("action") == "cash_dividend" and act.get("amount")
                    and act.get("not_applied_why") in (None, "the amount is not below the close")):
                paid.setdefault(act["security_id"], []).append((read._day(act["ex_date"]), float(act["amount"])))
        for month in sorted({(ex.year, ex.month) for _, ex, _ in units}):      # a narrow read a month, not a year
            due = [(sid, ex) for sid, ex, _ in units if (ex.year, ex.month) == month]
            first, last = min(ex for _, ex in due) - slip, max(ex for _, ex in due) + slip
            read_closes({sid for sid, _ in due}, first, last)
            halted = {sid for sid, ex in due if not any(ex - slip <= d < ex for d in closes.get(sid, ()))}
            if halted:
                read_closes(halted, first - halt, last)
        off = split_days.decide(units, {sid: sorted(days.items()) for sid, days in closes.items()}, paid,
                                [o for o in others if o[0] in names])
    except Exception as exc:  # noqa: BLE001 - no closes is "splits as recorded", never a failed board
        if strict:
            raise
        logger.warning("recorded splits not checked against the closes: %s: %s", type(exc).__name__, exc)
        return {}
    out: dict[str, list[tuple]] = {}
    for sid, ex, ratio in units:
        if (sid, ex) in off:
            out.setdefault(sid, []).append((ex, ratio, off[(sid, ex)]))
    if out:
        logger.info("recorded splits the closes show on another day or not at all: %s", out)
    return out


def misdated_splits_of(tickers) -> dict[str, list[tuple]]:
    """``misdated_splits`` of ``tickers``. A caller of more than one of ``split_factors_13f``, ``shares_outstanding``
    and ``short_pct`` hands it to each as ``misdated``: without it each reads the closes again (#2694)."""
    from revenuechaser.rcdata import read
    try:
        return misdated_splits(read._split_factors(set(read.security_ids(tickers).values())))
    except Exception as exc:  # noqa: BLE001 - the recorded splits then stand, never a failed board
        logger.warning("recorded splits not checked against the closes: %s: %s", type(exc).__name__, exc)
        return {}


def _split_correction(when: date, splits: list[tuple] | None) -> float:
    """What a recorded split factor of the day ``when`` is multiplied by, for ``splits`` of ``misdated_splits``."""
    out = 1.0
    for ex, ratio, day in splits or []:
        if when < ex:
            out /= ratio                      # the record counts it from its ex-date
        if day and when < day:
            out *= ratio                      # the price did from here
    return out


SPLIT_LOOKBACK_DAYS = 10    # a quarter end on a weekend or a holiday still finds the session before it


def split_factors_13f(periods: dict, misdated: dict | None = None) -> dict[str, dict[str, float]]:
    """``{ticker: {period: split_factor}}`` for ``periods`` (``{ticker: [ISO period, ...]}``): the prices store's
    factor that turns a share count of that quarter end into today's share basis (shares ÷ factor; a 1-for-25 reverse
    split after it serves 25, a 2-for-1 split serves 0.5); a split counts from the day the closes show it
    (``misdated_splits``). The factor of the last bar on or before the quarter end, at most
    ``SPLIT_LOOKBACK_DAYS`` earlier: Compustat's and Alpaca's splits, applied the way every board's split
    basis is (``rcdata.read.bars``). One bar read per quarter, not one per ticker.

    The one split rule for 13F share counts: the 13F board puts every quarter on today's basis with it (#732) and
    Asymmetric Growth its institutional share. A ticker or a quarter the store cannot place has no entry, so its
    shares stay as filed; a store it cannot read gives ``{}`` and a warning, never a failed board.
    """
    from datetime import timedelta

    from revenuechaser.rcdata import read
    out: dict[str, dict[str, float]] = {}
    try:
        ids = read.security_ids(periods)
        by_period: dict[str, list[str]] = {}
        for t, ps in periods.items():
            if t in ids:
                for p in ps:
                    by_period.setdefault(str(p)[:10], []).append(t)
        for period, tickers in sorted(by_period.items()):
            end = date.fromisoformat(period)
            sid_to = {ids[t]: t for t in tickers}
            # Rows come by security and session, so the last one on or before the quarter end wins.
            for b in read.bars(sid_to, start=end - timedelta(days=SPLIT_LOOKBACK_DAYS), end=end, basis="split"):
                if b.get("split_factor"):
                    out.setdefault(sid_to[b["security_id"]], {})[period] = float(b["split_factor"])
    except Exception as exc:  # noqa: BLE001 - no prices store is "no factor", never a failed board
        logger.warning("13F split factors unread, shares stay as filed: %s: %s", type(exc).__name__, exc)
        return {}
    try:
        if misdated is None:
            misdated = misdated_splits(read._split_factors({ids[t] for t in out}))
    except Exception as exc:  # noqa: BLE001 - the recorded splits then stand
        logger.warning("13F splits not checked against the closes: %s: %s", type(exc).__name__, exc)
        misdated = {}
    for t, by_period in out.items():
        for period in by_period:
            by_period[period] *= _split_correction(date.fromisoformat(period), misdated.get(ids[t]))
    return out


def splits_between(tickers, was: str, now: str) -> dict[str, tuple[float, float | None]]:
    """``{ticker: (ratio, price move)}`` of the ``tickers`` that split between two ISO days (#3036): what a share count
    of ``was`` is multiplied by to stand on ``now``'s basis (``split_factors_13f``: 4 for a 4-for-1), and the close as
    traded of ``now`` over that of ``was`` (None without both). Read for the whole market once per pair of days and
    prices file, so a page waits for it once and not per fund (6 s for VTI). A store that cannot be read gives ``{}``
    and a warning, never a failed board, and is asked again."""
    try:
        rows = spine_reads._kept("splits_between", (was, now), lambda: _market_splits(was, now), kind="prices",
                                 also=("spine",))
    except Exception as exc:  # noqa: BLE001 - no prices store is "as filed", never a failed board
        logger.warning("splits between %s and %s unread, shares stay as filed: %s: %s", was, now,
                       type(exc).__name__, exc)
        return {}
    held = set(tickers)
    return {r["ticker"]: (r["ratio"], r["move"]) for r in rows if r["ticker"] in held}


def keep_splits(quarters: list[str]) -> None:
    """Read ``splits_between`` ahead for the two newest ``quarters`` (Investors) and the pairs of report dates most
    ETFs have; a fund with other dates still waits for its own once per prices file. Never raises."""
    from revenuechaser.rcdata import read
    pairs = [tuple(quarters)] if len(quarters) == 2 else []
    try:
        pairs += [(was.isoformat(), now.isoformat()) for was, now in read.etf_nport_date_pairs()]
    except Exception as exc:  # noqa: BLE001 - the ETFs tab then reads them when it is opened
        logger.warning("N-PORT report dates unread, their splits not read ahead: %s: %s", type(exc).__name__, exc)
    for was, now in dict.fromkeys(pairs):
        splits_between((), was, now)


def _market_splits(was: str, now: str) -> list[dict]:
    """The rows behind ``splits_between``: ``ticker``, ``ratio`` and ``move`` of every name that split."""
    from revenuechaser.rcdata import read
    from revenuechaser.rcdata.build.prices import split_days      # here: ``rcdata.build`` imports every dataset
    first, last = date.fromisoformat(was), date.fromisoformat(now)
    slip = timedelta(days=split_days.SLIP_DAYS)                   # a split recorded outside can have traded inside
    near = sorted(read.split_tickers(first - slip, last + slip))
    if not near:
        return []
    misdated = misdated_splits(read._split_factors(set(read.security_ids(near).values())), strict=True)
    factors = split_factors_13f({t: [was, now] for t in near}, misdated)
    if not factors:
        raise LookupError("no split factor read")                 # it catches its own failure, which is not to be kept
    ratios = {t: f[now] / f[was] for t, f in factors.items()
              if was in f and now in f and not math.isclose(f[was], f[now])}
    if not ratios:
        return []
    ids = read.security_ids(ratios)
    closes: dict[tuple[str, date], float] = {}
    for day in (first, last):
        for b in read.bars(ids.values(), start=day - timedelta(days=SPLIT_LOOKBACK_DAYS), end=day):
            if b.get("close"):
                closes[b["security_id"], day] = float(b["close"])
    return [{"ticker": t, "ratio": ratio, "move": closes[ids[t], last] / closes[ids[t], first]
             if {(ids[t], first), (ids[t], last)} <= closes.keys() else None} for t, ratio in ratios.items()]


#: A cover count further than this from market cap ÷ price (either way) is not trusted (decision K, 16 Nov 2026:
#: HQ's cover says 1 share, GENI's is 26x too small).
SHARES_DISAGREE = 3.0
SHARES_FILED_FIT = 1.5      # a count from before a split stands as filed only this near cap ÷ price (OPTT: 2.6x)
#: Market cap ÷ price this far above the cover: shares were issued since it (#2748: KMB 1.85x, RIG 1.96x).
SHARES_MOVED = 1.25
#: A cover count older than this is not used (decision K: 429 board tickers had a count from before 2026).
SHARES_MAX_AGE_DAYS = 365
#: Where market cap ÷ price may stand in for a missing count: plain one-class common (decision I, narrowed by K).
#: An ADR's cap is of the ordinary shares while its price is the ADS's; a preferred, a unit or a warrant has no
#: cap of its own; a second listed class makes the class cap a part of the issuer's.
ESTIMATE_TYPES = ("common", "reit")


def shares_outstanding(tickers, today: date | None = None, misdated: dict | None = None) -> dict[str, dict]:
    """``{ticker: {"shares", "as_of", "source", "note"}}``: the shares outstanding the 13F board's ``% Out`` and
    Asymmetric Growth's institutional share divide by. The one reader of it (#646): both screens used to carry a
    rule of their own.

    - ``source`` ``cover``: the newest SEC cover count of the ticker's own class (``shares_class``), unless it is
      over ``SHARES_MAX_AGE_DAYS`` old or differs over ``SHARES_DISAGREE`` x from market cap ÷ price. A split after
      its day is applied, so the count is on today's share basis (#2399); a count already closer to market cap ÷
      price as filed stays as filed when it is within ``SHARES_FILED_FIT`` x of it (a name that split and then sold
      new stock, RUBI 22 Dec 2026); further off, the estimate below stands in (OPTT). A split with no
      market cap ÷ price to check it against gives no shares. The estimate also stands in when it is over
      ``SHARES_MOVED`` x the count: a merger or an offering reaches the price file's own count months before the
      next cover (#2748). Not when it is lower: a cover can count every class where the price file counts one.
    - ``source`` ``estimate``: no usable count, and the ticker is one-class common or a REIT: the newest market cap
      ÷ the newest close. The board marks it ``≈``.
    - ``shares`` None: neither; ``note`` says why, so the cell can say it rather than show a bare dash.

    Every ticker asked for has a row. No network; a store it cannot read gives no shares and a warning, never a
    failed board.
    """
    from datetime import timedelta

    from revenuechaser.rcdata import read
    wanted = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    out = {t: {"shares": None, "as_of": None, "source": None, "note": "no shares count and no market cap"}
           for t in wanted}
    if not wanted:
        return out
    today = today or date.today()
    try:
        market = read.latest_market(wanted)
        ids = read.security_ids(wanted)
        covers: dict[str, dict] = {}
        for r in read.shares(set(ids.values()), measure="outstanding"):
            if r.get("value") is not None and float(r["value"]) > 0:
                covers[r["security_id"]] = r       # rows come oldest first: the newest wins
        types = {r["ticker"]: r.get("security_type") for r in read.identity(wanted)}
    except Exception as exc:  # noqa: BLE001 - no store is "no shares", never a failed board
        logger.warning("shares outstanding unread, %% Out stays empty: %s: %s", type(exc).__name__, exc)
        return out
    try:
        periods = read._split_factors(set(covers))
    except Exception as exc:  # noqa: BLE001 - no factors is "counts as filed", never a failed board
        logger.warning("shares outstanding split factors unread, counts as filed: %s: %s", type(exc).__name__, exc)
        periods = {}
    if not periods:
        misdated = {}                         # no factors read: no split to correct either
    elif misdated is None:
        misdated = misdated_splits(periods)
    for t in wanted:
        m = market.get(t) or {}
        cap, price = m.get("market_cap"), m.get("price")
        est = cap / price if cap and price and cap > 0 and price > 0 else None
        issuer = m.get("issuer_market_cap")
        one_class = not issuer or not cap or abs(issuer - cap) <= 0.01 * cap      # the issuer's cap is the class's own
        estimable = est is not None and types.get(t) in ESTIMATE_TYPES and one_class
        cover = covers.get(ids.get(t, ""))
        if cover is not None:
            n, as_of = float(cover["value"]), read._day(cover.get("as_of"))
            if as_of is not None and as_of < today - timedelta(days=SHARES_MAX_AGE_DAYS):
                out[t]["note"] = f"shares count of {as_of} is over a year old: check"
                continue
            carried = read._adjust(n, as_of, periods.get(ids[t], [])) if as_of is not None else None
            splits = misdated.get(ids[t], [])
            if carried:
                carried /= _split_correction(as_of, splits)
                if est is not None and min(max(c / est, est / c) for c in (n, carried)) > SHARES_DISAGREE:
                    # The store may have built the cap from this count over a split that did not trade: undo that.
                    est *= math.prod(ratio for ex, ratio, day in splits if day is None and as_of < ex)
            usable = True
            if carried and not math.isclose(carried, n):         # a split after the count's day (#2399)
                if est is None:
                    out[t]["note"] = f"shares count of {as_of} is from before a split and has no price check: check"
                    continue
                filed, n = n, min(carried, n, key=lambda count: abs(math.log(count / est)))
                usable = (n != filed or not estimable
                          or not SHARES_FILED_FIT < max(n / est, est / n) <= SHARES_DISAGREE)
            if estimable and SHARES_MOVED * n < est <= SHARES_DISAGREE * n:
                usable = False
            if usable:
                if est is not None and max(n / est, est / n) > SHARES_DISAGREE:
                    out[t]["note"] = (f"shares count {n:,.0f} and market cap ÷ price {est:,.0f} differ over "
                                      f"{SHARES_DISAGREE:g}x: check")
                    continue
                out[t] = {"shares": n, "as_of": as_of, "source": "cover", "note": None}
                continue
        if est is None:
            continue
        if estimable:
            out[t] = {"shares": est, "as_of": read._day(m.get("cap_session")), "source": "estimate", "note": None}
        elif types.get(t) not in ESTIMATE_TYPES:
            out[t]["note"] = f"no shares count; market cap ÷ price is not used for this type ({types.get(t) or 'untyped'})"
        else:
            out[t]["note"] = "no shares count; market cap ÷ price is not used: the issuer has another listed class"
    return out


INSIDER_BUY_DAYS = 90       # the window of open-market insider buys the 13F board shows (#1423 research, 2 Dec 2026)
INSIDER_CLUSTER_DAYS = 30   # two or more insiders buying within this many days is a cluster


INSIDER_PRICE_BAND = 5.0    # a line priced over 5x, or under 1/5 of, the stock's reference close is a typo
_SHARE_CLASS = re.compile(r"\b(class|series)\s+([a-z])\b", re.I)
_PREFERRED = re.compile(r"\b(preferred|preference|pfd)\b", re.I)
_COMMON = re.compile(r"^(?!.*\bwarrants?\b.*\b(common|ordinary)\b).*\b(common|ordinary)\b", re.I)    # no "Warrants to buy Common Stock"


def _day_closes(tickers, start: date, end: date) -> dict[str, list[tuple[date, float]]]:
    """``{ticker: [(session, close as traded)]}``, oldest first, for the price check of ``insider_buys``. No prices
    store is no closes and a warning: the check then takes the quarter end's."""
    from revenuechaser.rcdata import read
    try:
        ticker_of = {sid: t for t, sid in read.security_ids(tickers).items()}
        out: dict[str, list[tuple[date, float]]] = {}
        for b in read.bars(ticker_of, start=start, end=end):
            if b.get("close"):
                out.setdefault(ticker_of[b["security_id"]], []).append((read._day(b["session_date"]), float(b["close"])))
        return out
    except Exception as exc:  # noqa: BLE001 - a check with the older close beats a lost cell
        logger.warning("insider prices checked against the quarter end, the days' closes are unread: %s: %s",
                       type(exc).__name__, exc)
        return {}


def _preferred(title) -> bool:
    """Whether a Form 4 line is of a preferred share; "Common Stock (from preferred)" is common."""
    found = _PREFERRED.search(title := str(title or ""))
    return found is not None and "common" not in title[:found.start()].lower()


def _company_lines(tickers, code: str, start: date, today: date) -> dict[str, tuple[list[tuple[date, dict]], list[str]]]:
    """``{ticker: (lines, classes)}``: the Form 4 lines of ``code`` of each ticker's company, each trade told once
    (``_share_lines``), and the share classes whose closes can judge their price.

    A share is read by its company, not by its ticker: the store names one class of a company (GOOGL, never GOOG) and
    none where the filing's symbol box holds two ("HEI, HEI.A"), and such a company read as "nobody bought" (#3323). So
    every class shows the company's trades, as the ticker page does. An ETF, a preferred share or a warrant is read by its
    own ticker: an ETF's number is its trust's, shared with hundreds of others. A line the store names one of those for
    is the company's when its title says common shares."""
    from datetime import timedelta

    from revenuechaser.core.identity.types import EXCLUDED_TYPES, OPERATING_TYPES
    from revenuechaser.rcdata import read

    def cik_of(value) -> str:
        return str(value or "").lstrip("0")
    names = sorted({str(t).strip().upper() for t in tickers if str(t or "").strip()})
    types: dict[str, dict[str, str | None]] = {}
    company: dict[str, str] = {}
    no_share: set[str] = set()                  # the tickers of notes, warrants, preferred shares, funds
    try:
        for r in read.identity():
            if r.get("security_type") in EXCLUDED_TYPES - {"spac", "cef"}:
                no_share.add(r["ticker"])
            elif cik_of(r.get("cik")) and r.get("security_type") in OPERATING_TYPES | {"spac", "cef"}:
                types.setdefault(cik_of(r["cik"]), {})[r["ticker"]] = r["security_type"]
                company[r["ticker"]] = cik_of(r["cik"])
    except Exception as exc:  # noqa: BLE001 - the ticker's own filings beat a lost cell
        logger.warning("insider trades read by ticker only, the companies are unread: %s: %s", type(exc).__name__, exc)
    ciks = {company[t] for t in names if t in company}
    end = today + timedelta(days=7)
    rows: dict[str, list[dict]] = {}            # by company, or by ticker where that is what is read
    read_already = set()                        # the company's lines that name one of its shares
    for r in read.insider_transactions(sorted({*names, *(t for cik in ciks for t in types[cik])}), start=start, end=end):
        ticker = str(r.get("ticker") or "").upper()
        rows.setdefault(company.get(ticker, ticker), []).append(r)
        if ticker in company:
            read_already.add((r.get("accession"), r.get("tx_table"), r.get("line")))
    for r in read.insider_transactions_filed(start, ciks):
        if ((r["accession"], r["tx_table"], r["line"]) not in read_already and read._day(r["filed"]) <= end
                and (r.get("ticker") not in no_share or _COMMON.search(str(r.get("security_title") or "")))):
            rows.setdefault(cik_of(r["issuer_cik"]), []).append(r)
    lines = {key: _share_lines([r for r in of if r.get("code") == code], start, today) for key, of in rows.items()}
    return {t: (lines[key], _classes(t, types.get(key, {}))[0]) for t in names if lines.get(key := company.get(t, t))}


def insider_buys(tickers, today: date | None = None, days: int = INSIDER_BUY_DAYS,
                 ref_price: dict[str, float] | None = None,
                 splits: dict[str, list] | None = None, receipts=()) -> dict[str, dict]:
    """``{ticker: {usd, buys, buyers, cluster, newest, dropped}}``: the open-market purchases (Form 4 code ``P``,
    no derivative and no preferred stock) of officers, directors and 10 % owners with a transaction date in the last
    ``days`` up to ``today``. Awards, option exercises, tax withholding and sales are not buys, so they are left out. ``usd`` is
    shares times price; ``cluster`` is whether two or more distinct insiders bought within ``INSIDER_CLUSTER_DAYS``
    of each other. A line whose price lies outside ``INSIDER_PRICE_BAND`` of the close as traded of the buy day is a
    typo in the filing (SLBT 29 Sep 2026: the total, $2.27M, in the price box) or a price agreed off the market (SAFX
    16 Oct 2026: 119 million shares at $1.19, near $0.14 on the exchange) and is counted in ``dropped``, not summed; a
    ticker with dropped lines only has ``buys`` 0 and ``usd`` None. A ticker with no buy has no key. A store error is
    raised, as ``finra_short`` does.

    The buys are the company's (#3323): with two share classes both tickers show the same ones, so never add up a
    company's tickers. A price is right when it fits one of the classes.

    One purchase that several holders report, each in an own filing (a company and the trust that controls it: ROL, 29
    Oct 2026), counts once: the same day, shares, price and shares held after (#2996). Two directors
    with equal grants can buy and hold the same too, so two holders without a 10 % owner between them stay two. A
    corrected filing (Form 4/A) takes the place of the one it corrects (#3335). Both as ``_share_lines`` has it.

    Without a close in the ``SPLIT_LOOKBACK_DAYS`` up to the buy day the check takes ``ref_price``, the quarter end's
    (#3066: it is up to three months old, and dropped the real buys of a stock that had fallen since). It is on today's
    share basis, a Form 4 price on the buy day's: ``splits`` (``{ticker: [(ex_date,
    ratio)]}``, ``price_actions``' split rows) divides a line's price by each split after its day before the band
    check (#2251 M2), so a buy before a 10-for-1 split is not a typo. ``usd`` (shares x price) needs no split.

    ``receipts`` are the depositary receipts (ADR) among the tickers. Their insiders also buy the home share, filed in
    US dollars per ordinary share, and one receipt can stand for many of them (TSM: 5, EVAX: 50), so a low price is
    not a typo there and only the upper limit holds (#2659)."""
    from datetime import timedelta

    today = today or date.today()
    start = today - timedelta(days=days)
    told = _company_lines(tickers, "P", start, today)
    traded = _day_closes({c for _, classes in told.values() for c in classes},
                         start - timedelta(days=SPLIT_LOOKBACK_DAYS), today) if told else {}

    def fits(of: str, day: date, price: float, receipt: bool) -> bool | None:
        """Whether ``price`` can be one of the share ``of`` that day; None when nothing says what it cost."""
        basis = price
        seen_on, ref = next(((d, c) for d, c in reversed(traded.get(of, []))
                             if day - timedelta(days=SPLIT_LOOKBACK_DAYS) <= d <= day),
                            (None, (ref_price or {}).get(of)))
        for ex_date, ratio in (splits or {}).get(of, []) if ref else ():
            if not ratio or not 0 < float(ratio) < float("inf"):              # NaN fails both
                continue
            if seen_on is None and day < ex_date:
                basis /= float(ratio)
            elif seen_on and seen_on < ex_date <= day:                        # the close is from before the split
                ref /= float(ratio)
        return (0.0 if receipt else ref / INSIDER_PRICE_BAND) <= basis <= ref * INSIDER_PRICE_BAND if ref else None
    got: dict[str, dict] = {}
    for ticker, (lines, classes) in told.items():
        for day, r in lines:
            # A receipt can stand for the preferred share (ITUB, PBR-A).
            if (not _has_role(r) or not r.get("price")
                    or ticker not in receipts and _preferred(r.get("security_title"))):
                continue
            shares, price = float(r["shares"]), float(r["price"])
            row = got.setdefault(ticker, {"usd": 0.0, "buys": 0, "owners": set(), "days": [], "dropped": 0})
            known = [ok for c in classes if (ok := fits(c, day, price, ticker in receipts)) is not None]
            if known and not any(known):
                row["dropped"] += 1
                continue
            row["usd"] += shares * price
            row["buys"] += 1
            row["owners"].add(str(r.get("owner_cik") or r.get("owner_name")))
            row["days"].append((day, str(r.get("owner_cik") or r.get("owner_name"))))
    out = {}
    for ticker, row in got.items():
        if not row["buys"]:
            out[ticker] = {"usd": None, "buys": 0, "buyers": 0, "cluster": False, "newest": None,
                           "dropped": row["dropped"]}
            continue
        days_owners = sorted(row["days"])
        cluster = any(len({o for d2, o in days_owners if d <= d2 <= d + timedelta(days=INSIDER_CLUSTER_DAYS)}) >= 2
                      for d, _ in days_owners)
        out[ticker] = {"usd": row["usd"], "buys": row["buys"], "buyers": len(row["owners"]), "cluster": cluster,
                       "newest": days_owners[-1][0].isoformat(), "dropped": row["dropped"]}
    return out


INSIDER_TRADE_DAYS = 365    # the window of the insider trades list on the ticker page (#3259)
#: Form 4's transaction codes in words; any other code is "Other". Only P and S are trades on the open market.
INSIDER_TRADES = {"P": "Buy", "S": "Sale", "A": "Grant", "M": "Option exercise", "X": "Option exercise", "F": "Shares kept for tax",
                  "G": "Gift", "C": "Conversion", "D": "Sale to the company"}


#: On a trade with no close of our own in the ``SPLIT_LOOKBACK_DAYS`` up to its day: its price can be a typo.
PRICE_UNCHECKED = "price not checked, no close that day"


def insider_trades(ticker: str, today: date | None = None, days: int = INSIDER_TRADE_DAYS) -> list[dict]:
    """The Form 4 trades in the shares of ``ticker`` in the last ``days`` up to ``today``, newest first: ``day``, ``name``
    (with ``others``, how many more filed it together), ``role``, ``trade`` (in words), ``side`` (``buy`` or ``sale`` on the
    open market, else None), ``shares``, ``price`` (the average), ``value`` and ``notes``. One row per insider, day and kind
    of trade: a sale filled at ten prices is one sale. Option lines are left out, their exercise is a line in the shares.
    The list is the company's: the store has a filing under one of its share classes only, so with more than one class each
    trade is here and ``notes`` names its class, whose price can be another's many times over (BRK-A, BRK-B).

    A trade told by two filings counts once, and a price far from the day's close is a typo, both as ``insider_buys``
    has it; here the trade stays, without its price and value, and ``notes`` says why. A Form 4 store error is raised;
    without prices ``notes`` says that the price is not checked."""
    from datetime import timedelta

    from revenuechaser.rcdata import read
    today = today or date.today()
    start = today - timedelta(days=days)
    lines = _share_lines(read.company_insider_transactions(ticker, start=start, end=today + timedelta(days=7)), start, today)
    if not lines:
        return []
    classes, receipt = _classes(ticker, {r["ticker"]: r.get("security_type") for r in read.identity(read.company_tickers(ticker))})
    return _trades(lines, _day_closes(classes, start - timedelta(days=SPLIT_LOOKBACK_DAYS), today), receipt, len(classes) > 1)


def _classes(ticker: str, types: dict[str, str | None]) -> tuple[list[str], bool]:
    """``ticker`` and its company's other share classes, not its notes and preferreds, and whether it is a receipt;
    ``types`` are the security types of the company's tickers. A warrant's page lists the trades in the common share."""
    return sorted({ticker} | {t for t, kind in types.items() if kind in (types.get(ticker), "common")}), types.get(ticker) == "adr"


def _trades(lines: list[tuple[date, dict]], closes: dict[str, list[tuple[date, float]]], receipt: bool, several: bool) -> list[dict]:
    """The rows of ``insider_trades`` from ``_share_lines``, checked against the ``closes`` of the company's share classes;
    ``several`` says that it has more than one, so each trade names its own."""
    from datetime import timedelta
    got: dict[tuple, dict] = {}
    for day, r in lines:
        code, price = r.get("code"), r.get("price") or None
        preferred = not receipt and _preferred(r.get("security_title"))
        refs = [ref for of in closes.values()
                if (ref := next((c for d, c in reversed(of) if day - timedelta(days=SPLIT_LOOKBACK_DAYS) <= d <= day), None))]
        typo = bool(price and refs and code in ("P", "S") and not preferred
                    and not any((0 if receipt else ref / INSIDER_PRICE_BAND) <= price <= ref * INSIDER_PRICE_BAND for ref in refs))
        named = _class_name(r) if several else ""
        unchecked = bool(price) and code in ("P", "S") and not preferred and not refs
        notes = [text for text, on in ((named, named), ("10b5-1 plan", r.get("aff10b5one")),
                                       ("preferred share", preferred), ("price in the filing cannot be right", typo),
                                       (PRICE_UNCHECKED, unchecked)) if on]
        role = [text for text, on in ((r.get("officer_title") or "Officer", r.get("is_officer")), ("Director", r.get("is_director")),
                                      ("10% owner", r.get("is_ten_pct"))) if on]
        row = got.setdefault((day, r.get("owner_cik") or r.get("owner_name"), code, *notes), {
            "day": day.isoformat(), "name": r.get("owner_name") or "Name not given", "others": max((r.get("owners") or 1) - 1, 0),
            "role": ", ".join(role) or "Other", "trade": INSIDER_TRADES.get(code, "Other"),
            "side": None if preferred else {"P": "buy", "S": "sale"}.get(code), "shares": 0.0, "value": 0.0, "notes": notes})
        row["shares"] += float(r["shares"])
        # one line without a usable price leaves the whole trade without a value
        row["value"] = None if typo or price is None or row["value"] is None else row["value"] + float(r["shares"]) * float(price)
    for row in got.values():
        row["price"] = None if row["value"] is None else round(row["value"] / row["shares"], 4)
        row["value"] = None if row["value"] is None else round(row["value"], 2)
    return sorted(got.values(), key=lambda row: (row["day"], row["value"] or 0.0, row["name"]), reverse=True)


def _class_name(r: dict) -> str:
    """The share class a Form 4 line names, as "Class A"; empty when it names none."""
    named = _SHARE_CLASS.search(r.get("security_title") or "")
    return f"{named[1].title()} {named[2].upper()}" if named else ""


def _same_kind(a: dict, b: dict) -> bool:
    """Whether two Form 4 lines can be of one kind of share: a line that names no class can be of any."""
    one, other = _class_name(a), _class_name(b)
    return not (one and other and one != other) and _preferred(a.get("security_title")) == _preferred(b.get("security_title"))


def _held(r: dict) -> tuple[float, float] | None:
    """The insider's holding a line goes through, low and high: from before the trade to after it."""
    if r.get("shares_after") is None:
        return None
    after = float(r["shares_after"])
    before = round(after + (float(r["shares"]) if r.get("acquired_disposed") == "D" else -float(r["shares"])), 4)
    return min(before, after), max(before, after)


def _alike(new: dict, old: dict, lone: bool = False) -> tuple[int, float]:
    """How well a correction fits a line, best first; the second figure tells two equal fits apart. By the shares, the price
    and the shares held after: 5 with all three, 4 with all three under another kind of share (the title is what it
    corrects), 3 with two of them.
    2 for a buy or a sale that goes through the same part of the holding, however else they differ, for two of a day hardly
    ever do; the second figure is how much of it. A grant or shares kept for tax stand among others of their day at the same
    price, and a line taken for another is lost, which is worse than one told twice: there it is 2 only from the same start
    or to the same end, or with 90 % of the size, or 65 % and a holding no more than a fifth apart.
    1 with the shares in common, a buy's or sale's price (to 0.1 %: many a correction gives it exactly), or both under
    another kind; not when they are of an indirect holding a third apart, for there can be several of those. Also 1 for a
    grant or tax line that is ``lone``, the only one left on both sides, with 40 % of the size and nearly the holding. Else 0."""
    kind = _same_kind(new, old)
    same = [new.get(k) == old.get(k) for k in ("shares", "price", "shares_after")]
    if all(same):
        return (5 if kind else 4), 0.0
    if not kind:
        return int(same[0] and same[1] and bool(new["price"])), 0.0
    if sum(eq and new.get(k) is not None for eq, k in zip(same, ("shares", "price", "shares_after"))) >= 2:
        return 3, 0.0
    if new.get("direct_indirect") != old.get("direct_indirect"):
        return 0, 0.0
    one, other = _held(new), _held(old)
    traded = new.get("code") in ("P", "S")
    if one and other:
        apart = abs(one[0] - other[0])
        both = min(one[1], other[1]) - max(one[0], other[0])
        near = min(new["shares"], old["shares"]) / max(new["shares"], old["shares"])
        end = one[0] == other[0] or one[1] == other[1]
        if traded and both > 0:
            return 2, both
        if not traded and (end or near >= (0.65 if apart <= other[0] / 5 else 0.9) and not _next_to(new, old)):
            return 2, end + near
        if new.get("direct_indirect") == "I" and apart > other[0] / 3:
            return 0, 0.0
        if not traded and lone and near >= 0.4 and apart <= max(other[0] / 5, old["shares"]):
            return 1, 0.0
    a, b = new.get("price"), old.get("price")
    return int(same[0] or bool(traded and a and b) and abs(a - b) <= 0.001 * b), 0.0


def _next_to(new: dict, old: dict) -> bool:
    """Whether one line starts at the holding where the other ends: two trades of a day, not one told twice."""
    one, other = _held(new), _held(old)
    return bool(one and other and new.get("direct_indirect") == old.get("direct_indirect") and (one[0] == other[1] or one[1] == other[0]))


def _has_role(r: dict) -> bool:
    return bool(r.get("is_officer") or r.get("is_director") or r.get("is_ten_pct"))


def _teller(line: dict, r: dict) -> tuple[str, ...]:
    """The fields that say who traded, where ``line`` takes them from ``r``: the first filing with a role. A role once told
    stays, with its owner: a correction that leaves out the 10 % mark made a joint holder's filing a second purchase."""
    if _has_role(line) or not _has_role(r):
        return ()
    return "owner_cik", "owner_name", "owners", "is_officer", "is_director", "is_ten_pct", "officer_title"


def _share_lines(rows: list[dict], start: date, today: date) -> list[tuple[date, dict]]:
    """One company's Form 4 lines in its shares that are of a day from ``start`` to ``today``, each trade told once: under who
    filed it first and ``filed`` on that day, with the numbers of its last correction (Form 4/A). Where who filed first ticks
    no role and a later teller does, it stands under the one with the role: the first of two joint owners often ticks none
    (GROW, 6 Nov 2026), and a purchase of nobody with a role is no insider's.

    A 4/A gives the lines it amends or adds and does not say which is which. A line that fits one of the same insider, day
    and kind of trade (``_alike``) takes its place, the best fit first; one that only has the shares or the price in common is
    a trade the first filing forgot when it goes on where another ended. Where a 4/A's lines add up to all the lines before
    it, those it left out are gone too (AMRX, 8 Dec 2026: 500,000 shares told under a trust and sold by the insider).

    shortcut: read off some 850 corrections of 2026 and the reasons many of their filers gave; one that fits no line stands
    beside the old one and is told twice. The filers' own words (remarks, footnotes) would settle it; the
    store does not hold them."""
    from itertools import groupby

    from revenuechaser.rcdata import read
    lines: list[tuple[date, dict]] = []
    gone: set[int] = set()
    at: dict[tuple, list[int]] = {}         # the lines that have, or had before a correction, these numbers
    of: dict[tuple, list[int]] = {}         # the lines of one insider, day and kind of trade, one that another holder told first too

    def order(r: dict) -> tuple[str, str]:
        return str(read._day(r.get("filed")) or ""), str(r.get("accession") or "")

    def numbers(r: dict) -> tuple:
        return r.get("code"), read._day(r["transaction_date"]), r["shares"], r.get("price"), r.get("shares_after")

    def told_before(r: dict) -> int | None:                     # two holders without a 10 % owner between them stay two (#2996)
        return next((i for i in at.get(numbers(r), ()) if r.get("shares_after") is not None and _same_kind(r, lines[i][1]) and (
            r.get("is_ten_pct") or lines[i][1].get("is_ten_pct") or r.get("owner_cik") == lines[i][1].get("owner_cik"))), None)
    for _, filing in groupby(sorted(rows, key=order), key=order):
        trades: dict[tuple, list[dict]] = {}
        for r in filing:
            day = read._day(r.get("transaction_date"))
            if r.get("tx_table") == "non_derivative" and day is not None and start <= day <= today and r.get("shares"):
                trades.setdefault((r.get("owner_cik") or r.get("owner_name"), day, r.get("code")), []).append(r)
        told = {id(r): told_before(r) for todo in trades.values() for r in todo}       # by an earlier filing, never by this one
        for who, todo in trades.items():
            day, mine = who[1], of.setdefault(who, [])
            before = {i: lines[i][1] for i in dict.fromkeys(mine) if i not in gone}
            free = dict(before) if todo[0].get("form") == "4/A" else {}
            total = sum(r["shares"] for r in todo)
            for least in (5, 4, 3, 2, 1):   # the lines told again as they were first: a changed one takes none of theirs
                left, lone = [], len(todo) == len(free) == 1
                for r in todo:
                    fits = {i: (*_alike(r, old, lone), r.get("security_title") == old.get("security_title")) for i, old in free.items()}
                    old = max(fits, key=fits.get, default=None)
                    if old is None or fits[old][0] < least or least == 1 and any(_next_to(r, o) for o in (*before.values(), *left)):
                        left.append(r)
                        continue
                    del free[old]
                    at.setdefault(numbers(r), []).append(old)
                    lines[old] = (day, {**lines[old][1], **{k: r.get(k) for k in (
                        "shares", "price", "shares_after", "security_title", "aff10b5one", "acquired_disposed", "direct_indirect",
                        *_teller(lines[old][1], r))}})
                todo = left
            if free and not todo and total == sum(old["shares"] for old in before.values()):
                gone.update(free)
            for r in todo:
                i = told[id(r)]
                if i is None:
                    i = len(lines)
                    at.setdefault(numbers(r), []).append(i)
                    lines.append((day, r))
                else:
                    lines[i] = (day, {**lines[i][1], **{k: r.get(k) for k in _teller(lines[i][1], r)}})
                mine.append(i)
    return [line for i, line in enumerate(lines) if i not in gone]


def insider_trades_filed(since: date, least: float, today: date | None = None, *, sided: bool = True, checked: bool = True) -> list[dict]:
    """The open-market trades of the names we keep that are worth ``least`` dollars or more and were filed on or after
    ``since`` (#3256): ``insider_trades``' rows, each with its ``ticker``, its company's ``cik`` and all its ``tickers``, and the
    day it was first ``filed``, so a correction of an older filing is not here. Nor is a trade whose price cannot be right, for
    it has no value, or is not checked yet: it is here once a close is stored. A store error is raised. The stores are read for all names at once: name by name it took 5.5 minutes.

    For the list of all names (#3259) ``sided`` False adds the trades off the open market (grants, tax, exercises), and
    ``checked`` False keeps a trade whose price is not checked or cannot be right: its ``notes`` say so."""
    from datetime import timedelta

    from revenuechaser.rcdata import read
    today = today or date.today()
    start = today - timedelta(days=INSIDER_TRADE_DAYS)

    def cik_of(value) -> str:
        return str(value or "").lstrip("0")
    keep = {r["ticker"] for r in read.my_universe()}
    types: dict[str, dict[str, str | None]] = {}
    for r in read.identity():
        if cik_of(r.get("cik")):
            types.setdefault(cik_of(r["cik"]), {})[r["ticker"]] = r.get("security_type")
    gross: dict[str, float] = {}
    oldest: dict[str, date] = {}
    days: set[date] = set()
    for r in read.insider_transactions_filed(since):
        cik, day = cik_of(r.get("issuer_cik")), read._day(r.get("transaction_date"))
        if ((not sided or r.get("code") in ("P", "S")) and r.get("tx_table") == "non_derivative" and day and start <= day <= today
                and keep & set(types.get(cik, ()))):
            gross[cik] = gross.get(cik, 0.0) + float(r.get("shares") or 0) * float(r.get("price") or 0)
            oldest[cik] = min(oldest.get(cik, day), day)
            days.add(day)
    rows: dict[str, list[dict]] = {cik: [] for cik, usd in gross.items() if usd >= least}     # the rest cannot reach it in one trade
    for r in read.insider_transactions_filed(start, rows, days) if rows else ():              # an older filing of the same trades too
        rows[cik_of(r["issuer_cik"])].append(r)
    names = {}                       # the ticker the filings are under, else the company's first of those we keep
    for cik, mine in rows.items():
        named = [r["ticker"] for r in mine if r.get("ticker") in keep and r["ticker"] in types[cik]]
        names[cik] = max(sorted(set(named)), key=named.count) if named else min(keep & set(types[cik]))
    classes = {cik: _classes(ticker, types[cik]) for cik, ticker in names.items()}
    closes, recent = {}, since - timedelta(days=30)
    for late in (False, True):               # few file a trade long after its day; a year of closes is read for those only
        of = {cik for cik in rows if (oldest[cik] < recent) is late}
        if of:
            closes |= _day_closes({t for cik in of for t in classes[cik][0]}, min(oldest[cik] for cik in of) - timedelta(days=SPLIT_LOOKBACK_DAYS), today)
    out = []
    for cik, mine in rows.items():
        first: dict[tuple, date] = {}
        lines = _share_lines(mine, start, today)
        for day, r in lines:
            key = (day.isoformat(), r.get("owner_name") or "Name not given", INSIDER_TRADES.get(r.get("code"), "Other"))
            first[key] = min(first.get(key, date.max), read._day(r["filed"]))
        of, receipt = classes[cik]
        for row in _trades(lines, {t: closes[t] for t in of if t in closes}, receipt, len(of) > 1):
            if (row["side"] or not sided) and (row["value"] or 0) >= least and not (checked and PRICE_UNCHECKED in row["notes"]):
                filed = first[(row["day"], row["name"], row["trade"])]
                if filed >= since:
                    out.append({**row, "cik": cik, "ticker": names[cik], "tickers": sorted(types[cik]), "filed": filed.isoformat()})
    return out


def insider_buys_checked(tickers, closes: dict[str, dict[str, float]]) -> dict[str, dict]:
    """``insider_buys`` with a line that has no close of its own day checked against the newest quarter-end close
    (``closes``, ``prices.quarter_end_closes``), its price first put on today's basis by the splits of the window
    (#2251 M2).
    The 13F board and the Earnings Radar both read this, so they show one number (#1867). Unread splits check every
    line as filed, and unread security types check a depositary receipt like any share; an unreadable
    Form 4 table is raised, as ``insider_buys`` does."""
    from datetime import timedelta

    from revenuechaser.core import prices
    from revenuechaser.rcdata import read
    ref = {t: px[max(px)] for t, px in closes.items() if px}
    names = sorted({str(t).strip().upper() for t in tickers if t})
    splits: dict[str, list] = {}
    try:
        start = date.today() - timedelta(days=INSIDER_BUY_DAYS)
        for r in (prices._read(f"SELECT * FROM price_actions WHERE action = 'split' AND ticker IN "
                               f"({', '.join('?' * len(names))}) AND ex_date > ?", [*names, start], layer=True)
                  if names else []):
            splits.setdefault(r["ticker"], []).append((r["ex_date"], r["value"]))
    except Exception as exc:  # noqa: BLE001 - no split rows is "prices as filed", never a lost cell
        logger.warning("insider splits unread, prices checked as filed: %s: %s", type(exc).__name__, exc)
    try:
        receipts = {r["ticker"] for r in read.identity(names) if r.get("security_type") == "adr"}
    except Exception as exc:  # noqa: BLE001 - no type is "checked like any share", never a lost cell
        logger.warning("insider security types unread: %s: %s", type(exc).__name__, exc)
        receipts = set()
    return insider_buys(tickers, ref_price=ref, splits=splits, receipts=receipts)


def short_pct(rows: dict[str, tuple], misdated: dict | None = None) -> dict[str, float]:
    """``{ticker: shares short as a percent of a share count}`` for ``{ticker: (short, settlement, count, as_of)}``,
    both counts put on one split basis first (a split counts from the day the closes show it): FINRA's count is of
    its settlement day, so a reverse split between the two days showed BLNK (1-for-30, 11 Dec 2026) at 333 % of its
    float. A ticker whose factors the prices store cannot give keeps the plain ratio; an unreadable store is a
    warning, never a failed board.

    Only a count newer than the settlement is converted. An older one is a raw cover: a name that split and then sold
    new stock has such a count, and carrying it over the splits made RUBI 1,621,952 % (22 Dec 2026). A
    ``shares_outstanding`` count is on today's basis already, so its caller passes today as ``as_of`` (#2399)."""
    from revenuechaser.rcdata import read
    ids, periods = {}, {}
    try:
        ids = read.security_ids(rows)
        periods = read._split_factors(set(ids.values()))
        if misdated is None:
            misdated = misdated_splits(periods)
    except Exception as exc:  # noqa: BLE001 - no prices store is "no factor", never a failed board
        logger.warning("short interest split factors unread, counts as filed: %s: %s", type(exc).__name__, exc)
    out = {}
    for t, (short, settled, count, as_of) in rows.items():
        known = periods.get(ids.get(t), []) if as_of and as_of > settled else []
        a, b = read._adjust(1.0, settled, known), read._adjust(1.0, as_of, known) if known else 1.0
        if a and b and known:
            splits = (misdated or {}).get(ids[t])
            a, b = a / _split_correction(settled, splits), b / _split_correction(as_of, splits)
        out[t] = 100.0 * float(short) / float(count) * (a / b if a and b else 1.0)
    return out


def finra_short_recent(tickers, today: date | None = None) -> dict[str, dict]:
    """``finra_short`` over the age the ``ownership.short_interest`` need allows (calendar days) up to ``today``."""
    from datetime import timedelta

    from revenuechaser.rcdata import needs
    today = today or date.today()
    return finra_short(tickers, today - timedelta(days=needs.catalog.NEEDS["ownership.short_interest"].max_lag), today)


def finra_short(tickers, start: date, end: date) -> dict[str, dict]:
    """``{ticker: row}``: FINRA's newest settlement of each ticker with ``start <= settlement_date <= end``; on two
    rows of one day, the one under the ticker's own symbol. ``settlement_date`` is a ``date``; ``current_short`` and
    ``days_to_cover`` are FINRA's. The one FINRA short-interest reader of the Earnings board (R5) and the 13F board's
    Short% (#576, #646). A store error is raised: each caller says in its own words that the figure is not stored."""
    from revenuechaser.rcdata import read
    best: dict[str, dict] = {}
    for r in read.finra_short_interest(tickers, start=start, end=end):
        ticker, day = str(r.get("ticker") or "").upper(), read._day(r.get("settlement_date"))
        if not ticker or day is None:
            continue
        rank = (day, r.get("symbol") == ticker)
        if ticker not in best or rank > best[ticker]["_rank"]:
            best[ticker] = {**r, "settlement_date": day, "_rank": rank}
    for row in best.values():
        del row["_rank"]
    return best
