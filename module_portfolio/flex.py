"""IBKR's Flex report as rows: positions, cash by currency, and the account value of each day (#1818).

The report is made by the owner's saved query: Open Positions (Summary), Cash Report, Net Asset Value in Base. Every value
is the report's own; nothing is recomputed, because a bond is quoted per 100 and a future by its notional. An error names
the field or the section that is wrong, never a value.
"""
from __future__ import annotations

import math
from datetime import date, datetime

from revenuechaser.core.safe_xml import safe_root

#: What a position needs. A field that is not in the report was not ticked in the query.
POSITION_FIELDS = ("accountId", "assetCategory", "conid", "currency", "description", "fxRateToBase", "markPrice",
                   "position", "positionValue", "symbol", "costBasisPrice", "costBasisMoney", "fifoPnlUnrealized",
                   "listingExchange")
#: What an option needs besides.
OPTION_FIELDS = ("underlyingSymbol", "underlyingListingExchange", "expiry", "strike", "putCall", "multiplier")
VALUE_FIELDS = ("reportDate", "cash", "stock", "options", "bonds", "funds", "total")
#: The report's kind of a position -> the account value column that sums it. Kinds not named here are not compared.
SUMMED = {"STK": "stock", "OPT": "options", "BOND": "bonds", "FUND": "funds"}
#: A sum may differ from the report's own figure by this share of it, or by one unit of the base currency.
TOLERANCE = 0.005

#: The exchanges whose dollar listings carry our own tickers.
US_EXCHANGES = frozenset({"NYSE", "NASDAQ", "ARCA", "AMEX", "BATS", "CBOE", "IEX", "NYSENAT", "PINK", "OTCQX", "OTCQB"})


class ReportError(Exception):
    """A report that cannot be used. ``str()`` names a field or a section, never a value."""

    kind = "report"

    def __init__(self, said: str):
        self.said = said
        super().__init__(said)


def parse(body: bytes) -> list[dict]:
    """One ``{"report", "positions", "cash", "values"}`` for each account of the report, in the report's order."""
    root = safe_root(body)
    if root is None:
        raise ReportError("The report is not readable XML.")
    by_account: dict[str, list] = {}
    for statement in root.iter("FlexStatement"):
        account = (statement.get("accountId") or "").strip()
        if not account:
            raise ReportError("The report has a statement without accountId.")
        by_account.setdefault(account, []).append(statement)
    if not by_account:
        raise ReportError("The report has no account in it.")
    short = {account: "…" + account[-3:] for account in by_account}
    if len(set(short.values())) != len(short):
        raise ReportError("Two accounts end in the same three characters, so they cannot be told apart.")
    return [_account(short[account], statements) for account, statements in by_account.items()]


def _account(account: str, statements: list) -> dict:
    # "Breakout by day" gives one statement a day: the positions are the newest day's, the values are every day's.
    newest = max(statements, key=lambda s: _day(s.get("toDate"), "toDate") or date.min)
    values = _values(account, statements)
    positions = _positions(account, newest)
    held = [p.pop("_day") for p in positions]
    day = max((d for d in held if d), default=None) or _day(newest.get("toDate"), "toDate") \
        or max(v["value_date"] for v in values)
    for row in positions:
        row["report_date"] = day
    last = max((v for v in values if v["value_date"] <= day), key=lambda v: v["value_date"], default=None)
    if last is None:
        raise ReportError("Net Asset Value has no day up to the report's own day.")
    summed = {name: abs(last[name] or 0.0) for name in SUMMED.values()}
    if not positions and any(v > 1 for v in summed.values()):
        raise ReportError("Open Positions is empty while the account value still has positions. Tick Summary in it.")
    base = _base(newest, positions)
    off = _off(positions, last)
    return {
        "report": {"report_date": day, "account": account, "period_from": _day(newest.get("fromDate"), "fromDate"),
                   "period_to": _day(newest.get("toDate"), "toDate"), "generated_at": newest.get("whenGenerated") or None,
                   "base_currency": base, "positions": len(positions), "net_value": last["total"],
                   "adds_up": not off, "off_kinds": ", ".join(off) or None},
        "positions": positions, "cash": _cash(account, day, newest), "values": values}


