"""The figures of a 20-F or 40-F the SEC's companyfacts answer lacks, read from the report's own XBRL (#2174, #2975).

The SEC's answer holds no ``ifrs-full`` figure of a report filed after 3 April 2026 (measured 26 Dec 2026: 210
companies, TSM's 20-F of 16 April among them), while the report itself is on disk (``raw/sec/filings/documents``,
fetched by ``sec/filings``) and tags every figure. ``merge`` adds them to the SEC's answer in the SEC's own shape while
``sec/companyfacts`` types a company, so every rule after it reads them as it reads the SEC's. The raw answer is never
changed: the accession still counts as missing, the SEC is asked again, and its answer replaces ours once it carries the
report. Measured against the SEC's quarterly data set: 7,031 of 7,032 values equal; against companyfacts on 40 10-Ks:
18,481 of 18,481 (claude-coordinator ``store_fundamentals/logs/2026-12-26_1300_2174-own-xbrl-measure``).

A 40-F keeps its statements in an exhibit, under any name (#2975). Read is the one file the SEC extracts from all the
inline XBRL of a filing (``<name>_htm.xml``: 147 of 149 stored 40-F listings name it, none twice), which
``read_instances`` fetches beside the main document only for a report the SEC's answer lacks. The same file is
read for a 20-F whose main document holds no figure (Harmony Gold and Sasol file theirs in parts), and for the newest
amendment with figures where the 20-F has none at all (Aura Minerals; #3436).

A 6-K with the statements of a quarter or half year is read from that file too (#3438: the SEC's answer lacks the 2026
ones of 476 companies, Shell's and AstraZeneca's half year among them). Measured on ten 6-Ks the answer holds: all
3,825 values equal. A rounded figure never takes the place of the exact one the answer has (argenx).

No 10-K: it reaches companyfacts within days, and one that stays out is a joint report (#2743). Skipped whole, with the
reason in the sidecar:

- a report that repeats a served money figure at a thousandth (or a thousand times) of what the SEC holds for it: the
  company typed a wrong scale (GRFS, 316,000 for 318.2 million), and its new year cannot be trusted. A wrong scale on
  the new year alone is not seen. ``facts.IFRS_FINANCING`` in a wrong scale costs only itself, where another
  served money figure equals the SEC's: it is served nowhere and only proves a debt sum (BrilliA, 1,681 for 1,680,386
  beside right figures, #3245);
- a report with a served figure nobody can read (a number format ``ixbrl.number`` does not know, two tags that disagree
  beyond rounding), for a period the SEC's answer lacks: without its current debt, a total debt would be served too low;
- a report of a company in ``LEFT_OUT``, until its issue is done.

A tag's figures are left out alone when the SEC holds one of them with the opposite sign (``_lost_signs``); the whole
report is, when the tag is a part of a sum that would then be served without it (``_broken_sum``).
"""
from __future__ import annotations

import io
import json
import math
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Collection

from ....core.providers import sec_edgar
from .. import base
from . import common, facts, filings, ixbrl

SIDECAR = "own_xbrl.json"
FORM, EXHIBIT_FORM = "20-F", "40-F"
INSTANCE = "_htm.xml"          # the end of the name of the SEC's extracted XBRL file
NO_FIGURE = "no tagged figure"
COVER_DAYS = 10                # a 6-K about a day nearer to its filing than this is a press release with a tagged cover
#: Companies whose new report waits, and why (measured 26 and 27 Dec 2026 on every company with a missing 20-F).
#: Akanda would lose right older values.
#: shortcut: a list, not a rule; each issue removes its own, with a higher ``EXTRACT_VERSION`` so they are typed again.
LEFT_OUT = {"1888014": "older values would go (#2981)"}
#: The us-gaap tag of the minority owners' part of the profit (``sec_edgar._net_income`` takes it out of the group's).
_MINORITY = frozenset({sec_edgar._MINORITY_PART})
#: The tags the served fields are read from, per taxonomy; the last three make a bank's top line (``facts``).
SERVED = {"ifrs-full": frozenset({*facts.IFRS_AS_GAAP, *facts.IFRS_ADD_ONLY, *facts.IFRS_COLLECT,
                                  "InterestRevenueExpense", "FeeAndCommissionIncomeExpense", "RevenueFromInterest"}),
          "us-gaap": _MINORITY.union(*(tags for tags, _ in sec_edgar.CONCEPTS.values()))}
