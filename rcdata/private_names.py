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
    # #3023, all measured on the 2026q3 set (level-3 holdings, "price" is value over shares). A shared first word is no
    # proof: VAST Data (AI storage) and Vast, Inc. (space stations) are both in the set and stay apart.
    # Crusoe Energy Systems LLC (GLEIF 549300W4OD94I5O9DV29, before that Inc.) is the company behind crusoe.ai by its
    # own website privacy notice. Funds hold its series E under either name; no LEI or price is shared.
    "crusoe energy systems": "crusoe",
    "crusoe 2": "crusoe",                        # one fund's second line, "Crusoe, Inc. - 2", at the same 108.00
    # Stripe Global Holdings Inc. (GLEIF 254900VYCQ4K0SLSXF22) is the parent of Stripe, LLC (549300CLHGIPTCYHQ143);
    # class B at 63.00 under both names.
    "stripe global": "stripe",
    # "PLAID INC/CA" is EDGAR's state suffix; its LEI 98450079AA92C0CDB189 is PLAID INC. at GLEIF. Class A at 278
    # and 296 a share, 259 and 279 under "Plaid, Inc.".
    "plaid ca": "plaid",
    # Canva Australia Holdings Pty Ltd, the parent before Canva, Inc. (Wikipedia, "Canva"); both at 1,646.14.
    "canva australia pty": "canva",
    # "OPENAI GROUP PCB" is a typing error for PBC, "Open AI Group PBC" a space; all at 687.69. Not joined: OpenAI
    # Global LLC and OpenAI Foundation, other legal entities.
    "openai pcb": "openai",
    "openai private placement": "openai",
    "open ai": "openai",
    # LEI 254900CIXLZUXXNYQW57 and 68.95 under both; "- 2" and "- 6" are one fund's further lines at 68.95.
    # Not joined: Anduril Engineering LLC, no LEI.
    "anduril": "anduril industries",
    "anduril industries 2": "anduril industries",
    "anduril industries 6": "anduril industries",
    # "DATABRICKS INC PRIVATE PLACEMENT SER H" at 245.96, "Databricks, Inc. - 2" and "- 3" at 222.74, as "databricks".
    "databricks private placement": "databricks",
    "databricks 2": "databricks",
    "databricks 3": "databricks",
    # "EPIC GAMES, INC. PRIVATE COMMON STOCK": the full legal name, then security text
    # (at 228.84, the others at 385 to 557).
    "epic games private": "epic games",
}


def rules_state() -> str:
    """The rules as one text, for the ``rules_state()`` of ``sec/nport``: this file is outside the build package, so
    ``dirty.code_files`` never sees it, and a new alias would wait for the next quarter's data (#3023)."""
    return repr((_TAIL.pattern, _FORMS.pattern, sorted(_NONE), sorted(ALIASES.items())))


def company_key(name: str | None) -> str:
    """``"Anthropic PBC SER F-1 CVT PFD PP"`` -> ``"anthropic"``; ``""`` when nothing of a name is left."""
    s = re.sub(r"[^a-z0-9]+", " ", (name or "").lower())
    s = " ".join(_FORMS.sub(" ", _TAIL.sub(" ", s)).split())
    if s in _NONE or len(s) < 2:
        return ""
    return ALIASES.get(s, s)
