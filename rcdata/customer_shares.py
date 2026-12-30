"""One company's customers with a share of its revenue that two sources agree on (#2928): the question
``company.customers`` and the comparison of its answer with the filing's tags and the data vendor's rows.

The model is shown only the text around each percentage that stands near a customer or sales word (:func:`evidence`), never
a tagged customer, and says what each percentage is of (:data:`SYSTEM`). :func:`confirmed` then keeps a share only when the
filing's own XBRL tag or the vendor's customer row (Compustat, ``wrds/segments``) gives the same figure, so a model's
misreading alone reaches no board.

Tried on 505 companies (27 Dec 2026). On the 259 whose answers no rule was written from, 2 of 114 such shares were not in
the blind reader's key. On 100 further companies 6 of 180 were wrong, each of a part of revenue that the filing tags as
revenue, and 2 disputed. Another wording of :data:`SYSTEM` is another trial and another :data:`PROMPT_VERSION`.
"""
from __future__ import annotations

import json
import re
from datetime import date

from .sec_locator import strip_fence

PROMPT_VERSION = "company.customers-1"

SYSTEM = """You read excerpts from one company's annual report. Each excerpt has a percentage near words about customers or sales.
Return ONE JSON object: {"statements": [ ... ]}. One statement for each percentage that says how much came from a customer
or from customers. Copy what the text says; calculate nothing. Give the newest fiscal year's figure only. When a sentence lists
several years, or several customers for several years, match each figure to its year in the order the text gives them.

Each statement:
{"quote": the sentence or table row with the percentage, copied, at most 300 characters,
 "heading": for a table row, the words above the table that say what its percentages are of, copied; otherwise "",
 "percent": the number as written, for example 17.2,
 "party": the name as written; without a name the text's own label ("Customer A"), or "unnamed 1", "unnamed 2" in order,
 "party_is": "one customer" | "several together" | "kind or channel" | "region" | "own unit" | "not a customer",
 "of": "total revenue" | "part of revenue" | "receivables" | "other",
 "of_words": the words that name what the percentage is of, copied ("of our Chemicals Segment's net sales"),
 "period": "full year" | "part of a year" | "a date",
 "year": the fiscal year the percentage is for, as a number}

party_is: "one customer" is one company (also with "and its affiliates"), one government, one agency, one programme such as
Medicare, one fund that pays the company fees, or one single distributor, mining pool or partner, named or not ("our U.S.
distributor", "one mining pool operator"). "several together" is one percentage for two or more customers. "kind or channel" is a
type of customer, payer, industry, sales channel, product or revenue line (distributors, dealers, Medicaid, self-pay). "own unit" is
the company's own subsidiary, segment, controlled entity or a business it bought. "not a customer" is one that sells for the company or to it
(a sales representative, an agent paid a commission, a supplier).
of: "total revenue" is the whole company's revenue, net sales, turnover or operating revenue. "part of revenue" is a segment, product,
country or one kind of revenue such as product or lease revenue; it is also a percentage of the revenue of a subsidiary, when the
sentence speaks of that subsidiary's customers. "other" is premiums, rent, volume, passengers, purchases, orders or backlog.
"A and B accounted for 12% and 10%" gives two statements. "Three customers accounted for 40%" gives one, several together. When a table
splits one customer over several rows and has a total row for it, give the total row only.
No such percentage in the excerpts: {"statements": []}."""

# ── the evidence ────────────────────────────────────────────────────────────────────────────────────────────────

#: Characters kept before and after a percentage, how near a customer or sales word must stand, the longest excerpt (the
#: longest seen in 600 companies had 4,426) and the most sent.
BEFORE, AFTER, NEAR_WORD, MAX_EXCERPT, MAX_EVIDENCE = 450, 250, 250, 6_000, 12_000
_CUSTOMER_WORD = re.compile(
    r"customers?\b|clients?\b|receivable|distributor|pay[oe]rs?\b|charterer|licensee|tenant|partners?\b"
    r"|wholesaler|concentrat|accounted for|largest|major|significant"
    r"|(?:of|in) (?:our |its |the |total |net |consolidated |annual |operating )*(?:revenues?|sales)\b", re.I)
