"""#3491: the size of a credit line that nobody drew is no debt. In thousands. No network."""
from __future__ import annotations

from .fund_fixture import thousands as _at, total_debt as _debt


def test_a_credit_line_that_was_never_drawn_is_no_debt():
    # Taylor Devices: a demand line of 10 m in every 10-K, and no interest paid.
    def debt(interest, last=10_000, years=(2023, 2024, 2025)):
        tags: dict[str, list[dict]] = {}
        for y in years:
            report = f"{y}-05-31", f"K{y}", f"{y}-08-15", "10-K", "FY"
            for tag, val in {"Assets": 71_618, "LiabilitiesCurrent": 9_574, "LineOfCredit": last if y == years[-1] else 10_000}.items():
                tags.setdefault(tag, []).append(_at(val, *report))
            if interest is not None:
                tags.setdefault("InterestPaid", []).append(_at(interest, *report, f"{y - 1}-06-01"))
        return _debt(tags, "annual", f"{years[-1]}-05-31")
    assert debt(0) is None
    assert debt(12) == 10_000               # it pays for the line
    assert debt(None) == 10_000             # it does not say that it pays nothing
    assert debt(0, last=9_000) == 9_000     # a balance moves, a limit does not
    assert debt(0, years=(2024, 2025)) == 10_000
