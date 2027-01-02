"""#3479: a quarter's total debt that fell because it was paid back. The figures of XPEL are its own (SEC facts, read on
2 Jan 2027), in thousands. No network."""
from __future__ import annotations

from .fund_fixture import thousands as _at, total_debt as _debt

YEAR, JUNE = ("2025-12-31", "K25", "2026-02-28", "10-K", "FY"), ("2026-06-30", "Q26", "2026-08-09", "10-Q", "Q2")


def _quarter(*, owed: float = 63_353, **flows: float) -> float | None:
    """The debt of June beside XPEL's year end: 26 m of the credit line then, 13 m now."""
    tags = {"Assets": [_at(193_362, *YEAR), _at(216_661, *JUNE)], "Liabilities": [_at(68_640, *YEAR), _at(owed, *JUNE)],
            "LongTermDebtNoncurrent": [_at(26_000, *YEAR)], "LongTermLineOfCredit": [_at(13_000, *JUNE)]}
    tags.update({tag: [_at(val, *JUNE, "2026-01-01")] for tag, val in flows.items()})
    return _debt(tags, "quarterly", "2026-06-30")


def test_a_quarters_fall_that_was_paid_back_is_the_debt():
    assert _quarter(ProceedsFromRepaymentsOfLinesOfCredit=-13_000) == 13_000
    assert _quarter(RepaymentsOfLinesOfCredit=20_000, ProceedsFromLinesOfCredit=7_000) == 13_000
    for why, flows in (("nothing says that it was paid", {}),
                       ("more was paid than the line fell: another debt took its place", {"RepaymentsOfLinesOfCredit": 20_000}),
                       ("as much was borrowed anew", {"RepaymentsOfLinesOfCredit": 13_000, "ProceedsFromIssuanceOfDebt": 13_000}),
                       ("all that is owed rose by the old debt", {"RepaymentsOfLinesOfCredit": 13_000, "owed": 94_640})):
        assert _quarter(**flows) is None, why
