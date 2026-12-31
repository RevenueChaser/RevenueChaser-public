"""The inline XBRL of an annual report (10-K, 20-F): revenue by segment, product and country, and major customers.

The facts are the document's own ``ix:nonFraction`` elements and their contexts (``ix:resources``); no taxonomy or
label file is read, so a member's label is its name split into words (``msft:IntelligentCloudMember`` is
"Intelligent Cloud"). Read here:

- **Segment revenue.** A revenue fact (``REVENUE_CONCEPTS``, in that order of preference per member) in a currency
  (the fact's own: an IFRS 20-F reports in EUR, JPY ...) whose context has exactly one dimension besides
  ``ConsolidationItemsAxis = OperatingSegmentsMember``, on one of ``AXES`` (business segment, product or service, geography), for a
  year-long period; only the newest such year of the document (an annual report repeats the years before).
- **Major customers.** ``ConcentrationRiskPercentage1`` whose context names the customer on ``MajorCustomersAxis``
  (whatever ``ConcentrationRiskByTypeAxis`` says: VRTX tags McKesson as a product concentration); the benchmark (revenue, accounts
  receivable) from ``ConcentrationRiskByBenchmarkAxis``; the share as the fraction the fact holds (``scale`` -2 on a
  displayed 12 is 0.12); the newest period only. A share that the numbers show to be of a segment, a product or
  another part of the revenue has the benchmark :data:`PART_OF_REVENUE` (#3086, :func:`_of_a_part`). A share above 1
  is left out (counted), never guessed at.

Numbers as displayed (``number``): the transformation formats of the dot-decimal and comma-decimal kinds and the
zero dash; another format is left out (counted). A fact marked nil is left out.
"""
from __future__ import annotations

import re
from datetime import date
from html.parser import HTMLParser

REVENUE_CONCEPTS = ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                    "RevenueFromContractWithCustomerIncludingAssessedTax", "Revenue")
AXES = {"StatementBusinessSegmentsAxis": "business", "ProductOrServiceAxis": "product",
        "StatementGeographicalAxis": "geographic"}
SHARE_CONCEPT = "ConcentrationRiskPercentage1"
CUSTOMER_AXIS = "MajorCustomersAxis"
TYPE_AXIS = "ConcentrationRiskByTypeAxis"
BENCHMARK_AXIS = "ConcentrationRiskByBenchmarkAxis"
#: The benchmark of a share that is of a part of the company's revenue (:func:`_of_a_part`).
PART_OF_REVENUE = "part of revenue"
#: Axes that may name the part of the revenue a customer's share is of.
BASE_AXES = (*AXES, "SubsegmentsAxis", "CounterpartyNameAxis")
RANGE_AXIS, ENTITY_AXIS = "RangeAxis", "LegalEntityAxis"
#: Shares are tagged as displayed, to a percent or a tenth of one.
SHARE_ROUNDING = 0.0101
#: Contract revenue this near the company's largest revenue lacks only some rent or interest: its segments are the company's.
NEARLY_ALL = 0.9
#: Two shares of one customer further apart than this are two figures: 24 % and 24.5 % may be one, 24 % and 25 % are not.
SAME_SHARE = 0.0051
# A segment may carry a second dimension saying it is an operating segment (PG, PLD, TJX, NEE; #400 WP4), and an
# IFRS 20-F reports in its own currency (SAP in EUR), so the currency is the fact's unit and not always USD.
CONSOLIDATION_AXIS = "ConsolidationItemsAxis"
OPERATING_SEGMENTS = "OperatingSegmentsMember"
_CURRENCY = re.compile(r"[A-Z]{3}")
YEAR_DAYS = (300, 400)
_WORDS = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+")


def local(qname: str | None) -> str:
    return str(qname or "").rsplit(":", 1)[-1]


def label(member: str) -> str:
    """``msft:IntelligentCloudMember`` -> "Intelligent Cloud"; ``country:US`` -> "US"."""
    name = local(member)
    name = name[:-len("Member")] if name.endswith("Member") and len(name) > len("Member") else name
    return " ".join(_WORDS.findall(name)) or name


