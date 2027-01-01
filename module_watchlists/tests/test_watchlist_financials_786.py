"""The Watch lists board's Financials tab (#786 step 4c): revenue, EPS, P/E, beta, dividend and yield.

The arithmetic is ``module_watchlists/financials.py``, pure functions over rows handed in, so most tests here hand it
rows directly. The last ones drive ``board.columns`` with every ``rcdata.read`` call and the fundamentals layer
stubbed, to pin which number lands under which symbol and that a symbol without a source gets no row.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.module_watchlists import board, financials, store

pytestmark = pytest.mark.rawstore_schema_from_scratch

TODAY = date(2026, 11, 12)


def _year(fy: int, revenue: float, net_income: float, shares: float, eps: float | None = None,
          start: str = "2024-10-01", end: str = "2025-09-30") -> dict:
    """An annual record in ``core.fundamentals_layer``'s shape."""
    rec = {"fiscal_year": str(fy), "revenue": revenue, "net_income": net_income, "diluted_shares": shares,
           "period_starts": {"revenue": start, "net_income": start, "diluted_shares": start},
           "period_ends": {"revenue": end, "net_income": end, "diluted_shares": end}}
    if eps is not None:
        rec["eps_diluted"] = eps
    return rec


def _quarter(end: str, start: str, months: int, revenue: float, net_income: float, shares: float) -> dict:
    """A quarterly record carrying its fiscal year to date, as ``_add_ytd`` writes it."""
    return {"period": end, "revenue": revenue, "net_income": net_income, "diluted_shares": shares,
            "ytd": {"revenue": {"start": start, "months": months, "val": revenue},
                    "net_income": {"start": start, "months": months, "val": net_income}}}


# ── revenue and EPS ──────────────────────────────────────────────────────────

def test_a_10q_after_the_year_gives_the_trailing_twelve_months():
    """FY25 (Oct-Sep) revenue 400, net income 40. Q1 FY26 (to 31 Dec 2025) 120 / 15; the same quarter a year
    earlier 100 / 10. Trailing: 400 + 120 - 100 = 420 revenue, 40 + 15 - 10 = 45 net income, over 10 shares."""
    annual = [_year(2025, 400.0, 40.0, 10.0, eps=4.0)]
    quarterly = [_quarter("2024-12-31", "2024-10-01", 3, 100.0, 10.0, 10.0),
                 _quarter("2025-12-31", "2025-10-01", 3, 120.0, 15.0, 10.0)]
    got = financials.statements(annual, quarterly)
    assert got["rev"] == pytest.approx(420.0)
    assert got["eps"] == pytest.approx(4.5), "trailing net income over the newest quarter's diluted shares"
    assert got["fb"] == "TTM to 2025-12-31; EPS is before preferred dividends", "no filed quarter to roll"


def test_the_eps_basis_is_the_filing_day_of_the_share_count_it_divides_by():
    """The layer keeps ``filed`` per field and none for EPS itself (``core/fundamentals_layer``): the trailing
    year's basis is the newest quarter's share-count filing, the year's its 10-K's share count."""
    annual = [{**_year(2025, 400.0, 40.0, 10.0, eps=4.0),
               "filed": {"revenue": "2025-11-14", "net_income": "2025-11-14", "diluted_shares": "2025-11-14"}}]
    quarterly = [_quarter("2024-12-31", "2024-10-01", 3, 100.0, 10.0, 10.0),
                 {**_quarter("2025-12-31", "2025-10-01", 3, 120.0, 15.0, 10.0),
                  "filed": {"net_income": "2026-01-30", "diluted_shares": "2026-01-30"}}]
    assert financials.statements(annual, quarterly)["basis"] == "2026-01-30"
    assert financials.statements(annual, [])["basis"] == "2025-11-14", "the filer's EPS rides its 10-K's day"


def test_with_no_quarter_after_the_year_the_year_itself_stands_with_the_filers_own_eps():
    annual = [_year(2024, 300.0, 20.0, 10.0, eps=1.9, start="2023-10-01", end="2024-09-30"),
              _year(2025, 400.0, 40.0, 10.0, eps=3.9)]
    got = financials.statements(annual, [])
    assert got == {"rev": 400.0, "eps": 3.9, "fb": "FY2025", "basis": None}, \
        "the newest year, and the EPS the filer tagged"


def test_a_year_without_a_tagged_eps_divides_net_income_by_the_diluted_shares():
    got = financials.statements([_year(2025, 400.0, -30.0, 10.0)], [])
    assert got["eps"] == pytest.approx(-3.0) and got["fb"] == "FY2025; EPS is before preferred dividends"


