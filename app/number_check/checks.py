"""Does a number a board shows contradict another stored number? (#3026)

Six checks, once a day (``RC-Check-Numbers``: ``python -m revenuechaser.app.number_check``). Each reads what a board shows
and works out the same number another way, from other stored values and never with the board's own function, because a check
that shares the fault agrees with it. The names further apart than the check's limit are kept in the ops store with the
number shown and the number expected; ``GET /api/number-check`` gives them and home-server's Grafana Home shows them.

It reads only: it repairs nothing, stops no deploy and asks no provider. It waits until the dashboard says that nothing
writes a file it reads, and stops between two checks when a build has started. A check that could not judge says so and is never "ok".

Limits: the count of 27 Dec 2026 on the live data (claude-coordinator ``repos/revenuechaser/store_all/plans/
2026-12-27_0209_claude-b_3026-nightly-number-check-plan.md``). A repair adds its check as one reader and one row of ``TRUTHS``.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, NamedTuple

import httpx

from revenuechaser.core import calendar, job_lock, settings_store
from revenuechaser.core.calendar import AMS
from revenuechaser.rcdata import serving

STATE = "number_check"         # the ops store's settings key: per check its newest result, and ``_run``
WAIT_S = 60 * 60               # on 22 and 25 Dec 2026 the prices build and the board Fetches ended at 13:55-14:00
SECTION_SECONDS = 300          # the slowest check of the count took 6 s
KEPT = 20                      # names kept of a check; ``count`` is always the whole number
EXIT_FAILED, EXIT_NOT_RUN = 1, 3


class Row(NamedTuple):
    name: str
    shown: str
    expected: str
    apart: float
    hollow: bool = False           # the one number was worked out from the other: a fit proves nothing, a misfit does


class NoInput(Exception):
    """A file this check reads is not there."""


class Waiting(Exception):
    """The calendar's own gap: the input cannot be whole yet, and nobody has to look."""