def _positions(account: str, statement) -> list[dict]:
    rows = list(statement.iter("OpenPosition"))
    options = [r for r in rows if (r.get("assetCategory") or "").strip().upper() == "OPT"]
    for names, needing in ((POSITION_FIELDS, rows), (OPTION_FIELDS, options)):
        for name in names:
            if any(name not in r.attrib for r in needing):
                raise ReportError(f"Open Positions has no field {name}. Tick it in the query.")
    levels = {(r.get("levelOfDetail") or "SUMMARY").upper() for r in rows}
    if rows and "SUMMARY" not in levels:
        raise ReportError("Open Positions has lots only. Tick Summary in the query.")
    out, seen = [], set()
    for r in rows:
        if (r.get("levelOfDetail") or "SUMMARY").upper() != "SUMMARY":
            continue
        conid = (r.get("conid") or "").strip()
        if not conid or conid in seen:
            raise ReportError("Open Positions lists a position twice or without conid.")
        seen.add(conid)
        quantity, value = _need(r, "position"), _need(r, "positionValue")
        rate = _number(r, "fxRateToBase")
        in_base = _number(r, "positionValueInBase") if rate is None else value * rate
        if in_base is None:
            raise ReportError("Open Positions has an empty fxRateToBase.")
        kind = (r.get("assetCategory") or "").strip().upper()
        out.append({
            "account": account, "conid": conid, "kind": kind, "sub_kind": _text(r, "subCategory"),
            "symbol": _text(r, "symbol"), "name": _text(r, "description"), "ticker": _ticker(r, kind),
            "currency": _text(r, "currency"), "fx": rate, "exchange": _text(r, "listingExchange"),
            "isin": _text(r, "isin"), "underlying": _text(r, "underlyingSymbol"),
            "underlying_conid": _text(r, "underlyingConid"), "multiplier": _number(r, "multiplier"),
            "strike": _number(r, "strike"), "expiry": _day(r.get("expiry"), "expiry"), "put_call": _text(r, "putCall"),
            "quantity": quantity, "price": _number(r, "markPrice"), "value": value, "value_base": in_base,
            "cost_price": _number(r, "costBasisPrice"), "cost": _number(r, "costBasisMoney"),
            "pnl": _number(r, "fifoPnlUnrealized"), "_day": _day(r.get("reportDate"), "reportDate")})
    return out


def _ticker(r, kind: str) -> str | None:
    """Our ticker of a share, or of the share under an option: only a dollar listing on a US exchange has one."""
    under = kind in ("OPT", "WAR")
    if kind != "STK" and not under:
        return None
    listed = r.get("underlyingListingExchange") if under else r.get("listingExchange")
    symbol = _text(r, "underlyingSymbol" if under else "symbol")
    if symbol is None or (r.get("currency") or "").upper() != "USD" or (listed or "").upper() not in US_EXCHANGES:
        return None
    return symbol.upper().replace(" ", "-").replace(".", "-")


def _cash(account: str, day: date, statement) -> list[dict]:
    out: dict[str, dict] = {}
    for r in statement.iter("CashReportCurrency"):
        currency = (r.get("currency") or "").strip().upper()
        if not currency or currency == "BASE_SUMMARY":          # the total in base, not one more currency
            continue
        if "endingCash" not in r.attrib:
            raise ReportError("Cash Report has no field endingCash. Tick it in the query.")
        out[currency] = {"report_date": day, "account": account, "currency": currency,
                         "amount": _number(r, "endingCash") or 0.0}
    return list(out.values())


def _values(account: str, statements: list) -> list[dict]:
    out: dict[date, dict] = {}
    for statement in statements:
        for r in statement.iter("EquitySummaryByReportDateInBase"):
            for name in VALUE_FIELDS:
                if name not in r.attrib:
                    raise ReportError(f"Net Asset Value has no field {name}. Tick it in the query.")
            day = _day(r.get("reportDate"), "reportDate")
            if day is None:
                raise ReportError("Net Asset Value has a day without a date.")
            out[day] = {"value_date": day, "account": account,
                        **{name: _number(r, name) for name in VALUE_FIELDS[1:]}}
            if out[day]["total"] is None:
                raise ReportError("Net Asset Value has a day without a total.")
    if not out:
        raise ReportError("The report has no Net Asset Value section. Add it to the query.")
    return [out[d] for d in sorted(out)]


def _base(statement, positions: list[dict]) -> str | None:
    """The account's own currency: the value section names it, else a position whose rate is 1 has it."""
    for r in statement.iter("EquitySummaryByReportDateInBase"):
        if (r.get("currency") or "").strip():
            return r.get("currency").strip().upper()
    named = {p["currency"] for p in positions if p["fx"] == 1.0}
    return named.pop() if len(named) == 1 else None


def _off(positions: list[dict], last: dict) -> list[str]:
    """The kinds whose positions do not add up to the account value's own figure, sorted."""
    sums = dict.fromkeys(SUMMED.values(), 0.0)
    for p in positions:
        if p["kind"] in SUMMED:
            sums[SUMMED[p["kind"]]] += p["value_base"]
    # Warrants and options on futures are counted under options by the value section and apart by the positions.
    skip = {"options"} if any(p["kind"] in ("FOP", "WAR", "FSFOP") for p in positions) else set()
    return sorted(name for name, got in sums.items()
                  if name not in skip and abs(got - (last[name] or 0.0)) > max(1.0, TOLERANCE * abs(last[name] or 0.0)))


def _text(r, name: str) -> str | None:
    return (r.get(name) or "").strip() or None


def _number(r, name: str) -> float | None:
    raw = (r.get(name) or "").strip().replace(",", "")
    if not raw or raw in ("--", "N/A"):
        return None
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ReportError(f"The field {name} holds something that is no number.")
    return value


def _need(r, name: str) -> float:
    value = _number(r, name)
    if value is None:
        raise ReportError(f"The field {name} is empty on a position.")
    return value


def _day(raw: str | None, name: str) -> date | None:
    text = (raw or "").strip().split(";")[0].split(",")[0].strip()
    if not text or text in ("--", "N/A", "MULTI"):
        return None
    for shape in ("%Y%m%d", "%Y-%m-%d", "%d-%b-%y"):
        try:
            return datetime.strptime(text, shape).date()
        except ValueError:
            continue
    raise ReportError(f"The date in {name} has another shape. Set the query's date format to yyyyMMdd.")
