"""``ibkr/spx_chain``: every evening after the close, the SPX and SPXW option chain within +-10 % of the spot from the
IBKR gateway, with IBKR's model greeks, and the per-expiry, per-strike exposure the SPX Gamma board reads instead of
Unusual Whales (test A5 / measurement M35, avo 9 Dec 2026 09:22 Amsterdam: "Tamam ne gerekiyorsa yapalim").

Measured before it was built (claude-coordinator ``repos/revenuechaser/store_options/live_data/logs/
2026-12-09_0920_claude-a_spxw-chain-ibkr.md``, 8 Dec 2026): SPX 9,994 + SPXW 20,526 = 30,520 listed contracts; after
the close 9,174 contracts of the nearest 28 expiries read in 27 minutes, about 20,500 an hour, with bid and ask on
94.5 %, the model's IV and gamma on 97.7 % and the open interest on 96.1 %. The live SPX index answers error 354 (no
Cboe index subscription is held), so the spot is the **delayed** index (market data type 3, 15 minutes late), which
after the close is the final close; ``undPrice`` in the model greeks is empty for the same reason.

**The evening of session D**, from ``READ_FROM`` to ``READ_UNTIL`` New York, read-only and with its own client id
(``CLIENT_ID``):

1. The spot (``spot.json.gz``): the delayed SPX index (its last, else its close) and, as a check, SPY's last x 10.
   No spot, no chain: the strike window needs it.
2. The plan (``plan.json.gz``): the SPX index's contract id, then ``reqSecDefOptParams``: the expiries of the ``SPX``
   (monthly, AM-settled) and ``SPXW`` (weekly and daily, PM-settled) classes from D on, nearest first.
3. Per expiry and class, every listed contract (``reqContractDetails``), kept when its strike is within ``WINDOW`` of
   the spot (``contracts/<class>_<expiry>.json.gz``), then its quote: ``BATCH`` contracts subscribed at once with
   generic ticks ``GENERIC`` (100 option volume, 101 open interest, 106 implied volatility), read for ``WAIT_S``
   seconds and cancelled. One record per contract in ``snapshot.jsonl.gz``, appended a batch at a time (gzip
   members): bid, ask, last, close, the day's volume, the open interest and the model's IV, delta, gamma, vega,
   theta. ``done.json.gz`` once every expiry is listed and every contract read.

Every step's file is its resume marker, so a run stopped by its budget, ``READ_UNTIL`` or the gateway goes on where
it stopped on the next hourly pass of the same evening (``ctx.next_check_due`` stays D while the evening is open
and the chain not done: the #1966 lesson of ``ibkr/far_contracts``, whose reading did not resume under
``--no-duckdb``). A whole batch refused by the gateway (10197 while avo's live user is logged in) writes nothing and
stops the run; 10090 ("part of the requested market data is not subscribed": the index part) and 10167 (delayed
data shown) are notices, never a refusal (M35: every request logged 10090 and the option fields still filled).

**It shares the gateway's market-data lines with** ``ibkr/far_contracts`` (client 93, from 16:45 New York), so the
two never read at once: ``ibkr/far_contracts`` waits while this evening's chain is being read
(:func:`holds_gateway`) and starts after it, and this reading stops at ``READ_UNTIL`` whatever it has, so the far
snapshot always gets the rest of the evening.

**The rows of D** (``ibkr_spx_chain`` Parquet only; ``spx_chain_expiry_strike`` served since options 5):

- ``ibkr_spx_chain``: one row per contract read (key ``session_date``, ``con_id``), with the OCC symbol, the class,
  the spot of the evening and IBKR's numbers as they came.
- ``spx_chain_expiry_strike``: one row per expiry and strike, both classes summed (on a third Friday SPX and SPXW
  share an expiry date and a strike: the exposure there is the two together, as ``uw/greek_expiry_strike`` sums
  them). Per side (``call_``, ``put_``): ``oi``, ``volume``, ``iv`` (open-interest weighted), ``pm_iv`` (SPXW's
  own: SPX settles at the open and SPXW at the close, #3015), and four exposures in
  the two conventions the board already reads from UW:

  * ``*_gamma_oi = gamma x OI x spot^2`` (UW's spot exposures, ``uw/spot_expiry_strike``; measured equal to UW's own
    on 65 names, ``core/gex.py``), puts negative;
  * ``*_gex = gamma x OI x 100`` and ``*_delta = delta x OI x 100`` (UW's greek exposure, ``uw/greek_expiry_strike``:
    "the sum of the gamma values ... multiplied by the open interest and the number of shares per contract"), puts'
    gamma negative, delta with its own sign;
  * ``*_charm`` and ``*_vanna`` x OI x 100: **ours**, Black-Scholes on IBKR's model IV (IBKR sends no charm or
    vanna): ``r`` = ``R``, no dividend, expiry at the day's close, charm per calendar day, vanna per 1.00 of volatility.
    Not compared with UW's (UW closed); their scale is the formula's, not a match.

  ``dte`` counts NYSE sessions from D (the spot-exposure measure; None past the calendar's table) and ``dte_days``
  calendar days (the greek-exposure measure). ``contracts`` and ``with_greeks`` count the contracts behind a row.
  A contract with no open interest or no model gamma adds nothing to an exposure, and is never counted as 0.

The GEX convention is the board's own (``core/gex.py``, ``module_spx_gamma/dealer_book.py``), so the walls computed
from these rows do not depend on which of the two scales is read.
"""
from __future__ import annotations