#: The tags of a flow that cannot be below zero (``sec_edgar._NON_NEGATIVE_FLOWS``).
_NEVER_NEGATIVE = frozenset(tag for field in sec_edgar._NON_NEGATIVE_FLOWS for tag in sec_edgar.CONCEPTS[field][0])
#: A dash line written out: "no borrowings" tagged as a figure (``ixt-sec:numwordsen``). Other number words stay unread.
_NO = frozenset({"no", "none", "nil", "zero"})
_DOCUMENT = re.compile(r"(\d{10}-\d{2}-\d{6})\.html\.gz")
# Layout tags are cut out first: the parser then sees only the tags it reads, and is several times faster.
_OTHER_TAGS = re.compile(r"<(?!/?(?:ix:nonfraction|(?:\w+:)?(?:context|explicitmember|typedmember|startdate|enddate"
                         r"|instant|unit|measure))\b)[^>]*>", re.I)


class _Reader(HTMLParser):
    """Every numeric fact with its context and unit. Unlike ``ixbrl._Reader`` it reads a fact nested in another one
    (one figure tagged twice), a typed member as a dimension, and a per-share unit."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.contexts: dict[str, dict] = {}
        self.units: dict[str, list[str]] = {}
        self.facts: list[tuple] = []          # (name, context, unit, format, value or None, decimals)
        self._open: list[tuple[dict, list[str]]] = []
        self._context: dict | None = None
        self._unit: str | None = None
        self._field: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        a, name = dict(attrs), ixbrl.local(tag)
        if tag == "ix:nonfraction":
            self._open.append((a, []))
        elif name == "context":
            self._context = {"id": a.get("id"), "dims": 0, "start": None, "end": None}
        elif name in ("explicitmember", "typedmember") and self._context is not None:
            self._context["dims"] += 1
        elif name == "unit":
            self._unit = a.get("id")
            self.units[self._unit] = []
        elif (name in ("startdate", "enddate", "instant") and self._context is not None
              or name == "measure" and self._unit is not None):
            self._field, self._text = name, []

    def handle_data(self, data):
        for _, text in self._open:
            text.append(data)
        if self._field:
            self._text.append(data)

    def handle_endtag(self, tag):
        name, text = ixbrl.local(tag), "".join(self._text).strip()
        if tag == "ix:nonfraction" and self._open:
            a, parts = self._open.pop()
            text, fmt = "".join(parts).strip(), a.get("format")
            # An empty cell: the prefix is the filer's own (``xs:nil`` in 16 of the 210 reports, #2174).
            if not any(ixbrl.local(k) == "nil" and str(v).lower() in ("true", "1") for k, v in a.items()):
                said_no = ixbrl.local(fmt) == "numwordsen" and text.lower() in _NO
                self.facts.append((a.get("name") or "", a.get("contextref"), a.get("unitref"), fmt,
                                   0.0 if said_no else ixbrl.number(text, fmt, a.get("scale"), a.get("sign")),
                                   a.get("decimals")))
        elif name == self._field:
            if name == "measure":
                self.units[self._unit].append(ixbrl.local(text))
            else:
                self._context["start" if name == "startdate" else "end"] = text[:10]
            self._field = None
        elif name == "context" and self._context is not None:
            self.contexts[self._context["id"]] = self._context
            self._context = None
        elif name == "unit":
            self._unit = None


def _parts(tag: str) -> tuple[str, str]:
    """``("ifrs-full", "Revenue")`` of an element's tag; no taxonomy for a name outside ``SERVED``."""
    namespace, _, name = tag.rpartition("}")
    return next((t for t in SERVED if t in namespace.split("/")), ""), name


class _Instance:
    """The same three books as ``_Reader``, of the SEC's extracted file: plain XML, every value whole and signed."""

    def __init__(self, document: bytes):
        self.contexts: dict[str, dict] = {}
        self.units: dict[str, list[str]] = {}
        self.facts: list[tuple] = []
        self.focus = ""                # the filer's own word for the period: Q1 to Q4, or FY
        for _, el in ET.iterparse(io.BytesIO(document)):
            taxonomy, name = _parts(el.tag)
            if name == "DocumentFiscalPeriodFocus":
                self.focus = (el.text or "").strip()
            elif name == "context":
                held = {_parts(e.tag)[1]: (e.text or "").strip()[:10] for e in el.iter()}
                self.contexts[el.get("id")] = {
                    "dims": sum(_parts(e.tag)[1] in ("explicitMember", "typedMember") for e in el.iter()),
                    "start": held.get("startDate"), "end": held.get("endDate") or held.get("instant")}
            elif name == "unit":
                self.units[el.get("id")] = [ixbrl.local((e.text or "").strip()) for e in el.iter()
                                            if _parts(e.tag)[1] == "measure"]
            elif el.get("contextRef") is None:
                continue                   # a part of a context or a unit: read, and cleared, with it
            elif taxonomy and el.get("unitRef") and not any(
                    ixbrl.local(k.replace("}", ":")) == "nil" and v in ("true", "1") for k, v in el.attrib.items()):
                try:
                    value = float(el.text or "")
                except ValueError:
                    value = None
                self.facts.append((f"{taxonomy}:{name}", el.get("contextRef"), el.get("unitRef"), "no number", value,
                                   el.get("decimals")))
            el.clear()


