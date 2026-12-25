"""An invented Flex report. No account, holding or amount here is anybody's: the account is called ``DEMO``."""
from __future__ import annotations

from xml.sax.saxutils import quoteattr

ACCOUNT = "DEMO-ACCOUNT-789"

#: What IBKR writes on every position when all fields are ticked; a test changes what it is about.
_POSITION = {
    "accountId": ACCOUNT, "currency": "USD", "fxRateToBase": "0.9", "assetCategory": "STK", "subCategory": "COMMON",
    "listingExchange": "NASDAQ", "underlyingListingExchange": "", "underlyingSymbol": "", "underlyingConid": "",
    "multiplier": "1", "strike": "", "expiry": "", "putCall": "", "isin": "", "reportDate": "20261223",
    "levelOfDetail": "SUMMARY"}


def position(symbol: str, conid: str, quantity: float, price: float, cost: float, **changed) -> dict:
    multiplier = float(changed.get("multiplier", 1))
    value = quantity * price * multiplier
    return {**_POSITION, "symbol": symbol, "conid": conid, "description": f"{symbol} INVENTED CO",
            "position": f"{quantity}", "markPrice": f"{price}", "positionValue": f"{value}", "costBasisPrice": f"{cost}",
            "costBasisMoney": f"{quantity * cost * multiplier}",
            "fifoPnlUnrealized": f"{quantity * (price - cost) * multiplier}", **changed}


#: A dollar share, a share class, a European listing, an option on the first, a bond quoted per 100, a short.
POSITIONS = (
    position("AAAA", "101", 100, 50.0, 40.0),
    position("BB B", "102", 10, 400.0, 420.0, listingExchange="NYSE"),
    position("CCCC", "103", 20, 100.0, 90.0, currency="EUR", fxRateToBase="1", listingExchange="AEB"),
    position("AAAA  270115C00060000", "104", -2, 1.5, 2.0, assetCategory="OPT", listingExchange="CBOE", multiplier="100",
             strike="60", expiry="20270115", putCall="C", underlyingSymbol="AAAA", underlyingConid="101",
             underlyingListingExchange="NASDAQ"),
    position("DDDD 4 03/15/30", "105", 5000, 98.0, 99.0, assetCategory="BOND", listingExchange="", positionValue="4900"),
    position("EEEE", "106", -30, 20.0, 25.0, listingExchange="NYSE"),
)


def _sum(rows, kind: str) -> float:
    return sum(float(r["positionValue"]) * float(r["fxRateToBase"]) for r in rows if r["assetCategory"] == kind)


def value_day(day: str, rows=POSITIONS, cash: float = 1000.0, **changed) -> dict:
    stock, options, bonds = _sum(rows, "STK"), _sum(rows, "OPT"), _sum(rows, "BOND")
    return {"accountId": ACCOUNT, "currency": "EUR", "reportDate": day, "cash": f"{cash}", "stock": f"{stock}",
            "options": f"{options}", "bonds": f"{bonds}", "funds": "0",
            "total": f"{cash + stock + options + bonds}", **changed}


def _tag(name: str, fields: dict) -> str:
    return f"<{name} " + " ".join(f"{k}={quoteattr(str(v))}" for k, v in fields.items()) + " />"


def statement(positions=POSITIONS, values=None, cash=(("EUR", 550.0), ("USD", 500.0)), account: str = ACCOUNT,
              to: str = "20261223", generated: str = "20261224;011500") -> str:
    values = [value_day("20261222", positions, 900.0), value_day("20261223", positions)] if values is None else values
    cash_rows = [{"accountId": account, "currency": c, "endingCash": a, "levelOfDetail": "Currency"} for c, a in cash]
    cash_rows.append({"accountId": account, "currency": "BASE_SUMMARY", "endingCash": 1000.0,
                      "levelOfDetail": "BaseCurrency"})
    return (f'<FlexStatement accountId="{account}" fromDate="20251224" toDate="{to}" period="Last365CalendarDays" '
            f'whenGenerated="{generated}">'
            "<EquitySummaryInBase>" + "".join(_tag("EquitySummaryByReportDateInBase", v) for v in values)
            + "</EquitySummaryInBase>"
            f'<CashReport>{"".join(_tag("CashReportCurrency", c) for c in cash_rows)}</CashReport>'
            f'<OpenPositions>{"".join(_tag("OpenPosition", p) for p in positions)}</OpenPositions></FlexStatement>')


def report(*statements: str) -> bytes:
    inside = "".join(statements or (statement(),))
    return (f'<FlexQueryResponse queryName="demo" type="AF"><FlexStatements count="{max(1, len(statements))}">{inside}'
            "</FlexStatements></FlexQueryResponse>").encode()
