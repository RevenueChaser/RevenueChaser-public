"""The company profile v3 (#400, Relatedness v2 plan Step 1): one structured JSON per company.

Moved here from ``module_relatedness/profile_v3.py`` unchanged (#894): the SEC reading service asks it as the
question ``company.profile`` (``rcdata/build/sec_reads/company_profile.py``), and the Relatedness board still
imports it under its old name.

The writer reads the whole Item 1 (10-K) / Item 4 (20-F), with no ``MAX_BUSINESS_CHARS``, plus the filing's segment note,
the SIC, sector and industry, and returns one JSON object. It is given no candidate names: the keyword scan that
supplied them scored 31 of 80 on its own labelled fixture and is gone (#748).

``summary`` (one or two sentences), ``segments`` (``name``, ``share``, ``source``, ``products``, ``end_markets``),
``customers`` (``name``, ``type``, ``share``, ``share_year``, ``quote``, ``parent``, ``public``), ``suppliers`` (the
same without ``share`` and ``share_year``), ``named_competitors``, ``business_model``, ``channel``, ``geography``, ``stage`` and ``keywords``
(at most 15).

``quote`` (the sentence a customer or supplier is named in) is read by Value Chain (#410): one extraction for both
boards. ``parent`` and ``public`` (v3c, #717) are hints for that board's name resolver, never an answer on their
own: a ``parent`` counts only when it matches a spine name, and ``public`` only narrows a search. 83.8% of the
party names a profile writes down have no row in the equity universe (measured 11 Nov 2026), and a subsidiary
named instead of its listed parent is the part of that a filing can itself resolve.

The object is stored whole in ``relatedness_profiles.profile_json`` (schema 13, #401); the board's filters
keep reading the attribute rows ``to_attributes`` derives from it (``config.PROFILE_FIELDS``).

Every function here is pure: no store, no network.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from datetime import date

# v3e (#2273 item 21, avo's card B of 21 Dec 2026 01:18 Amsterdam): a customer's share carries the fiscal year it is
# for, so Value Chain stops serving a prior year's share as the current one (MU: 17% was FY2025's, read off the 2026
# filing).
# v3f (#2928, avo 25 Dec 2026): a share is of the company's total sales, never of accounts receivable (Veeva, Vulcan and
# W&T gave a receivable's), and only of the newest fiscal year, else null; a customer is listed once;
# regions are no segments. Every older answer reads stale and is asked again on a request with reread.
# v3g (#2928, after the first trial of 200, 26 Dec 2026): a customer the text gives a share but no name is listed under a
# label (21 of the 23 missed customers of 10% or more), and a percentage of a part of the sales (an airport's
# aeronautical revenue, one country's, a lease income) is no share (ASR, OMAB).
# v3h (#2928, after the second trial of 227, 26 Dec 2026): the tagged list no longer names groups ("10 Customers") and
# kinds of customer ("Managed Care"), 20 of the 37 wrong shares; the check takes out what still comes back. v3f and v3g
# were never stored.
# v3i (#2928, after the third trial of 227, 26 Dec 2026): 24 of its 26 wrong shares stood in the tagged list, 15 of them
# kinds and regions no word list knew ("Dealer", "Medicaid MCO"). The model says what each customer is and the check keeps
# companies, agencies and unnamed customers. A supplier is defined and every one of a list is asked for (76 were missed).
# v3h was never stored.
PROMPT_VERSION = "v3i"
MAX_KEYWORDS = 15
MAX_LIST = 30
# A customer's or supplier's quote: one sentence, kept short so a reply of 30 parties fits ``token_budget``.
MAX_QUOTE = 300

# The closed sets the prompt offers for the enum fields. A reply outside its set keeps its own short label
# (``_label``), so a new kind of company is not forced into a wrong one; the board filters on the value as written.
BUSINESS_MODELS = ("product", "service", "subscription", "platform", "licensing", "financial", "resource", "mixed")
CHANNELS = ("direct", "indirect", "mixed")
GEOGRAPHIES = ("domestic", "regional", "global")
STAGES = ("shell", "development", "growth", "mature", "declining")
ENUM_FIELDS = ("business_model", "channel", "geography", "stage")
SEGMENT_SOURCES = ("table", "text")
#: What a customer's name stands for; :func:`parse` keeps the first three, and none of the words.
WHATS = ("company", "agency", "unnamed customer", "group", "kind", "region")
NO_CUSTOMER = frozenset(WHATS[3:])

SYSTEM = (
    "You are a financial analyst. You read a company's annual-report business description and return ONE JSON "
    "object describing what the company actually does. Use only what the text states; never invent a name, a "
    "number or a segment. Tags are short lowercase noun phrases (1-3 words).\n"
    "Schema:\n"
    "{\"summary\": \"one or two plain sentences\",\n"
    " \"segments\": [{\"name\": str, \"share\": number or null, \"source\": \"table\" | \"text\", "
    "\"products\": [tag], \"end_markets\": [tag]}],\n"
    f" \"customers\": [{{\"name\": str, \"what\": one of {list(WHATS)}, \"type\": tag, "
    "\"share\": number or null, \"share_year\": int or null, "
    "\"quote\": str, "
    "\"parent\": str or null, \"public\": true | false | null}],\n"
    " \"suppliers\": [{\"name\": str, \"type\": tag, \"quote\": str, \"parent\": str or null, "
    "\"public\": true | false | null}],\n"
    " \"named_competitors\": [str],\n"
    f" \"business_model\": one of {list(BUSINESS_MODELS)},\n"
    f" \"channel\": one of {list(CHANNELS)},\n"
    f" \"geography\": one of {list(GEOGRAPHIES)},\n"
    f" \"stage\": one of {list(STAGES)},\n"
    f" \"keywords\": [tag] (at most {MAX_KEYWORDS})}}\n"
    "Rules: a segment's share is its fraction of revenue (0 to 1) when the text or a table states it, else null; "
    "never list regions as segments, unless regions are the only segments the text states; "
    "source is \"table\" only when the share comes from a segment table or note. A customer's or supplier's name is "
    "a named company, never a category (\"government entities\", \"distributors\"), with one exception: one customer whose "
    "share of total sales the text or the tagged list states without its name is listed too, under the text's own label "
    "(\"Customer A\", \"One customer\"), or as \"Customer 1\", \"Customer 2\" when one sentence gives several such "
    "customers a share each; an unnamed customer without such a share, or several customers with one share together, are "
    "not listed; what says what a customer's name stands for, judged by its meaning in this filing: \"company\" one named "
    "company or organisation; \"agency\" one government, government body or its one programme (\"U.S. "
    "Government\", \"Medicare\"); \"unnamed customer\" one customer without its name (\"Customer A\", \"One customer\"); "
    "\"group\" several customers together (\"Top Ten Customers\", four customers with one share); \"kind\" a type of "
    "customer, payer, sales channel or revenue line, however few words name it (\"Dealer\", \"Medicaid\" as it is many "
    "states' programmes, \"Self-pay\", "
    "\"Miscellaneous\"); \"region\" a place (\"North America\", \"Outside the U.S.\"); when a line of the tagged list is a "
    "group, a kind or a region, leave it out or say so in what, never call it a company; "
    "type says what the party does (\"distributor\", \"oem\", \"government\"); its "
    "share is the stated fraction of the company's total sales (revenue), else null: a percentage of accounts "
    "receivable, or of any other balance, is never a share, nor is a percentage of only a part of the sales (one segment, "
    "product, country or subsidiary, or one kind of revenue such as aeronautical, regulated or lease revenue) or of "
    "passengers, volume, rent or orders, so that customer is listed with share null; share_year is "
    "the fiscal year that share is for, as the text states it (2025 for \"fiscal 2025\"), else null; share and "
    "share_year are the newest fiscal year's only: when the text gives several years take the newest, and when it "
    "gives a customer no share for the newest year, or says no customer reached 10% in it, both are null, never an earlier "
    "year's; list a customer once: when the text names a customer it also calls \"Customer A\", list it "
    "under its name only; a supplier is a company the text names as selling or providing goods or services to this company "
    "for its business (materials, parts, contract manufacturing, cloud and software, transport, staffing, outsourced work): "
    "list every one, also each name of a long list; a competitor, a customer, a lender, a licensor or a partner in a "
    "venture is no supplier; "
    f"quote is the one sentence that names it, copied as written (at most {MAX_QUOTE} characters). "
    "parent is the larger company the text says this party "
    "belongs to (\"Amazon Web Services, a subsidiary of Amazon.com\" -> \"Amazon.com\"), null when the text says "
    "nothing; public is true only when the text presents the party as a publicly traded company, false when it "
    "calls it private, and null when the text does not say. Never guess parent or public from what you know of the "
    "company: null is the right answer when this filing is silent. A blank-check company or one with no operations has "
    "stage \"shell\"."
)


def system_prompt(version: str | None = None) -> str:
    """``SYSTEM`` with the prompt version appended, so a version bump misses the LLM cache (as v2's)."""
    return f"{SYSTEM}\n\nPrompt version: {version or PROMPT_VERSION}."


def _context_lines(context: dict | None) -> list[str]:
    c = context or {}
    out = []
    for key, label in (("sic", "SIC"), ("sector", "Sector"), ("industry", "Industry")):
        if c.get(key):
            out.append(f"{label}: {c[key]}")
    if c.get("fiscal_year_end"):
        out.append(f"{_YEAR_END}{c['fiscal_year_end']}")
    if c.get("segment_note"):
        out.append(f"Segment note (same filing):\n{c['segment_note']}")
    if c.get("segment_block"):
        out.append(f"Segment note as the filing writes it (same filing):\n{c['segment_block']}")
    if c.get("filing_sentences"):
        out.append("Other sentences of the same filing that name customers, suppliers or concentration:\n"
                   + "\n".join(f"- {x}" for x in c["filing_sentences"]))
    if c.get("concentration_block"):
        out.append(f"Concentration note as the filing writes it (same filing):\n{c['concentration_block']}")
    if c.get("xbrl_customers"):
        out.append("Major customers, tagged (a region or a type of customer in this list is not a customer):\n"
                   + "\n".join(f"- {x}" for x in c["xbrl_customers"]))
    return out


def build_user(name: str, text: str, context: dict | None = None, part: tuple[int, int] | None = None) -> str:
    """The user prompt of one call: the company, its context and the text (one chunk of it when ``part``)."""
    head = [f"Company: {name}", *_context_lines(context)]
    label = "Business description (10-K Item 1 / 20-F Item 4)"
    if part and part[1] > 1:
        label += f", part {part[0] + 1} of {part[1]}"
    return "\n".join(head) + f"\n\n{label}:\n{text or ''}"


# ── parse ───────────────────────────────────────────────────────────────────

def _tag(value) -> str:
    s = re.sub(r"\s+", " ", str(value or "").strip().lower()).strip(" .,;:-")
    return s if s and len(s) <= 60 else ""


def _tags(values, cap: int = MAX_LIST) -> list[str]:
    if isinstance(values, str):
        values = re.split(r"[,;\n]", values)
    if not isinstance(values, list):
        return []
    out = []
    for v in values:
        s = _tag(v)
        if s and s not in out:
            out.append(s)
        if len(out) >= cap:
            break
    return out


def _name(value) -> str:
    s = re.sub(r"\s+", " ", str(value or "").strip()).strip(" ,;:")
    return s if s and len(s) <= 120 else ""


def _text(value, cap: int = 1000) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:cap]


