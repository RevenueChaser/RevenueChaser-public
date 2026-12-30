"""Turkish number tokens as the weekly credit report prints them (#63; formats from step 0b).

The report writes a decimal comma and a dot thousands separator (``1.234,5``), a prefix percent with the sign before
it (``-%0,25``, ``+%1,4``), an ASCII or U+2212 minus, an explicit ``+`` on many changes, and Turkish case suffixes
after an apostrophe (``%1,75'e``, ``123'den``). A three-decimal comma value (``123,456`` milyar dolar) is a decimal,
never an English thousands group: the separator decides, not the digit count. A dot group never follows a lone zero
(``0.350`` is a misread decimal, not three hundred and fifty), so it is refused.

``parse`` returns the number as printed (a percent stays ``1.75``, a bp stays ``123``): the unit is the cell's
``unit`` field, never a scale applied here. Anything else raises ``ValueError``; nothing is guessed.
"""
from __future__ import annotations

import re

_MINUS = "-−"
_SIGN = "[+" + re.escape(_MINUS) + "]?"   # escaped: a bare "+-−" in a class is a range that holds the digits
_TOKEN = re.compile(
    r"(?P<sign>" + _SIGN + r")(?P<pct>%?)(?P<sign2>" + _SIGN + r")"
    r"(?P<body>[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)"
)
_SUFFIX = re.compile(r"['’][^\W\d_]+$")


def parse(token: str) -> float:
    """The value of one printed number token; ``ValueError`` when it is not one."""
    text = _SUFFIX.sub("", (token or "").strip())
    m = _TOKEN.fullmatch(text)
    if not m or (m["sign"] and m["sign2"]):
        raise ValueError(f"not a number token: {token!r}")
    value = float(m["body"].replace(".", "").replace(",", "."))
    return -value if (m["sign"] or m["sign2"]) in tuple(_MINUS) else value


#: unit -> (fewest decimals, prefix, suffix) of the shown number (#2412)
SHOW = {"bp": (0, "", " bp"), "pct": (2, "", "%"), "usd_tn": (2, "$", "T"), "usd_bn": (2, "$", "B"),
        "usd_mn": (0, "$", "M"), "thousand": (0, "", "K"), "index": (0, "", ""), "ratio": (2, "", ""), "count": (0, "", "")}


def show(value: float, unit: str, printed: str) -> str:
    """The stored value in one rule per unit (#2412): sign as printed (U+2212 minus), never fewer decimals than the
    token, so the shown number is the printed one and is never rounded. ``KeyError`` for a unit not in ``SHOW``."""
    places, prefix, suffix = SHOW[unit]
    m = _TOKEN.fullmatch(_SUFFIX.sub("", (printed or "").strip()))
    places = max(places, len(m["body"].partition(",")[2]) if m else 0)
    printed_sign = (m["sign"] + m["sign2"]) if m else ""
    sign = "−" if (printed_sign in ("-", "−") if m else value < 0) else ("+" if printed_sign == "+" else "")
    return f"{sign}{prefix}{abs(value):,.{places}f}{suffix}"