import gzip
import json
import math
import time
from datetime import date, datetime
from datetime import time as dtime
from pathlib import Path

import duckdb

from ....core import calendar, ibkr_login
from ....core.providers import ibkr_tws, spend
from .. import base
from . import KIND, tables
from .alpaca_chain import mid

NAME = "ibkr/spx_chain"
SOURCE = NAME
PROVIDER = "ibkr"
ROW_SOURCE = "ibkr"
UNDERLYING = "SPX"
CLASSES = ("SPX", "SPXW")
PM_CLASS = "SPXW"               # settled at the close; SPX is settled at the open (#3015)
CHAIN_TABLE = "ibkr_spx_chain"
STRIKE_TABLE = "spx_chain_expiry_strike"
# Not 73 (iv_history), 74-76 (news), 77 (the login probe), 81-87 (Test 8), 91-92 (probes and the 6 Dec trial),
# 93 (far_contracts), 94 (earnings_straddle) or 175 (the 8 Dec measurement script).
CLIENT_ID = 95
READ_FROM = dtime(16, 16)       # New York on D: the close plus the delayed index's 15 minutes
READ_UNTIL = dtime(18, 0)       # New York on D: whatever is not read by then waits; ibkr/far_contracts reads after
WINDOW = 0.10                   # strikes within +-10 % of the spot
GENERIC = "100,101,106"         # option volume, open interest, implied volatility (M35)
BATCH, WAIT_S = 80, 12.0        # M35's: 80 contracts per 12 s, no pacing error
SPOT_WAIT_S = 8.0
RUN_BUDGET_S = 100 * 60         # one run's asking; the ±10 % chain is about an hour (M35)
SPY_TOLERANCE = 0.01            # the spot check: SPY x 10 within 1 % of the SPX spot (SPY runs ~0.3 % under it)
R = 0.04                        # Black-Scholes rate for our charm and vanna, as alpaca/option_chain's
#: Refusals that are about one contract (the gateway does not know it): the record is written. 10090 and 10167 are
#: notices that came with values on every M35 request. Any other code with no value is the gateway's, not the
#: contract's: the record is not written and the contract stays due (:func:`refused`).
CONTRACT_ERRORS = frozenset({200})
NOTICES = frozenset({10090, 10167})
VALUE_KEYS = ("bid", "ask", "last", "close", "volume", "oi", "iv", "gamma")

IBKR_SPX_CHAIN = tables.Table(
    CHAIN_TABLE,
    [("session_date", "DATE"), ("con_id", "BIGINT"), ("contract", "TEXT"), ("trading_class", "TEXT"),
     ("expiry", "DATE"), ("right", "TEXT"), ("strike", "DOUBLE"), ("spot", "DOUBLE"),
     ("bid", "DOUBLE"), ("ask", "DOUBLE"), ("mid", "DOUBLE"), ("last", "DOUBLE"), ("close", "DOUBLE"),
     ("volume", "BIGINT"), ("open_interest", "BIGINT"),
     ("iv", "DOUBLE"), ("delta", "DOUBLE"), ("gamma", "DOUBLE"), ("vega", "DOUBLE"), ("theta", "DOUBLE"),
     ("model_price", "DOUBLE"), ("quote_at", "TEXT"), ("error", "INTEGER")]
    + tables.PROVENANCE,
    ("session_date", "con_id"), (SOURCE,))