def _filed(rec: dict, eps: float, day: str) -> dict:
    return {**rec, "eps_diluted": eps, "filed": {"diluted_shares": day, "net_income": day}}


def _filer(preferred: float = 0.0, split: float = 1.0) -> tuple[list[dict], list[dict]]:
    """FY25 (Oct-Sep) net income 40 over 10 shares, and two quarters of FY26 with the two they replace. ``preferred``
    is paid each quarter; ``split`` is a split between the two new quarters, which the last filing shows."""
    def quarter(end, start, months, income, day, shares=10.0):
        rec = _quarter(end, start, months, 100.0 * months / 3, income, shares)
        return _filed(rec, (income - preferred) / shares, day)

    quarters = [quarter("2024-12-31", "2024-10-01", 3, 10.0, "2025-01-30"),
                quarter("2025-03-31", "2024-10-01", 6, 10.0, "2025-04-30"),
                quarter("2025-12-31", "2025-10-01", 3, 15.0, "2026-01-30"),
                quarter("2026-03-31", "2025-10-01", 6, 12.0, "2026-04-30", 10.0 * split)]
    for q, to_date in zip(quarters, (10.0, 20.0, 15.0, 27.0)):
        q["ytd"]["net_income"]["val"] = to_date
    return [_filed(_year(2025, 400.0, 40.0, 10.0), (40.0 - 4 * preferred) / 10.0, "2025-11-14")], quarters


def test_the_trailing_eps_of_a_company_with_preferred_dividends_is_after_them():
    """#3056, ALB's case: 40 + 27 - 20 = 47 over 10 shares is 4.70, but 1 a quarter goes to the preferred holders:
    3.60 + (1.40 + 1.10) - (0.90 + 0.90) = 4.30."""
    found = financials.statements(*_filer(preferred=1.0))
    assert found["eps"] == pytest.approx(4.30) and found["fb"] == "TTM to 2026-03-31"
    assert found["basis"] == "2025-01-30", "the oldest filing, so the splits after it are read"


def test_without_preferred_dividends_the_trailing_eps_does_not_change():
    assert financials.statements(*_filer())["eps"] == pytest.approx(4.70)


def test_quarters_from_before_and_after_a_split_are_summed_on_one_share_basis():
    """A 2-for-1 on 15 April 2026: only the last quarter is filed on the new shares. 4.70 old is 2.35 new."""
    found = financials.statements(*_filer(split=2.0))
    split = [{"action": "split", "ex_date": date(2026, 4, 15), "ratio": 2.0}]
    assert financials.found_eps_on_today(found, split, TODAY) == pytest.approx(2.35)


def test_a_missing_filed_quarter_falls_back_to_net_income_and_says_so():
    annual, quarters = _filer(preferred=1.0)
    for lost in ({"eps_diluted": None}, {"filed": {}}, {"preliminary": ["eps_diluted"]}):
        for i in range(4):
            found = financials.statements(annual, [{**q, **lost} if n == i else q for n, q in enumerate(quarters)])
            assert found["eps"] == pytest.approx(4.70), (lost, i)
            assert found["fb"].endswith("; EPS is before preferred dividends"), (lost, i)


def _listed(before: float, now: float = 10.0) -> tuple[list[dict], list[dict]]:
    """``_filer`` whose quarters of last year stood on ``before`` shares, each EPS filed on its own count."""
    annual, quarters = _filer()
    for q, shares in zip(quarters, (before, before, now, now)):
        q.update(diluted_shares=shares, eps_diluted=q["net_income"] / shares)
    return annual, quarters


def test_after_a_listing_the_eps_is_net_income_over_todays_shares_and_says_so():
    """#3249, Caris: 4.00 a year, 1.50 + 1.20 new, and 10 + 10 of income on one share gave 6.70 - 20 = -13.30. Net income
    is 40 + 27 - 20 = 47 over 10 shares."""
    found = financials.statements(*_listed(before=1.0))
    assert financials.found_eps_on_today(found, [], TODAY) == pytest.approx(-13.3)
    got = financials.after_share_issue(found, [], TODAY)
    assert financials.found_eps_on_today(got, [], TODAY) == pytest.approx(4.70)
    assert got["fb"] == "TTM to 2026-03-31; EPS is before preferred dividends"
    assert got["rev"] == found["rev"]