def _quote(value) -> str:
    """A party's quote, cut at :data:`MAX_QUOTE` on a word boundary (#2414 SC057-T1-I2-p1: it ended mid-word)."""
    text = _text(value, MAX_QUOTE + 1)
    if len(text) <= MAX_QUOTE:
        return text
    cut = text[:MAX_QUOTE]
    return cut if text[MAX_QUOTE] == " " or " " not in cut else cut.rsplit(" ", 1)[0]


def _flag(value) -> bool | None:
    """A party's ``public`` (v3c): the reply's boolean, or None for anything else, "unknown" included."""
    return value if isinstance(value, bool) else None


def _share(value) -> float | None:
    """A fraction 0..1; a percent (1 < x <= 100) is read as one. Anything else is None."""
    if isinstance(value, str):
        value = value.strip().rstrip("%").strip()
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    if x != x or x < 0:
        return None
    if x > 1:
        x = x / 100.0 if x <= 100 else None
    return None if x is None else round(x, 4)


def _year(value) -> int | None:
    """A share's fiscal year (v3e): a four-digit year 1990-2100 as a number or inside text ("FY2025"), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        y = int(value) if math.isfinite(value) else None
    else:
        m = re.search(r"(?<!\d)(19|20|21)\d\d(?!\d)", str(value or ""))
        y = int(m.group(0)) if m else None
    return y if y is not None and 1990 <= y <= 2100 else None


def _label(value) -> str:
    return _tag(value) if isinstance(value, str) else ""      # a number or a list is no enum value


def _segments(values) -> list[dict]:
    out, seen = [], set()
    for s in values if isinstance(values, list) else []:
        if not isinstance(s, dict):
            continue
        name = _name(s.get("name"))
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        src = _tag(s.get("source"))
        out.append({"name": name, "share": _share(s.get("share")),
                    "source": src if src in SEGMENT_SOURCES else "text",
                    "products": _tags(s.get("products")), "end_markets": _tags(s.get("end_markets"))})
    return out[:MAX_LIST]


def _parties(values, with_share: bool) -> list[dict]:
    out, seen = [], set()
    for p in values if isinstance(values, list) else []:
        if isinstance(p, str):
            p = {"name": p}
        if not isinstance(p, dict):
            continue
        name = _name(p.get("name"))
        key = resolve_key(name)
        if not key or key in seen:
            continue
        row = {"name": name, "type": _tag(p.get("type")), "quote": _quote(p.get("quote")),
               "parent": _name(p.get("parent")), "public": _flag(p.get("public"))}
        if with_share:
            what = _text(p.get("what"), 40).lower()
            if what in NO_CUSTOMER and not (what == "kind" and _PAYS_ITSELF.fullmatch(name)) and not (
                    what == "group" and _NTH.fullmatch(name) and p.get("share") is not None):
                continue                        # the model's own word (v3i)
            row["share"] = _share(p.get("share"))
            year = _year(p.get("share_year"))
            if year is not None and row["share"] is not None:     # a year without a share says nothing (v3e)
                row["share_year"] = year
        seen.add(key)
        out.append(row)
    return out[:MAX_LIST]


def empty() -> dict:
    return {"summary": "", "segments": [], "customers": [], "suppliers": [], "named_competitors": [],
            "business_model": "", "channel": "", "geography": "", "stage": "", "keywords": []}


def parse(raw) -> dict | None:
    """The model's reply as a normalised v3 profile, or ``None`` when it is not one (never raises).

    ``None`` means unusable: not JSON, not an object, or an object that carries nothing at all.
    """
    if isinstance(raw, str):
        from .sec_locator import strip_fence  # here: sec_locator imports this module
        raw = strip_fence(raw)
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    prof = {
        "summary": _text(data.get("summary"), 600),
        "segments": _segments(data.get("segments")),
        "customers": _parties(data.get("customers"), with_share=True),
        "suppliers": _parties(data.get("suppliers"), with_share=False),
        "named_competitors": _named(data.get("named_competitors")),
        **{f: _label(data.get(f)) for f in ENUM_FIELDS},
        "keywords": _tags(data.get("keywords"), MAX_KEYWORDS),
    }
    return prof if usable(prof) else None


def _named(values) -> list[str]:
    out, seen = [], set()
    for v in values if isinstance(values, list) else []:
        if isinstance(v, dict):
            v = v.get("name")
        name = _name(v)
        key = resolve_key(name)
        if key and key not in seen:
            seen.add(key)
            out.append(name)
    return out[:MAX_LIST]


_RECEIVABLE = re.compile(r"\breceivables?\b", re.I)
_SALES = re.compile(r"\b(sales|revenues?)\b", re.I)
_PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|per\s?cent\b)", re.I)
#: A percent that is a floor, or one of several customers together, says nothing against one customer's own share.
_FLOOR = re.compile(r"(?:\b(more than|over|above|at least|no less than|exceed\w*|in excess of|greater than)"
                    r"(?:\s+or\s+equal\s+to)?\s+(?=\d)|[>\u2265]\s*)"
                    + _PERCENT.pattern + "|" + _PERCENT.pattern + r"\s+or\s+(more|greater|higher|above)\b", re.I)
#: "* represented less than 10% of accounts receivable" gives nobody's share.
_CEILING = re.compile(r"\b(?:less than|under|below|(?:no|not) more than|up to)\s+" + _PERCENT.pattern, re.I)
_TEN = re.compile(r"\bten\s+per\s?cent\b", re.I)
_TOGETHER = re.compile(r"\b(together|combined|combination|collectively|aggregate|total of)\b", re.I)
#: "Four customers accounted for 97.5%": one percent for all of them, unless the quote says "each".
_GROUP = re.compile(r"\b(two|three|four|five|six|seven|eight|nine|ten|[2-9]|\d\d)\s+(\w+\s+){0,3}"
                    r"(customers|clients|distributors)\b", re.I)
_EACH = re.compile(r"\beach\b", re.I)
_THEM = re.compile(r"\b(?:them|they|these|those)\b", re.I)
#: "Two customers accounted for 35%", not "one of our two customers accounted for 35%".
_GROUP_HAS = re.compile(r"(?<!\bof )(?<!\bof our )(?<!\bof the )(?<!\bof these )" + _GROUP.pattern
                        + r"\s+(?:\w+\s+){0,2}?(?:accounted|represented|comprised|contributed|made up)\b", re.I)
#: "Sold 100% of its production to four and two customers" (EONR), "derived 45% of revenue from three customers".
_GROUP_OF = re.compile(r"%[^%.,;]*?\b(?:to|from)\s+(?:(?:our|its|only|just)\s+)?"
                       r"(?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|\d\d)"
                       r"(?:\s+and\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|\d))?\s+(?:\w+\s+){0,3}"
                       r"(?:customers|clients|distributors)\b", re.I)
#: "During the second half of 2025, two customers accounted for 83% and 10%" (PROP): no share of the year.
_PART_YEAR = re.compile(r"^\W*(?:during|in|for)\s+the\s+(?:(?:first|second)\s+half|(?:first|second|third|fourth|last)\s+"
                        r"(?:fiscal\s+)?quarter|(?:three|six|nine)[\s-]+months?(?:\s+period)?\s+ended)\b"
                        r"(?:\s+of\s+(?:the\s+)?(?:fiscal\s+)?(?:year\s+)?\d{4})?", re.I)
_YEAR = re.compile(r"\b(?:fiscal|years?|annual|full[\s-]year|twelve\s+months|weeks)\b", re.I)
#: What a filer calls a customer it does not name, always with a letter or a number: "Charterer A" (TEN), "Licensee One".
_CALLED = "charterer|licensee|partner|tenant|purchaser|buyer|offtaker|payor|payer|wholesaler"
#: A customer's label in a sentence ("Customer B"), and the words of a sentence that may give a customer's share.
_LABEL = re.compile(rf"\b(?:customer|client|distributor|{_CALLED})\s+"
                    r"(?:[a-z]|\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\b", re.I)
_BUYS = re.compile(r"\b(?:customers?|clients?|distributors?|sales|revenues?|receivables?)\b", re.I)
_TAGGED = re.compile(r"^- (.+): (\d+\.\d)% of revenue in the year ended ", re.M)
_YEAR_END = "Newest fiscal year: the one that ended "
#: "Customer A", "Customer One", "Distributor 2": a name the filer uses in place of the real one.
_PLACEHOLDER = re.compile(r"(?:(?:one|our|the|largest|major|single|significant|unnamed)\s+)*"
                          r"(?:customer|client|distributor)s?"
                          r"(?:\s+(?:no\.?\s*|#\s*)?(?:[a-z]|\d+|one|two|three|four|five|six|seven|eight|nine|ten))?"
                          rf"|(?:{_CALLED})\s+(?:[a-z]|\d+|one|two|three|four|five|six|seven|eight|nine|ten)", re.I)
#: A stand-in whose own quote speaks so is a customer beside the named one, not the same one.
_BESIDE = re.compile(r"\b(other|another|each|both|second|third(?![\s-]+part)|additional)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
#: The message's own line of a tagged customer, or the end of one, quoted back.
_TAG_QUOTE = "% of revenue in the year ended "
#: A tag of the third customer, not of three (AUC: "Three Customer", 14%).
_NTH = re.compile(r"(?:two|three|four|five|six|seven|eight|nine|ten)\s+customer", re.I)
#: The stand-ins without a letter or number of their own.
_BARE = re.compile(r"(?:(?:one|our|the|largest|major|single|significant|unnamed)\s+)*(?:customer|client)", re.I)
_MANY = (r"(?:(?:[2-9]|\d\d+)|two|three|four|five|six|seven|eight|nine|ten|twenty|top|all|other|no|primary|principal|major|"
         r"largest|third[- ]party|unrelated|single|several|certain|significant|key|various)")
#: "10 Customers", "Top Five Customer", "Three Largest Clearing Members", "No Single Customer", "Customers". A tag's
#: "Two Customer" is the second one and "Top Customer" is one, no group.
_GROUP_NAME = re.compile(rf"(?:our\s+|the\s+)?(?:{_MANY}\s+)*(?:clearing\s+)?(?:customers|clients|distributors|wholesalers|retailers|"
                         rf"suppliers|vendors|members)|(?:(?:top|all)\s+(?:{_MANY}\s+)+|no\s+(?:{_MANY}\s+)*)"
                         r"(?:customer|client|supplier|vendor|member)", re.I)
#: A tag of "no single customer accounted for more than 2%".
_THRESHOLD_NAME = re.compile(r"(?:any\s+|no\s+)?single\s+(?:largest\s+)?customer", re.I)
#: Words that name a kind of customer or a sales channel. A name with one of them and nothing but them and
#: :data:`_KIND_WORDS` is no party.
_KINDS = frozenset(
    "distributors wholesalers wholesale retail retailers resellers dealers brokers stores pharmacies chains channel channels "
    "online consumer commercial residential industrial governments governmental public private sector state local patients "
    "patient managed medicare insurance payor payors payer payers contracted non-contracted noncontracted hospitals clinics "
    "institutions subcontractors contractors oem oems manufacturers users b2b b2c other others reported sales income "
    "entities agencies compensation infrastructure defense aerospace financial domestic".split())
#: The words beside them. A name of one such word is a kind too ("Enterprise"); of several it may be a company
#: ("Direct Energy", "Enterprise Products Partners").
_KIND_WORDS = frozenset(
    "all various and or of the to non revenue revenues services products customers clients distribution convenience grocery "
    "drugstore drug direct indirect partners digital marketplace enterprise enterprises business businesses consumers "
    "companies self pay care advantage workers workers' worker's third party third-party healthcare health education "
    "telecommunications transportation manufacturing energy original equipment manufacturer end not pharmaceutical "
    "aviation automotive medical construction restaurants food service foreign government".split())
#: A government programme that pays by itself is a payer the filings name as a customer.
_PROGRAMMES = frozenset({"medicare", "medicaid", "government", "governments"})
#: One customer even when the model calls it a kind.
_PAYS_ITSELF = re.compile(r"(?:the\s+)?(?:u\.?\s?s\.?\s+|united states\s+|federal\s+)*(?:medicare|governments?)"
                          r"(?:\s+program(?:me)?)?", re.I)
#: A table heading that gives percentages of a part of the sales, a country's among them; the nearest heading counts.
_HEADING = re.compile(r"(?:percentages?|%|per\s?cent)\s+of\s+[^.:%]{0,60}?(?:revenues?|sales|income)\b", re.I)
_PART_OF_SALES = re.compile(r"\b(?:regulated|aeronautical|passenger|lease|rental|segment|division|"
                            r"(?-i:[A-Z][a-z]+(?:ian|ican|ean|ish|ese)))\s+(?:[\w'\u2019]+\s+){0,2}?(?:revenues?|sales|income)\b", re.I)
#: A heading's second line may name the base in other words ("regulated revenues", then "Percentage of ASUR Mexico Revenues").
SAME_HEADING = 300
#: "Of the total aeronautical revenues", "of the segment's total net revenues", "of the revenue of our Food segment": the
#: sentence itself names a part, and no whole.
_PART_NAMED = re.compile(
    r"\b(?:(?:aeronautical|regulated|lease|rental)\s+(?:(?:income\s+)?(?:revenues?|sales)\b|income\b)"
    r"|(?:segment|division)['\u2019]?s?['\u2019]?\s+(?:(?:total|net|external)\s+)*(?:revenues?|sales)\b"
    r"|(?:revenues?|sales)\s+(?:of|in|from|for|within)\s+(?:our|the|its)\s+(?:\w+\s+){1,3}(?:segment|division)\b)", re.I)
#: "Our Component Products Segment's largest customers accounted for 52% of its consolidated net sales" (VHI): "its" is the
#: segment's.
_ITS_SEGMENT = re.compile(r"\b(?:[Oo]ur|[Tt]he)\s+(?:[A-Z][\w&'\u2019-]*\s+){1,4}(?:[Ss]egment|[Dd]ivision)\b[^.;]*?\bof\s+its\s+"
                          r"(?:(?:total|operating|net|consolidated|annual)\s+)*(?:revenues?|sales)\b")
_WHOLE = r"(?:(?:total|operating|net|consolidated|annual)\s+)*(?:revenues?|sales)\b"
_WHOLE_NAMED = re.compile(rf"\b(?:total|our|its|net|consolidated|company['\u2019]s)\s+{_WHOLE}", re.I)
_OF_ITS = re.compile(rf"(\d+(?:[.,]\d+)?)\s*%\s+of\s+its\s+{_WHOLE}", re.I)
#: "22% of revenue": plain revenue is the whole for that figure, not for another one of the sentence.
_OF_WHOLE = re.compile(_PERCENT.pattern + rf"\s+of\s+{_WHOLE}", re.I)
#: How far above a table's row its heading is looked for, in characters.
HEADING_REACH = 2500
#: How many places a row's first words are looked for in: a filing says a thing two or three times.
MAX_ROWS = 5
#: A quote that says so gives its one share to each of the customers it names.
_APIECE = re.compile(r"\b(each|both|individually|apiece)\b", re.I)
#: "22% of our trade accounts receivable".
_OF_RECEIVABLES = re.compile(_PERCENT.pattern + r"\s+of\s+(?:(?!both\b)\w+\s+){0,4}receivables?\b", re.I)
#: A quote's percent this close to the share, in points, is the share, rounded ("33%" for 32.4%).
SAME_PERCENT = 0.6
#: A label's share this close to a named customer's, in points, is that customer's unless each has its own figure in the
#: text (BAOS: 43.0% and a tagged 43.1%).
SAME_CUSTOMER = 0.11


def _year_end(message: str) -> date | None:
    """The fiscal year end the message names (:func:`_context_lines`), or None."""
    m = re.search(re.escape(_YEAR_END) + r"(\d{4}-\d\d-\d\d)", message or "")
    return date.fromisoformat(m.group(1)) if m else None


def no_party(name: str, share: float | None = None) -> bool:
    """Whether ``name`` is a group ("10 Customers") or a kind of customer ("Managed Care", "Distributors"), no one party.

    "Single Customer" is a threshold's tag up to 10% ("no single customer accounted for more than 2%"), a customer above."""
    name = re.sub(r"\s+", " ", str(name or "")).strip(" .")
    words = {w for w in re.split(r"[\s,/&()]+", name.lower()) if w} - {"the", "our"}
    if _GROUP_NAME.fullmatch(name) or (_THRESHOLD_NAME.fullmatch(name) and (share or 0) <= 0.1):
        return True
    return (bool(words) and words <= _KINDS | _KIND_WORDS and (len(words) == 1 or bool(words & _KINDS))
            and not words <= _PROGRAMMES)