def number(text: str, fmt: str | None, scale: str | None, sign: str | None) -> float | None:
    """A displayed number as its value, or None for a format this reader does not know."""
    kind = local(fmt).replace("-", "").lower()
    raw = (text or "").strip()
    if kind in ("fixedzero", "zerodash") or (raw in ("-", "—", "–") and kind in ("", "numdotdecimal")):
        value = 0.0
    else:
        digits = raw.strip("()").replace(" ", "").replace(" ", "")
        if kind in ("numdotdecimal", "numcommadecimal", ""):
            if kind == "numcommadecimal":
                digits = digits.replace(".", "").replace(",", ".")
            else:
                digits = digits.replace(",", "")
        else:
            return None
        try:
            value = float(digits)
        except ValueError:
            return None
    try:
        value *= 10 ** int(scale or 0)
    except ValueError:
        return None
    return -value if (sign or "").strip() == "-" else value


def _day(text: str | None) -> date | None:
    try:
        return date.fromisoformat(str(text or "").strip()[:10])
    except ValueError:
        return None


class _Reader(HTMLParser):
    """The contexts, units and numeric facts of one document (tag names arrive lower-cased)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.contexts: dict[str, dict] = {}
        self.units: dict[str, str] = {}
        self.facts: list[dict] = []
        self._ctx: dict | None = None
        self._unit: str | None = None
        self._field: str | None = None
        self._dim: str | None = None
        self._fact: dict | None = None
        self._depth = 0
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        name, a = local(tag), {k: v for k, v in attrs}
        if tag == "ix:nonfraction":
            if self._fact is not None:
                self._depth += 1
                return
            self._fact = {"name": a.get("name"), "context": a.get("contextref"), "unit": a.get("unitref"),
                          "scale": a.get("scale"), "sign": a.get("sign"), "format": a.get("format"),
                          "nil": str(a.get("xsi:nil") or "").lower() == "true"}
            self._depth, self._text = 1, []
        elif name == "context":
            self._ctx = {"id": a.get("id"), "dims": {}, "start": None, "end": None}
        elif name == "explicitmember" and self._ctx is not None:
            self._dim, self._text = a.get("dimension"), []
        elif name in ("startdate", "enddate", "instant") and self._ctx is not None:
            self._field, self._text = name, []
        elif name == "unit":
            self._unit = a.get("id")
        elif name == "measure" and self._unit is not None:
            self._field, self._text = "measure", []

    def handle_data(self, data):
        if self._fact is not None or self._dim is not None or self._field is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        name, text = local(tag), "".join(self._text).strip()
        if tag == "ix:nonfraction" and self._fact is not None:
            self._depth -= 1
            if self._depth == 0:
                self.facts.append({**self._fact, "text": text})
                self._fact = None
        elif name == "explicitmember" and self._dim is not None and self._ctx is not None:
            self._ctx["dims"][self._dim] = text
            self._dim = None
        elif name in ("startdate", "enddate", "instant") and self._field == name and self._ctx is not None:
            self._ctx["start" if name == "startdate" else "end"] = _day(text)
            self._field = None
        elif name == "context" and self._ctx is not None:
            if self._ctx["id"]:
                self.contexts[self._ctx["id"]] = self._ctx
            self._ctx = None
        elif name == "measure" and self._field == "measure" and self._unit is not None:
            self.units.setdefault(self._unit, local(text))
            self._field = None
        elif name == "unit":
            self._unit = None


def _year_long(ctx: dict) -> bool:
    start, end = ctx.get("start"), ctx.get("end")
    return bool(start and end and YEAR_DAYS[0] <= (end - start).days <= YEAR_DAYS[1])


def parse(html: str, counts: dict | None = None) -> tuple[list[dict], list[dict]]:
    """``(segments, customers)`` of one annual report's inline XBRL (empty when it has none)."""
    counts = counts if counts is not None else {}
    reader = _Reader()
    reader.feed(html or "")
    reader.close()
    found: list[tuple[dict, dict, float]] = []
    for f in reader.facts:
        ctx = reader.contexts.get(f["context"] or "")
        if f["nil"] or ctx is None:
            continue
        value = number(f["text"], f["format"], f["scale"], f["sign"])
        if value is None:
            counts["format_unknown"] = counts.get("format_unknown", 0) + 1
            continue
        found.append((f, ctx, value))
    return _segments(found, reader.units), _customers(found, counts)


