"""Revenue by country on the Fundamentals card (#1351; mock approved by avo 26 Nov 2026 10:40 Amsterdam).

Per company, its newest annual report's geographic revenue (``segment_revenue``, ``source = 'sec/filings'``), one
row per area, the biggest first, and beside each country Compustat's figure for the same country and fiscal year
(``wrds/segments``, a segment ``seg_geo`` gives exactly one country, served as ``country:XX``). avo's decisions of
26 Nov 2026 on the issue: a second series shown beside ours (1), one summary row instead of a build issue per
company (2).

What a row says (``kind``):

- ``agree``: Compustat's figure is within :data:`BAND` (2 %) of ours.
- ``differ``: both figures exist and are further apart; ``diff`` is ours over Compustat's, less one.
- ``no_compustat``: a country (or a mapped region) of ours with no single-area Compustat row of that year
  (Compustat files that money under another code or a segment spanning several areas).
- A region of ours (``srt:EuropeMember``, ``us-gaap:NonUsMember``...) is compared with Compustat's segment of that
  year coded with the one region code :data:`REGION_CODES` names for it (avo's option A of 7 Dec 2026 on #1351:
  11 labels, one code each), plus Compustat's single-country segments inside that region that our report does not
  list itself (:func:`_region_peer`). Its row carries ``basis = "region"``; ``srt:AmericasMember`` also ``weak = True``
  (75 % of pairs within 2 % in the measurement, against about 90 % for the others).
- ``region``: a region of ours with no clean Compustat code (``srt:AsiaPacificMember``, ``us-gaap:EMEAMember``):
  not compared. Compustat files those under several codes at once, and summing its countries into M49 regions
  gave a median of 1.17 (the 7 Dec 2026 measurement).
- ``state``: a US state (``stpr:XX``), part of the United States.
- ``no_peer``: the filer's own member (``eeft:OtherCountriesMember``): no Compustat row can ever match it.

**Display only.** Nothing here is scored, ranked, bucketed or frozen. Read-only store reads, no network call; a
company the store cannot answer for gets no ``countries`` key, nor does one whose report is not in USD (#2273 item
13: Compustat's figures are USD).
"""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata.build.fundamentals import regions

#: Two figures agree when they are this close, over the larger one (the 2 % band of the #1351 measurement).
BAND = 0.02
#: A Compustat fiscal year pairs with the annual report's when the period ends are this many days apart or fewer
#: (``wrds_fund.PERIOD_DAYS``, the fundamentals check's own pairing).
PERIOD_DAYS = 7
OURS, COMPUSTAT = "sec/filings", "wrds/segments"
COUNTRY, STATE, REGION = "country:", "stpr:", "region:"
#: Our region label -> the Compustat region code(s) it is checked against, first present wins (avo, 7 Dec 2026
#: 13:35 Amsterdam, option A on #1351; claude-coordinator
#: ``repos/revenuechaser/store_fundamentals/plans/2026-12-07_1329_1351-region-mapping-options.md``). Share of
#: pairs within 2 % in the measurement after each. ``OTHER`` is Compustat's generic code: it pairs with NonUs only.
REGION_CODES: dict[str, tuple[str, ...]] = {
    regions.NON_US: ("OTHER", "R_WORLD"),              # 331/370, R_WORLD 49/51
    "srt:EuropeMember": ("EUROPE",),                   # 235/259
    "srt:NorthAmericaMember": ("N_AMER",),             # 122/134
    "srt:AmericasMember": ("AMERICAS",),               # 95/127: weaker evidence
    "srt:AsiaMember": ("ASIA",),                       # 67/74
    "srt:LatinAmericaMember": ("L_AMER",),             # 62/63
    "srt:SouthAmericaMember": ("S_AMER",),             # 24/26
    "srt:AfricaMember": ("AFRICA",),                   # 16/17
    "us-gaap:MiddleEastMember": ("MID_EAST",),         # 13/14
    regions.EUROPEAN_UNION: ("EUR_UN",),               # 4/4
    "srt:CentralAmericaMember": ("C_AMER",),           # 1/1
}
#: Labels compared but marked weaker evidence on the card.
WEAK = frozenset({"srt:AmericasMember"})
#: The order of the summary's "not compared" reasons, as the card prints them.
NOT_COMPARED = ("no_compustat", "region", "state", "no_peer")
CHUNK = 2000


def _day(v) -> date | None:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _kind_of(member: str) -> str:
    if member.startswith(COUNTRY):
        return "country"
    if member.startswith(STATE):
        return "state"
    if member in REGION_CODES:
        return "mapped"
    if member in regions.PLAIN or member in regions.CONVENTIONS or member in (regions.NON_US, regions.EUROPEAN_UNION):
        return "region"
    return "no_peer"


def _region_peer(member: str, end: date, theirs: dict[str, float], listed: set[str],
                 nested: bool = False) -> tuple[float | None, tuple]:
    """Compustat's figure for one of our mapped region rows: its region code's segment, plus Compustat's own
    single-country segments inside that region that our report does not list on a row of its own. Compustat often
    splits a filer's region into a country and the rest (FTNT: ``country:US`` and ``AMERICAS`` = "Other Americas",
    against the filer's whole Americas). No code row: no peer. Returns (figure, countries added).

    ``nested``: our report's rows overlap (they add up to more than Compustat's whole geographic total), so a
    region of ours also holds the countries it lists on rows of their own (FTNT: United States $1.93B and Americas
    $2.70B, the Americas including the US). Then a country we list is added too."""
    code = next((REGION + c for c in REGION_CODES[member] if REGION + c in theirs), None)
    if code is None:
        return None, ()
    have = {m[len(COUNTRY):] for m in theirs if m.startswith(COUNTRY)}
    inside = regions.members(member, end, have) or frozenset()
    added = tuple(sorted(c for c in inside if COUNTRY + c in theirs and (nested or COUNTRY + c not in listed)))
    return theirs[code] + sum(theirs[COUNTRY + c] for c in added), added