def test_a_steady_share_count_a_split_or_a_mistyped_count_keeps_the_filed_eps():
    def kept(found, actions=()):
        return financials.after_share_issue(found, list(actions), TODAY) is found
    assert kept(financials.statements(*_filer(preferred=4.0))), "a preferred dividend is no share issue"
    # Twice the shares only because of a 2-for-1 split between the two new quarters.
    split = [{"action": "split", "ex_date": date(2026, 4, 15), "ratio": 2.0}]
    assert kept(financials.statements(*_filer(preferred=4.0, split=2.0)), split)
    annual, quarters = _filer()
    quarters[0]["diluted_shares"] = 0.01
    assert kept(financials.statements(annual, quarters)), "an old count in thousands: the sum and the quotient agree"
    annual, quarters = _listed(before=1.0)
    quarters[-1]["diluted_shares"] = 0.01
    assert financials.statements(annual, quarters)["quotient"] is None, "the newest count does not give its own EPS back"
    adr = {**financials.statements(*_listed(before=1.0)), "eps": None}
    assert kept(adr), "an ADR shows no EPS"


def _counted(diluted: float, basic: float | None) -> tuple[list[dict], list[dict]]:
    """``_filer`` whose year and quarters of last year stood on these counts, and the two new ones on 10 and 10."""
    annual, quarters = _filer()
    for rec, dil, bas in zip(annual + quarters, [diluted] * 3 + [10.0] * 2, [basic] * 3 + [10.0] * 2):
        rec.update(diluted_shares=dil, basic_shares=bas, eps_diluted=rec["net_income"] / dil)
    return annual, quarters


@pytest.mark.parametrize("diluted, basic, issued", [
    (5.0, 5.0, True),       # twice the shares
    (5.5, 5.5, False),      # less than twice
    (5.0, None, True),      # last year's basic count not filed: the diluted one alone
    (5.5, None, False),
    (5.5, 2.0, True),       # like Hinge Health: not quite twice diluted, far more basic
    (7.0, 2.0, False),      # Ethos: the diluted count held the preferred shares all along
    (30.0, 15.0, True),     # a third left
    (30.0, 10.0, False),    # Sky Harbour: only the warrants left the diluted count
    (20.0, 20.0, False),    # halved, but the sum is near net income over the newest count
])
def test_a_share_issue_moves_both_counts(diluted, basic, issued):
    """#3369. Net income is 47 over 10 shares; the filed sums lie between 3.37 and 6.70."""
    found = financials.statements(*_counted(diluted, basic))
    got = financials.after_share_issue(found, [], TODAY)
    assert (got is not found) is issued
    if issued:
        assert financials.found_eps_on_today(got, [], TODAY) == pytest.approx(4.70)


def test_a_share_issue_is_seen_when_one_old_count_is_not_filed():
    """#3369, Hyperliquid Strategies: the counts that are filed moved, which a missing one does not undo."""
    annual, quarters = _counted(1.0, 1.0)
    del quarters[0]["diluted_shares"], quarters[0]["basic_shares"]
    found = financials.statements(annual, quarters)
    assert financials.after_share_issue(found, [], TODAY) is found["quotient"] is not None


def test_a_count_that_holds_units_whose_income_is_not_in_net_income_proves_nothing():
    """#3369, Flowco: 20.1 million over 91.4 million diluted shares is 0.22, and it filed 0.40. A loss may lie further
    from its filed EPS, because preferred dividends make that one larger."""
    def proven(income, eps):
        annual, quarters = _listed(before=1.0)
        quarters[-1].update(net_income=income, eps_diluted=eps)
        return financials.statements(annual, quarters)["quotient"] is not None
    assert not proven(12.0, 2.0), "1.20 of 2.00"
    assert proven(12.0, 1.7), "1.20 of 1.70"
    assert proven(-12.0, -2.0)


def test_a_report_filed_after_the_newest_close_and_a_split_is_put_back_on_the_closes_shares():
    """The close is of 28 April, the 2-for-1 of the 29th, the last report of the 30th: 4.70 stands beside that close,
    and 2.35 once the split is in it."""
    found = financials.statements(*_filer(split=2.0))
    split = [{"action": "split", "ex_date": date(2026, 4, 29), "ratio": 2.0}]
    assert financials.found_eps_on_today(found, split, date(2026, 4, 28)) == pytest.approx(4.70)
    assert financials.found_eps_on_today(found, split, date(2026, 4, 29)) == pytest.approx(2.35)


def _loss_year(basic_only: bool = False) -> tuple[list[dict], list[dict]]:
    """A trailing net loss of 3 whose filed EPS add up to a profit: last year's profit quarter was filed on 16 diluted
    shares, everything else on 10."""
    annual, quarters = _filer()
    for rec, income, shares in zip(annual + quarters, (-20.0, 16.0, -30.0, 2.0, 1.0), (10.0, 16.0, 10.0, 10.0, 10.0)):
        rec.update(net_income=income, diluted_shares=shares, eps_diluted=income / shares)
        if basic_only:
            rec["basic_shares"] = rec.pop("diluted_shares")
    for q, to_date in zip(quarters, (16.0, -14.0, 2.0, 3.0)):
        q["ytd"]["net_income"]["val"] = to_date
    return annual, quarters