def _usd(v: float) -> str:
    size = abs(v)
    unit, word = next(((u, w) for u, w in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")) if size >= u), (1, ""))
    return f"{'-' if v < 0 else ''}${size / unit:.4g}{word}"


def _off(a: float, b: float) -> float:
    """How far two positive numbers are apart: 0.25 = one is 25 % above the other."""
    return max(a / b, b / a) - 1


def _written(path: Path) -> date:
    if not path.exists():
        raise NoInput(path.name)
    return datetime.fromtimestamp(path.stat().st_mtime, AMS).date()


def _day(d: date) -> str:
    return f"{d.day} {d:%b}"


# ── the checks: each reader gives (the day of its data or None, one row per number compared) ──

_CAPS = """
WITH kinds AS (SELECT CASE WHEN nullif(gvkey, '') IS NOT NULL AND nullif(iid, '') IS NOT NULL THEN gvkey || ':' || iid
                           WHEN nullif(composite_figi, '') IS NOT NULL THEN 'figi:' || composite_figi
                           WHEN nullif(cik, '') IS NOT NULL THEN 'cik:' || cik || ':' || upper(ticker)
                           ELSE 'sym:' || upper(ticker) END AS security_id,
                      any_value(ticker) AS ticker, any_value(security_type) AS kind FROM spine.security GROUP BY 1),
     issue AS (SELECT gvkey || ':' || iid AS security_id, trim(tpci) AS tpci FROM read_parquet(?, union_by_name = true)
               QUALIFY row_number() OVER (PARTITION BY gvkey, iid ORDER BY fetched_at DESC) = 1),
     newest AS (SELECT * FROM prices.market_cap_daily WHERE market_cap > 0
                    AND session_date >= (SELECT max(session_date) FROM prices.market_cap_daily) - INTERVAL 14 DAY
                QUALIFY row_number() OVER (PARTITION BY security_id ORDER BY session_date DESC) = 1),
     caps AS (SELECT coalesce(n.cik, n.security_id) AS issuer, k.ticker, n.session_date, n.market_cap, n.issuer_market_cap,
                     CASE WHEN coalesce(k.kind, 'unknown') NOT IN ('unknown', 'other')
                          THEN k.kind IN ('common', 'reit', 'bank_nonsec', 'bdc', 'mlp', 'royalty_trust', 'spac', 'cef')
                          ELSE coalesce(i.tpci = '0', false) END AS common
              FROM newest n LEFT JOIN kinds k USING (security_id) LEFT JOIN issue i USING (security_id)),
     whole AS (SELECT issuer, sum(market_cap) AS cap FROM caps WHERE common GROUP BY 1)
SELECT c.ticker, c.issuer_market_cap, w.cap FROM caps c JOIN whole w USING (issuer)
WHERE c.issuer_market_cap > 0 AND c.session_date = (SELECT max(session_date) FROM newest)
  AND c.ticker IN (SELECT ticker FROM spine.my_universe WHERE kind = 'stock')"""


def _market_cap(con):
    """A company's cap = the caps of its common classes: a preferred or a warrant is no part of it (#2987). A class without a
    bar of the newest session counts in the sum with its last one, and its own older row is not judged."""
    from revenuechaser.rcdata.build.spine import wrds
    files = [str(f) for f in wrds.parquet_files("wrds/sec_idhist", "security")]
    if not files:
        raise NoInput("wrds/sec_idhist")
    as_of = con.execute("SELECT max(session_date) FROM prices.market_cap_daily").fetchone()[0]
    return as_of, [Row(ticker, _usd(shown), _usd(right), _off(shown, right))
                   for ticker, shown, right in con.execute(_CAPS, [files]).fetchall()]


_YEARS = """
WITH mine AS (SELECT c.cik, min(c.ticker) AS ticker FROM fundamentals.fundamental_company c JOIN spine.my_universe u USING (ticker)
              WHERE u.kind = 'stock' AND u.stock_filter_pass GROUP BY 1),
     f AS (SELECT cik, field, period_type, period_start, period_end, value, derived, filed, first_value, first_filed
           FROM fundamentals.fundamental_fact JOIN mine USING (cik)
           WHERE field IN ('revenue', 'net_income') AND period_type IN ('annual', 'quarterly')
           QUALIFY row_number() OVER (PARTITION BY cik, field, period_type, period_end ORDER BY filed DESC NULLS LAST) = 1),
     y AS (SELECT * FROM f WHERE period_type = 'annual' AND period_end >= current_date - INTERVAL 1200 DAY
           QUALIFY row_number() OVER (PARTITION BY cik, field ORDER BY period_end DESC) = 1)
SELECT m.ticker, y.field, y.value, sum(q.value), arg_max(q.derived, q.period_end),
       sum(CASE WHEN q.filed > y.filed AND q.first_filed <= y.filed THEN q.first_value ELSE q.value END),
       string_agg(CASE WHEN q.filed > y.filed AND q.first_filed <= y.filed AND q.first_value <> q.value
                       THEN strftime(q.period_end, '%-d %b %Y') END, ', ' ORDER BY q.period_end)
FROM y JOIN mine m USING (cik) JOIN f q ON q.cik = y.cik AND q.field = y.field AND q.period_type = 'quarterly'
     AND q.period_end > y.period_end - INTERVAL 350 DAY AND q.period_end <= y.period_end + INTERVAL 7 DAY
WHERE coalesce(y.period_end - y.period_start BETWEEN 350 AND 380, true)
GROUP BY y.cik, m.ticker, y.field, y.value HAVING count(*) = 4"""


def _year(con):
    """The newest year = the sum of its four quarters (#2992, #2973). A transition year and a year without four are left out.

    The quarters are those that end in the 350 days before the year's end, not after the year's own first day: among the 9,536
    newest years in the SEC's files the window loses no quarter of a year of 52 or 53 weeks, and the first day gave one company
    the quarter before its year (#3139, counted 28 Dec 2026).

    Most fourth quarters are stored as the year less nine months, so their fit is hollow. Their misfit is not: it says that
    the year and the quarters come from different tags or filings (68 of the 82 names of 27 Dec 2026 hold a derived quarter).

    A quarter that a report after the year's gave anew counts as first reported too, and the sum nearer to the year is the
    one judged: a 10-Q that leaves out a business sold since is no fault of the year, which only the next 10-K renews
    (#3442). Where that sum does not fit either, the row names the quarters given anew and the sum with them."""
    rows = []
    for ticker, field, whole, parts, hollow, stood, anew in con.execute(_YEARS).fetchall():
        if whole:
            near = min(parts, stood, key=lambda total: abs(total / whole - 1))
            said = _usd(near) + (f" ({_usd(parts)} with {anew} as given anew)" if near != parts else "")
            rows.append(Row(f"{ticker} {field.replace('_', ' ')}", _usd(whole), said, abs(near / whole - 1), hollow))
    return None, rows


#: The price is the median of at least this many filers. A sum follows one filer that writes thousands for dollars: FLQM's
#: value over its shares gave +88,908 % where its price rose 5.8 % (the first run, 27 Dec 2026).
FILERS = 5
PRICE_DELTAS = 1800            # fewer names are not judged
ARRIVING_DAYS = 60             # filers have 45 days after the quarter's end, then the store takes the reports in
_SPLITS = (1.5, 1 / 1.5, 1.25, .8, *range(1, 101), *(1 / n for n in range(2, 101)))


def _price_delta(con):
    """13F's Price Δ = the change of the price the filers themselves reported, first to last quarter (#2988). Theirs is the
    median value per share over the filers that hold the name among their 25 largest.

    The board is read from v2's files: a restart of the dashboard drops v1's until somebody opens the page."""
    from revenuechaser.app import runners
    from revenuechaser.core import v2_envelope, v2_parts

    def read(path: Path) -> dict:
        return json.loads(gzip.decompress(path.read_bytes()))
    envelope = v2_envelope.envelope_path(runners.SEC_13F_LATEST)
    as_of, view = _written(envelope), read(envelope)
    detail = view["data"]["parts"]["detail"]
    parts = [read(path) for key, path in v2_parts.existing(runners.SEC_13F_LATEST).items() if key.startswith(detail["prefix"])]
    if len(parts) != detail["buckets"] or any(part["built_at"] != view["built_at"] for part in parts):
        raise NoInput("13F files half written")                 # a draw's files are replaced one by one
    at, shares = detail["cols"].index("price_delta"), {c[3:]: i for i, c in enumerate(detail["cols"]) if c.startswith("sh_")}
    first, last = min(shares), max(shares)
    held = {(ticker, period): rest for ticker, period, *rest in con.execute(
        """SELECT h.ticker, strftime(h.period, '%Y-%m-%d'), median(h.value / h.shares), CAST(any_value(t.shares) AS DOUBLE)
           FROM ownership.sec13f_filer_holdings h JOIN ownership.sec13f_ticker_period t USING (ticker, period)
           WHERE h.value > 0 AND h.shares > 0 AND t.shares > 0 GROUP BY 1, 2 HAVING count(*) >= ?""", [FILERS]).fetchall()}
    rows = []
    for ticker, _, _, cells, *_ in (row for part in parts for row in part["data"]["rows"].values()):
        shown, ends = cells[at][1], [(cells[shares[q]][1], held.get((ticker, q))) for q in (first, last)]
        if shown is None or not all(n and stored for n, stored in ends):
            continue
        # A closed quarter keeps its cell when a build restates it, so the board's shares can be another count.
        if any(min(_off(n / filed, k) for k in _SPLITS) > .02 for n, (_, filed) in ends):
            continue
        before, now = (price * filed / n for n, (price, filed) in ends)          # on the board's share basis: a split divides both
        right = (now / before - 1) * 100
        rows.append(Row(ticker, f"{shown:+.1f} %", f"{right:+.1f} %", abs(shown - right)))
    if len(rows) < PRICE_DELTAS and (datetime.now(AMS).date() - date.fromisoformat(last)).days <= ARRIVING_DAYS:
        raise Waiting(f"the 13F reports of {last}")
    return as_of, rows


def _spx(con):
    """SPX Gamma's one-day range = what the at-the-money straddle of the front expiry costs, per session (#2991)."""
    from revenuechaser.module_spx_gamma.config import PARSED_ROOT
    from revenuechaser.rcdata.build.options import tables, thetadata_spx_chain as chain
    page = max(PARSED_ROOT.glob("*/snapshot.json"), default=None)
    if page is None:
        raise NoInput("snapshot.json")
    day, snap = date.fromisoformat(page.parent.name), json.loads(page.read_text(encoding="utf-8"))
    level, move, live = snap.get("current_level"), snap.get("expected_move"), snap.get("historical_live_files") or []
    if not (level and move) or "interpolated_iv.json" in live:         # the board shows no range from a later session's IV
        raise NoInput(f"no range on the board for {day}")
    part = tables.partition_path(chain.SOURCE, chain.CHAIN_TABLE, day)
    found = part.exists() and con.execute("""SELECT expiry, sum(mid) FROM read_parquet(?) WHERE trading_class = 'SPXW' AND mid > 0
        AND expiry > ? GROUP BY expiry, strike HAVING count(DISTINCT "right") = 2 ORDER BY expiry, abs(strike - ?), strike LIMIT 1""",
                                          [str(part), day, level]).fetchone()
    if not found:
        raise NoInput(f"no option chain of {day}")
    (front, straddle), sessions, d = found, 0, day
    while d < front:
        d, sessions = calendar.next_trading_day(d), sessions + 1
    shown, right = move["points"], straddle / math.sqrt(2 / math.pi) / math.sqrt(sessions)
    return day, [Row(_day(day), f"{shown:.0f} points", f"{right:.0f} points", _off(shown, right))]


def _card_day(text: str, near: date) -> tuple[date, str, bool] | None:
    """The day, the AM or PM and the "unconfirmed" of a card's ``12/16 PM unconfirmed``; the page gives no year, so the one nearest to the page's day."""
    m = re.match(r"(\d\d)/(\d\d)\s*(AM|PM)?", text)
    if not m:
        return None
    days = [date(y, int(m[1]), int(m[2])) for y in (near.year - 1, near.year, near.year + 1)
            if (m[1], m[2]) != ("02", "29") or y % 4 == 0]
    return min(days, key=lambda d: abs(d - near)), m[3] or "", "unconfirmed" in text


def _session(day: date, late: bool) -> date:
    """The first session that could answer news of ``day``."""
    return day if not late and calendar.is_trading_day(day) else calendar.next_trading_day(day)


#: A company has this many sessions, the card's own included, to file before a card without a report is named.
FILING_SESSIONS = 4


def _radar(con):
    """A past card's day is not before the company reported: the 8-K with results (item 2.02), the 10-Q or 10-K, or the stored
    day of its result, whichever came first (#2990). A report in the ten days before the card fits, because it can be an early
    estimate. Left out: a foreign filer, and a company that gave no such 8-K in 400 days.

    A 10-Q or 10-K counts also when an 8-K gave results of its period weeks before, which can hide a wrong card. Such an 8-K
    can hold first figures only, and then the 10-Q is the report the card means. Only 16 of 14,949 reports of 13 months had
    both that 8-K and new results within 20 days: too few to risk naming a right card (#3139, counted 28 Dec 2026)."""
    from revenuechaser.app import runners
    from revenuechaser.module_earnings_radar.v2_split import read_page
    written = _written(runners.EARNINGS_LATEST)
    newest = con.execute("SELECT max(filing_date) FROM fundamentals.filing_item").fetchone()[0]
    if newest is None:
        raise NoInput("filing_item")
    upto = min(written, newest)                 # a report the store cannot know yet is not a missing one
    cards = {row["ticker"]: card for section in read_page(runners.EARNINGS_LATEST.read_text(encoding="utf-8")).get("sections", [])
             for row in section["rows"] if (card := _card_day(row["cells"]["datetime"]["t"], written)) and card[0] < upto}
    if not cards:
        return upto, []
    ciks = dict(con.execute("SELECT ticker, cik FROM fundamentals.fundamental_company WHERE is_us").fetchall())
    proofs: dict[str, list[tuple[date, date]]] = {}        # per company (the session that could answer it, its day)
    for cik, event, filed, at in con.execute("""SELECT cik, report_date, filing_date, accepted_at AT TIME ZONE 'UTC' AT TIME ZONE
            'America/New_York' FROM fundamentals.filing_item WHERE form LIKE '8-K%' AND item = '2.02' AND filing_date >= ?""",
                                         [upto - timedelta(days=400)]).fetchall():
        day = at.date() if at else filed
        late = bool(at) and calendar.is_trading_day(day) and at >= calendar.market_close(day).replace(tzinfo=None)
        if event and event < day:                          # the 8-K of a press release may follow days later
            day, late = event, False
        proofs.setdefault(cik, []).append((_session(day, late), day))
    for cik, filed in con.execute("""SELECT cik, filed FROM fundamentals.fundamental_fact
                                     WHERE form IN ('10-Q', '10-K', '10-QT', '10-KT') AND filed >= $since
                                     UNION SELECT cik, filing_date FROM fundamentals.filing_item      -- its figures can come later
                                     WHERE form IN ('10-Q', '10-K', '10-QT', '10-KT') AND filing_date >= $since
                                     UNION SELECT cik, report_date FROM fundamentals.earnings_reported WHERE report_date >= $since""",
                                  {"since": min(day for day, *_ in cards.values()) - timedelta(days=10)}).fetchall():
        if cik in proofs:
            proofs[cik].append((_session(filed, False), filed))
    rows = []
    for ticker, (day, half, unconfirmed) in cards.items():
        known = proofs.get(ciks.get(ticker))
        if not known:
            continue
        first = min((p for p in known if p[1] >= day - timedelta(days=10)), default=None)
        if first is None:
            sessions = sum(calendar.is_trading_day(day + timedelta(days=n)) for n in range((upto - day).days + 1))
            if unconfirmed or sessions < FILING_SESSIONS:          # the card says itself that nothing confirms its day
                continue
        wrong = first is None or (first[1] > day and _session(day, half != "AM") < first[0])
        rows.append(Row(ticker, _day(day), _day(first[1]) if first else "no report at the SEC", float(wrong)))
    return upto, rows


def _funds(con):
    """A quarter's fund total is near the larger of the quarters beside it: #3017 left out a month of two quarters in a row, so
    the smaller proves nothing. One far above two that agree (the newest: the three before it, because two may both be short) is
    the wrong one, and no measure for them. The table's first quarter, when the reports began, is not judged."""
    totals = con.execute("""SELECT CAST(quarter AS VARCHAR), CAST(sum(value_usd) AS DOUBLE) AS total
        FROM ownership.fund_debt_holding GROUP BY 1 HAVING total > 0 ORDER BY 1""").fetchall()
    if not totals:
        raise NoInput("fund_debt_holding")
    year, quarter = map(int, totals[-1][0].lower().split("q"))
    usd, high, rows = [total for _, total in totals], {}, []
    for i in range(1, len(usd)):
        pair = usd[i - 1:i + 2:2] if i + 1 < len(usd) else usd[-4:-1]
        if len(pair) >= 2 and min(pair) >= .8 * max(pair) and usd[i] > 1.2 * max(pair):
            high[i] = max(pair)
    for i in range(1, len(usd)):
        beside = high.get(i) or max((usd[n] for n in (i - 1, i + 1) if n < len(usd) and n not in high), default=usd[i])
        rows.append(Row(totals[i][0], _usd(usd[i]), f"about {_usd(beside)}", usd[i] / beside - 1 if i in high else 1 - usd[i] / beside))
    return date(year + quarter // 4, quarter % 4 * 3 + 1, 1) - timedelta(days=1), rows


class Truth(NamedTuple):
    key: str
    board: str
    label: str
    read: Callable
    kinds: tuple[str, ...]          # the served files it reads
    limit: float                    # a row further apart is named
    flood: float                    # above this share of the rows the check or its input broke, not the companies
    least: int                      # fewer rows are not judged; a hollow fit is no row
    max_age: int | None             # days; older data is not judged
    open_issue: int | None = None   # the known bug behind its names: Home folds the check into one line until it is off


TRUTHS = (
    Truth("market_cap", "All boards", "Market cap", _market_cap, ("prices", "spine"), .01, .10, 2400, 5),
    Truth("year", "Fundamentals", "Year against its quarters", _year, ("fundamentals", "spine"), .05, .5, 200, None, open_issue=3442),
    # No age: the page is drawn when somebody opens it, and until then these are the numbers it shows.
    Truth("price_delta", "SEC 13F", "Price Δ", _price_delta, ("ownership",), 10, .05, PRICE_DELTAS, None),
    Truth("spx", "SPX Gamma", "One-day range", _spx, (), .10, 1, 1, 5),
    Truth("radar", "Earnings Radar", "Report day", _radar, ("fundamentals",), 0, .5, 10, 5),
    Truth("funds", "Credit Report", "Fund total", _funds, ("ownership",), .20, 1, 20, 200),
)


# ── the rule ──

def judged(truth: Truth, as_of: date | None, rows: list[Row], before: dict, day: date) -> dict:
    """The check's entry after a read: ``state`` is ``ok`` or ``named``, or why it could not judge."""
    rows = [r for r in rows if not (r.hollow and r.apart <= truth.limit)]
    if len(rows) < truth.least:
        return unjudged(before, "no input", f"{len(rows)} rows")
    if truth.max_age is not None and (day - as_of).days > truth.max_age:
        return unjudged(before, "old", f"data of {as_of}")
    off = sorted((r for r in rows if not r.apart <= truth.limit), key=lambda r: -r.apart)     # "not <=": NaN is named too
    return {"state": "named" if off else "ok", "compared": len(rows), "count": len(off), "flood": len(off) > truth.flood * len(rows),
            "since": (before.get("since") or day.isoformat()) if off else None, "names": [list(r[:3]) for r in off[:KEPT]]}


def unjudged(before: dict, state: str, why: str) -> dict:
    """The last judged names stand; only the state says that today did not judge."""
    return {**before, "state": state, "why": why}


# ── the run ──

def _building() -> str | None:
    return next((name for name, _ in job_lock.holders() if name == "rcdata_build" or name.startswith("rcdata_kind_")), None)


#: The fetch-only runs whose Parquet a check reads (``_market_cap``, ``_spx``).
_READ_HERE = ("rcdata_fetch_wrds_sec_idhist", "rcdata_fetch_thetadata_spx_chain")


def _read(truth: Truth) -> tuple[date | None, list[Row]]:
    if missing := next((kind for kind in truth.kinds if not serving.live_path(kind).exists()), None):
        raise NoInput(f"{missing}.duckdb")
    con = serving.connect_scratch()
    timer = threading.Timer(SECTION_SECONDS, con.interrupt)
    try:
        con.execute("SET memory_limit = '2GB'; SET threads = 2")
        for kind in truth.kinds:
            path = str(serving.live_path(kind)).replace("'", "''")
            con.execute(f"ATTACH '{path}' AS {kind} (READ_ONLY)")
        timer.start()
        return truth.read(con)
    finally:
        timer.cancel()
        con.close()


def _states() -> dict[str, dict]:
    from revenuechaser.rcdata import ops
    return {key: json.loads(text) for key, text in settings_store.fold(ops.setting_changes(STATE)).items()}


def main() -> int:
    from revenuechaser.rcdata import ops
    from revenuechaser.scripts import board_fetch
    started = time.monotonic()
    try:
        busy = "; ".join(board_fetch._wait_idle(started + WAIT_S, _READ_HERE))
    except (httpx.HTTPError, ValueError) as exc:
        busy = f"the dashboard does not answer: {type(exc).__name__}"
    states, day, after = _states(), datetime.now(AMS).date(), {}
    for truth in TRUTHS:
        before = states.get(truth.key, {})
        if busy := busy or _building():
            after[truth.key] = unjudged(before, "not run", busy)
            continue
        try:
            after[truth.key] = judged(truth, *_read(truth), before, day)
        except Waiting as exc:
            after[truth.key] = unjudged(before, "waiting", str(exc))
        except (NoInput, FileNotFoundError) as exc:
            after[truth.key] = unjudged(before, "no input", str(exc))
        except Exception as exc:  # noqa: BLE001 - one check must not stop the next; its type is all that is said
            after[truth.key] = unjudged(before, "failed", type(exc).__name__)
    for key, entry in after.items():             # the log gets names and counts, never a value
        print(json.dumps({"check": key, **{k: entry.get(k) for k in ("state", "why", "compared", "count", "since")},
                          "names": [name for name, *_ in entry.get("names", [])]}))
    changed = {key: entry for key, entry in after.items() if entry != states.get(key)}
    changed["_run"] = {"at": datetime.now(AMS).isoformat(timespec="seconds"), "seconds": round(time.monotonic() - started)}
    ops.setting_change(STATE, {k: json.dumps(v, ensure_ascii=False, separators=(",", ":")) for k, v in changed.items()}, by="number check")
    if busy:
        print(json.dumps({"status": "not_ready", "reason": busy}))
        return EXIT_NOT_RUN
    return EXIT_FAILED if any(entry["state"] == "failed" for entry in after.values()) else 0


def report() -> dict:
    """``{ran, truths: [{key, board, label, open_issue, state, why, compared, count, flood, since, names: [{name, shown,
    expected}]}]}``: every check, also one that never ran."""
    states = _states()
    return {"ran": states.get("_run", {}).get("at"), "truths": [
        {"key": t.key, "board": t.board, "label": t.label, "open_issue": t.open_issue, "why": None, "compared": 0, "count": 0,
         "flood": False, "since": None, **(entry := states.get(t.key, {"state": "not run", "why": "never"})),
         "names": [dict(zip(("name", "shown", "expected"), name)) for name in entry.get("names", [])]} for t in TRUTHS]}