SIDE_FIELDS = tables.SPX_SIDE_FIELDS
SPX_CHAIN_EXPIRY_STRIKE = tables.SPX_CHAIN_EXPIRY_STRIKE
OWNED = (STRIKE_TABLE,)


# ── where things are ──

def session_root(session: date) -> Path:
    return base.raw_root() / "ibkr" / "spx_chain" / session.isoformat()


def spot_path(session: date) -> Path:
    return session_root(session) / "spot.json.gz"


def plan_path(session: date) -> Path:
    return session_root(session) / "plan.json.gz"


def contracts_path(session: date, trading_class: str, expiry: str) -> Path:
    return session_root(session) / "contracts" / f"{trading_class}_{expiry}.json.gz"


def snapshot_path(session: date) -> Path:
    return session_root(session) / "snapshot.jsonl.gz"


def done_path(session: date) -> Path:
    return session_root(session) / "done.json.gz"


def progress_path(session: date) -> Path:
    return session_root(session) / "progress.json.gz"


# ── the evening ──

def evening(session: date) -> tuple[datetime, datetime]:
    return (datetime.combine(session, READ_FROM, tzinfo=calendar.NY),
            datetime.combine(session, READ_UNTIL, tzinfo=calendar.NY))


def evening_open(session: date) -> bool:
    start, end = evening(session)
    return calendar.is_trading_day(session) and start <= calendar.now_ny() < end


def holds_gateway(session: date) -> bool:
    """Whether ``ibkr/far_contracts`` must wait for this dataset on ``session``'s evening: the chain's evening is
    open, the chain is not done, no switch holds it, and it reads this evening: it has started (its raw folder of the
    spot of the session is kept; a run by hand) or the hourly pass runs it (a mode that is not ``off``, and it has run before).
    Any error reading that is "no": a broken ops file must never stop the far snapshot for good."""
    try:
        if not evening_open(session) or done_path(session).exists():
            return False
        if base.held_by_switch(NAME) is not None:
            return False
        if spot_path(session).exists():
            return True
        from ... import ops
        return ops.dataset_mode(NAME, KIND) != "off" and ops.read_latest_check(NAME) is not None
    except Exception:  # noqa: BLE001 - see the doc: never a reason to hold the far snapshot
        return False


# ── small rules ──

def occ_symbol(trading_class: str, expiry: str, right: str, strike: float) -> str:
    """The OCC symbol: the class (``SPXW``), ``YYMMDD``, C/P, strike x 1000."""
    return f"{trading_class.replace(' ', '').upper()}{expiry[2:8]}{right}{int(round(float(strike) * 1000)):08d}"


def in_window(strike: float, spot: float) -> bool:
    return abs(strike / spot - 1) <= WINDOW + 1e-12


def refused(quote: dict, keys: tuple[str, ...] = VALUE_KEYS, notices: frozenset[int] = NOTICES) -> bool:
    """A quote that is only a gateway-side refusal: an error that is neither about the contract nor a notice, and no
    value at all in ``keys``."""
    err = quote.get("error")
    return (err is not None and err not in CONTRACT_ERRORS and err not in notices
            and all(quote.get(k) is None for k in keys))


def charm_vanna(spot: float, strike: float, t: float, sigma: float, right: str) -> tuple[float, float] | None:
    """Black-Scholes charm (the change of delta per calendar day) and vanna (of delta per 1.00 of volatility) at
    ``R``, no dividend; None when ``t`` or ``sigma`` leave no value."""
    if not spot or spot <= 0 or not strike or strike <= 0 or t <= 0 or not sigma or sigma <= 0:
        return None
    st = sigma * math.sqrt(t)
    d1 = (math.log(spot / strike) + (R + 0.5 * sigma * sigma) * t) / st
    d2 = d1 - st
    pdf = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi)
    vanna = -pdf * d2 / sigma
    # charm = dDelta/dt (time passing) per year, the same for a call and a put without a dividend
    charm_year = -pdf * (2 * R * t - d2 * st) / (2 * t * st)
    del right
    return charm_year / 365.0, vanna