@pytest.mark.parametrize("basic_only", [False, True], ids=["PENN", "XLO: tags no diluted count"])
def test_a_trailing_net_loss_is_never_a_profit_per_share(basic_only):
    """#3369: -2.00 + 0.20 + 0.10 - 1.00 + 3.00 = 0.30, but net income is -20 + 3 + 14 = -3 over 10 shares."""
    found = financials.statements(*_loss_year(basic_only))
    assert financials.found_eps_on_today(found, [], TODAY) == pytest.approx(0.30)
    got = financials.after_share_issue(found, [], TODAY)
    assert financials.found_eps_on_today(got, [], TODAY) == pytest.approx(-0.30)
    assert got["fb"] == "TTM to 2026-03-31; EPS is before preferred dividends"


def test_a_profit_that_preferred_dividends_eat_stays_a_loss_per_share():
    """The other way round is right as filed: 47 of net income, but the year's 40 went to the preferred holders with 10
    more (#3369): -1.00 + 2.70 - 2.00 = -0.30."""
    annual, quarters = _filer()
    annual[0]["eps_diluted"] = -1.0
    found = financials.statements(annual, quarters)
    assert financials.found_eps_on_today(found, [], TODAY) == pytest.approx(-0.30)
    assert found["quotient"]["eps"] == pytest.approx(4.70)
    assert financials.after_share_issue(found, [], TODAY) is found


def test_the_trailing_revenue_stands_without_a_trailing_eps_and_the_years_eps_beside_it():
    """#2981: a quarter without a net income (Parker-Hannifin's, December 2026) or without a share count. The
    revenue is 400 + 120 - 100 = 420 all the same; the EPS is the fiscal year's, and the row says both."""
    before = _quarter("2024-12-31", "2024-10-01", 3, 100.0, 10.0, 10.0)
    newest = _quarter("2025-12-31", "2025-10-01", 3, 120.0, 15.0, 10.0)
    no_income = {**newest, "net_income": None, "ytd": {"revenue": newest["ytd"]["revenue"]}}
    for lost in (no_income, {**newest, "diluted_shares": None}):
        got = financials.statements([_filed(_year(2025, 400.0, 40.0, 10.0), 3.9, "2025-11-14")], [before, lost])
        assert got == {"rev": pytest.approx(420.0), "eps": 3.9, "fb": "TTM to 2025-12-31; EPS is for FY2025",
                       "basis": "2025-11-14"}
    untagged = financials.statements([_year(2025, 400.0, 40.0, 10.0)], [before, no_income])
    assert untagged["eps"] == pytest.approx(4.0)
    assert untagged["fb"] == "TTM to 2025-12-31; EPS is for FY2025; EPS is before preferred dividends"
    neither = financials.statements([_year(2025, 400.0, None, None)], [before, no_income])
    assert (neither["rev"], neither["eps"], neither["fb"]) == (pytest.approx(420.0), None, "TTM to 2025-12-31")


def test_the_revenue_alone_makes_no_trailing_year_on_a_year_its_quarters_contradict():
    """Starz: its fiscal year was filed again without the business it split off, its first quarters were not. 400 + 120
    - 100 would mix the two, so the fiscal year stands."""
    def quarter(start, end, revenue, to_date=None):
        rec = {"period": end, "revenue": revenue, "period_starts": {"revenue": start}}
        return {**rec, "ytd": {"revenue": {"start": start, "months": 3, "val": revenue}}} if to_date else rec
    quarters = [quarter("2024-10-01", "2024-12-31", 100.0, True), quarter("2025-01-01", "2025-03-31", 60.0),
                quarter("2025-04-01", "2025-06-30", 60.0), quarter("2025-07-01", "2025-09-30", 60.0),
                quarter("2025-10-01", "2025-12-31", 120.0, True)]
    annual = [_year(2025, 400.0, 40.0, 10.0, eps=4.0)]
    got = financials.statements(annual, quarters)
    assert (got["rev"], got["fb"]) == (400.0, "FY2025")
    for q in quarters[1:4]:
        q["revenue"] = 100.0
    assert financials.statements(annual, quarters)["rev"] == pytest.approx(420.0)