_PERCENT = re.compile(r"\d+(?:[.,]\d+)?\s*(?:/\s*)?(?:%|per\s?cent\b)", re.I)


def evidence(messages: list[str]) -> str:
    """The text around each percentage near a customer or sales word, repeats dropped, in filing order; "" when none.

    Over :data:`MAX_EVIDENCE` the excerpts that name no customer go first, the last of them before the others."""
    seen: set[str] = set()
    out: list[tuple[bool, str]] = []
    for body in messages:
        spans: list[list[int]] = []
        for m in _PERCENT.finditer(body):
            if not _CUSTOMER_WORD.search(body[max(0, m.start() - NEAR_WORD):m.end() + NEAR_WORD]):
                continue
            a, b = max(0, m.start() - BEFORE), min(len(body), m.end() + AFTER)
            if spans and a <= spans[-1][1] and b - spans[-1][0] <= MAX_EXCERPT:
                spans[-1][1] = b
            else:
                spans.append([a, b])
        for a, b in spans:
            text = re.sub(r"[^\S\n]+", " ", re.sub(r"\s*\n\s*", "\n", body[a:b])).strip()
            figures = {re.sub(r"\s+", " ", body[max(a, m.start() - 60):m.end()]) for m in _PERCENT.finditer(body, a, b)}
            if not figures <= seen:
                seen |= figures
                out.append((bool(re.search(r"customers?\b|clients?\b", text, re.I)), text))
    size = sum(len(t) for _c, t in out)
    for i in sorted(range(len(out)), key=lambda i: (out[i][0], -i)):
        if size <= MAX_EVIDENCE:
            break
        size -= len(out[i][1])
        out[i] = (out[i][0], "")
    return "\n---\n".join(t for _c, t in out if t)


def message(name: str, year_end: date | None, text: str) -> str:
    return (f"Company: {name}\nNewest fiscal year: {f'the one that ended {year_end}' if year_end else 'not known'}\n\n"
            f"Excerpts:\n{text}")


def parse(raw: str) -> dict | None:
    """``{"statements": [...]}``, or None for a reply that is no such object."""
    try:
        data = json.loads(strip_fence(raw))
    except ValueError:
        return None
    rows = data.get("statements") if isinstance(data, dict) else None
    return {"statements": [r for r in rows if isinstance(r, dict)]} if isinstance(rows, list) else None


# ── what a name is ──────────────────────────────────────────────────────────────────────────────────────────────

LABEL, LETTERED, NAMED = 0, 1, 2
_COUNT = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "ii", "iii", "iv")
#: Words that name no one: a party of only these is a label.
_PLAIN = {*_COUNT, "unnamed", "customer", "customers", "client", "clients", "the", "our", "its", "an", "third", "related",
          "party", "single", "largest", "major", "significant", "top", "key", "external", "other", "another", "first",
          "second", "fourth", "fifth", "1st", "2nd", "3rd", "4th", "5th", "licensee", "licensees", "distributor",
          "distributors", "payor", "partner", "wholesale", "wholesaler", "retail", "commercial", "individual", "this", "of",
          "no", "number", "tenant", "charterer", "unaffiliated"}
_FORMS = {"inc", "corp", "corporation", "company", "co", "ltd", "limited", "llc", "plc", "the", "and", "of", "group", "sa",
          "ag", "member"}
_GROUP = re.compile(r"\b(?:customers|clients|distributors|others?|various|aggregate|total|top (?:two|three|five|ten|\d+))\b"
                    r"|\brange\b|^(?:no|any|each)\b", re.I)