def years_to(session: date, expiry: date) -> float:
    """From close to close, each day's own (13:00 on a half day, #2867)."""
    return (calendar.day_close(expiry) - calendar.day_close(session)).total_seconds() / (365 * 86400)


def sessions_to(session: date, expiry: date) -> int | None:
    """NYSE sessions from ``session`` to ``expiry`` (``uw_spot_expiry_strike.dte``); None past the calendar's table."""
    n, d = 0, session
    try:
        while d < expiry:
            d = calendar.next_trading_day(d)
            n += 1
    except ValueError:
        return None
    return n


# ── raw reads ──

def read_json(path: Path):
    return base.read_raw_json(path) if path.exists() else None


def read_jsonl_gz(path: Path) -> list[dict]:
    """The records of a gzip file with one JSON object a line (empty without the file)."""
    if not path.exists():
        return []
    with gzip.open(path, "rt") as f:
        return [r for r in map(json.loads, f) if r]


def read_snapshot(session: date) -> dict[int, dict]:
    """``{conId: record}`` of ``session``'s snapshot (empty without one)."""
    return {int(r["conId"]): r for r in read_jsonl_gz(snapshot_path(session))}


def listed(session: date, plan: dict) -> list[tuple[str, str, list[dict] | None]]:
    """``(class, expiry, contracts or None when not listed yet)`` of the plan, nearest expiry first."""
    return [(tc, e, read_json(contracts_path(session, tc, e))) for e, tc in plan_order(plan)]


def plan_order(plan: dict) -> list[tuple[str, str]]:
    return sorted((e, tc) for tc, exps in plan["expiries"].items() for e in exps)


# ── rows ──

def contract_rows(session: date, snap: dict[int, dict], spot: float, prov: dict) -> list[dict]:
    rows = []
    for con_id, rec in sorted(snap.items()):
        bid, ask = rec.get("bid"), rec.get("ask")
        rows.append({
            "session_date": session, "con_id": con_id,
            "contract": occ_symbol(rec["tradingClass"], rec["expiry"], rec["right"], rec["strike"]),
            "trading_class": rec["tradingClass"], "expiry": datetime.strptime(rec["expiry"][:8], "%Y%m%d").date(),
            "right": rec["right"], "strike": float(rec["strike"]), "spot": spot, "bid": bid, "ask": ask,
            "mid": mid(bid, ask),
            "last": rec.get("last"), "close": rec.get("close"),
            "volume": None if rec.get("volume") is None else int(rec["volume"]),
            "open_interest": None if rec.get("oi") is None else int(rec["oi"]),
            **{k: rec.get(k) for k in ("iv", "delta", "gamma", "vega", "theta", "model_price")},
            "quote_at": rec.get("at"), "error": rec.get("error"), **prov})
    return rows


def strike_rows(session: date, rows: list[dict], spot: float, prov: dict) -> list[dict]:
    """``spx_chain_expiry_strike`` rows of one session's contract rows (see the module doc)."""
    agg: dict[tuple[date, float], dict] = {}
    iv_w: dict[tuple[date, float, str], list[float]] = {}
    for r in rows:
        key = (r["expiry"], r["strike"])
        side = "call" if r["right"] == "C" else "put"
        row = agg.get(key)
        if row is None:
            row = {"session_date": session, "expiry": r["expiry"], "strike": r["strike"],
                   "dte": sessions_to(session, r["expiry"]), "dte_days": (r["expiry"] - session).days, "spot": spot,
                   **{f"{s}_{f}": None for s in ("call", "put") for f in SIDE_FIELDS},
                   "contracts": 0, "with_greeks": 0, "call_pm_iv": None, "put_pm_iv": None, **prov}
            agg[key] = row
        row["contracts"] += 1
        oi, vol, gamma, delta, iv = r.get("open_interest"), r.get("volume"), r.get("gamma"), r.get("delta"), r.get("iv")
        if gamma is not None:
            row["with_greeks"] += 1
        if r.get("trading_class") == PM_CLASS and iv is not None and iv > 0:
            row[f"{side}_pm_iv"] = iv          # one contract per expiry, strike and side: nothing to weigh

        def add(field: str, value, row=row, side=side) -> None:
            if value is not None:
                row[f"{side}_{field}"] = (row[f"{side}_{field}"] or 0) + value

        add("oi", oi)
        add("volume", vol)
        if oi is None:
            continue
        sign = 1.0 if side == "call" else -1.0
        if gamma is not None:
            add("gamma_oi", sign * gamma * oi * spot * spot)
            add("gex", sign * gamma * oi * 100)
        if delta is not None:
            add("delta", delta * oi * 100)
        if iv is not None and iv > 0:
            w = iv_w.setdefault((r["expiry"], r["strike"], side), [0.0, 0.0])
            w[0] += iv * oi
            w[1] += oi
            cv = charm_vanna(spot, r["strike"], years_to(session, r["expiry"]), iv, r["right"])
            if cv is not None:
                add("charm", cv[0] * oi * 100)
                add("vanna", cv[1] * oi * 100)
    for (expiry, strike, side), (num, den) in iv_w.items():
        if den > 0:
            agg[(expiry, strike)][f"{side}_iv"] = num / den
    return [agg[k] for k in sorted(agg)]