def test_a_year_its_quarters_contradict_keeps_its_own_revenue_beside_the_trailing_eps():
    """#3212, Banc of California: a year of 38.8 m against quarters of 450 m gave a trailing revenue of -224 m."""
    annual, quarters = _filer(preferred=1.0)
    quarters += [{"period": end, "revenue": 100.0, "period_starts": {"revenue": start}}
                 for start, end in (("2025-04-01", "2025-06-30"), ("2025-07-01", "2025-09-30"))]
    quarters[3]["ytd"]["revenue"]["val"] = 260.0           # 200 a year before, so a mixed sum is not the year's figure
    whole = financials.statements(annual, quarters)
    assert (whole["rev"], whole["fb"]) == (pytest.approx(460.0), "TTM to 2026-03-31")
    annual = [{**annual[-1], "revenue": annual[-1]["revenue"] / 10}]
    got = financials.statements(annual, quarters)
    assert got["rev"] == annual[-1]["revenue"] and got["eps"] == whole["eps"] == pytest.approx(4.30)
    assert got["fb"] == f"FY{annual[-1]['fiscal_year']}; EPS is TTM to 2026-03-31"


def test_a_small_gap_in_a_year_the_company_has_outgrown_keeps_the_trailing_revenue():
    """XTI Aerospace: 22.5 m a year, 117.5 m trailing. The quarters add up to 400, the year says 380: 5 % of the year,
    1 % of a trailing 1,980."""
    annual, quarters = _filer()
    quarters += [{"period": end, "revenue": 100.0, "period_starts": {"revenue": start}} for start, end in
                 (("2025-04-01", "2025-06-30"), ("2025-07-01", "2025-09-30"))]
    for q, start in zip(quarters[:2], ("2024-10-01", "2025-01-01")):
        q.update(revenue=100.0, period_starts={"revenue": start})
    annual = [{**annual[-1], "revenue": 380.0}]
    quarters[3]["ytd"]["revenue"]["val"] = 210.0
    assert financials.statements(annual, quarters)["rev"] == 380.0, "20 of a trailing 390 is a contradiction"
    quarters[3]["ytd"]["revenue"]["val"] = 1800.0
    got = financials.statements(annual, quarters)
    assert (got["rev"], got["fb"]) == (pytest.approx(1980.0), "TTM to 2026-03-31")


def test_the_filed_eps_is_rolled_forward_where_only_the_net_income_is_missing():
    annual, quarters = _filer(preferred=1.0)
    quarters[-1] = {**quarters[-1], "net_income": None, "ytd": {"revenue": quarters[-1]["ytd"]["revenue"]}}
    found = financials.statements(annual, quarters)
    assert found["eps"] == pytest.approx(4.30) and found["fb"] == "TTM to 2026-03-31"


def test_a_filer_with_no_diluted_count_is_divided_by_its_basic_one():
    """Exxon Mobil tags its EPS and its basic count, and no diluted count since 2013: on the trailing year the
    Watchlists showed neither EPS nor P/E for it (27 Dec 2026)."""
    annual = [_year(2025, 400.0, 40.0, None, eps=4.0)]
    before = _quarter("2024-12-31", "2024-10-01", 3, 100.0, 10.0, None)
    newest = {**_quarter("2025-12-31", "2025-10-01", 3, 120.0, 15.0, None), "basic_shares": 10.0, "eps_diluted": 1.49,
              "filed": {"net_income": "2026-01-29", "basic_shares": "2026-01-30"}}
    got = financials.statements(annual, [before, newest])
    assert got["eps"] == pytest.approx(4.5) and got["fb"].startswith("TTM to 2025-12-31") and got["basis"] == "2026-01-30"

    def eps(**changed):
        return financials.statements(annual, [before, {**newest, **changed}])["eps"]
    assert eps(diluted_shares=12.0) == pytest.approx(45 / 12), "the diluted count comes first"
    # A count that proves nothing gives no trailing EPS: the fiscal year's 4.0 stands beside the revenue (#2981).
    assert eps(basic_shares=0.01) == 4.0, "a count of another class or unit does not give the filer's EPS back"
    assert eps(eps_diluted=1.40) == 4.0, "nor does a basic count far above the diluted one"
    assert eps(eps_diluted=0.04, net_income=0.4) == 4.0, "and an EPS under five cents proves nothing"
    unproven = financials.statements(annual, [before, {**newest, "eps_diluted": None}])
    assert (unproven["rev"], unproven["eps"]) == (pytest.approx(420.0), 4.0), "with no EPS to prove it"
    assert unproven["fb"] == "TTM to 2025-12-31; EPS is for FY2025"


def test_a_company_the_layer_does_not_hold_has_no_numbers():
    assert financials.statements([], []) == {"rev": None, "eps": None, "fb": None, "basis": None}


