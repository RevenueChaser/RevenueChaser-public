"""The company key of a private company's name (#1674, avo 6 Dec 2026, option B "özel şirket çipi").

One rule on both sides of the join: ``sec/nport`` keys each level-3 holding's issuer name with :func:`company_key`
when it builds ``fund_private_holding``, and the Value Chain board keys an unresolved edge's ``dst_name`` the same
way when it draws the chip. A fund writes one company several ways ("ANTHROPIC PBC", "Anthropic PBC SER F-1 CVT PFD
PP"; measured on the 2026q3 set, claude-coordinator ``board_value_chain/notes/2026-12-06_0824_vc1674-dell-measure.md``),
so the key is the name before its share-class or series text, without its legal form.
"""
from __future__ import annotations

import re

# Share-class, series and security text a fund writes after the name: the key ends where the first such word starts.
_TAIL = re.compile(r"\b(ser|series|class|cl|cvt|conv|convertible|pfd|pref|preferred|pp|common|units?|warrants?|"
                   r"dba|fka)\b.*$")
# The legal form, which the filings and a filer's prose write or leave out at will.
_FORMS = re.compile(r"\b(the|incorporated|inc|corporation|corp|company|co|limited|ltd|llc|lp|plc|pbc|holdings?|"
                    r"group|sa|ag|nv|bv|gmbh)\b")
# What the set writes for no name.
_NONE = {"", "n a", "na", "none", "unknown"}

#: One company the filings and the filers spell two ways: key -> the key it is shown under. Each with its source.
ALIASES: dict[str, str] = {
    # Douyin Co Ltd is the N-PORT name of ByteDance's shares (Grok xReview vc1674 round 1, M5: Dell top 15 holds
    # DOUYIN CO LTD, 36 funds $1.152bn, and no ByteDance; TickerInside lists the same holding as ByteDance).
    "douyin": "bytedance",
    # Space Exploration Technologies Corp is SpaceX (Dell measurement M2, 10 funds $4.82bn).
    "space exploration technologies": "spacex",
    # ZenPayroll is Gusto's legal name (Fable review vc1674 finding 3: TickerInside lists both).
    "zenpayroll": "gusto",
}


def company_key(name: str | None) -> str:
    """``"Anthropic PBC SER F-1 CVT PFD PP"`` -> ``"anthropic"``; ``""`` when nothing of a name is left."""
    s = re.sub(r"[^a-z0-9]+", " ", (name or "").lower())
    s = " ".join(_FORMS.sub(" ", _TAIL.sub(" ", s)).split())
    if s in _NONE or len(s) < 2:
        return ""
    return ALIASES.get(s, s)