def _words(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", str(name).lower()) if w not in _FORMS}


def rank(name: str) -> int:
    """:data:`LABEL` for "unnamed 1" or "largest customer", :data:`LETTERED` for "Customer A", :data:`NAMED` for a name."""
    w = re.findall(r"[a-z0-9]+", str(name).lower())
    if re.match(r"(?:an?|one|our|the|this|another)\s.*\b(?:customer|client|distributor)$", str(name).strip(), re.I):
        return LABEL                    # "an Integrated Memory customer"
    if any(x not in _PLAIN and len(x) > 1 and not x.isdigit() for x in w):
        return NAMED
    lettered = len(w) > 1 and w[0] not in ("unnamed", "one", "a") and (
        len(w[-1]) == 1 or w[-1].isdigit() or w[-1] in _COUNT)
    return LETTERED if lettered else LABEL


def _alike(a: str, b: str) -> bool:
    """One name or label in two spellings: "ZIM" and "ZIM Integrated Shipping Services", "CMACGM" and "CMA CGM"."""
    if a.lower() == b.lower() or rank(a) != NAMED or rank(b) != NAMED:
        return a.lower() == b.lower()
    x, y = ("".join(re.findall(r"[a-z0-9]+", n.lower())) for n in (a, b))
    return bool((_words(a) - _PLAIN) & (_words(b) - _PLAIN)) or (min(len(x), len(y)) >= 4 and (x in y or y in x))


def same_name(a: str, b: str) -> bool:
    """One is the other's name, whole or shortened ("Kami", "Kami Vision Incorporated"); not two agencies of one
    government."""
    x, y = _words(a), _words(b)
    return a.lower() == b.lower() or (rank(a) == rank(b) == NAMED and bool(x and y) and (x <= y or y <= x))


def _one_party(a: str, b: str, one_sentence: bool = False) -> bool:
    """Whether two names of one figure may be one party: not two labels in one sentence, and not two different names, or
    two different letters."""
    x, y = rank(a), rank(b)
    if x != y or a.lower() == b.lower():
        return True
    return not one_sentence if x == LABEL else same_name(a, b)


def _one_name(a: str, b: str) -> bool:
    """:func:`_one_party`, also for a name a tag runs together ("Lipsey's", "Lipseys")."""
    x, y = ("".join(re.findall(r"[a-z0-9]+", n.lower())) for n in (a, b))
    return _one_party(a, b) or (min(len(x), len(y)) >= 5 and (x in y or y in x))


# ── the text's shares ───────────────────────────────────────────────────────────────────────────────────────────

#: Two figures this close are one share: the rounding of a percent.
NEAR = 0.0065
YEAR_DAYS = 31
TOTAL, ONE, PART = "total revenue", "one customer", "part of revenue"
_FAMILY = re.compile(r"\band (?:its|their|other)? ?(?:affiliate|subsidiar|related|consolidated)", re.I)
_FIGURE = re.compile(r"\d+(?:[.,]\d+)?")


_MANY_CUSTOMERS = re.compile(r"^(?!one of\b).*\b(?:customers|clients)\b|^(?!one of\b).*\b(?:top|largest)\b.*\b(?:partners|distributors|wholesalers|retailers)\b", re.I)


def _one_family(party: str) -> bool:
    """One customer with its own companies ("Amazon Inc. and its affiliated entities"); not two customers with theirs (TRIP:
    "Booking (and its subsidiaries) and Expedia (and its subsidiaries)", 21% together), nor a group with theirs. A list after
    "including" is of its own companies."""
    m = _FAMILY.search(party)
    if m is None or _MANY_CUSTOMERS.search(party[:m.start()]):
        return False
    own = re.sub(rf",?\s*{_FAMILY.pattern}\w*", "", re.split(r"\bincluding\b", party, flags=re.I)[0], flags=re.I)
    return not re.search(r"\band\b|[,;](?!\s*(?:inc|ltd|limited|llc|llp|lp|corp|corporation|co|na|nv|sa|se|ag|plc|gmbh)\b)\s*\w",
                         own.replace(".", ""), re.I)


def _near(a: float, b: float) -> bool:
    return abs(a - b) <= NEAR


def _short_for(a: str, b: str) -> bool:
    """One name is the other's initials, with or without the country before it: "USMS" and "United States Marshals Service",
    "ICE" and "United States Immigration and Customs Enforcement", "BOP" and "Federal Bureau of Prisons". "SMS" is not USMS."""
    for short, name in ((a, b), (b, a)):
        short, name = re.sub(r"^the ", "", short.strip(), flags=re.I), name.lower()
        country = r"^(?:the )?(?:united states|u\.s\.|us|federal) "
        for whole in (name, re.sub(country, "", name), re.sub(country + "department of ", "", name)):
            words = re.findall(r"[a-z0-9]+", whole)
            if re.fullmatch(r"[A-Z]{3,}", short) and len(words) > 1 and any(
                    "".join(w[0] for w in words if w not in skip).startswith(short.lower())
                    for skip in ((), ("and", "of", "the"), ("and", "for", "of", "the"))):
                return True
    return False


def _numbered(name: str) -> str:
    """"Customer One" as "customer 1"."""
    return " ".join(str(_COUNT.index(w) + 1) if w in _COUNT[:10] else w for w in re.findall(r"[a-z0-9]+", name.lower()))


def _same_party(own: str, own_quote: str, name: str, quote: str) -> bool:
    """Whether a profile's customer and the party of a confirmed share of the same figure are one: :func:`_one_party`, one
    number in two spellings, a name and its initials, or two alike names of one sentence ("Florida DOT", "Florida
    Department of Transportation")."""
    a, b = (re.sub(r"\s+", "", q).lower() for q in (own_quote, quote))
    return (_one_party(own, name) or _numbered(own) == _numbered(name) or _short_for(own, name)
            or (own.lower() not in own_quote.lower()        # "General Motors and General Dynamics each ..." are two
                and min(len(a), len(b)) >= 20 and (a in b or b in a) and rank(own) == rank(name) == NAMED and _alike(own, name)))


def one_figure(own: dict, share: dict) -> bool:
    """Whether a profile's customer ``own`` (``{name, share, quote}``) is the party of the confirmed ``share``: the same
    figure, no other party (:func:`_same_party`), and the profile's figure not read off a sentence about receivables only.
    A named customer takes a label's share only when its own quote holds both its name and the figure, not a bound: who the
    label is would otherwise rest on the profile alone."""
    name, quote, party = str(own.get("name") or "").strip(), str(own.get("quote") or ""), str(share["name"])
    if not name or not isinstance(own.get("share"), (int, float)) or not _near(own["share"], share["share"]):
        return False
    if not _same_party(name, quote, party, str(share.get("quote") or "")):
        return False
    if rank(name) == NAMED != rank(party):
        figures = [f for f in re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|percent)", quote) if not _bound(f, quote)]
        if not (_words(name) - _PLAIN) & _words(quote) or not any(_near(float(f) / 100, share["share"]) for f in figures):
            return False
    return not re.search(r"receivable", quote, re.I) or bool(re.search(r"revenue|sales", quote, re.I))


def _bound(figure: str, quote: str) -> bool:
    """The figure is given as a bound ("more than 10%", "10% or more"); "approximately 23%" is a figure. Read without
    blanks, because a filing's text may split a word ("g reater than 3 %")."""
    q = re.sub(r"\s+", "", quote).lower()
    return bool(re.search(r"(?:(?:more|greater|less|higher|lower|larger)than|over|under|exceed(?:s|ed|ing)?|above|below"
                          rf"|atleast|upto|atmost|inexcessof|<|>)(?:approximately|about)?{figure}(?!\d)", q)
                or re.search(rf"(?<![\d.]){figure}(?:%|percent)or(?:more|greater|less|higher)", q))


def _year(s: dict) -> int | None:
    return int(s["year"]) if re.fullmatch(r"[0-9]{4}", str(s.get("year") or "")) else None


def _years(statements: list[dict], year_end: date | None) -> set[int | None]:
    """The fiscal years a share may be for: the newest one stated, when it can be the report's own. A fiscal year is named
    for the year it ends in, or, ending early in a year, for the one before."""
    newest = max((y for y in map(_year, statements) if y and 1990 < y < 2100), default=None)
    if year_end is None:
        return {newest}
    allowed = {year_end.year, *([year_end.year - 1] if year_end.month <= 5 else [])}
    return {newest} if newest in allowed else allowed


def _cut_list(party: str, quote: str) -> bool:
    """The sentence began before its party: "ICE and the U.S. Marshals Service, accounted for 66.6%" cut after "U.S." gives the
    last of the list the share of all. So a second source must name a party directly followed by ", accounted for": its figure
    alone confirms nothing (:func:`confirmed`)."""
    return rank(party) == NAMED and not re.search(r"customer|client", party, re.I) and bool(re.match(
        rf"{re.escape(party)}\s*,\s*(?:accounted|represent|compris|contribut)", quote.strip(), re.I))


def _stated(statements: list[dict], year_end: date | None, whole: list[dict]) -> list[dict]:
    """``{name, share, quote, heading}`` of the statements that give one customer's share of the newest year's revenue.

    ``whole`` are the rows (:func:`_tagged`) of the shares the filing tags as of all its revenue: a share the sentence gives
    "of our oil and gas revenue" counts when the filing tags that customer so, and not when another one has the figure."""
    years, out = _years(statements, year_end), []
    for s in statements:
        party, quote, m = str(s.get("party") or "").strip(), str(s.get("quote") or ""), _FIGURE.search(str(s.get("percent") or ""))
        if m is None:
            continue
        share, figure, year = float(m[0].replace(",", ".")) / 100, re.escape(m[0]), _year(s)
        one = s.get("party_is") == ONE or (s.get("party_is") == "several together" and _one_family(party))
        if not one or not 0 < share <= 1 or s.get("period") == "part of a year" or no_party(party, share):
            continue
        if s.get("of") == PART:
            if re.search(r"\bsegment\b", str(s.get("of_words") or ""), re.I):
                continue                # CETX: "27% of sales for that segment and 14% of consolidated revenues", tagged 27%
            if any(_near(share, w["share"]) and _one_name(party, w["name"]) for w in whole):
                out.append((True, party, share, s))
        elif (s.get("of") == TOTAL and not _bound(figure, quote) and (year is None or year in years)
              and re.search(rf"(?<![\d.]){figure}(?!\d)", quote)):
            out.append((False, party, share, s))
    out.sort(key=lambda x: x[0])                        # the shares of the whole first
    return [{"name": party, "share": share, "quote": str(s.get("quote") or ""), "heading": str(s.get("heading") or "").strip(),
             "cut": _cut_list(party, str(s.get("quote") or ""))} for _part, party, share, s in out]


def _one_figure(rows: list[dict]) -> list[dict]:
    """One share for a party the text gives several: a table's total, else the sum of its rows; two sentences that differ
    leave the share out (``disputed``)."""
    out, done = [], set()
    for r in rows:
        if id(r) in done:
            continue
        mine = [o for o in rows if o is r or (rank(r["name"]) != LABEL and same_name(r["name"], o["name"]))]
        done |= {id(o) for o in mine}
        if len(mine) > 1:
            top = max(mine, key=lambda o: o["share"])
            rest = sum(o["share"] for o in mine) - top["share"]
            if re.search(r"\bcustomers?\b|\bclients?\b", r["name"], re.I) and rank(r["name"]) == NAMED \
                    and abs(rest - top["share"]) > 0.011:
                out += mine             # "Contract Mining customer" twice in a table is two
                continue
            in_table = all(o["heading"] or not re.search(r"\b(?:accounted|represented|comprised|contributed)\b", o["quote"])
                           for o in mine)
            if abs(rest - top["share"]) <= 0.011:
                r = top
            elif in_table and rest + top["share"] <= 1:
                r = {**top, "share": round(rest + top["share"], 4)}
            else:
                r = {**top, "disputed": True}
        out.append(r)
    return out


# ── the two other sources ───────────────────────────────────────────────────────────────────────────────────────

#: A tagged concentration of something other than who buys. A filer's own type ("mpt:OperatorConcentrationRiskMember") counts.
_OTHER_RISK = re.compile(r"Supplier|Vendor|Product|Geographic|Credit|Lender|Liabilit", re.I)
#: A benchmark that names one kind of revenue ("regn:GrossProductRevenueMember"); SalesRevenueNet is a total.
_PART_MEMBER = re.compile(r"Product|Gross|Segment|Rental|Lease|License|Royalt|Service|Goods|Cost|Purchase", re.I)


def _tagged(facts: list[dict], year_end: date | None) -> list[dict]:
    """``{name, share, whole}`` of the newest period's tagged shares of revenue (``ixbrl.customer_facts``); ``whole`` when
    nothing in the tag says it is of a part, of another period or of a group."""
    facts = [f for f in facts if 0 < f["share"] <= 1 and f["benchmark"] == "revenue"
             and not str(f["type"]).endswith("SupplierConcentrationRiskMember")]
    newest = max((f["end"] for f in facts), default=None)
    if newest is None or (year_end and abs((date.fromisoformat(newest) - year_end).days) > YEAR_DAYS):
        return []
    return [{"name": f["customer"], "share": f["share"], "source": "tag",
             "whole": f["year_long"] and not f["other"] and not _OTHER_RISK.search(str(f["type"]))
             and not _PART_MEMBER.search(str(f["benchmark_member"]).split(":")[-1]) and not _GROUP.search(f["customer"])}
            for f in facts if f["end"] == newest]


#: A row its own source calls no customer: Compustat's market segments and regions, and a member of the SEC's own lists of
#: places, which names no company ("srt:NorthAmericaMember").
NO_CUSTOMER_TYPES = ("MARKET", "GEOREG")
NO_CUSTOMER_MEMBERS = ("country:", "stpr:", "srt:")
#: Compustat's word for a customer whose name the filing withholds.
NOT_REPORTED = "not reported"
#: Real estate investment trusts: Compustat's customer amounts are a tenant's yearly base rent there, not revenue (PINE).
REIT_SIC = "6798"
#: A vendor or supplier without its name, which some filers tag on the customers' axis: "Vendor A", "Two Supplier".
_VENDOR = re.compile(r"(?:(?:first|second|third|one|two|three|major)\s+)*(?:vendor|supplier)s?"
                     r"(?:\s+(?:[a-z]|\d+|one|two|three|four|five))?", re.I)
#: The most customers of a company that are compared, the biggest first.
MAX_LISTED = 15
_MANY = (r"(?:(?:[2-9]|\d\d+)|two|three|four|five|six|seven|eight|nine|ten|twenty|top|all|other|no|primary|principal|major|"
         r"largest|third[- ]party|unrelated|single|several|certain|significant|key|various)")
#: "10 Customers", "Top Five Customer", "Three Largest Clearing Members", "No Single Customer", "Customers". A tag's
#: "Two Customer" is the second one and "Top Customer" is one, no group.
_GROUP_NAME = re.compile(
    rf"(?:our\s+|the\s+)?(?:{_MANY}\s+)*(?:clearing\s+)?(?:customers|clients|distributors|wholesalers|retailers|suppliers"
    rf"|vendors|members)|(?:(?:top|all)\s+(?:{_MANY}\s+)+|no\s+(?:{_MANY}\s+)*)(?:customer|client|supplier|vendor|member)", re.I)
_THRESHOLD_NAME = re.compile(r"(?:any\s+|no\s+)?single\s+(?:largest\s+)?customer", re.I)
#: Words that name a kind of customer or a sales channel, and the words beside them. A name of only these is no party
#: ("Managed Care"); of several words it needs one of the first list ("Direct Energy" is a company).
_KINDS = frozenset(
    "distributors wholesalers wholesale retail retailers resellers dealers brokers stores pharmacies chains channel channels "
    "online consumer commercial residential industrial governments governmental public private sector state local patients "
    "patient managed medicare insurance payor payors payer payers contracted non-contracted noncontracted hospitals clinics "
    "institutions subcontractors contractors oem oems manufacturers users b2b b2c other others reported sales income "
    "entities agencies compensation infrastructure defense aerospace financial domestic".split())
_KIND_WORDS = frozenset(
    "all various and or of the to non revenue revenues services products customers clients distribution convenience grocery "
    "drugstore drug direct indirect partners digital marketplace enterprise enterprises business businesses consumers "
    "companies self pay care advantage workers workers' worker's third party third-party healthcare health education "
    "telecommunications transportation manufacturing energy original equipment manufacturer end not pharmaceutical "
    "aviation automotive medical construction restaurants food service foreign government".split())
#: A government programme that pays by itself is a payer the filings name as a customer.
_PROGRAMMES = frozenset({"medicare", "medicaid", "government", "governments"})


def no_party(name: str, share: float | None = None) -> bool:
    """Whether ``name`` is a group ("10 Customers") or a kind of customer ("Managed Care", "Distributors"), no one party.

    "Single Customer" is a threshold's tag up to 10% ("no single customer accounted for more than 2%"), a customer above."""
    name = re.sub(r"\s+", " ", str(name or "")).strip(" .")
    words = {w for w in re.split(r"[\s,/&()]+", name.lower()) if w} - {"the", "our"}
    if _GROUP_NAME.fullmatch(name) or (_THRESHOLD_NAME.fullmatch(name) and (share or 0) <= 0.1):
        return True
    return (bool(words) and words <= _KINDS | _KIND_WORDS and (len(words) == 1 or bool(words & _KINDS))
            and not words <= _PROGRAMMES)


def day(value) -> date | None:
    return date.fromisoformat(str(value)[:10]) if value else None


def listed(rows: list[dict], year_end: date | None, sic: str = "") -> list[tuple[str, float]]:
    """``(name, share of revenue)`` of the newest year's rows of ``customer_share``, newest period first
    (``read.customers``' order); none when that year is not the report's own.

    Compustat dates a 52-week filer's year at the month's end, hence :data:`YEAR_DAYS`; the filing's own share wins over its.
    Its unnamed customers are "One customer", or "Customer 1", "Customer 2", from a share of 10% on. A REIT's Compustat
    share is a rent and left out."""
    newest = day(rows[0].get("period_end")) if rows else None
    if newest is None or (year_end and abs((newest - year_end).days) > YEAR_DAYS):
        return []
    rows = [r for r in rows if r.get("period_end") and abs((newest - day(r["period_end"])).days) <= YEAR_DAYS
            and str(r.get("customer_type") or "").strip().upper() not in NO_CUSTOMER_TYPES
            and not str(r.get("member") or "").startswith(NO_CUSTOMER_MEMBERS)]
    rows.sort(key=lambda r: r.get("source") != "sec/filings")
    of_sales = [r for r in rows if r.get("benchmark") == "revenue" and isinstance(r.get("share"), float)
                and not (sic == REIT_SIC and r.get("source") != "sec/filings")]

    def unnamed(r: dict) -> bool:
        return str(r.get("customer")).strip().lower() == NOT_REPORTED

    share = {str(r.get("customer")): r["share"] for r in reversed(of_sales) if not unnamed(r)}
    names = [n for n in dict.fromkeys(str(r.get("customer")) for r in rows if not unnamed(r))
             if not no_party(n, share.get(n)) and not _VENDOR.fullmatch(n)]
    withheld = [r["share"] for r in of_sales if unnamed(r) and r["share"] >= 0.1]
    for i, x in enumerate(withheld, 1):
        label = f"Customer {i}" if len(withheld) > 1 else "One customer"
        if label not in share:
            share[label] = x
            names.append(label)
    return [(n, round(share[n], 3)) for n in list(dict.fromkeys(names))[:MAX_LISTED] if n in share]


# ── the comparison ──────────────────────────────────────────────────────────────────────────────────────────────

def confirmed(statements: list[dict], tags: list[dict], vendor: list[tuple[str, float]],
              year_end: date | None) -> list[dict]:
    """``{name, share, source, quote}`` of each customer whose share the text and a second source give alike.

    ``statements`` are the model's (:func:`parse`), ``tags`` every customer share the filing tags
    (``ixbrl.customer_facts``), ``vendor`` the company's other rows (:func:`listed`). ``source`` is ``text and tag`` or
    ``text and vendor``. The name is the text's, or the second source's where the text has only a label."""
    if year_end is None:
        return []                       # nothing says which year is the newest
    tagged = _tagged(tags, year_end)
    out: list[dict] = []
    for s in _stated(statements, year_end, [t for t in tagged if t["whole"]]):
        twin = next((o for o in out if _near(o["share"], s["share"]) and (o["cut"] == s["cut"] or same_name(o["name"], s["name"]))
                     and _one_party(o["name"], s["name"], o["quote"] == s["quote"])), None)
        if twin is None:
            out.append(s)
            continue
        twin["cut"] = twin["cut"] and s["cut"]
        if rank(s["name"]) > rank(twin["name"]):
            twin["name"] = s["name"]
    out = [{"disputed": False, "source": "", "behind": {"tag": [], "vendor": []}, **o} for o in _one_figure(out)]
    # A vendor's figure that this year's revenue tags hold is the filing's own again. An older year's tag says nothing of this
    # one (KHC: Walmart 21% in 2025 and in 2024, tagged for 2024 only), nor does one of receivables (POWI: Avnet 32% of both).
    own = [t["share"] for t in tags if t["benchmark"] == "revenue"
           and abs((date.fromisoformat(t["end"]) - year_end).days) <= YEAR_DAYS]
    rows = tagged + [{"name": n, "share": x, "source": "vendor", "whole": True} for n, x in vendor
                     if not any(_near(x, y) for y in own)]

    def back(r: dict, by_name: bool) -> bool:
        """Put ``r`` behind the text's share it repeats: one figure, and no other name of the same source behind it yet.
        A row that names another customer of the text is that customer's: its figure confirms no one else's."""
        for o in out:
            others = o["behind"][r["source"]]
            if o["cut"] and not by_name:
                continue
            if not by_name and any(p is not o and same_name(p["name"], r["name"]) for p in out if rank(p["name"]) == NAMED):
                continue
            if _near(o["share"], r["share"]) and (_alike(o["name"], r["name"]) if by_name
                                                  else all(_one_party(n, r["name"]) for n in others)):
                others.append(r["name"])
                o["source"] = o["source"] or f"text and {r['source']}"
                if not by_name and r["whole"] and rank(r["name"]) > rank(o["name"]) and not _GROUP.search(r["name"]) \
                        and not re.search(r"vendor|supplier|reported|lender", r["name"], re.I):
                    o["name"] = r["name"]
                return True
        return False

    left = [r for r in rows if not back(r, by_name=True)]
    for r in sorted(left, key=lambda r: -rank(r["name"])):
        if back(r, by_name=False) or r["source"] != "vendor" or rank(r["name"]) != NAMED:
            continue
        rival = next((o for o in out if same_name(o["name"], r["name"])), None)
        if rival is not None and not rival["source"]:
            rival["disputed"] = True            # the vendor gives this customer another share, and nothing decides
    return [{k: o[k] for k in ("name", "share", "source", "quote")} for o in out if o["source"] and not o["disputed"]]