def _segments(found, units) -> list[dict]:
    best: dict[tuple[str, str], tuple[int, dict]] = {}
    rows = []
    for f, ctx, value in found:
        concept = local(f["name"])
        unit = units.get(f["unit"] or "") or ""
        if concept not in REVENUE_CONCEPTS or not _CURRENCY.fullmatch(unit):
            continue
        dims = {a: m for a, m in ctx["dims"].items()
                if not (local(a) == CONSOLIDATION_AXIS and local(m) == OPERATING_SEGMENTS)}
        if len(dims) != 1:
            continue
        (axis, member), = dims.items()
        if local(axis) not in AXES or not _year_long(ctx):
            continue
        rows.append((ctx["end"], REVENUE_CONCEPTS.index(concept), AXES[local(axis)], member, concept, value, ctx, unit))
    if not rows:
        return []
    newest = max(r[0] for r in rows)
    for end, rank, axis, member, concept, value, ctx, unit in rows:
        if end != newest:
            continue
        key = (axis, member)
        if key not in best or rank < best[key][0]:
            best[key] = (rank, {"axis": axis, "member": member, "label": label(member), "concept": concept,
                                "value": value, "unit": unit, "period_start": ctx["start"], "period_end": end})
    return [row for _, row in sorted(best.values(), key=lambda x: (x[1]["axis"], x[1]["member"]))]


def _benchmark(member: str | None) -> str | None:
    name = label(member or "") if member else None
    if not name:
        return None
    low = name.lower()
    # "Accounts receivable and unbilled revenue" (LBRT) and "cost of revenues" (ZBAO) are no revenue.
    return "accounts_receivable" if "receivable" in low else name if "cost" in low.split() else \
        "revenue" if ("revenue" in low or "sales" in low) else name


def customer_facts(html: str) -> list[dict]:
    """Every customer's share an annual report tags, of any period and base, each with all its context says (#2928):
    ``{customer, share, end, year_long, type, benchmark, benchmark_member, other}``, ready for JSON. ``other`` are the axes
    beside the customer, the risk type and the benchmark. :func:`parse` keeps the newest period's one row a customer."""
    reader = _Reader()
    reader.feed(html or "")
    reader.close()
    rows = []
    for f in reader.facts:
        ctx = reader.contexts.get(f["context"] or "")
        if f["nil"] or ctx is None or ctx["end"] is None or local(f["name"]) != SHARE_CONCEPT:
            continue
        dims = {local(a): m for a, m in ctx["dims"].items()}
        share = number(f["text"], f["format"], f["scale"], f["sign"])
        if CUSTOMER_AXIS not in dims or share is None:
            continue
        member = dims.get(BENCHMARK_AXIS)
        rows.append({"customer": label(dims[CUSTOMER_AXIS]), "share": share, "end": str(ctx["end"]),
                     "year_long": _year_long(ctx), "type": dims.get(TYPE_AXIS), "benchmark": _benchmark(member),
                     "benchmark_member": member,
                     "other": {a: m for a, m in dims.items() if a not in (CUSTOMER_AXIS, TYPE_AXIS, BENCHMARK_AXIS)}})
    return rows


def _plain(member: str) -> str:
    """A member's label without the word "segment", which a filer adds in one place and not in another."""
    return re.sub(r"\s*\bsegments?\b", "", label(member), flags=re.I).strip().lower()


def _part_sizes(found, end: date) -> dict[tuple[str, str], float]:
    """``{(axis, member): its part of the revenue of the year that ended ``end``}`` of the members of :data:`BASE_AXES`
    whose revenue the document tags, each over the whole of its own concept. A concept that is less than
    :data:`NEARLY_ALL` of the company's largest is measured over that one: a segment may hold all of the contract revenue
    and a fifth of the company (#3419)."""
    wholes: dict[str, float] = {}
    parts: dict[tuple[str, str, str], float] = {}
    for f, ctx, value in found:
        concept = local(f["name"])
        if concept not in REVENUE_CONCEPTS or ctx["end"] != end or not _year_long(ctx):
            continue
        dims = [(local(a), m) for a, m in ctx["dims"].items()
                if not (local(a) == CONSOLIDATION_AXIS and local(m) == OPERATING_SEGMENTS)]
        if not dims:
            wholes[concept] = max(wholes.get(concept, 0.0), value)
        elif len(dims) == 1 and dims[0][0] in BASE_AXES:
            key = (concept, dims[0][0], _plain(dims[0][1]))
            parts[key] = max(parts.get(key, 0.0), value)
    largest = max(wholes.values(), default=0.0)
    sizes: dict[tuple[str, str], float] = {}
    for (concept, axis, member), value in parts.items():
        whole = wholes.get(concept, 0.0)
        whole = whole if whole >= NEARLY_ALL * largest else largest
        if whole > 0:
            sizes[axis, member] = max(sizes.get((axis, member), 0.0), value / whole)
    return sizes