# ── dividend, P/E and yield ──────────────────────────────────────────────────

def _div(day: date, amount: float, **extra) -> dict:
    return {"security_id": "S1", "ex_date": day, "action": "cash_dividend", "amount": amount, "currency": "USD",
            **extra}


def test_the_dividend_is_a_years_cash_with_specials_and_older_ones_left_out():
    actions = [_div(TODAY - timedelta(days=30), 0.25), _div(TODAY - timedelta(days=120), 0.25),
               _div(TODAY - timedelta(days=200), 0.25), _div(TODAY - timedelta(days=300), 0.25),
               _div(TODAY - timedelta(days=60), 5.00, special=True),
               _div(TODAY - timedelta(days=400), 0.25)]
    assert financials.dividends_per_share(actions, TODAY) == pytest.approx(1.00)


def test_a_special_counts_only_when_it_recurs():
    """#2558: Compustat flags MAIN's quarterly supplemental special; it recurs, so the yield keeps it. A special with
    no USD special in the year before the window is a one-off (TASK's 3.65) and stays out; one only in that earlier
    year adds nothing itself, and one older than two years or in another currency does not make a new one recur."""
    actions = [_div(TODAY - timedelta(days=d), 0.25) for d in (30, 120, 200, 300)]
    actions += [_div(TODAY - timedelta(days=d), 0.30, special=True) for d in (35, 125, 205, 305, 395, 485)]
    assert financials.dividends_per_share(actions, TODAY) == pytest.approx(1.00 + 1.20)
    one_off = [_div(TODAY - timedelta(days=60), 3.65, special=True)]
    assert financials.dividends_per_share(one_off, TODAY) is None
    stale = one_off + [_div(TODAY - timedelta(days=800), 3.65, special=True)]
    assert financials.dividends_per_share(stale, TODAY) is None
    foreign = one_off + [_div(TODAY - timedelta(days=400), 1.0, special=True, currency="CAD")]
    assert financials.dividends_per_share(foreign, TODAY) is None
    held_back = one_off + [_div(TODAY - timedelta(days=400), 3.65, special=True, applied=False)]
    assert financials.dividends_per_share(held_back, TODAY) is None
    twins = [_div(TODAY - timedelta(days=d), 0.1321, **f) for d in (40, 420) for f in ({}, {"special": True})]
    assert financials.dividends_per_share(twins, TODAY) == pytest.approx(0.1321)
    only_before = [_div(TODAY - timedelta(days=30), 0.25), _div(TODAY - timedelta(days=400), 2.0, special=True)]
    assert financials.dividends_per_share(only_before, TODAY) == pytest.approx(0.25)


def test_a_split_after_a_dividend_puts_that_dividend_on_todays_shares():
    """A 2-for-1 (ratio 2: new shares over old) 100 days ago halves the two dividends paid before it."""
    actions = [_div(TODAY - timedelta(days=300), 0.50), _div(TODAY - timedelta(days=200), 0.50),
               {"security_id": "S1", "ex_date": TODAY - timedelta(days=100), "action": "split", "ratio": 2.0},
               _div(TODAY - timedelta(days=30), 0.25)]
    assert financials.dividends_per_share(actions, TODAY) == pytest.approx(0.25 + 0.25 + 0.25)


def test_no_dividend_is_none_and_not_zero():
    assert financials.dividends_per_share([], TODAY) is None
    assert financials.dividends_per_share([_div(TODAY - timedelta(days=10), 0.3, currency="CAD")], TODAY) is None


def test_a_split_after_today_does_not_adjust_a_dividend_yet():
    actions = [_div(TODAY - timedelta(days=30), 0.50),
               {"security_id": "S1", "ex_date": TODAY + timedelta(days=10), "action": "split", "ratio": 2.0}]
    assert financials.dividends_per_share(actions, TODAY) == pytest.approx(0.50)


def test_a_split_recorded_twice_divides_the_dividend_once():
    actions = [_div(TODAY - timedelta(days=30), 0.50),
               {"security_id": "S1", "ex_date": TODAY - timedelta(days=10), "action": "split", "ratio": 2.0},
               {"security_id": "S1", "ex_date": TODAY - timedelta(days=10), "action": "split", "ratio": 2.0}]
    assert financials.dividends_per_share(actions, TODAY) == pytest.approx(0.25)


