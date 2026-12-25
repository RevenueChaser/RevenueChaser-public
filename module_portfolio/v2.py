"""What the Portfolio screen draws (#1818): one account as the newest stored report has it, joined to what our own store
knows of each holding (name, sector, next report day) and to the boards that list it.

Every figure is IBKR's own or a sum, a share or a difference of IBKR's own. This answer is private: ``app/dashboard.py``
gives it to the owner's login only, never lets a browser keep it, and answers a failure with a fixed sentence.
"""
from __future__ import annotations

import gzip
import json
import logging
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from pathlib import Path

from revenuechaser.core import earnings_dates, v2_envelope
from revenuechaser.module_portfolio import job, store
from revenuechaser.rcdata import read

logger = logging.getLogger(__name__)

#: From this many days before the key ends, the screen says so.
KEY_WARN_DAYS = 30
#: The sector column's word for what has no sector of its own.
FUNDS, OTHER = "Funds", "Other"
#: Kinds whose value in the report is the whole contract, not money in the account: they have no share of it.
NOTIONAL = ("FUT", "CFD")
KIND_WORDS = {"BOND": "Bonds", "BILL": "Bonds", "FUND": FUNDS, "CASH": "Currency", "CRYPTO": "Crypto", "FUT": "Futures",
              "FOP": "Futures", "CMDTY": "Commodities"}


def answer(files: Mapping[str, Path], *, key_set: bool, key_ends: str | None, account: int = 0,
           now: datetime | None = None) -> dict:
    """The screen's data for the ``account``-th account of the newest report. ``files`` are the screeners' page paths by
    the board's name; ``key_set`` and ``key_ends`` are the state of the key, never the key."""
    now = now or datetime.now(job.LOCAL)
    last, reports = store.last_run(), store.newest_reports()
    out = {"ok": True, "warnings": _key_words(key_set, key_ends, now.date()),
           "accounts": [{"name": r["account"], "base": r["base_currency"]} for r in reports]}
    if not reports:
        said = (last or {}).get("said") or ""
        return {**out, "state": "empty" if key_set else "no_key", "warnings": out["warnings"] if key_set else [],
                "message": said if key_set and said else "Waiting for the first report." if key_set
                else "Waiting for the IBKR key."}
    index = account if 0 <= account < len(reports) else 0
    report = reports[index]
    day = report["report_date"]
    out["warnings"] = _report_words(report, last, now) + out["warnings"]
    held = store.held(report["account"], day)
    values = store.account_values(report["account"], day)
    total = report["net_value"]
    positions = _positions(held["positions"], held["before"], total, _listed(files), day)
    cash = values[-1]["cash"] if values else None
    return {
        **out, "state": "ok", "account": index, "base": report["base_currency"], "day": day.isoformat(),
        "read_at": report["run_at"],
        "value": total, "cash": cash, "cash_share": _share(cash, total),
        "change": values[-1]["total"] - values[-2]["total"] if len(values) > 1 else None,
        "change_since": values[-2]["value_date"].isoformat() if len(values) > 1 else None,
        **_profit(positions), "moved_since": held["before_day"] and held["before_day"].isoformat(),
        "values": [{"d": v["value_date"].isoformat(), "v": v["total"]} for v in values],
        "positions": positions, "sectors": _sectors(positions, cash, total),
        "currencies": [{"currency": c["currency"], "amount": c["amount"]} for c in held["cash"]]}


def stamps(files: Mapping[str, Path]) -> tuple:
    """When each screener's file was written, None for one that is not there."""
    paths = [v2_envelope.envelope_path(path) for path in files.values()]
    return tuple(path.stat().st_mtime_ns if path.exists() else None for path in paths)


def _key_words(key_set: bool, key_ends: str | None, today: date) -> list[str]:
    if not key_set:
        return ["The IBKR key is not set, so no new report comes in."]
    try:
        left = (date.fromisoformat((key_ends or "").strip()) - today).days
    except ValueError:
        return []
    if left < 0:
        return ["The IBKR key has ended. Make a new one."]
    if left <= KEY_WARN_DAYS:
        return [f"The IBKR key ends {_in_days(left)}. Make a new one."]
    return []


def _in_days(left: int) -> str:
    return "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"


def _report_words(report: dict, last: dict | None, now: datetime) -> list[str]:
    """What is wrong with the shown report: the last run's own sentence, a day that is missing, sums that do not agree."""
    out = []
    # A report is due once the last hour of its day's asking is over, so the newest one still counts until then.
    late = report["report_date"] < job.expected_day(now - timedelta(hours=job.ASK_UNTIL))
    if last and last["kind"] != "ok" and (late or last["kind"] != "later"):
        out.append(last["said"])
    if late:
        out.append("A newer report should be here by now.")
    if not report["adds_up"]:
        out.append(f"The positions do not add up to the account value ({report['off_kinds']}).")
    return out


def _share(part: float | None, total: float | None) -> float | None:
    return part / total if part is not None and total else None