def _own_percents(quote: str) -> list[float]:
    """The percentages ``quote`` states that are no threshold."""
    return [float(x.replace(",", ".")) for x in _PERCENT.findall(_FLOOR.sub(" ", quote))]


def _only_a_floor(party: dict, message: str) -> bool:
    """Whether the customer's quote gives its share only as a threshold: "accounted for more than 10%" is no share of 10%.

    Its own tagged line of exactly that figure is taken at its word (Knowles: TTI, 10.0%), unless another named customer
    is tagged with it too: that is a threshold tagged as a share (Tripadvisor: Booking and Expedia)."""
    share, quote = party["share"], _TEN.sub("10%", party.get("quote") or "")
    at_it = {resolve_key(n) for n, pct in _TAGGED.findall(message) if round(float(pct) - 100 * share, 6) == 0}
    me = resolve_key(party.get("name"))
    if me in at_it and not _BARE.fullmatch(me) and all(k == me or _PLACEHOLDER.fullmatch(k) for k in at_it):
        return False
    floors = [float(x.replace(",", ".")) for m in _FLOOR.finditer(quote) for x in _PERCENT.findall(m.group(0))]
    return any(round(x - 100 * share, 6) == 0 for x in floors) and not any(_same(share, x) for x in _own_percents(quote))