# ── the dataset ──

class IBKRSPXChain:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = OWNED                    # the contracts stay Parquet only; the per-strike rows are served (options 5)
    starts_by_hand = True
    long_read = True                  # about an hour of quotes an evening: a pass stages it under its own fetch lock

    def default_as_of(self) -> date:
        return calendar.latest_complete_session()

    # ── fetch ──
    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        state = ctx.pending.setdefault(NAME, {"stopped": None, "read": 0, "written": False})
        if done_path(as_of).exists():
            pass
        elif evening_open(as_of):
            self._read(ctx, as_of, state)
        else:
            state["stopped"] = (f"outside the evening ({READ_FROM:%H:%M} to {READ_UNTIL:%H:%M} New York): "
                                "nothing read")
        if evening_open(as_of) and not done_path(as_of).exists():
            ctx.next_check_due = as_of.isoformat()      # the next hourly pass goes on this evening (#1966)
        return [snapshot_path(as_of)] if snapshot_path(as_of).exists() and spot_path(as_of).exists() else []

    def _read(self, ctx: base.RunContext, session: date, state: dict) -> None:
        host, port = ibkr_login.target()
        start = ctx.clock()
        session_root(session).mkdir(parents=True, exist_ok=True)
        progress = read_json(progress_path(session)) or {"requests": 0, "seconds": 0.0}
        req = [1]

        def next_id(n: int = 1) -> int:
            rid = req[0]
            req[0] += n
            return rid

        def over() -> str | None:
            if ctx.clock() - start >= RUN_BUDGET_S:
                return "the run's budget"
            if calendar.now_ny() >= evening(session)[1]:
                return f"{READ_UNTIL:%H:%M} New York"
            return None

        try:
            with ibkr_tws.TWSClient(host, port, client_id=CLIENT_ID) as client, spend.owned_by_caller():
                spot = self._spot(ctx, client, session, next_id)
                plan = self._plan(ctx, client, session, next_id)
                snap = read_snapshot(session)
                for e, tc in plan_order(plan):
                    why = over()
                    if why:
                        state["stopped"] = f"stopped at {why} before {tc} {e}"
                        return
                    path = contracts_path(session, tc, e)
                    found = read_json(path)
                    if found is None:
                        ctx.check_cap(PROVIDER)
                        ctx.count(PROVIDER, calls=1)
                        cs = client.option_contracts(next_id(), UNDERLYING, e, tc)
                        found = [{"conId": c.con_id, "symbol": c.symbol, "expiry": c.expiry, "strike": c.strike,
                                  "right": c.right, "tradingClass": c.trading_class, "multiplier": c.multiplier}
                                 for c in cs if in_window(c.strike, spot)]
                        base.write_raw_json(path, {"listed": len(cs), "contracts": found})
                        found = read_json(path)
                    todo = [c for c in found["contracts"] if int(c["conId"]) not in snap]
                    for i in range(0, len(todo), BATCH):
                        why = over()
                        if why:
                            state["stopped"] = f"stopped at {why} inside {tc} {e}: {len(todo) - i} left there"
                            return
                        ctx.check_cap(PROVIDER)
                        part = todo[i:i + BATCH]
                        ctx.count(PROVIDER, calls=len(part))
                        contracts = [ibkr_tws.OptionContract(int(c["conId"]), c["symbol"], c["expiry"],
                                                             float(c["strike"]), c["right"], c["tradingClass"],
                                                             c.get("multiplier") or "100") for c in part]
                        quotes = client.option_quotes(next_id(len(part)), contracts, WAIT_S, bid_ask=True,
                                                      generic=GENERIC, greeks=True)
                        kept = [c for c in part if not refused(quotes[int(c["conId"])])]
                        if not kept:
                            code = quotes[int(part[0]["conId"])]["error"]
                            if not state["read"]:
                                raise base.SourceDown(f"IBKR gateway {host}:{port} refused market data (IBKR {code})")
                            state["stopped"] = f"the gateway refused a whole batch (IBKR {code})"
                            return
                        at = datetime.now(calendar.NY).isoformat(timespec="seconds")
                        with gzip.open(snapshot_path(session), "at") as f:
                            for c in kept:
                                rec = {"at": at, "conId": int(c["conId"]), "tradingClass": c["tradingClass"],
                                       "expiry": c["expiry"], "right": c["right"], "strike": float(c["strike"]),
                                       **quotes[int(c["conId"])]}
                                f.write(json.dumps(rec) + "\n")
                                snap[int(c["conId"])] = rec
                        state["read"] += len(kept)
                        state["written"] = True
                        if len(kept) < len(part):
                            state["refused"] = state.get("refused", 0) + len(part) - len(kept)
                if state.get("refused"):
                    state["stopped"] = f"{state['refused']} contracts refused by the gateway stay due for the next run"
                    return
                base.write_raw_json(done_path(session), {"session_date": session.isoformat(), "done_at": time.time(),
                                                         "run_id": ctx.run_id, "contracts": len(snap)})
        except base.CapReached as e:
            state["stopped"] = str(e)
        except ibkr_tws.TWSError as e:
            if not state["read"]:
                raise base.SourceDown(f"IBKR gateway {host}:{port}: {e}") from e
            state["stopped"] = f"the gateway went away: {e}"
        finally:
            progress = {"requests": progress["requests"] + (req[0] - 1),
                        "seconds": round(progress["seconds"] + (ctx.clock() - start), 1)}
            base.write_raw_json(progress_path(session), progress)

    def _spot(self, ctx: base.RunContext, client, session: date, next_id) -> float:
        got = read_json(spot_path(session))
        if got is None:
            ctx.check_cap(PROVIDER)
            ctx.count(PROVIDER, calls=2)
            client.market_data_type(ibkr_tws.DELAYED)
            try:
                spx = client.stock_quote(next_id(), ibkr_tws.contract_for(UNDERLYING), SPOT_WAIT_S)
                spy = client.stock_quote(next_id(), ibkr_tws.contract_for("SPY"), SPOT_WAIT_S)
            finally:
                client.market_data_type(ibkr_tws.LIVE)
            spot = spx.get("last") or spx.get("close")
            if not spot:
                raise base.SourceError(f"IBKR: no delayed SPX index value (error {spx.get('error')}); no chain "
                                       "without a spot")
            spy_x10 = (spy.get("last") or spy.get("close") or 0) * 10 or None
            got = {"session_date": session.isoformat(), "spot": spot, "spx": spx, "spy": spy, "spy_x10": spy_x10,
                   "spy_gap": None if not spy_x10 else round(spy_x10 / spot - 1, 5),
                   "at": datetime.now(calendar.NY).isoformat(timespec="seconds")}
            base.write_raw_json(spot_path(session), got)
        return float(got["spot"])

    def _plan(self, ctx: base.RunContext, client, session: date, next_id) -> dict:
        plan = read_json(plan_path(session))
        if plan is not None:
            return plan
        ctx.check_cap(PROVIDER)
        ctx.count(PROVIDER, calls=2)
        con_id = client.con_id(next_id(), ibkr_tws.contract_for(UNDERLYING))
        params = client.option_params(next_id(), UNDERLYING, "IND", con_id)
        first = session.strftime("%Y%m%d")
        expiries: dict[str, list[str]] = {}
        for tc in CLASSES:
            # SPX is answered under SMART, SPXW under CBOE (M35); the first one of a class is kept
            mine = [p for p in params if p["trading_class"] == tc and p["exchange"] in ("SMART", "CBOE")]
            mine.sort(key=lambda p: p["exchange"] != "SMART")
            if mine:
                expiries[tc] = [e for e in mine[0]["expirations"] if e[:8] >= first]
        if not expiries:
            raise base.SourceError(f"IBKR: no {'/'.join(CLASSES)} expiry in reqSecDefOptParams for {UNDERLYING}")
        plan = {"session_date": session.isoformat(), "con_id": con_id, "expiries": expiries}
        base.write_raw_json(plan_path(session), plan)
        return plan

    # ── type ──
    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out: list[Path] = []
        for session in sorted({date.fromisoformat(p.parent.name) for p in raws}):
            spot_doc = read_json(spot_path(session))
            snap = read_snapshot(session)
            if spot_doc is None or not snap:
                continue
            spot = float(spot_doc["spot"])
            prov = {"source": ROW_SOURCE, "source_as_of": session, "fetched_at": time.time(), "run_id": ctx.run_id,
                    "observed": True}
            rows = contract_rows(session, snap, spot, prov)
            out += tables.upsert(SOURCE, IBKR_SPX_CHAIN, rows)
            out += tables.upsert(SOURCE, SPX_CHAIN_EXPIRY_STRIKE, strike_rows(session, rows, spot, prov))
        return out

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        ctx.notes.append("no backfill: the evening's quotes and open interest are read only on that evening")

    # ── build and check ──
    def dirty(self, ctx: base.RunContext):
        from .. import dirty
        return dirty.keyed(ctx, self, "date")

    def full_rebuild_reason(self, ctx: base.RunContext) -> str | None:
        return tables.full_rebuild_reason(ctx)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return tables.build_tables(con, OWNED, ctx)

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        note = [evening_report(as_of)]
        try:
            served = con.execute(f"SELECT count(DISTINCT session_date) FROM {STRIKE_TABLE}").fetchone()[0]
            note.append(f"{served} sessions served")
        except duckdb.Error:
            pass
        if state.get("stopped"):
            note.append(f"stopped: {state['stopped']}")
        planned = 0
        plan = read_json(plan_path(as_of))
        if plan:
            planned = sum(len(c["contracts"]) for _, _, c in listed(as_of, plan) if c)
        read_n = len(read_snapshot(as_of))
        again = evening_open(as_of) and not done_path(as_of).exists()
        return {"dataset": NAME, "result": "changed" if state.get("written") else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": read_n, "added": state.get("read", 0), "removed": 0,
                "coverage": round(read_n / planned, 4) if planned else None,
                "next_check_due": as_of.isoformat() if again else base.next_due(as_of), "note": "; ".join(note)}


