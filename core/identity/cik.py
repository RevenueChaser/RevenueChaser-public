"""The one reader of an SEC CIK (#2244). Standard library only, so the boards, ``rcdata.read`` and the builder share it."""
from __future__ import annotations

import re

_CIK = re.compile(r"[0-9]{1,10}")


def norm_cik(value) -> str | None:
    """A CIK as the spine writes it (``789019``), from ``0000789019``, ``789019`` or an int; None for anything else:
    text, more than ten digits, or a digit that is not ASCII (``"²".isdigit()`` is true and ``int`` refuses it).

    Two callers answer otherwise for what is no CIK, on purpose: ``ownership/common.norm_cik`` keeps the text as filed
    (the row is served under it), ``rcdata.read._cik`` the text as asked (a query that finds nothing)."""
    text = str(value if value is not None else "").strip()
    return str(int(text)) if _CIK.fullmatch(text) else None