def _part_of_sales(share: float, quote: str, message: str) -> bool:
    """Whether ``quote`` speaks of a part of the sales only (OMAB: "of the total aeronautical revenues"), or is a row of a
    table under a heading that does (ASR: "based on the percentage of regulated revenues"). A quote whose own percent is
    another one says nothing of ``share`` ("CoreWeave is 100% of our Colocation segment revenue", tagged 20.5%)."""
    own = _own_percents(quote)
    if own and not any(_same(share, x) for x in own):
        return False
    if _ITS_SEGMENT.search(quote) and any(_same(share, float(x.replace(",", "."))) for x in _OF_ITS.findall(quote)):
        return True
    beside = _PART_NAMED.sub(" ", quote)
    if beside != quote and not _WHOLE_NAMED.search(beside) and not any(
            _same(share, float(x.replace(",", "."))) for x in _OF_WHOLE.findall(beside)):
        return True
    if len(re.findall(r"\d\s*%", quote)) < 2 or _SALES.search(quote):
        return False
    message, quote = (re.sub(r"[\s\u200b]+", " ", x) for x in (message, quote))      # a table's cells stand apart

    def under_a_part(at: int) -> bool:
        heads = list(_HEADING.finditer(message, max(0, at - HEADING_REACH), at))
        return any(_PART_OF_SALES.search(m.group(0)) for m in heads if m.start() >= heads[-1].start() - SAME_HEADING)

    rows = [m.start() for m in re.finditer(re.escape(quote[:20]), message)]
    return any(map(under_a_part, rows[:MAX_ROWS]))


