"""The one reader of an SEC CIK (#2244). Standard library only, so the boards, ``rcdata.read`` and the builder share it."""
from __future__ import annotations

import re

_CIK = re.compile(r"0*[0-9]{1,10}")


def norm_cik(value) -> str | None:
    """A CIK as the spine writes it (``789019``), from ``0000789019``, ``789019`` or an int, however many zeros it is
    padded with; None for anything else: text, a number of more than ten digits, or a digit that is not ASCII
    (``"²".isdigit()`` is true and ``int`` refuses it).

    Three callers answer otherwise, on purpose. For what is no CIK ``ownership/common.norm_cik`` keeps the text as filed
    (the row is served under it) and ``rcdata.read._cik`` the text as asked (a query that finds nothing). A zero is a
    number here; ``module_fundamentals/events._norm_cik`` takes it for none, so that company's events read unknown."""
    text = str(value if value is not None else "").strip()
    return str(int(text)) if _CIK.fullmatch(text) else None