def _open(path: Path) -> _Reader | _Instance:
    raw = base.read_raw(path)
    if path.name.endswith(f"{INSTANCE}.gz"):
        return _Instance(raw)
    reader = _Reader()
    reader.feed(_OTHER_TAGS.sub("", raw.decode("utf-8", "replace")))
    return reader


def _digits(value: float) -> int:
    if not value:
        return 0                           # a written "no" in a note never beats the statement's figure
    return len(f"{abs(value):.14e}".split("e")[0].replace(".", "").rstrip("0"))     # 33.3 x 10^9: 3, float noise or not


def _agree(exact: float, rounded: float, decimals: str | None) -> bool:
    """Whether ``rounded`` is ``exact`` with fewer digits (one step of its last digit is allowed, for a cut figure). The
    step is the filer's own (``decimals``: -6 is the million, ``INF`` an exact figure); none, and it is read off the
    digits."""
    if not rounded:
        return True
    try:
        step = 1e-9 * abs(rounded) if decimals == "INF" else 10.0 ** -int(decimals)
    except (TypeError, ValueError):
        step = 10 ** (math.floor(math.log10(abs(rounded))) - _digits(rounded) + 1)
    return abs(exact - rounded) <= step * 1.0001


def figures(reader: _Reader | _Instance) -> tuple[dict, dict, dict]:
    """``{(taxonomy, concept, unit, start, end): value}`` of the report's undimensioned facts, ``{the same key:
    format}`` of those no tag of which could be read, or whose tags disagree beyond rounding (never guessed), and
    ``{the same key: decimals}`` of the first."""
    out: dict[tuple, tuple[float, str | None]] = {}
    unread: dict[tuple, str] = {}
    torn = set()
    for name, context, unit, fmt, value, decimals in reader.facts:
        taxonomy, _, concept = name.partition(":")
        c = reader.contexts.get(context)
        if taxonomy not in SERVED or c is None or c["dims"] or not c["end"]:
            continue
        key = (taxonomy, concept, "/".join(reader.units.get(unit) or []), c["start"], c["end"])
        if value is None:
            unread[key] = ixbrl.local(fmt)
            continue
        # A figure tagged twice with other rounding: the one with more digits.
        new = (value, decimals)
        exact, rounded = sorted((out.get(key, new), new), key=lambda v: _digits(v[0]), reverse=True)
        out[key] = exact
        if not _agree(exact[0], *rounded):
            torn.add(key)
    unread = {key: fmt for key, fmt in unread.items() if key not in out} | dict.fromkeys(torn, "two values")
    out = {key: said for key, said in out.items() if key not in torn}
    return ({key: value for key, (value, _) in out.items()}, unread,
            {key: decimals for key, (_, decimals) in out.items()})


def _months(key: tuple) -> int:
    """The length of a figure's period (3, 6, 9 or 12 months), 0 for a balance and any other length."""
    return key[3] and sec_edgar._months_of(sec_edgar._span_days(key[3], key[4]) or 0) or 0


def _period(focus: str, newest: set[int]) -> str | None:
    """The ``fp`` of a 6-K's figures: the filer's own word, None where it gives none, as in the SEC's answer.
    ``newest``: the lengths of its flows that end last. "FY" stands only on a report of a year: with a half year or nine
    months beside it, twelve months are a trailing column."""
    if focus == "FY" and (12 not in newest or newest & {6, 9}):
        return "Q3" if 9 in newest else "Q2" if 6 in newest else "Q1"
    return focus if focus in ("Q1", "Q2", "Q3", "Q4", "FY") else None