def _another_percent(party: dict, message: str) -> bool:
    """Whether the customer's quote states percentages and none is its share. A share that the customer's tagged line in
    the message gives stands, whatever sentence the model quoted beside it."""
    share, quote = party["share"], party.get("quote") or ""
    stated = _own_percents(quote)
    if not stated or _TOGETHER.search(quote):
        return False
    if len(stated) == 1 and _GROUP.search(quote) and not _EACH.search(quote):
        return False
    me = resolve_key(party.get("name"))
    if any(resolve_key(name) == me and _same(share, float(pct)) for name, pct in _TAGGED.findall(message)):
        return False
    return not any(_same(share, x) for x in stated)


def _same(share: float, percent: float) -> bool:
    return round(abs(percent - 100 * share), 6) <= SAME_PERCENT


def _of_receivables(share: float, quote: str) -> bool:
    """Whether ``quote`` speaks of receivables and of no sales, or gives ``share`` only as a percentage of receivables."""
    if not _RECEIVABLE.search(quote):
        return False
    owed = [float(x.replace(",", ".")) for x in _OF_RECEIVABLES.findall(quote)]
    rest = [float(x.replace(",", ".")) for x in _PERCENT.findall(_OF_RECEIVABLES.sub(" ", quote))]
    return not _SALES.search(quote) or (any(_same(share, x) for x in owed) and not any(_same(share, x) for x in rest))


def _tag_only(party: dict) -> bool:
    """Whether nothing but the message's tagged list stands behind the customer's share."""
    return not party.get("quote") or _TAG_QUOTE in party["quote"]


def _text_says(party: dict, message: str) -> str:
    """Why an unnamed customer's share is none by the text's own sentences, or "".

    "Our two largest customers in the aggregate represented 35%" (BRLS: "One customer", 35%), whatever the model quoted.
    Against a share that only the tagged list gives also: "14% of total accounts receivable" and no other 14% (RFL, ORN:
    tagged "of revenue"), and "one customer accounted for greater than 10%" and no other 10% (XMAX). A sentence of another
    label says nothing, and a named customer's share is not doubted for another sentence's figure."""
    share, name = party["share"], party.get("name") or ""
    if not _PLACEHOLDER.fullmatch(name) and not _NTH.fullmatch(name):
        return ""

    def of_another(x: str) -> bool:
        labels = {resolve_key(m.group(0)) for m in _LABEL.finditer(x)}
        return bool(labels - {resolve_key(name)})

    told = [x for x in _SENTENCE.split(message) if _TAG_QUOTE not in x and _BUYS.search(x) and not of_another(x)]
    if any(_together(share, x) for x in told if not _of_receivables(share, x)):
        return "several customers"
    if not _tag_only(party):
        return ""
    with_it = [x for x in told if any(_same(share, y) for y in _own_percents(_CEILING.sub(" ", x)))]
    if with_it and all(_of_receivables(share, x) for x in with_it):
        return "receivables"
    if not with_it and _BARE.fullmatch(name) and any(_only_a_floor({**party, "quote": x}, "") for x in told):
        return "a threshold"
    return ""


def _together(share: float, sentence: str) -> bool:
    """Whether ``sentence`` gives the percentage ``share`` to several customers as one."""
    def says(text: str) -> bool:
        return any(round(x - 100 * share, 6) == 0 for x in _own_percents(text))

    if len(_own_percents(sentence)) == 1 and (_GROUP_HAS.search(sentence) or _GROUP_OF.search(sentence)) and not _APIECE.search(sentence):
        return says(sentence)
    of = [_GROUP] + [_THEM] * bool(_GROUP.search(sentence))         # "(the combination of them represented 88%)"
    return any(says(x) and _TOGETHER.search(x) and any(g.search(x) for g in of) and not _APIECE.search(x)
               for x in re.split(r"[,;]\s|[()]", sentence))