def _of_a_part(rows: list[dict], found, end: date) -> list[bool]:
    """Which of ``rows``, the newest period's shares of revenue, are of a part of it (#3086).

    A segment beside the customer says one of two things: the share is of that segment's revenue (Valhi: 26% of
    Component Products), or it is of the whole and the customer buys from that segment (Argan). The numbers tell them
    apart, for every share of that segment at once: a share of the whole is no bigger than the segment itself nor
    than the customer's share with nothing beside it (#3419), one customer has no two shares of the whole, and the
    customers' shares beside the members of one axis do not pass 100% together (NVIDIA tags two customers of a segment
    with 22% and 14% of the whole, beside a region with 76% of another base). What the numbers leave open stays a share
    of revenue, and so does a share of a segment that is the whole company. The top of a range ("up to 88%") and a share
    of another legal entity's revenue are none."""
    sizes = _part_sizes(found, end)
    bases = [{(a, _plain(m)) for a, m in r["dims"].items() if a in BASE_AXES} for r in rows]
    parts: set[tuple[str, str]] = set()
    beside = [set(r["dims"]) - {CUSTOMER_AXIS, TYPE_AXIS, BENCHMARK_AXIS} for r in rows]
    whole: dict[tuple, float] = {}      # each customer's biggest share with nothing beside it
    for r, axes in zip(rows, beside):
        if not axes:
            key = r["member"], r["period_start"]
            whole[key] = max(whole.get(key, 0.0), r["share"])
    biggest: dict[str, dict[str, float]] = {}      # by axis, each customer's biggest share
    for r, of, axes in zip(rows, bases, beside):
        parts |= {b for b in of if r["share"] > sizes.get(b, 1.0) + SHARE_ROUNDING}
        if len(axes) == 1 and r["share"] > whole.get((r["member"], r["period_start"]), 1.0) + SAME_SHARE:
            parts |= of
        for o, other in zip(rows, bases):
            if o["member"] == r["member"] and abs(o["share"] - r["share"]) > SAME_SHARE and of and other != of and other:
                parts |= of - other
        for axis, _member in of:
            shares = biggest.setdefault(axis, {})
            shares[r["member"]] = max(shares.get(r["member"], 0.0), r["share"])
    over = {axis for axis, shares in biggest.items() if sum(shares.values()) > 1 + SHARE_ROUNDING * len(shares)}
    parts |= {b for of in bases for b in of if b[0] in over}
    parts = {b for b in parts if sizes.get(b, 0.0) < 1 - SHARE_ROUNDING}
    return [bool(of & parts) or ENTITY_AXIS in r["dims"] or local(r["dims"].get(RANGE_AXIS)) == "MaximumMember"
            for r, of in zip(rows, bases)]


def _customers(found, counts) -> list[dict]:
    rows = []
    for f, ctx, value in found:
        if local(f["name"]) != SHARE_CONCEPT:
            continue
        dims = {local(a): m for a, m in ctx["dims"].items()}
        customer = dims.get(CUSTOMER_AXIS)
        kind = local(dims.get(TYPE_AXIS))
        # A named customer counts whatever type the filer wrote (VRTX), but a supplier is not a customer.
        if not customer or kind == "SupplierConcentrationRiskMember" or ctx["end"] is None:
            continue
        if not 0 <= value <= 1:
            counts["share_over_one"] = counts.get("share_over_one", 0) + 1
            continue
        rows.append({"customer": label(customer), "member": customer, "benchmark": _benchmark(dims.get(BENCHMARK_AXIS)),
                     "dims": dims, "share": value, "period_start": ctx["start"], "period_end": ctx["end"]})
    if not rows:
        return []
    newest = max(r["period_end"] for r in rows)
    rows = [r for r in rows if r["period_end"] == newest]
    of_revenue = [r for r in rows if r["benchmark"] == "revenue"]
    for r, part in zip(of_revenue, _of_a_part(of_revenue, found, newest)):
        r["benchmark"] = PART_OF_REVENUE if part else "revenue"
    out: dict[tuple, dict] = {}
    # A share without a segment beside it first: it is the whole's when a segment's share stands beside it.
    for r in sorted(rows, key=lambda r: any(a in BASE_AXES for a in r["dims"])):
        out.setdefault((r["member"], r["benchmark"]), {k: v for k, v in r.items() if k != "dims"})
    return sorted(out.values(), key=lambda r: (r["customer"], r["benchmark"] or ""))