def _is_rounded(exact: float, value: float, decimals: str | None) -> bool:
    """Whether ``value`` is ``exact`` with fewer digits; a 0 is, where ``exact`` is below one step of its last digit."""
    if value:
        return _digits(exact) > _digits(value) and _agree(exact, value, decimals)
    try:
        return abs(exact) <= 10.0 ** -int(decimals)
    except (TypeError, ValueError):
        return False


def _lost(body: dict, unread: dict) -> str | None:
    """The first served figure in an unknown format that the SEC's answer does not hold either, or None."""
    return next((f"{key[1]} ({fmt})" for key, fmt in unread.items()
                 if key[1] in SERVED[key[0]] and _secs(body, key) is None), None)


def _money(unit: str) -> str:
    """The currency of a plain money unit; a per-share unit and a share count have none here."""
    return "" if "/" in unit else facts._money_unit(unit)


def _secs(body: dict, key: tuple) -> float | None:
    """The newest value the SEC's answer holds for ``key``."""
    taxonomy, concept, unit, start, end = key
    units = (((body["facts"].get(taxonomy) or {}).get(concept) or {}).get("units") or {}).get(unit) or []
    same = [f for f in units if (f.get("start"), f.get("end")) == (start, end)
            and isinstance(f.get("val"), (int, float))]
    return max(same, key=lambda f: f.get("filed") or "")["val"] if same else None


def _lost_signs(body: dict, found: dict) -> set[tuple]:
    """The figures whose sign cannot be trusted: one the SEC's answer holds with the opposite sign, and with it every
    figure of the same tag and sign in this report, in any unit (the new year of SABESP's depreciation and of NaaS's
    EPS), unless another year of that sign agrees with the SEC (Polestar's equity: one year's slip). A flow that cannot
    be negative, and is where the SEC holds another, positive figure, is another line under that tag: the report's every
    figure of it goes (Alpha Compute: -242, -86 and 1,014 for a depreciation of 54, 35 and 193 thousand)."""
    held = {key: sec for key in found if (sec := _secs(body, key))}
    flipped = {key for key, sec in held.items() if abs(sec + found[key]) <= 0.005 * abs(sec)}
    agreed = {(*key[:2], sec > 0) for key, sec in held.items() if sec * found[key] > 0}
    lost = {(*key[:2], found[key] > 0) for key in flipped} - agreed
    other = {key[:2] for key, sec in held.items() if found[key] < 0 < sec and key not in flipped
             and {**facts.IFRS_AS_GAAP, **facts.IFRS_COLLECT}.get(key[1], key[1]) in _NEVER_NEGATIVE}
    return flipped | {key for key, value in found.items() if (*key[:2], value > 0) in lost or key[:2] in other}


def _broken_sum(body: dict, found: dict, signs: set[tuple]) -> str | None:
    """The first of ``signs`` for a year the SEC's answer lacks that a sum cannot do without, or None: a debt line, or
    the minority owners' part where the report does not tell the shareholders' profit by itself."""
    for key in signs:
        taxonomy, concept, *span = key
        tag = {**facts.IFRS_AS_GAAP, **facts.IFRS_COLLECT}.get(concept, concept)
        own = "ProfitLossAttributableToOwnersOfParent" if taxonomy == "ifrs-full" else "NetIncomeLoss"
        if _secs(body, key) is None and (tag in facts.DEBT_TAGS or tag in _MINORITY
                                         and (taxonomy, own, *span) not in found.keys() - signs):
            return concept
    return None


def _wrong_scale(body: dict, found: dict) -> str | None:
    """The served money concept the report repeats about 10^3 (10^6 ...) away from the SEC's newest value, or None."""
    for key, value in found.items():
        taxonomy, concept, unit = key[:3]
        sec = _secs(body, key) if value and _money(unit) and concept in SERVED[taxonomy] else None
        if sec:
            power = math.log10(abs(sec / value))
            step = 3 * round(power / 3)
            if step and 0.9 <= 10 ** (power - step) <= 1.1:
                return concept
    return None


def _documents(cik: str) -> dict[str, tuple[Path, str]]:
    """``{accession: (main document, form)}`` of the 20-Fs and 40-Fs of ``cik`` on disk."""
    folder = filings._doc_path(cik, "x").parent
    out = {}
    for path in sorted(folder.glob("*.html.gz")) if folder.is_dir() else []:
        name = _DOCUMENT.fullmatch(path.name)
        meta = common.meta_path(path)
        form = base.read_raw_json(meta).get("form") if name and meta.exists() else None
        if form in (FORM, EXHIBIT_FORM):
            out[name[1]] = path, form
    return out