def _why_no_share(party: dict, message: str, year_end: date | None) -> str:
    """Why a customer's share is not its share of sales in the newest year (#2928), or "" when nothing says so.

    Its own quote speaks of receivables and of no sales, states percentages and none of them is the share, gives it as a
    threshold, or is of a part of the sales or of the year; the text's own sentences say what an unnamed customer's share is
    (:func:`_text_says`); or its year is before the report's. A year that ends from January to May may be named after the
    calendar year before ("fiscal 2025" ending 31 March 2026), so that one stands there.

    shortcut: "10% and 22% of revenue and receivables, respectively" is left to the prompt."""
    if party.get("share") is None:
        return ""
    quote, year = party.get("quote") or "", party.get("share_year")
    if _of_receivables(party["share"], quote):
        return "receivables"
    if _another_percent(party, message):
        return "another percent"
    if _only_a_floor(party, message):
        return "a threshold"
    if _part_of_sales(party["share"], quote, message):
        return "a part of the sales"
    if any(_PART_YEAR.search(x) and not _YEAR.search(_PART_YEAR.sub(" ", x)) and any(
            _same(party["share"], y) for y in _own_percents(x)) for x in _SENTENCE.split(quote)):
        return "a part of the year"
    if why := _text_says(party, message):
        return why
    if year and year_end and year < (year_end.year if year_end.month > 5 else year_end.year - 1):
        return "earlier year"
    return ""


def _times(share: float, quote: str) -> int:
    """How often ``quote`` gives the figure ``share``, with or without a percent sign."""
    return sum(round(float(x) - 100 * share, 6) == 0 for x in re.findall(r"(?<![\d.,])\d+(?:\.\d+)?(?![\d,])", quote))


def _no_joint_shares(customers: list[dict]) -> list[dict]:
    """``customers`` with a share that one quote gives two of them together taken out of both: "Sierra Pacific Power and
    Nevada Power 13.8" is no 13.8% each. A quote that says "each" or gives the figure more than once stays."""
    def joint(c: dict) -> bool:
        quote, share = c.get("quote") or "", c.get("share")
        if share is None or not quote or _APIECE.search(quote):
            return False
        used = sum(o.get("quote") == quote and o.get("share") == share for o in customers)
        return used > 1 and _times(share, quote) == 1

    return [{**{k: v for k, v in c.items() if k != "share_year"}, "share": None} if joint(c) else c for c in customers]


def _one_each(customers: list[dict]) -> list[dict]:
    """``customers`` without the shorter name of one that is there twice with one quote and share: its words are all in the
    other's ("Vivid Army developer", "Vivid Army and related developer"), or it is the other's initials (KPLC). A name
    without a share goes beside "it and another" with one (Nevada Power Company), beside a name that gives it in
    brackets ("AeroRepública S.A. (COPA Airlines)") or that is it with brackets, beside a name whose own quote shortens it
    so ("Teva Pharmaceutical Industries Ltd. (Teva)"), and beside its initials ("LSEG", "London Stock Exchange Group plc")."""
    def words(c: dict) -> list[str]:
        return [w for w in re.split(r"[^\w]+", str(c.get("name") or "").lower()) if w and w != "and"]

    def shorter(c: dict, o: dict) -> bool:
        a, b = words(c), words(o)
        return len(a) < len(b) and (set(a) <= set(b) or (
            len(a) == 1 and len(a[0]) > 2 and "".join(w[0] for w in b).startswith(a[0])))

    def goes(c: dict) -> bool:
        name, quote = c.get("name") or "", c.get("quote") or ""
        if _PLACEHOLDER.fullmatch(name):
            return False
        if c.get("share") is None and any(resolve_key(name) in (a, b) for o, a, b in aliases if o is not c):
            return True
        if c.get("share") is None and any(b == resolve_key(o.get("name")) and o.get("share") is not None
                                          for x, _a, b in aliases if x is c for o in customers):
            return True
        if c.get("share") is None and any(
                initials(c, o) or (o.get("share") is not None and initials(o, c)) for o in customers if o is not c):
            return True
        if c.get("share") is None:
            return any(resolve_key(name) in map(resolve_key, parts) for parts in pairs)
        return not _APIECE.search(quote) and _times(c["share"], quote) < 2 and any(
            o.get("share") == c["share"] and (o.get("quote") or "") == quote and shorter(c, o) for o in customers)

    def initials(c: dict, o: dict) -> bool:
        a, b = words(c), words(o)
        return len(a) == 1 and len(a[0]) > 2 and len(a[0]) >= len(resolve_key(o.get("name")).split()) and (
            len(b) > 2 and "".join(w[0] for w in b).startswith(a[0]))

    aliases = [(o, resolve_key(m.group(2)), resolve_key(m.group(1))) for o in customers
               if (m := re.fullmatch(r"(.*?)\s*\(([^()]{3,})\)\s*", o.get("name") or ""))]
    aliases += [(o, resolve_key(m.group(1)), resolve_key(o["name"])) for o in customers if o.get("name")
                if (m := re.search(re.escape(o["name"]) + r"\s*\(\W{0,2}([^()]{3,40}?)\W{0,2}\)", o.get("quote") or ""))]
    pairs = [x for x in (re.split(r"\s+(?:and|&)\s+", o.get("name") or "", flags=re.I) for o in customers
                         if o.get("share") is not None) if len(x) > 1]
    return [c for c in customers if not goes(c)]


