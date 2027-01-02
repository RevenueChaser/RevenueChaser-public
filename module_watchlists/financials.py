"""The watch list's Financials columns: revenue, EPS, P/E, beta, dividend and yield (#786 step 4c).

TradingView's Financials tab shows these six over a list's rows (avo's screenshot 3, 12 Nov 2026). Here each one
is worked out from what this repository already holds, through the read layer only:

- **Revenue** and **EPS** come from the fundamentals layer (``core/fundamentals_layer``, the SEC's statements). The
  trailing twelve months where the newest 10-Q follows the fiscal year (``core/trailing_year``, the same rule the
  Fundamentals and Asymmetric Growth boards use), the newest fiscal year otherwise. The basis rides the row
  (``fb``: ``TTM`` or ``FY``, and the period end), so a reader can tell which one a number is. The revenue's trailing
  year does not hang on net income: where a quarter's net income or share count is missing and no trailing EPS can be
  worked out, the fiscal year's EPS stands beside it, and ``fb`` names both periods (#2981). Where the fiscal year's
  revenue and its quarters differ by more than 2 % (a business sold, a year filed again), a sum would mix the two, so
  the fiscal year's revenue stands, beside the trailing EPS, unless the gap is under 2 % of the trailing year (#3212).
  A year with a balance sheet alone (a short year, a figure dated after the year) is passed over for the year before,
  under that year's own name, unless that one ended over ``fiscal_year.STALE_DAYS`` ago (#3398).
- **EPS** is the diluted EPS the company files, which is after preferred dividends. On the trailing year the filed
  figures are rolled forward: the fiscal year's EPS, plus this year's filed quarters, minus the same quarters of last
  year, each on today's share basis (avo's choice, 27 Dec 2026; #3056). EPS does not add up exactly over quarters
  (the share count moves), so the sum is close to a filed trailing year and not equal to it.
- **Where a filed figure is missing**, or the share count at least doubled or halved within those filings (a listing, a
  large share issue; #3249) and the sum is far from it, or the sum is a profit on a trailing net loss (#3369), EPS is
  net income over diluted shares: the trailing net income over the newest quarter's count, or the fiscal year's own two.
  That is before preferred dividends, and ``fb`` says so.
  A filer that tags no diluted count (Exxon Mobil since 2013) is divided by its basic one, when that count gives the
  quarter's own diluted EPS back: a count of another share class or in another unit does not, and gives no trailing EPS.
- **P/E** is the newest close over that EPS, with the EPS put on today's share basis by the splits after its filing.
  A loss gives no P/E ("—"), as TradingView shows it.
- **An ADR has neither EPS nor P/E** (``board._financials``): the store's EPS is per ordinary share, its price is the
  ADS's, and one ADS can stand for several shares (BABA 8), whose ratio is not stored. Unknown until it is, as on
  the Fundamentals board (avo's decision B of 17 Nov 2026; #3037).
- **Dividend** is the cash dividends per share with an ex-date in the last 365 days, each put on today's share basis
  by the splits that came after it. A special counts only when it recurs: the same security paid a special in the
  365 days before that window too (MAIN's supplemental counts, a one-off special does not; #2558). **Yield** is
  that over the newest close.
- **Beta** is the one-year beta against the S&P 500 ETF, the Risk tab's own measure (``indicators.beta``).

Everything here is a pure function of rows handed in: the board does the reads, so a test needs no store.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from revenuechaser.core import fiscal_year, trailing_year

#: The flows the trailing year must carry, and the balance figure the EPS quotient divides by.
TTM_FLOWS = ("revenue", "net_income")
TTM_BALANCE = ("diluted_shares",)
#: What ``fb`` adds when the EPS is a quotient of net income and not the filed figures (#3056).
BEFORE_PREFERRED = "; EPS is before preferred dividends"
#: How far back a dividend counts: one year of ex-dates.
DIVIDEND_DAYS = 365
#: How far the quarter's net income over its basic count may lie from the diluted EPS the filer tagged for that quarter:
#: 3 % and the half cent the filer rounds by. An EPS under five cents proves no count: the rounding is most of it.
BASIC_WITHIN, HALF_CENT, BASIC_MIN_EPS = 0.03, 0.005, 0.05
#: From this change in the share count on, filed EPS figures no longer add up (a listing, a large share issue; #3249): on
#: 2,039 stocks of 28 Dec 2026 their sum was the better figure below twice the shares and the worse one from 3 times on.
SHARES_MOVED = 2.0
#: One count alone can move with no share issued: a loss leaves out the warrants a profit counts (Sky Harbour, 77.8 to
#: 34.1 million diluted on a steady basic count), and a listing turns preferred shares the diluted count held into common
#: ones (Ethos). So the other count, where filed, must have moved too, by at least this much (#3369).
OTHER_MOVED = 1.5
#: A profit over the newest count must give at least this part of the quarter's own filed EPS. Less, and the count holds
#: partnership units whose income is not in net income (Flowco, 0.22 of 0.40; #3369).
OWN_EPS_PART = 2 / 3
#: The sum still stands when it is this near to net income over the newest count: then only an old count is mistyped.
SUM_WITHIN = 0.25
#: How far back a special must have a predecessor to count as recurring: the year before the dividend window (#2558).
SPECIAL_LOOKBACK_DAYS = 2 * DIVIDEND_DAYS
#: A special with a regular row of the same amount this close is one payment written twice (the store before #2553's
#: whole build; ``rcdata/build/prices/serving.py`` ``SPLIT_SAME_DAYS``), so it is not added again.
TWIN_DAYS = 3
#: The cash-dividend action as ``corporate_action`` names it, and the actions that change the share count.
CASH_DIVIDEND = "cash_dividend"
SHARE_ACTIONS = ("split", "stock_dividend")


def _f(value) -> float | None:
    try:
        out = None if value is None else float(value)
    except (TypeError, ValueError):
        return None
    return None if out is None or out != out else out


def _eps(net_income, shares) -> float | None:
    ni, sh = _f(net_income), _f(shares)
    return ni / sh if ni is not None and sh not in (None, 0.0) and sh > 0 else None


def _shares(quarter: dict) -> tuple[float | None, str | None]:
    """``(the quarter's share count, the day it was filed)``: diluted, else the basic count its own EPS proves."""
    filed = quarter.get("filed") or {}
    diluted = _f(quarter.get("diluted_shares"))
    if diluted is not None:
        return diluted, filed.get("diluted_shares")
    tagged, eps = _f(quarter.get("eps_diluted")), _eps(quarter.get("net_income"), quarter.get("basic_shares"))
    if tagged is None or eps is None or abs(tagged) < BASIC_MIN_EPS \
            or abs(eps - tagged) > BASIC_WITHIN * abs(tagged) + HALF_CENT:
        return None, None
    return _f(quarter.get("basic_shares")), filed.get("basic_shares")


def _filed_day(rec: dict) -> str | None:
    """The day ``rec``'s EPS was filed. The layer keeps none for EPS itself; it came in the same filing as the share
    count and net income."""
    filed = rec.get("filed") or {}
    day = filed.get("diluted_shares") or filed.get("net_income")
    return str(day)[:10] if day else None


def _rolled(year: dict, quarterly: list[dict], ttm: dict) -> list[tuple[float, str, float | None, float | None]] | None:
    """The filed EPS figures that make the trailing year, ``[(signed EPS, the day it was filed, its diluted and its basic
    share count)]``: the fiscal year, plus the quarters after it, minus the same quarters one year earlier. None when a
    figure or its day is missing: without the day a split between two of them cannot be seen."""
    def of(rec: dict | None, sign: int) -> tuple[float, str, float | None, float | None] | None:
        if rec is None or "eps_diluted" in (rec.get("preliminary") or ()):
            return None
        eps, day = _f(rec.get("eps_diluted")), _filed_day(rec)
        return None if eps is None or day is None else (
            sign * eps, day, _f(rec.get("diluted_shares")), _f(rec.get("basic_shares")))

    year_end, end = str((year.get("period_ends") or {}).get("revenue"))[:10], str(ttm["period"])[:10]
    parts, news = [of(year, 1)], [q for q in quarterly if year_end < str(q.get("period"))[:10] <= end]
    if len(news) != ttm["months"] // 3:
        return None
    for q in news:
        low, high = trailing_year.YEAR_DAYS
        before = next((p for p in quarterly
                       if low <= (_day(q["period"]) - (_day(p.get("period")) or date.max)).days <= high), None)
        parts += [of(q, 1), of(before, -1)]
    return None if None in parts else parts


def statements(annual: list[dict], quarterly: list[dict], today: date | None = None) -> dict:
    """``{rev, eps, fb, basis}`` of one company: the trailing year where the layer gives one, else its newest fiscal
    year; the revenue and the EPS each by themselves (#2981). ``basis`` is the ISO day the EPS share count was filed,
    None when not known. An EPS rolled from several filings also has ``parts`` (``_rolled``), and its
    ``basis`` is the oldest of their days; with them comes the ``quotient`` ``after_share_issue`` may put in its place.

    ``annual`` and ``quarterly`` are ``core.fundamentals_layer.records_many``'s, oldest first. A company with no
    annual record gives no numbers at all, never a quarter's figure dressed as a year's.
    """
    last = next((i for i in range(len(annual) - 1, -1, -1)
                 if any(_f(annual[i].get(f)) is not None for f in ("revenue", "net_income", "eps_diluted"))), None)
    if last is None or last < len(annual) - 1 and fiscal_year.is_stale(annual[last], today or date.today()):
        return {"rev": None, "eps": None, "fb": None, "basis": None}
    newest = annual[last]
    rev, fb = _f(newest.get("revenue")), f"FY{newest.get('fiscal_year')}"
    # None for a year its quarters contradict (C15): Starz's was filed again after its split, its quarters were not.
    whole = trailing_year.trailing_year(annual, quarterly, last, ("revenue",), whole_years=("revenue",))
    ttm = trailing_year.trailing_year(annual, quarterly, last, TTM_FLOWS, TTM_BALANCE) or whole
    if whole is None and ttm is not None and rev:
        # XTI Aerospace: a gap of 2 % in a tiny year is nothing in a trailing year five times as large.
        # The four quarters stand for the year to date it is cut by: the layer sums that from them (``_add_ytd``).
        near = trailing_year.YEAR_TOLERANCE * abs(ttm["revenue"] / rev)
        whole = ttm if trailing_year.year_adds_up(newest, quarterly, "revenue", tol=near) else None
    if whole is not None:
        rev, fb = _f(whole.get("revenue")), f"TTM to {whole['period']}"
    if ttm is not None:
        trailing = fb if whole is not None else f"{fb}; EPS is TTM to {ttm['period']}"
        quarter = next((q for q in quarterly if str(q.get("period"))[:10] == str(ttm["period"])[:10]), None) or {}
        shares, day = _shares(quarter)
        eps = _eps(ttm.get("net_income"), shares)
        basis = day or (quarter.get("filed") or {}).get("net_income")
        quotient = {"rev": rev, "eps": eps, "fb": trailing + BEFORE_PREFERRED,
                    "basis": str(basis)[:10] if basis else None}
        if parts := _rolled(newest, quarterly, ttm):
            own, tagged = _eps(quarter.get("net_income"), shares), _f(quarter.get("eps_diluted"))
            # A count in the wrong unit (McDonald's, in millions) does not give the quarter's own EPS back, not even
            # within three times; a warrant's gain or loss in a loss's diluted EPS (XTI Aerospace) stays inside that.
            proven = eps is not None and own is not None and (
                abs(own - tagged) <= HALF_CENT
                or own * tagged > 0 and (OWN_EPS_PART if own > 0 else 1 / 3) <= own / tagged <= 3)
            return {"rev": rev, "eps": sum(p[0] for p in parts), "fb": trailing, "basis": min(p[1] for p in parts),
                    "parts": parts, "quotient": {**quotient, "shares": shares, "basic": _f(quarter.get("basic_shares"))}
                    if proven else None}
        if eps is not None:
            return quotient
    eps, note = _f(newest.get("eps_diluted")), ""
    if eps is None:
        eps = _eps(newest.get("net_income"), newest.get("diluted_shares"))
        note = BEFORE_PREFERRED if eps is not None else ""
    if whole is not None and eps is not None:
        fb += f"; EPS is for FY{newest.get('fiscal_year')}"
    return {"rev": rev, "eps": eps, "fb": fb + note, "basis": _filed_day(newest)}


def _day(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()                # a Timestamp is a datetime, and a datetime will not compare with a date
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def dividends_per_share(actions: list[dict], today: date, *, splits_until: date | None = None) -> float | None:
    """The cash paid per share over the last ``DIVIDEND_DAYS``, on today's share basis; None when none was paid.

    ``actions`` are one security's ``corporate_action`` rows. A special dividend counts only when it recurs: another
    special was paid in the year before the window (avo, #2558). A one-off special is left out, because a yield that
    counts it overstates what the name pays; Compustat also flags recurring supplementals special (MAIN). A special
    with a regular twin of the same amount within ``TWIN_DAYS`` is that regular row written twice and counts once.
    A split after a dividend's ex-date and not after today divides that dividend by the split's ratio (new shares
    over old), so a 2-for-1 halves what each of today's shares received; a split after ``splits_until`` (today, or
    the session of the close the yield divides by) is not applied yet, and one recorded twice counts once. A dividend
    in another currency is left out, because the price it is compared with is in dollars.
    """
    start = today - timedelta(days=DIVIDEND_DAYS)
    until = splits_until or today
    splits, seen = [], set()
    for a in actions:
        if a.get("action") not in SHARE_ACTIONS or a.get("applied") is False:
            continue                       # an unapplied row is a second source's copy of a step the factors hold
        split_day, ratio = _day(a.get("ex_date")), _f(a.get("ratio"))
        if (split_day, ratio) in seen:
            continue
        seen.add((split_day, ratio))
        splits.append((split_day, ratio))
    regular = [(_day(a.get("ex_date")), _f(a.get("amount")), (a.get("currency") or "USD").upper()) for a in actions
               if a.get("action") == CASH_DIVIDEND and not a.get("special")]

    def twin(a: dict) -> bool:
        day, amount, cur = _day(a.get("ex_date")), _f(a.get("amount")), (a.get("currency") or "USD").upper()
        return any(d is not None and day is not None and amt is not None and amount is not None and c == cur
                   and abs((d - day).days) <= TWIN_DAYS and abs(amt - amount) < 1e-9 for d, amt, c in regular)

    prior_start = today - timedelta(days=SPECIAL_LOOKBACK_DAYS)
    recurring = any(a.get("action") == CASH_DIVIDEND and a.get("special") and a.get("applied") is not False
                    and (a.get("currency") or "USD").upper() == "USD"
                    and (d := _day(a.get("ex_date"))) is not None and prior_start < d <= start
                    for a in actions)
    total, paid = 0.0, False
    for a in actions:
        if a.get("action") != CASH_DIVIDEND or (a.get("special") and (not recurring or twin(a))):
            continue
        if (a.get("currency") or "USD").upper() != "USD":
            continue
        day, amount = _day(a.get("ex_date")), _f(a.get("amount"))
        if day is None or amount is None or not start < day <= today:
            continue
        for split_day, ratio in splits:
            if split_day is not None and ratio and ratio > 0 and day < split_day <= until:
                amount /= ratio
        total += amount
        paid = True
    return total if paid else None


def eps_on_today(eps: float | None, basis: str | None, actions: list[dict], today: date) -> float | None:
    """Put ``eps`` on today's share basis: divide it by every split or stock dividend after ``basis`` and by today.
    ``today`` is the newest close's session on the board; a report filed after it already shows a split of the days
    between, so there the ratio is taken out again.

    ``basis`` is the ISO day the EPS share count was filed (``statements``'s ``basis``). With no basis the EPS comes
    back unchanged; each distinct split counts once.
    """
    if eps is None:
        return None
    basis_day = _day(basis)
    if basis_day is None:
        return eps
    out = float(eps)
    seen = set()
    for a in actions:
        if a.get("action") not in SHARE_ACTIONS or a.get("applied") is False:
            continue                       # an unapplied row is a second source's copy of a step the factors hold
        day, ratio = _day(a.get("ex_date")), _f(a.get("ratio"))
        if (day, ratio) in seen:
            continue
        seen.add((day, ratio))
        if day is not None and ratio is not None and ratio > 0 and basis_day < day <= today:
            out /= ratio
        elif day is not None and ratio is not None and ratio > 0 and today < day <= basis_day:
            out *= ratio
    return out


def found_eps_on_today(found: dict, actions: list[dict], today: date) -> float | None:
    """The EPS ``statements`` found, on today's share basis: each filed figure of a rolled one by the splits after its
    own filing, so quarters from before and after a split are summed on one basis."""
    if found.get("eps") is None:
        return None
    parts = found.get("parts") or [(found["eps"], found.get("basis"))]
    return sum(eps_on_today(p[0], p[1], actions, today) for p in parts)


def after_share_issue(found: dict, actions: list[dict], today: date) -> dict:
    """``found``, or its ``quotient`` where the filed EPS figures stand on share counts too far apart to be summed, or
    sum to a profit on a trailing net loss.

    Last year's quarters of a company that listed since stand on a few shares, so each weighs many times too much: Caris
    read 8.29 where its net income over its shares is 0.33 (#3249). The diluted and the basic
    count must both have moved, compared on today's basis, so a split is no issue of shares.

    A smaller move can still turn the sign: a profit quarter's diluted count holds convertibles that a loss leaves out,
    so PENN read 0.10 on a trailing net loss (#3369). The other way round stands: a profit less preferred dividends can
    be a loss per share."""
    quotient = found.get("quotient")
    if found.get("eps") is None or not quotient:
        return found

    summed, whole = found_eps_on_today(found, actions, today), found_eps_on_today(quotient, actions, today)
    if summed > 0 > whole:
        return quotient

    def moved(newest: float | None, at: int) -> float | None:
        """How many times the count at ``at`` of the parts changed at most, up or down. None when it
        cannot be told: a count one of them did not file may have moved (PURR), but is not known to have stood still."""
        def count(shares: float, day: str | None) -> float:
            return shares / eps_on_today(1.0, day, actions, today)
        ratios = [count(p[at], p[1]) / count(newest, quotient["basis"]) for p in found["parts"] if p[at] and newest]
        most = max((max(r, 1 / r) for r in ratios), default=0.0)
        return most if most >= OTHER_MOVED or len(ratios) == len(found["parts"]) else None
    moves = [m for m in (moved(quotient["shares"], 2), moved(quotient["basic"], 3)) if m is not None]
    if not moves or max(moves) < SHARES_MOVED or min(moves) < OTHER_MOVED:
        return found
    near = abs(summed - whole) <= SUM_WITHIN * abs(whole) + len(found["parts"]) * HALF_CENT
    return found if near else quotient


def row(found: dict, price: float | None, dividend: float | None, beta: float | None) -> dict:
    """One symbol's Financials values: what ``statements`` found, and what the price makes of it."""
    eps = found.get("eps")
    return {"rev": found.get("rev"), "eps": eps, "fb": found.get("fb"),
            "pe": price / eps if price is not None and eps is not None and eps > 0 else None,
            "beta": beta, "div": dividend,
            "yld": dividend / price * 100.0 if dividend is not None and price not in (None, 0.0) and price > 0
            else None}