def company(rows: list[dict]) -> dict | None:
    """One company's country block from its geographic ``segment_revenue`` rows (both sources), or None when its
    annual report has no geographic row. ``{period_end, unit, rows, summary}``; ``rows`` are ours, biggest first,
    each ``{label, member, value, compustat, diff, kind}``."""
    ours = [r for r in rows if r.get("source") == OURS and r.get("value") is not None and _day(r.get("period_end"))]
    if not ours:
        return None
    end = max(_day(r["period_end"]) for r in ours)
    ours = [r for r in ours if _day(r["period_end"]) == end]
    if any((r.get("unit") or "USD") != "USD" for r in ours):
        # #2273 item 13: Compustat's figures are USD and ours are the filing's currency (EUR, JPY, CNY...), so every
        # row would "differ" by the exchange rate (49 companies on the 13 Dec copy). No comparison is shown rather
        # than a wrong one. shortcut: no block at all; serve the rows in USD at build (MR01 P4-I2) to compare them.
        return None
    theirs: dict[str, float] = {}
    whole = 0.0                                   # Compustat's geographic total of the year, every segment
    for r in rows:
        day, member = _day(r.get("period_end")), str(r.get("member") or "")
        if (r.get("source") == COMPUSTAT and day and abs((day - end).days) <= PERIOD_DAYS
                and r.get("value") is not None):
            whole += float(r["value"])
            if member.startswith((COUNTRY, REGION)):
                theirs[member] = theirs.get(member, 0.0) + float(r["value"])
    listed = {str(r.get("member") or "") for r in ours}
    # US states sit inside the US row by design, so they do not count toward the overlap test.
    ours_sum = sum(float(r["value"]) for r in ours if not str(r.get("member") or "").startswith(STATE))
    nested = whole > 0 and ours_sum > (1 + BAND) * whole
    out = []
    summary = {"areas": 0, "compared": 0, "agree": 0, "regions_compared": 0, "regions_agree": 0,
               **{k: 0 for k in NOT_COMPARED}}
    for r in sorted(ours, key=lambda x: (-float(x["value"]), str(x.get("member") or ""))):
        member = str(r.get("member") or "")
        value = float(r["value"])
        kind, cs, diff, added = _kind_of(member), None, None, ()
        basis = "region" if kind == "mapped" else "country"
        if kind in ("country", "mapped"):
            if kind == "country":
                cs = theirs.get(member)
            else:
                cs, added = _region_peer(member, end, theirs, listed, nested)
            if cs is None:
                kind = "no_compustat"
            else:
                top = max(abs(value), abs(cs))
                kind = "agree" if top == 0 or abs(value - cs) <= BAND * top else "differ"
                diff = None if cs == 0 else value / cs - 1
        summary["areas"] += 1
        if kind in ("agree", "differ"):
            pre = "regions_" if basis == "region" else ""
            summary[pre + "compared"] += 1
            summary[pre + "agree"] += kind == "agree"
        else:
            summary[kind] += 1
        row = {"label": r.get("segment") or member, "member": member, "value": value, "compustat": cs,
               "diff": diff, "kind": kind, "basis": basis}
        if member in WEAK:
            row["weak"] = True
        if added:
            row["compustat_countries"] = list(added)
        out.append(row)
    return {"period_end": end.isoformat(), "unit": ours[0].get("unit") or "USD", "rows": out, "summary": summary}


def country_revenue(tickers, *, rows: list[dict] | None = None, cik_of: dict[str, str] | None = None) -> dict:
    """``{ticker: block}`` (:func:`company`) for the tickers whose newest annual report has a geographic row.
    ``rows`` (``segment_revenue`` rows) and ``cik_of`` (ticker -> CIK) replace the store reads in a test."""
    wanted = list(dict.fromkeys(t for t in (tickers or []) if t))
    if not wanted:
        return {}
    from revenuechaser.rcdata import read as rc_read
    if cik_of is None:
        cik_of = {}
        for i in range(0, len(wanted), CHUNK):
            for row in rc_read.fundamental_companies(wanted[i:i + CHUNK]):
                if row.get("ticker") and row.get("cik"):
                    cik_of[row["ticker"]] = rc_read._cik(row["cik"])
    ciks = sorted(set(cik_of.values()))
    if rows is None:
        rows = []
        for i in range(0, len(ciks), CHUNK):
            rows += rc_read.segments_many(ciks[i:i + CHUNK], axis="geographic")
    by_cik: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("axis", "geographic") == "geographic":
            by_cik.setdefault(str(r.get("cik")), []).append(r)
    out = {}
    for ticker in wanted:
        cik = cik_of.get(ticker)
        block = company(by_cik.get(cik, [])) if cik else None
        if block:
            out[ticker] = block
    return out


def board_summary(blocks: dict) -> dict:
    """The one summary row over every card (avo's decision 2): companies, areas, countries and regions compared,
    within the band, and the areas not compared by reason."""
    total = {"companies": len(blocks), "areas": 0, "compared": 0, "agree": 0, "regions_compared": 0,
             "regions_agree": 0, **{k: 0 for k in NOT_COMPARED}}
    for block in blocks.values():
        for k, v in block["summary"].items():
            total[k] = total.get(k, 0) + v
    return total