def _no_stand_ins(customers: list[dict], message: str = "") -> list[dict]:
    """``customers`` without a "Customer A" that is one of the named ones: exactly one named customer has its share, and
    its own quote does not speak of another customer ("Acme and one other customer each accounted for 12%").

    One that only the tagged list gives goes beside any named customer of about its share (Liberty Energy; PLBY: 17% and
    16.5%), and without a letter beside any other customer of it: two sources round one customer apart (NIO). A label
    without a share and without a letter goes beside any label or any share. One with a letter goes when ``message`` tags
    it with a share that did not stand and the shares are of names (Core Scientific: "Customer J", 100% of a segment, is
    CoreWeave); a "Customer A" of whom the text gives no figure is a customer of its own (ECX)."""
    def label(c: dict) -> bool:
        return bool(_PLACEHOLDER.fullmatch(c.get("name") or ""))

    def stands_in(c: dict) -> bool:
        return label(c) and not _BESIDE.search(c.get("quote") or "")

    def bare(c: dict) -> bool:
        return bool(_BARE.fullmatch(c.get("name") or ""))

    def is_it(c: dict, o: dict) -> bool:
        """Whether the label ``c`` is the named customer ``o``: one share, or one that two sources round apart."""
        apart = round(100 * abs(o["share"] - c["share"]), 6)
        if not apart or (_tag_only(c) and apart <= SAME_PERCENT):
            return True
        own = _own_percents(o.get("quote") or "")
        return apart <= SAME_CUSTOMER and (_tag_only(o) or any(round(x - 100 * c["share"], 6) == 0 for x in own)
                                           or not any(_same(o["share"], x) for x in own))

    def goes(i: int, c: dict) -> bool:
        if c.get("share") is None and label(c):
            if bare(c):
                return any(o.get("share") is not None or (label(o) and (not bare(o) or j < i))
                           for j, o in enumerate(customers))
            shared = [o for o in customers if o.get("share") is not None and not bare(o)]
            return bool(shared) and not any(map(label, shared)) and resolve_key(c["name"]) in tagged
        if c.get("share") is None or not stands_in(c):
            return False
        of = [o for o in named if is_it(c, o)]
        if (len(of) == 1 or (of and _tag_only(c))) and any(
                abs(o["share"] - c["share"]) <= min(abs(o["share"] - x) for x in labels) for o in of):
            return True
        return _tag_only(c) and bare(c) and any(
            o.get("share") is not None and _same(o["share"], 100 * c["share"]) and (not bare(o) or j < i)
            for j, o in enumerate(customers))

    tagged = {resolve_key(n) for n, _pct in _TAGGED.findall(message)}
    named = [c for c in customers if not stands_in(c) and c.get("share") is not None]
    labels = [c["share"] for c in customers if stands_in(c) and c.get("share") is not None]
    return [c for i, c in enumerate(customers) if not goes(i, c)]


def check(prof: dict | None, message: str) -> dict | None:
    """``prof`` (:func:`parse`'s) with every customer or supplier quote that is not in ``message`` emptied (#2354,
    #2266 LA1-F2): the name, type and share stay, ``quotes_dropped`` counts what was emptied. The message holds the
    context lines too, so a quote taken from them is kept; a quote cut at :data:`MAX_QUOTE` is its own prefix.

    A group or a kind of customer is dropped by its name (:func:`no_party`; :func:`parse` has dropped what the model
    itself calls one). A customer's share that is not one of the newest year's sales is taken out with its year
    (:func:`_why_no_share`, :func:`_no_joint_shares`), and a stand-in name beside the real one is dropped (:func:`_no_stand_ins`, #2928)."""
    if prof is None:
        return None
    from .call_read import quoted
    out, dropped, year_end = dict(prof), 0, _year_end(message)
    for key in ("customers", "suppliers"):
        rows = []
        for p in prof.get(key) or []:
            if no_party(p.get("name"), p.get("share")):
                continue
            why = _why_no_share(p, message, year_end)
            if why == "several customers" and _NTH.fullmatch(p["name"]):    # "Four Customer" is the four (ATCX)
                continue
            if why:
                p = {**{k: v for k, v in p.items() if k != "share_year"}, "share": None}
            if p.get("quote") and not quoted(p["quote"], message):
                p, dropped = {**p, "quote": ""}, dropped + 1
            rows.append(p)
        out[key] = rows
    out["customers"] = _no_stand_ins(_no_joint_shares(_one_each(out["customers"])), message)
    if dropped:
        out["quotes_dropped"] = dropped
    return out


def usable(prof: dict | None) -> bool:
    """True when the profile says something: a shell's (stage only) counts, an all-empty one does not."""
    return bool(prof) and any(prof.get(k) for k in empty())


def is_shell(prof: dict | None, sic=None) -> bool:
    """A blank check (SIC 6770) or a profile whose stage is ``shell``: no profile, no peers, no theme (#400)."""
    return str(sic or "").strip() == "6770" or (prof or {}).get("stage") == "shell"


# A company suffix dropped before two names are compared ("Apple Inc." and "Apple" are one counterparty).
_SUFFIX = re.compile(r"(?:[\s,]+|(?<=\bco)\.)(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|llc|lp|l\.p|ag|sa|s\.a|"
                     r"nv|n\.v|se|gmbh|holdings?|group)\.?$", re.I)


#: "S.A. de C.V.", "SA De CV", "S.A.P.I. de C.V.", "S.A.B. de C.V.", "S. de R.L. de C.V." at the end of a name.
_MEXICAN = re.compile(r"[\s,]+s\.?\s*(?:a\.?\s*(?:p\.?\s*i\.?\s*|b\.?\s*)?|de\s+r\.?\s*l\.?\s*)de\s+c\.?\s*v\.?\s*$")