def evening_report(session: date) -> str:
    """The evening's numbers: spot, expiries listed of planned, contracts read, and the share with a bid and an ask,
    the model's gamma and the open interest (the DFSS bars: 90 %, 95 %, 95 %), and the minutes spent."""
    spot = read_json(spot_path(session))
    plan = read_json(plan_path(session))
    if spot is None or plan is None:
        return f"{session}: not started"
    lists = listed(session, plan)
    snap = read_snapshot(session)
    n = len(snap)
    def share(k: int) -> str:
        return f"{100 * k / n:.1f} %" if n else "-"
    quoted = sum(1 for r in snap.values() if r.get("bid") and r.get("ask"))
    greeks = sum(1 for r in snap.values() if r.get("gamma") is not None)
    oi = sum(1 for r in snap.values() if r.get("oi") is not None)
    progress = read_json(progress_path(session)) or {}
    gap = spot.get("spy_gap")
    check = "" if gap is None else f" (SPY x 10 {100 * gap:+.2f} %{', off' if abs(gap) > SPY_TOLERANCE else ''})"
    return (f"{session}: spot {spot['spot']:,.2f}{check}, expiries {sum(1 for *_, c in lists if c)} of {len(lists)}, "
            f"contracts {n:,}, quoted {share(quoted)}, model greeks {share(greeks)}, OI {share(oi)}, "
            f"minutes {progress.get('seconds', 0) / 60:,.0f}" + (" (done)" if done_path(session).exists() else ""))


DATASET = IBKRSPXChain()