def _profit(positions: list[dict]) -> dict:
    """Unrealised profit of the whole account in its own currency, over what the counted positions cost. A future's cost in
    the report is the whole contract, so it is not counted there."""
    counted = [p for p in positions if p["pnl_base"] is not None]
    cost = sum(abs(p["cost_base"] or 0.0) for p in counted if p["kind"] not in NOTIONAL)
    pnl = sum(p["pnl_base"] for p in counted) if counted else None
    return {"pnl": pnl, "pnl_share": _share(pnl, cost)}


def _positions(rows: list[dict], before: dict[str, float] | None, total: float | None, listed: dict[str, list[str]],
               day: date) -> list[dict]:
    """The positions, the largest first. An option or a warrant carries ``group``: the share it is on."""
    tickers = sorted({r["ticker"] for r in rows if r["ticker"]})
    known = {r["ticker"]: r for r in read.identity(tickers)} if tickers else {}
    funds = {r["ticker"] for r in read.etf_names(tickers)} if tickers else set()
    reports = {**earnings_dates.stored_next_dates(), **earnings_dates.calendar_next_dates()} if tickers else {}
    shares = {r["ticker"]: r["conid"] for r in rows if r["kind"] == "STK" and r["ticker"]}
    out = []
    for r in rows:
        ticker, kind = r["ticker"], r["kind"]
        option = kind in ("OPT", "WAR", "FOP")
        company = known.get(ticker) or {}
        to_base = r["fx"] if r["fx"] is not None else (r["value_base"] / r["value"] if r["value"] else None)
        next_report = reports.get(ticker)
        out.append({
            "id": r["conid"], "ticker": ticker, "symbol": r["symbol"], "name": company.get("name") or r["name"],
            "etf": ticker in funds, "kind": kind, "sector": _sector(kind, ticker, company, funds),
            "group": (r["underlying_conid"] or shares.get(ticker) or r["underlying"] or r["conid"]) if option else r["conid"],
            "underlying": r["underlying"] if option else None, "currency": r["currency"], "quantity": r["quantity"],
            # None: no earlier report to compare with. A position the earlier report did not have is all new.
            "moved": None if before is None else r["quantity"] - before.get(r["conid"], 0.0),
            "cost_price": r["cost_price"], "price": r["price"], "value": r["value"], "value_base": r["value_base"],
            "share": _share(r["value_base"], total) if kind not in NOTIONAL else None, "pnl": r["pnl"],
            "pnl_share": _share(r["pnl"], abs(r["cost"]) if r["cost"] else None),
            "pnl_base": r["pnl"] * to_base if r["pnl"] is not None and to_base is not None else None,
            "cost_base": r["cost"] * to_base if r["cost"] is not None and to_base is not None else None,
            "strike": r["strike"], "put_call": r["put_call"], "expiry": r["expiry"] and r["expiry"].isoformat(),
            "next_report": next_report.isoformat() if next_report and next_report >= day else None,
            "boards": listed.get(ticker, []) if ticker else []})
    return sorted(out, key=lambda p: (-abs(p["value_base"]), p["id"]))


def _sector(kind: str, ticker: str | None, company: dict, funds: set[str]) -> str:
    if ticker in funds:
        return FUNDS
    return company.get("sector") or KIND_WORDS.get(kind, OTHER)


def _sectors(positions: list[dict], cash: float | None, total: float | None) -> list[dict]:
    """The account by sector, cash included, the largest first; an option counts under its share's sector and a
    future not at all."""
    sums: dict[str, float] = {}
    for p in positions:
        if p["kind"] in NOTIONAL:
            continue
        sums[p["sector"]] = sums.get(p["sector"], 0.0) + p["value_base"]
    if cash:
        sums["Cash"] = cash
    return [{"sector": name, "value": value, "share": _share(value, total)}
            for name, value in sorted(sums.items(), key=lambda kv: (-abs(kv[1]), kv[0]))]


def _listed(files: Mapping[str, Path]) -> dict[str, list[str]]:
    """``{ticker: [board, …]}`` from the screeners' own written files. One that is missing or being written is left out."""
    out: dict[str, list[str]] = {}
    for board, path in files.items():
        try:
            data = json.loads(gzip.decompress(v2_envelope.envelope_path(path).read_bytes()))["data"] or {}
            for ticker in _tickers(data):
                out.setdefault(ticker, []).append(board)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Portfolio: the file of %s could not be read (%s)", board, type(exc).__name__)
    return out


def _tickers(data: dict) -> Iterable[str]:
    """The names a screener passes: its ``rows``. Asymmetric Growth scores every company, so there it is tiers 2 and 3
    (its page opens on them), and its view is packed by column."""
    if "columns" not in data:
        return [row["ticker"] for row in data["rows"]]
    keys = data["keys"]
    pairs = [*zip(data["columns"][keys.index("ticker")], data["columns"][keys.index("tier")]),
             *((card["ticker"], card.get("tier")) for card in data["odd"].values())]    # null in both columns
    return [ticker for ticker, tier in pairs if tier in (2, 3)]