def resolve_key(name: str) -> str:
    """The key two spellings of one company share: lower case, accents and punctuation folded, legal suffixes dropped.

    It only decides "the same name" inside one profile (the chunk merge's union). Resolving a name to a spine issuer
    is #410's resolver."""
    s = "".join(c for c in unicodedata.normalize("NFKD", str(name or "")) if not unicodedata.combining(c))
    s = re.sub(r"\s+", " ", s.strip().lower())
    s = _MEXICAN.sub("", s.replace("&", " and "))
    prev = None
    while prev != s:
        prev = s
        s = _SUFFIX.sub("", s).strip(" .,")
    s = re.sub(r"[^\w ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# ── the board's attribute rows ──────────────────────────────────────────────

def to_attributes(prof: dict | None) -> dict[str, list[str]]:
    """The ``config.PROFILE_FIELDS`` lists the board filters and the current similarity read (until Step 2).

    products / end_markets: the union over segments; business_model: the enum; customer_types: the customers' types;
    value_chain_role: the channel; keywords: the keywords."""
    p = prof or {}

    def union(key):
        out = []
        for s in p.get("segments") or []:
            for v in s.get(key) or []:
                if v not in out:
                    out.append(v)
        return out[:MAX_LIST]

    def one(v):
        return [v] if v else []

    types = []
    for c in p.get("customers") or []:
        if c.get("type") and c["type"] not in types:
            types.append(c["type"])
    return {"products": union("products"), "end_markets": union("end_markets"),
            "business_model": one(p.get("business_model")), "customer_types": types,
            "value_chain_role": one(p.get("channel")), "keywords": list(p.get("keywords") or [])}


# ── chunks ──────────────────────────────────────────────────────────────────

# A text up to CHUNK_MAX characters is one call. A longer one is cut at its headings into chunks of at most CHUNK_MAX;
# a section that is itself longer (an overrun with no heading) is cut into fixed WINDOW-character windows.
CHUNK_MAX = 60_000
WINDOW = 40_000

_SMALL = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with", "&", "-"}


def _is_heading(line: str) -> bool:
    """A line that reads as a heading: short, no closing punctuation, every word capitalised but the small ones.

    The same family of headers the Value Chain splitter cuts Item 1 on (``ITEM 1. BUSINESS``), widened to the
    sub-headings inside Item 1 (``Building Technologies``)."""
    s = (line or "").strip()
    if not (3 <= len(s) <= 100) or s[-1] in ".;,:?!" or not re.search(r"[A-Za-z]", s):
        return False
    words = s.split()
    if len(words) > 12 or not words[0][:1].isupper() and not words[0][:1].isdigit():
        return False
    for w in words:
        core = w.strip("()\"'.,—–-")
        if not core or core.lower() in _SMALL or not core[0].isalpha():
            continue
        if not core[0].isupper():
            return False
    return True


def _sections(text: str) -> list[str]:
    cuts, pos = [], 0
    for line in text.splitlines(keepends=True):
        if pos and _is_heading(line):
            cuts.append(pos)
        pos += len(line)
    bounds = [0, *cuts, len(text)]
    return [text[a:b] for a, b in zip(bounds, bounds[1:]) if b > a]


def split_chunks(text: str) -> list[str]:
    """``text`` as the chunks the writer reads, in order; joined they are ``text`` again."""
    text = text or ""
    if len(text) <= CHUNK_MAX:
        return [text]
    out, cur = [], ""
    for sec in _sections(text):
        if len(sec) > CHUNK_MAX:
            if cur:
                out.append(cur)
                cur = ""
            out += [sec[i:i + WINDOW] for i in range(0, len(sec), WINDOW)]
        elif len(cur) + len(sec) > CHUNK_MAX:
            out.append(cur)
            cur = sec
        else:
            cur += sec
    if cur:
        out.append(cur)
    return out


# ── merge (avo's amendment 1) ───────────────────────────────────────────────

def _union_parties(profs, key: str, with_share: bool) -> list[dict]:
    by: dict[str, dict] = {}
    for _i, p, _n in profs:
        for c in p.get(key) or []:
            k = resolve_key(c.get("name"))
            if not k:
                continue
            row = by.setdefault(k, {"name": c["name"], "type": "", "quote": "", "parent": "", "public": None,
                                    **({"share": None} if with_share else {})})
            row["type"] = row["type"] or c.get("type") or ""
            row["quote"] = row["quote"] or c.get("quote") or ""
            row["parent"] = row["parent"] or c.get("parent") or ""
            if row["public"] is None:           # False is an answer; only None means no chunk said anything
                row["public"] = c.get("public") if isinstance(c.get("public"), bool) else None
            if with_share and c.get("share") is not None:
                # The newest year's share first (v3e), then the larger; a share with no year ranks below a dated one.
                new, old = (c.get("share_year") or 0, c["share"]), (row.get("share_year") or 0, row["share"] or 0.0)
                if row["share"] is None or new > old:
                    row["share"] = c["share"]
                    row.pop("share_year", None)
                    if c.get("share_year"):
                        row["share_year"] = c["share_year"]
    return list(by.values())[:MAX_LIST]


#: Shares that add up to this much still read as one breakdown, rounded.
SHARES_FULL = 1.01


def _union_segments(profs) -> list[dict]:
    by: dict[str, dict] = {}
    weight: dict[str, float] = {}
    length: dict[str, int] = {}
    for _i, p, n in profs:
        seen: set[str] = set()              # two rows of one chunk under one name add up, over one chunk length
        for s in p.get("segments") or []:
            k = resolve_key(s.get("name")) or s.get("name", "").lower()
            row = by.setdefault(k, {"name": s["name"], "share": None, "source": "text", "products": [],
                                    "end_markets": []})
            for f in ("products", "end_markets"):
                row[f] += [v for v in s.get(f) or [] if v not in row[f]]
            if s.get("share") is not None:
                weight[k] = weight.get(k, 0.0) + float(s["share"]) * n
                length[k] = length.get(k, 0) + (0 if k in seen else n)
                seen.add(k)
    # A share is of the company's revenue, so shares that cover only part of it stay as the report gives them (avo
    # 22 Dec 2026; #2266 LA1-M1-r). Above 1 the chunks hold several breakdowns: scaled to 1, a longer chunk more.
    share = {k: w / length[k] for k, w in weight.items() if length[k]}
    total = sum(weight.values())
    if sum(share.values()) > SHARES_FULL:
        share = {k: w / total for k, w in weight.items()}
    for k, v in share.items():
        by[k]["share"] = round(v, 4)
    return list(by.values())[:MAX_LIST]


def merge_chunks(chunks: list[tuple[dict | None, int]]) -> tuple[dict | None, dict]:
    """One profile from the chunks' ``(profile, chunk length)``, and per field where its value came from.

    summary: the first chunk's. segments: the first chunk with a segment whose ``source`` is ``table``, else the union
    by name with each share weighted by its chunk's length, scaled down when they sum above 1. customers / suppliers /
    named_competitors: the union by resolved name. Enum fields: the longest chunk that has a value. keywords: the
    union, the most frequent first (then first seen), capped at 15. An unusable chunk is left out; none usable is
    ``(None, {})``.
    """
    profs = [(i, p, int(n)) for i, (p, n) in enumerate(chunks) if usable(p)]
    if not profs:
        return None, {}
    if len(profs) == 1:
        i, p, _n = profs[0]
        return dict(p), {f: f"chunk:{i}" for f in empty() if p.get(f)}

    out, labels = empty(), {}
    for i, p, _n in profs:
        if p.get("summary"):
            out["summary"], labels["summary"] = p["summary"], f"chunk:{i}"
            break
    table = next(((i, p) for i, p, _n in profs if any(s.get("source") == "table" for s in p.get("segments") or [])),
                 None)
    if table is not None:
        out["segments"], labels["segments"] = list(table[1]["segments"]), f"table:chunk:{table[0]}"
    else:
        out["segments"], labels["segments"] = _union_segments(profs), "union"
    out["customers"] = _no_stand_ins(_one_each(_union_parties(profs, "customers", with_share=True)))
    out["suppliers"] = _union_parties(profs, "suppliers", with_share=False)
    named: dict[str, str] = {}
    for _i, p, _n in profs:
        for name in p.get("named_competitors") or []:
            named.setdefault(resolve_key(name), name)
    out["named_competitors"] = [v for k, v in named.items() if k][:MAX_LIST]
    for f in ("customers", "suppliers", "named_competitors", "keywords"):
        labels[f] = "union"
    longest = sorted(profs, key=lambda x: (-x[2], x[0]))
    for f in ENUM_FIELDS:
        for i, p, _n in longest:
            if p.get(f):
                out[f], labels[f] = p[f], f"chunk:{i}"
                break
    count: dict[str, int] = {}
    first: dict[str, int] = {}
    for _i, p, _n in profs:
        for k in p.get("keywords") or []:
            count[k] = count.get(k, 0) + 1
            first.setdefault(k, len(first))
    out["keywords"] = sorted(count, key=lambda k: (-count[k], first[k]))[:MAX_KEYWORDS]
    dropped = sum(int(p.get("quotes_dropped") or 0) for _i, p, _n in profs)
    if dropped:
        out["quotes_dropped"] = dropped         # what :func:`check` emptied, over every chunk (#2354)
    return out, labels
