"""``yfinance/bars``: Yahoo's daily bars of the universe names Compustat does not price (avo, 24 Nov 2026, decision
card "Yahoo'dan günlük bar çek"; DECISIONS F7's amendment F28).

The served history is Compustat's (``prices/serving``, priority 1). A name with no Compustat bar in the last
:data:`RECENT_DAYS` days before its own newest one -- a fund Compustat does not carry, or a new listing it has
not picked up yet -- had no served bar at all. (ILCB, ISCB and RFDI, the names that started this, turned out to be
renamed funds Compustat prices under their new tickers MLRG, MSML and AFDM: Joker's check of 24 Nov 2026.) This dataset asks Yahoo for those names only, and ``prices/serving`` serves a Yahoo bar (priority 3) only on
a session no Compustat row of the security has.

**One call per name, the whole history** (``Ticker.history(period="max", auto_adjust=False, actions=True)``): a few
names, so the whole history costs no more than a window and a split Yahoo learns later restates every older row in
the next run. Yahoo's OHLC is **split-adjusted** even with ``auto_adjust=False`` (its ``Adj Close`` is the only
dividend-adjusted column), so :func:`nominal` rebuilds the prices as traded: each day times the product of the split
ratios after it, the volume divided by it. The store's factors then come from the served actions, Yahoo's own
splits and dividends on the days its bar is served (:data:`ACTIONS_SQL`). A 401 or 429 that outlasts
``yfinance/float``'s waits stops the run; what was read before it is kept, and the :data:`REFUSED` issue stands open
until Yahoo has answered a daily run to its last name. A run that read none is ``failed``, which the storage fetch tries once more an
hour later (``due._fetch_hour``); Yahoo's refusal passes within minutes. 7 to 31 Dec 2026 were refused, seconds after
``yfinance/float`` had met its limit, and read like good days (#3529, #3530).

Raw: ``raw/yfinance/bars/<as_of>/<ticker>.json.gz``; a name a file of the day holds is not asked again that day.
Parquet: ``parquet/yfinance/bars/ticker=<ticker>/part-0.parquet``, the name's whole history from its newest answer,
rewritten only when the bars changed; staging reads every ticker's file.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb

from ....core import calendar
from ... import ops
from .. import base, secd
from . import KIND, scope, stage, universe
from .floats import YahooRefused, _lookup_waiting, _num, _refused, heard

NAME = "yfinance/bars"
STAGING = "stg_yahoo_bars"
#: The open issue of a run Yahoo refused before its last name.
REFUSED = "yahoo_refused"
#: A name with a Compustat bar this many days before Compustat's newest one is Compustat's: Yahoo is not asked.
RECENT_DAYS = 14
#: Compustat's newest priced day more than this many sessions old stops the run (review finding 5).
STALE_SESSIONS = 5
#: The id a Yahoo row is served under, over ``y`` joined as :data:`JOIN` joins it: the Compustat series that claims
#: the fund's ticker (``universe.ETF_TIC_SERIES_SQL``, ``pick = 1``), so a fund Compustat picks up later keeps one id
#: (review finding 2), else the spine's row of the ticker and CIK, else the id the fetch saw. A ``class:`` id is
#: never served from Yahoo (finding 3): :data:`SERVED` says so.
ID = "coalesce(e.gid, s.security_id, r.security_id, y.security_id)"
JOIN = ("LEFT JOIN stg_spine s ON s.ticker = y.ticker AND s.cik IS NOT DISTINCT FROM y.cik "
        "LEFT JOIN _etf_tic_series e ON e.pick = 1 AND e.tic = " + universe.norm("y.ticker")
        + " LEFT JOIN _yahoo_rekey r ON r.ticker = y.ticker")
#: ``_yahoo_rekey``: the ticker files of a **renamed** name and the security id the spine now holds it under
#: (#1490 finding 8, #1509). The spine does not carry the old ticker any more, so neither the spine join nor the
#: fund's ticker claim reaches those rows: they kept keying the old id, and the name was served under two ids from
#: one file -- the old one frozen as soon as the old file stopped changing, which no check saw. The link is the CIK
#: the fetch stored with the rows: a rename keeps the CIK. It holds only when the spine has **exactly one** security
#: of that CIK, under another ticker, because one CIK reaches an issuer's other classes (review of #1490, findings 3
#: and 4) -- more than one and the rows stay where they are. ``prices/serving``'s re-key guard then moves the old
#: id's stored bars to the new id, as it moves any id nothing keys any more (``_move_rekeyed``). An old and a new
#: ticker file of one id is the shape :data:`ACTIONS_SQL` already dedups (review N1).
RENAMED_SQL = f"""
    SELECT y.ticker, any_value(s.security_id) AS security_id
    FROM (SELECT DISTINCT ticker, cik FROM {STAGING} WHERE nullif(cik, '') IS NOT NULL) y
    JOIN stg_spine s ON s.cik = y.cik AND s.ticker <> y.ticker
    WHERE s.security_id IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM stg_spine o WHERE o.ticker = y.ticker)
    GROUP BY 1 HAVING count(DISTINCT s.security_id) = 1"""
#: ``_yahoo_rekey``'s third part (#1600): a fund of the spine's ``etf`` table that its ``security`` table does not
#: hold, whose ``etf`` row has a composite FIGI, is served under ``figi:<FIGI>`` -- the id the spine implies
#: (``serving.SPINE_ID``) -- and not under the ``sym:<ticker>`` the fetch minted for a name with no ``security`` row
#: (DVAL, ``sym:DVAL`` with ``figi:BBG01B8C7YW2`` implied, measured 27 Nov and 5 Dec 2026). The link is the fund's
#: own row, ticker and FIGI, never a CIK: a fund's CIK is its trust's, shared by every fund of the trust, so a
#: trust CIK would put one issuer cap over all of them (``ISSUER_SQL``) and break the ``cik IS NOT DISTINCT FROM``
#: joins. A ticker the spine's ``security`` table holds keeps its spine row's id, and a Compustat series that claims
#: the ticker still wins (``ID``'s order). The old ``sym:`` id is then moved by the re-key guard
#: (``serving._move_rekeyed``, ``YAHOO_REKEYED_SQL``).
ETF_FIGI_SQL = f"""
    SELECT f.ticker, 'figi:' || any_value(f.composite_figi) AS security_id
    FROM stg_etf f
    WHERE nullif(f.composite_figi, '') IS NOT NULL
      AND f.ticker IN (SELECT DISTINCT ticker FROM {STAGING})
      AND NOT EXISTS (SELECT 1 FROM stg_spine s WHERE s.ticker = f.ticker)
    GROUP BY 1 HAVING count(DISTINCT f.composite_figi) = 1"""
#: ``_yahoo_rekey``'s first part (#2213): a ticker file keyed ``figi:<FIGI>`` whose FIGI the spine now holds under
#: another id. The file keeps the CIK it was fetched with, and when the issuer's CIK changes the spine join of
#: :data:`ID` misses (WQEY: CIK 2107968 until 11 Dec 2026, then 1738699 with gvkey 321467), so the rows kept keying
#: ``figi:BBG025N3SGZ0`` beside ``321467:01``: two rows a session in ``price_bars_daily`` for 44 sessions. The
#: evidence is the FIGI, as in ``serving.FIGI_REKEYED_SQL``, never a ticker or a CIK, and only one spine id of it.
FIGI_MOVED_SQL = f"""
    SELECT y.ticker, any_value(s.security_id) AS security_id
    FROM (SELECT DISTINCT ticker, security_id FROM {STAGING} WHERE security_id LIKE 'figi:%') y
    JOIN stg_spine s ON s.composite_figi = substr(y.security_id, 6)
    WHERE s.security_id IS NOT NULL AND nullif(s.composite_figi, '') IS NOT NULL
    GROUP BY 1 HAVING count(DISTINCT s.security_id) = 1 AND any_value(s.security_id) <> any_value(y.security_id)"""
#: ``_yahoo_rekey``: a FIGI the spine now keys to another id (:data:`FIGI_MOVED_SQL`, the security's own evidence,
#: first), a renamed name's old ticker (:data:`RENAMED_SQL`), and a fund only the ``etf`` table holds
#: (:data:`ETF_FIGI_SQL`); one row per ticker, in that order.
REKEY_SQL = f"""
    WITH moved AS ({FIGI_MOVED_SQL}), renamed AS ({RENAMED_SQL})
    SELECT ticker, security_id FROM moved
    UNION ALL
    SELECT r.ticker, r.security_id FROM renamed r WHERE r.ticker NOT IN (SELECT ticker FROM moved)
    UNION ALL
    SELECT e.ticker, e.security_id FROM ({ETF_FIGI_SQL}) e
    WHERE e.ticker NOT IN (SELECT ticker FROM renamed) AND e.ticker NOT IN (SELECT ticker FROM moved)"""
SERVED = f"{ID} NOT LIKE 'class:%'"
SCHEMA = [("ticker", "TEXT"), ("cik", "TEXT"), ("security_id", "TEXT"), ("session_date", "DATE"),
          ("open", "DOUBLE"), ("high", "DOUBLE"), ("low", "DOUBLE"), ("close", "DOUBLE"), ("volume", "DOUBLE"),
          ("split", "DOUBLE"), ("dividend", "DOUBLE"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
#: A stored Yahoo bar a later answer restates, kept before its file is replaced (#1514 9e): ``price_revision``'s Yahoo
#: rows, as ``alpaca/bars`` keeps its own (``bars.revision_path``).
REVISION_SCHEMA = SCHEMA + [("revised_at", "DOUBLE"), ("revised_by", "TEXT")]
REVISIONS = "stg_yahoo_bar_revisions"
#: ``price_revision``'s Yahoo rows (#1514 9e), in ``serving.REVISION_SQL``'s columns, under the id the bars are served under.
REVISION_SQL = f"""
    SELECT {ID} AS security_id, y.session_date, y.ticker AS symbol, y.open, y.high, y.low, y.close, y.volume,
           '{NAME}' AS source, y.fetched_at, y.run_id, y.revised_at, y.revised_by
    FROM {REVISIONS} y {JOIN} WHERE {SERVED}"""
#: The prices a revision is told by; a split or a dividend changes the actions, not the bar.
COMPARE = ("open", "high", "low", "close", "volume")


def revision_path(as_of: date, run_id: str) -> Path:
    return base.parquet_root() / "yfinance" / "bars_revision" / f"date={as_of.isoformat()}" / f"part-{run_id}.parquet"
#: Yahoo's splits and cash dividends as ``prices/serving`` actions (avo, 24 Nov 2026, D2 "Evet, Yahoo'dan al"),
#: in the columns of ``wrds_history``'s actions. ``PricesServing._wrds_actions`` takes one only on a day whose served
#: bar is Yahoo's and that no Alpaca or Compustat action of the kind already holds. One of a kind per id and day: two
#: tickers of one id (a rename's old file beside the new one) would apply a split or dividend twice (review N1).
ACTIONS_SQL = f"""
    SELECT {ID} AS security_id, 'yahoo:split:' || {ID} || ':' || CAST(y.session_date AS TEXT) AS action_id,
           CASE WHEN y.split < 1 THEN 'reverse_split' ELSE 'forward_split' END AS action_type,
           y.session_date AS ex_date, y.session_date AS eff, 1.0 AS old_rate, y.split AS new_rate,
           CAST(NULL AS DOUBLE) AS rate, false AS special, CAST(NULL AS TEXT) AS currency,
           CAST(NULL AS DATE) AS record_date, CAST(NULL AS DATE) AS payable_date, '{NAME}' AS source,
           y.source_as_of, y.fetched_at, y.run_id
    FROM {STAGING} y {JOIN} WHERE y.split > 0 AND y.split <> 1 AND {SERVED}
    QUALIFY row_number() OVER (PARTITION BY {ID}, y.session_date ORDER BY y.fetched_at DESC, y.ticker) = 1
    UNION ALL
    SELECT {ID}, 'yahoo:div:' || {ID} || ':' || CAST(y.session_date AS TEXT), 'cash_dividend', y.session_date,
           y.session_date, NULL, NULL, y.dividend, false, 'USD', NULL, NULL, '{NAME}', y.source_as_of, y.fetched_at,
           y.run_id
    FROM {STAGING} y {JOIN} WHERE y.dividend > 0 AND {SERVED}
    QUALIFY row_number() OVER (PARTITION BY {ID}, y.session_date ORDER BY y.fetched_at DESC, y.ticker) = 1"""


def _lookup(ticker: str) -> list[dict]:
    """Yahoo's daily rows of one ticker as ``{date, open, high, low, close, volume, split, dividend}``, oldest first,
    OHLC, volume and dividend as Yahoo gives them (split-adjusted). ``split`` is the day's ratio (new over old
    shares), 0 for none; ``dividend`` the cash per share going ex that day, a fund's capital-gains distribution
    included (review N7), 0 for none. An empty answer after a logged 401 or 429 raises ``YahooRefused``. The one
    function that talks to Yahoo."""
    import yfinance as yf
    frame, refused = heard(lambda: yf.Ticker(ticker).history(period="max", interval="1d", auto_adjust=False,
                                                             actions=True))
    if refused and (frame is None or frame.empty):
        raise YahooRefused(refused)
    if frame is None or frame.empty:
        return []
    return [{"date": ix.date().isoformat(), "open": r.get("Open"), "high": r.get("High"), "low": r.get("Low"),
             "close": r.get("Close"), "volume": r.get("Volume"), "split": r.get("Stock Splits") or 0,
             "dividend": (_num(r.get("Dividends")) or 0) + (_num(r.get("Capital Gains")) or 0)}
            for ix, r in frame.iterrows()]


def nominal(rows: list[dict]) -> list[dict]:
    """``rows`` (Yahoo's, split-adjusted, any order) as traded: a day's prices and dividend times the product of the
    split ratios of the later days, its volume divided by it."""
    out, after = [], 1.0
    for r in sorted(rows, key=lambda r: r["date"], reverse=True):
        f = after
        out.append({**r, **{k: (_num(r.get(k)) * f if _num(r.get(k)) is not None else None)
                            for k in ("open", "high", "low", "close", "dividend")},
                    "volume": _num(r.get("volume")) / f if _num(r.get("volume")) is not None else None})
        split = _num(r.get("split")) or 0
        if split > 0:
            after *= split                      # this day is the first on the new basis: the days before it scale
    return sorted(out, key=lambda r: r["date"])


def _compustat_recent(as_of: date) -> tuple[date | None, set[str], set[str]]:
    """Compustat's newest priced day up to ``as_of`` (None with no ``wrds/prices`` Parquet), the ``gvkey:iid`` of
    every security it priced in the ``RECENT_DAYS`` before that day, and the tickers (in ``universe.norm``'s
    spelling) those securities carry on their own newest day there. Only a day on an exchange whose days are served
    (``wrds_history.SERVED_EXCHG``) counts: a name Compustat still files as over-the-counter has no served bar from
    it, so Yahoo is asked (review N4: CZZL, Nasdaq-listed, priced by Compustat only as OTC ``CZZLF``). Counted back
    from Compustat's day, not from ``as_of``: a WRDS refresh a week late must not make every name look unpriced
    (review finding 5)."""
    from . import wrds_history
    files = [p for y in range(as_of.year - 1, as_of.year + 1)
             if (p := wrds_history.partition_path("secd", y)).is_file()]
    if not files:
        return None, set(), set()
    con = base.scratch_con()
    try:
        rows = con.execute(f"""
            WITH d AS (SELECT gvkey || ':' || iid AS gid, {universe.norm('tic')} AS tic, CAST(datadate AS DATE) AS day
                       FROM read_parquet([{", ".join(base.sql_path(p) for p in files)}], union_by_name = true)
                       WHERE {secd.PRICED} AND exchg IN ({wrds_history._SERVED})
                         AND CAST(datadate AS DATE) <= ?),
                 n AS (SELECT max(day) AS newest FROM d)
            SELECT n.newest, d.gid, arg_max(d.tic, d.day) FROM d, n
            WHERE d.day > n.newest - INTERVAL {RECENT_DAYS} DAY GROUP BY ALL""", [as_of]).fetchall()
    finally:
        con.close()
    if not rows:
        return None, set(), set()
    return rows[0][0], {r[1] for r in rows}, {r[2] for r in rows if r[2]}


def asked(want, as_of: date) -> list[dict]:
    """The names one run asks: the scope's names Compustat has not priced in the ``RECENT_DAYS`` before its own
    newest day. An explicit name list in the request is taken as it is. Never asked (review of #1490):

    - a ``class:`` id, a share class the SEC covers name and the spine lacks: a Yahoo bar under it would count the
      issuer's cap twice beside Compustat's series of the same class (finding 3);
    - a fund Compustat prices by its ticker (``universe.ETF_TIC_SERIES_SQL``): it is served under that series, and a
      Yahoo row under its ``sym:`` id would be a second id of the same fund (finding 2). A stock's link to Compustat
      is the spine's, never the ticker's, so this applies only to a name the stock rule does not hold.

    Compustat's newest day more than ``STALE_SESSIONS`` sessions before ``as_of`` (or none) stops the run."""
    names = scope(want=want)
    if want is not None and want.names:
        return names
    newest, priced, tics = _compustat_recent(as_of)
    floor = calendar.previous_trading_day(as_of)
    for _ in range(STALE_SESSIONS):
        floor = calendar.previous_trading_day(floor - timedelta(days=1))
    if newest is None or newest < floor:
        raise base.SourceError(f"Compustat's newest priced day is {newest or 'missing'}, before {floor}: "
                               "Yahoo is not asked until the WRDS prices are refreshed")
    return [n for n in names
            if n["security_id"] not in priced and not str(n["security_id"]).startswith("class:")
            and (universe.in_stock(n) or _norm(n["ticker"]) not in tics)]


def _norm(ticker: str) -> str:
    """``universe.norm`` in Python."""
    return str(ticker).upper().replace(".", "-")


#: Yahoo's prices arrive as float32 (DUKR 2026-11-24: close 1.6799999475479126), and the noise differs between two
#: answers of the same bar, so a price is stored at this many decimals: the file is not rewritten for noise (#1514).
PRICE_DECIMALS = 6


def _price(value: float | None) -> float | None:
    return None if value is None else round(value, PRICE_DECIMALS)


#: The columns that make two answers of a name the same bars (the fetch's own stamps left out).
_BARS = [c for c, _ in SCHEMA if c not in ("source_as_of", "fetched_at", "run_id")]


def _lost_sessions(con: duckdb.DuckDBPyConnection, final: Path) -> int:
    """The sessions of the Parquet file ``final`` that ``new_rows`` in ``con`` does not hold."""
    return con.execute(f"SELECT count(*) FROM (SELECT session_date FROM read_parquet({base.sql_path(final)}) "
                       "EXCEPT SELECT session_date FROM new_rows)").fetchone()[0]


def _restated(con: duckdb.DuckDBPyConnection, final: Path, fetched_at, run_id: str) -> list[dict]:
    """The stored bars of ``final`` that ``new_rows`` restates (a session both hold, a price in :data:`COMPARE` that
    differs), as revision rows: the old values, when and by which run they were replaced."""
    differs = " OR ".join(f"o.{c} IS DISTINCT FROM n.{c}" for c in COMPARE)
    cols = [c for c, _ in SCHEMA]
    got = con.execute(f"SELECT {', '.join('o.' + c for c in cols)} FROM read_parquet({base.sql_path(final)}) o "
                      f"JOIN new_rows n USING (session_date) WHERE {differs} ORDER BY o.session_date").fetchall()
    return [{**dict(zip(cols, r)), "revised_at": float(fetched_at), "revised_by": run_id} for r in got]


def _same(con: duckdb.DuckDBPyConnection, final: Path) -> bool:
    """``new_rows`` in ``con`` holds exactly the bars of the Parquet file ``final``."""
    cols = ", ".join(f'"{c}"' for c in _BARS)
    old = f"SELECT {cols} FROM read_parquet({base.sql_path(final)})"
    return not con.execute(f"SELECT count(*) FROM (({old} EXCEPT ALL SELECT {cols} FROM new_rows) UNION ALL "
                           f"(SELECT {cols} FROM new_rows EXCEPT ALL {old}))").fetchone()[0]


class YahooBars:
    name = NAME
    kind = KIND
    providers = ("yfinance",)
    tables = ("price_bar_daily",)
    feeds = ("market_cap_daily", "price_revision")  # a served close is a cap's close; a restated one is a revision
    # The build serves price_revision from this sibling folder too (dirty.read_dirs: the files it reads).
    parquet_reads = ("yfinance/bars_revision",)
    cadence = "daily"
    starts_by_hand = True
    honours_scope = True              # the request's names, else the scope's names Compustat does not price

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def raw_dir(self, as_of: date) -> Path:
        return base.raw_root() / "yfinance" / "bars" / as_of.isoformat()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        names = asked(ctx.scope, as_of)
        if not names:
            if not ctx.scope:
                ops.sync_issues(NAME, [REFUSED], [], run_id=ctx.run_id)
            raise base.NothingInScope("every name in scope has a Compustat bar in the last "
                                      f"{RECENT_DAYS} days: nothing for Yahoo")
        folder = self.raw_dir(as_of)
        # A file of the day is that name done, unless it holds only an error: that name is asked again (#1514 9d).
        out = [p for p in (sorted(folder.glob("*.json.gz")) if folder.is_dir() else [])
               if not base.read_raw_json(p).get("error")]
        done = {p.name.removesuffix(".json.gz") for p in out}
        todo = [n for n in sorted(names, key=lambda n: n["ticker"]) if n["ticker"] not in done]
        refused, read = None, 0
        for i, n in enumerate(todo):
            ctx.check_cap("yfinance")
            entry = {"ticker": n["ticker"], "cik": n.get("cik"), "security_id": n["security_id"],
                     "as_of": as_of.isoformat(), "fetched_at": calendar._now().timestamp(), "run_id": ctx.run_id}
            try:
                entry["rows"] = _lookup_waiting(ctx, n["ticker"], lambda t: _lookup(t))
                read += 1
            except Exception as e:  # noqa: BLE001 - one name's failure is that name's file, a refusal stops the run
                text = f"{type(e).__name__}: {e}"
                ctx.count("yfinance", failures=1, http_429=int(_refused(text)))
                if _refused(text):
                    refused = (f"yfinance stopped at {n['ticker']}, {len(todo) - i} of {len(names)} names not read: "
                               f"{text[:120]}")
                    ctx.notes.append(refused)
                    break
                entry["rows"], entry["error"] = [], text[:200]
            out.append(base.write_raw_json(folder / f"{n['ticker']}.json.gz", entry))
        if refused or (read and not ctx.scope):  # a run of a few names, or one nobody answered, closes nothing
            found = [(REFUSED, None, f"since the run of {as_of}: {refused}")] if refused else []
            ops.sync_issues(NAME, [REFUSED], found, run_id=ctx.run_id)
        if refused and not read:
            raise base.SourceError(f"Yahoo refused: {refused}")
        return out

    def backfill(self, ctx: base.RunContext, start, end: date) -> None:
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        """One file per ticker holding its whole Yahoo history, replaced whole, and **left untouched** when the new
        answer holds the same bars: the prices build on the live copy rebuilds a name only when its file changed
        (review of #1490, finding 6). An answer with no row (a failed name) keeps the file it had, and so does an answer
        that lacks more than ``serving.PER_ID_SHRINK_BARS`` of the file's sessions (#1511): the file is replaced whole,
        so such an answer would drop history, and the build's per-id shrink guard would then refuse the whole prices
        build. The run's note names each such ticker; the next answer that holds the sessions replaces the file."""
        from .serving import PER_ID_SHRINK_BARS
        from .wrds_history import COMPUSTAT_START
        newest: dict[str, dict] = {}
        for raw in raws:
            p = base.read_raw_json(raw)
            if p.get("rows") and float(p["fetched_at"]) >= float(newest.get(p["ticker"], {}).get("fetched_at", 0)):
                newest[p["ticker"]] = p
        out, kept, revised = [], [], []
        for ticker, p in sorted(newest.items()):
            # Nothing before the served history's first day, and no bar of a session still open at the fetch (Yahoo
            # answers today's partial bar during the session): review of #1490, finding 7 and the floor Low.
            last = calendar.latest_complete_session(datetime.fromtimestamp(float(p["fetched_at"]), tz=timezone.utc))
            rows = [{"ticker": ticker, "cik": p.get("cik"), "security_id": p.get("security_id"),
                     "session_date": date.fromisoformat(r["date"]), "open": _price(r["open"]),
                     "high": _price(r["high"]), "low": _price(r["low"]), "close": _price(r["close"]),
                     "volume": r["volume"], "split": _num(r.get("split")) or None,
                     "dividend": _price(r.get("dividend")) or None,
                     "source_as_of": date.fromisoformat(p["as_of"]), "fetched_at": p["fetched_at"],
                     "run_id": p["run_id"]}
                    for r in nominal(p["rows"])
                    if r["close"] is not None and COMPUSTAT_START.isoformat() <= r["date"] <= last.isoformat()]
            final = base.parquet_root() / "yfinance" / "bars" / f"ticker={ticker}" / "part-0.parquet"
            con = base.scratch_con()
            try:
                base.rows_table(con, "new_rows", SCHEMA, rows)
                lost = _lost_sessions(con, final) if final.exists() else 0
                if lost > PER_ID_SHRINK_BARS:
                    kept.append(f"{ticker} ({lost})")
                elif not (final.exists() and _same(con, final)):
                    if final.exists():
                        revised += _restated(con, final, p["fetched_at"], ctx.run_id)
                    base.write_parquet(con, "SELECT * FROM new_rows ORDER BY session_date", final)
            finally:
                con.close()
            out.append(final)
        if revised:
            stage.write_rows(revised, REVISION_SCHEMA, revision_path(ctx.as_of or self.default_as_of(), ctx.run_id),
                             order="ticker, session_date")
            ctx.notes.append(f"{len(revised)} Yahoo bars revised (the old values kept in price_revision)")
        if kept:
            ctx.notes.append(f"{len(kept)} Yahoo file(s) kept: the answer lacked more than {PER_ID_SHRINK_BARS} of "
                             f"their sessions (#1511): {', '.join(kept)}")
        return out

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        files = [f for _, f in stage.partitions(base.parquet_root() / "yfinance" / "bars", "ticker")]
        stage.create(con, STAGING, SCHEMA, files, select="SELECT * FROM {src} QUALIFY row_number() OVER ("
                     "PARTITION BY ticker, session_date ORDER BY fetched_at DESC) = 1")
        stage.create(con, REVISIONS, REVISION_SCHEMA,
                     sorted((base.parquet_root() / "yfinance" / "bars_revision").glob("date=*/part-*.parquet")))
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        names = con.execute(f"SELECT count(DISTINCT ticker) FROM {STAGING}").fetchone()[0]
        # The rows of the files this run wrote: a file whose bars did not change is left as it was, run id included
        # (``to_parquet_all``), so a run that changed nothing reads "unchanged" (#1514 9b; it always read "changed").
        added = stage.count(con, STAGING, f"run_id = '{ctx.run_id}'")
        return {"dataset": NAME, "result": "changed" if added else "unchanged", "source_as_of": as_of.isoformat(),
                "rows": stage.count(con, STAGING), "added": added, "names": int(names)}


DATASET = YahooBars()