def test_eps_on_today_divides_by_splits_after_the_basis_day_only():
    basis = TODAY - timedelta(days=100)
    actions = [
        {"security_id": "S1", "ex_date": basis - timedelta(days=10), "action": "split", "ratio": 2.0},
        {"security_id": "S1", "ex_date": basis, "action": "split", "ratio": 4.0},
        {"security_id": "S1", "ex_date": basis + timedelta(days=20), "action": "split", "ratio": 2.0},
        {"security_id": "S1", "ex_date": TODAY + timedelta(days=5), "action": "split", "ratio": 3.0},
    ]
    assert financials.eps_on_today(10.0, basis.isoformat(), actions, TODAY) == pytest.approx(5.0)
    # Compustat's step and Alpaca's copy of it two days later: only the applied row counts (corporate_action.applied).
    copy = {"security_id": "S1", "ex_date": basis + timedelta(days=22), "action": "split", "ratio": 2.0,
            "applied": False}
    assert financials.eps_on_today(10.0, basis.isoformat(), actions + [copy], TODAY) == pytest.approx(5.0)
    after_dividend = {**copy, "ex_date": TODAY - timedelta(days=10)}
    assert financials.dividends_per_share([_div(TODAY - timedelta(days=30), 0.50), after_dividend],
                                          TODAY) == pytest.approx(0.50)
    assert financials.eps_on_today(10.0, None, actions, TODAY) == 10.0
    assert financials.eps_on_today(None, basis.isoformat(), actions, TODAY) is None


def test_pe_is_the_close_over_eps_and_a_loss_has_none():
    profit = financials.row({"rev": 1e9, "eps": 4.0, "fb": "FY2025"}, 100.0, 2.0, 1.1)
    assert profit["pe"] == pytest.approx(25.0)
    assert profit["yld"] == pytest.approx(2.0)
    loss = financials.row({"rev": 1e9, "eps": -1.3, "fb": "FY2025"}, 100.0, None, None)
    assert loss["pe"] is None, "TradingView shows a loss's P/E as a dash"
    assert loss["yld"] is None and loss["eps"] == -1.3


# ── the board's tab ──────────────────────────────────────────────────────────

@pytest.fixture
def stubbed(monkeypatch):
    import pandas as pd
    monkeypatch.setattr(board.read, "ticker_bars", lambda *a, **k: pd.DataFrame(
        columns=["ticker", "session_date", "close", "high", "low", "volume"]))
    monkeypatch.setattr(board.read, "latest_market", lambda *a, **k: {"NVDA": {"price": 180.0}})
    monkeypatch.setattr(board.read, "security_ids", lambda *a, **k: {"NVDA": "S-NVDA"})
    monkeypatch.setattr(board.read, "actions", lambda *a, **k: [
        {"security_id": "S-NVDA", "ex_date": date.today() - timedelta(days=20), "action": "cash_dividend",
         "amount": 0.04, "currency": "USD"}])
    monkeypatch.setattr(board.fundamentals_layer, "records_many", lambda tickers: {
        "NVDA": ([_year(2025, 130e9, 72e9, 24.5e9, eps=2.94)], [], {})})


def test_the_financials_tab_answers_one_row_per_us_listing(stubbed):
    list_id = store.create_list("Growth")
    for symbol in ("NASDAQ:NVDA", "TVC:VIX", "BIST:THYAO"):
        store.add_symbol(list_id, symbol)
    answer = board.columns(list_id, "financials")
    assert answer["tab"] == "financials"
    assert set(answer["values"]) == {"NASDAQ:NVDA"}, "a market series and a symbol with no source get no row"
    row = answer["values"]["NASDAQ:NVDA"]
    assert row["rev"] == 130e9 and row["eps"] == 2.94 and row["fb"] == "FY2025"
    assert row["pe"] == pytest.approx(180.0 / 2.94)
    assert row["div"] == pytest.approx(0.04)
    assert row["yld"] == pytest.approx(0.04 / 180.0 * 100)
    assert row["beta"] is None, "no bars, no beta"


def test_a_year_with_a_balance_sheet_alone_is_passed_over():
    """AnaptysBio (#3398): its year of 2025, then a balance sheet of 30 June 2026 from a report on six months. Revenue
    and EPS were empty under "FY2026"."""
    year = _year(2025, 234.603, -13.232, 30.0, eps=-0.44, start="2025-01-01", end="2025-12-31")
    sheet = {"fiscal_year": "2026", "total_assets": 316.984, "period_ends": {"total_assets": "2026-06-30"}}
    got = financials.statements([year, sheet], [], TODAY)
    assert (got["rev"], got["eps"], got["fb"]) == (234.603, -0.44, "FY2025")