def _instances(cik: str) -> dict[str, Path]:
    """The stored XBRL files of ``cik`` the SEC extracted, by accession."""
    folder = filings._doc_path(cik, "x").parent
    return {p.name.split(".", 1)[0]: p for p in sorted(folder.glob(f"*{INSTANCE}.gz"))} if folder.is_dir() else {}


def newest_mtime(cik: str) -> float:
    return max((p.stat().st_mtime for p in _instances(cik).values()), default=0.0)


def reports(cik: str) -> dict[str, Path]:
    """The files on disk that hold the statements of a 20-F, 40-F or 6-K of ``cik``, by accession."""
    return {accn: path for accn, (path, form) in _documents(cik).items() if form == FORM} | _instances(cik)


def _wanted(cik: str, quarters: Collection[str] = ()) -> dict[str, str]:
    """``{accession: form}`` of the reports whose XBRL file the SEC extracted is to be read: each stored 40-F, and for a
    20-F the last typing found no figure in, that report or its newest amendment, the next where the last typing found
    none in the extracted file either (#3436). Of ``quarters``, its 6-Ks, those with a period's statements (#3438)."""
    stored = {accn: form for accn, (_, form) in _documents(cik).items()}
    out = {accn: form for accn, form in stored.items() if form == EXHIBIT_FORM}
    skipped = read_sidecar(common.parquet_dir("sec/companyfacts") / f"cik={cik}").get("skipped", {})
    empty = {accn for accn, form in stored.items() if form == FORM and skipped.get(accn) == NO_FIGURE}
    lists = filings._subs_raws(cik) if empty or quarters else []
    listed = filings.parse(cik, base.read_raw_json(lists[-1])) if lists else []
    bare = {accn for accn in _instances(cik) if skipped.get(accn) == NO_FIGURE}
    for report in (f for f in listed if f["accession"] in empty):
        amended = sorted((f for f in listed if f["form"] == f"{FORM}/A" and f["report_date"] == report["report_date"]),
                         key=lambda f: (str(f["filing_date"]), f["accession"]), reverse=True)
        one = next((f for f in [report, *amended] if f["xbrl"] and f["accession"] not in bare), None)
        if one:
            out[one["accession"]] = one["form"]
    return out | {f["accession"]: f["form"] for f in listed if f["accession"] in quarters and f["xbrl"]
                  and f["report_date"] and f["report_date"] <= str(f["filing_date"] - timedelta(days=COVER_DAYS))}


def _is_whole(content: bytes) -> bool:
    """Whether ``content`` is a whole XBRL file and not a cut-off one or an error page sent with 200."""
    try:
        for _event, element in ET.iterparse(io.BytesIO(content)):
            element.clear()
    except ET.ParseError:
        return False
    return element.tag.rpartition("}")[2] == "xbrl"


def read_instances(ctx: base.RunContext, cik: str, held: Callable[[], set[str]], as_of: date,
                   quarters: Collection[str] = ()) -> int:
    """Fetch the XBRL file of each report of ``cik`` that ``_wanted`` names and the SEC's answer lacks; how many were
    fetched. ``held`` gives the accessions the answer has, and is asked, once, only for a report whose file is not
    stored."""
    fetched, stored, answer = 0, _instances(cik), None
    for accn, form in _wanted(cik, quarters).items():
        listing = filings._exhibit_path(cik, accn, "index.json")
        if accn in stored:
            continue
        answer = held() if answer is None else answer
        if accn in answer:
            continue
        if not listing.exists():           # ``sec/filings`` stores the one of a report it reads, not an amendment's
            r = common.sec_get(ctx, filings.index_url(cik, accn), missing_object=True)
            if r is None:
                ctx.issue("index_missing", f"{cik}:{accn}", "the archive holds no index.json")
                continue
            try:
                base.write_raw_json(listing, r.json())
            except ValueError as e:
                raise base.SourceError(f"SEC {filings.index_url(cik, accn)}: the answer is not JSON") from e
        items = (base.read_raw_json(listing).get("directory") or {}).get("item") or []
        name = next((str(i.get("name")) for i in items if str(i.get("name")).endswith(INSTANCE)), None)
        if name is None:
            continue                       # a filing without XBRL
        url = filings.document_url(cik, accn, name)
        r = common.sec_get(ctx, url, missing_object=True)
        if r is None:
            ctx.issue("document_missing", f"{cik}:{accn}:{name}", f"the archive holds no {name}")
            continue
        if not _is_whole(r.content):       # the stored file is the marker: a bad one would never be asked for again
            raise base.SourceError(f"SEC {url}: not a whole XBRL file")
        out = filings._exhibit_path(cik, accn, name)
        base.write_raw_json(common.meta_path(out), {"cik": cik, "accession": accn, "form": form, "exhibit": name,
                                                    "as_of": as_of.isoformat(), "url": url, "fetched_at": time.time(),
                                                    "run_id": ctx.run_id})
        base.write_raw(out, r.content)
        fetched += 1
    return fetched