def test_the_year_before_a_balance_sheet_is_not_shown_once_it_is_old():
    """Wolfspeed (#3398): its year to June 2026 has no twelve months of flows (it left bankruptcy in September 2025),
    and its year to June 2025 is over 470 days back. A year that is itself the newest stays, however old."""
    year = _year(2025, 757.6, -1609.2, 141.0, eps=-11.39, start="2024-07-01", end="2025-06-29")
    sheet = {"fiscal_year": "2026", "total_assets": 3004.9, "period_ends": {"total_assets": "2026-06-28"}}
    assert financials.statements([year, sheet], [], TODAY) == {"rev": None, "eps": None, "fb": None, "basis": None}
    assert financials.statements([year], [], TODAY)["fb"] == "FY2025"


def test_the_tab_reads_a_listing_and_a_split_with_the_closes_session(stubbed, monkeypatch):
    """The tab itself, not only the rules: LSTD listed since (-13.30 as filed, #3249), and SPLT split 2-for-1 between the
    newest close and the report filed after it (2.35 without the session, #3369). Both make 4.70."""
    rows = {"LSTD": _listed(before=1.0), "SPLT": _filer(split=2.0)}
    monkeypatch.setattr(board.read, "identity", lambda tickers=None: [])
    monkeypatch.setattr(board.read, "security_ids", lambda *a, **k: {t: f"S-{t}" for t in rows})
    monkeypatch.setattr(board.read, "latest_market", lambda *a, **k: {
        t: {"price": 47.0, "price_session": date(2026, 4, 28)} for t in rows})
    monkeypatch.setattr(board.read, "actions", lambda *a, **k: [
        {"security_id": "S-SPLT", "action": "split", "ex_date": date(2026, 4, 29), "ratio": 2.0}])
    monkeypatch.setattr(board.fundamentals_layer, "records_many", lambda tickers: {
        t: (*rows[t], {}) for t in tickers})
    got = board._financials([board._parse(t, True) for t in rows], list(rows))
    assert {t: (round(r["eps"], 6), round(r["pe"], 6)) for t, r in got.items()} == {
        "LSTD": (4.7, 10.0), "SPLT": (4.7, 10.0)}


def test_an_adr_has_no_eps_and_no_pe_and_keeps_the_rest(stubbed, monkeypatch):
    """#3037: the stored EPS is per ordinary share and BABA's price is of an ADS of eight, so 150 / 1.36 read as a P/E
    of 110. No ratio is stored, so an ADR of one share (ASML) is as unknown as BABA; a common stock keeps both."""
    # ASML files no EPS here: the row has none either, so it does not say what an EPS is based on (#3056).
    held = {"BABA": ("adr", 150.0, 1.36), "ASML": ("adr", 1000.0, None), "KO": ("common", 70.0, 2.8)}
    monkeypatch.setattr(board.read, "identity", lambda tickers=None: [
        {"ticker": t, "security_type": kind} for t, (kind, _price, _eps) in held.items()])
    monkeypatch.setattr(board.read, "latest_market", lambda *a, **k: {
        t: {"price": price} for t, (_kind, price, _eps) in held.items()})
    monkeypatch.setattr(board.read, "security_ids", lambda *a, **k: {t: f"S-{t}" for t in held})
    monkeypatch.setattr(board.read, "actions", lambda *a, **k: [
        {"security_id": f"S-{t}", "ex_date": date.today() - timedelta(days=20), "action": "cash_dividend",
         "amount": 1.0, "currency": "USD"} for t in held])
    monkeypatch.setattr(board.fundamentals_layer, "records_many", lambda tickers: {
        t: ([_year(2025, 130e9, 13e9, 1e9, eps=e)], [], {}) for t, (_k, _p, e) in held.items()})
    list_id = store.create_list("Foreign")
    for symbol in ("NYSE:BABA", "NASDAQ:ASML", "NYSE:KO"):
        store.add_symbol(list_id, symbol)
    values = board.columns(list_id, "financials")["values"]
    for symbol, price in (("NYSE:BABA", 150.0), ("NASDAQ:ASML", 1000.0)):
        row = values[symbol]
        assert row["eps"] is None and row["pe"] is None, symbol
        assert row["rev"] == 130e9 and row["fb"] == "FY2025" and row["div"] == pytest.approx(1.0)
        assert row["yld"] == pytest.approx(100.0 / price), "the dividend is the ADS's own, like the price"
    assert values["NYSE:KO"]["eps"] == 2.8 and values["NYSE:KO"]["pe"] == pytest.approx(70.0 / 2.8)


def test_the_page_has_a_column_for_every_financials_value():
    keys = [k for k, *_ in board.COLUMNS["financials"]]
    assert keys == ["t", "rev", "eps", "pe", "beta", "div", "yld"]
    assert "financials" in board.DERIVED_TABS