def read_sidecar(folder: Path) -> dict:
    """What the last typing of a company's partition did: ``{"reports", "merged", "skipped", "signs"}``."""
    try:
        return json.loads((folder / SIDECAR).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def merge(body: dict, cik: str, held: set[str]) -> dict:
    """Add to ``body`` (the SEC's answer, changed in place) the figures of the reports whose accession it lacks
    (``held``: the ones it has); the sidecar's record. ``reports`` in it is every one that was on disk, held or not."""
    on_disk = reports(cik)
    lacking = {accn: path for accn, path in on_disk.items() if accn not in held}
    done = {"reports": sorted(on_disk), "merged": [], "skipped": {}, "signs": []}
    lists = filings._subs_raws(cik) if lacking else []
    listed = filings.parse(cik, base.read_raw_json(lists[-1])) if lists else []
    filed = {f["accession"]: f["filing_date"] for f in listed}
    form = {f["accession"]: f["form"] for f in listed}
    for older in reversed(lists[:-1]):              # Royal Bank's list of the newest filings holds a single year
        if lacking.keys() <= filed.keys():
            break
        for f in filings.parse(cik, base.read_raw_json(older)):
            filed.setdefault(f["accession"], f["filing_date"])
            form.setdefault(f["accession"], f["form"])
    for accn, path in sorted(lacking.items(), key=lambda r: (str(filed.get(r[0])), r[0])):
        if cik in LEFT_OUT:
            done["skipped"][accn] = LEFT_OUT[cik]
            continue
        try:
            found, unread, decimals = figures(reader := _open(path))
        except Exception as e:  # noqa: BLE001 - one unreadable report must not keep the SEC's own facts untyped
            done["skipped"][accn] = f"unreadable: {type(e).__name__}: {e}"[:200]
            continue
        note = {key: value for key, value in found.items() if key[1] == facts.IFRS_FINANCING}
        if _wrong_scale(body, note) and any(value and value == _secs(body, key) for key, value in found.items()
                                            if key not in note and key[1] in SERVED[key[0]] and _money(key[2])):
            found = {key: value for key, value in found.items() if key not in note}
        if filed.get(accn) is None:
            done["skipped"][accn] = "not on the filing list"
        elif not any(_money(key[2]) for key in found):
            done["skipped"][accn] = NO_FIGURE
        elif wrong := _wrong_scale(body, found):
            done["skipped"][accn] = f"scale: {wrong}"
        elif lost := _lost(body, unread):
            done["skipped"][accn] = f"unread: {lost}"
        elif broken := _broken_sum(body, found, signs := _lost_signs(body, found)):
            done["skipped"][accn] = f"sign: {broken}"
        else:
            day = filed[accn].isoformat()
            done["signs"] += sorted(f"{accn} {key[1]} {key[4]}" for key in signs if key[1] in SERVED[key[0]])
            fp = "FY"
            left = signs | {key for key, value in found.items() if (sec := _secs(body, key))
                            and _is_rounded(sec, value, decimals[key])}
            if form[accn].startswith("6-K"):
                last = max((key[4] for key in found if key[3]), default="")
                fp = _period(reader.focus, {_months(key) for key in found if key[4] == last})
                if fp != "FY":                      # a trailing twelve months is no fiscal year and no year to date
                    left |= {key for key in found if key[4] == last and _months(key) == 12}
            for (taxonomy, concept, unit, start, end), value in found.items():
                if (taxonomy, concept, unit, start, end) in left:
                    continue
                units = body["facts"].setdefault(taxonomy, {}).setdefault(concept, {}).setdefault("units", {})
                units.setdefault(unit, []).append({
                    **({"start": start} if start else {}), "end": end, "val": value, "accn": accn,
                    "fp": fp, "form": form[accn], "filed": day})
            done["merged"].append(accn)
    return done
