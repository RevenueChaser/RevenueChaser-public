"""The question ``debt.note``: a company's total borrowings, read from the debt note of its newest annual report (#737).

This is the pure half: which note blocks are read, the prompt, the message and the parse. The SEC reading service
asks it (``rcdata/build/sec_reads/debt_note.py``) and the Fundamentals board reads the answer
(``module_fundamentals/debt.py`` ``note_debt``). Like ``sec_notes`` and ``sec_locator`` it imports nothing but the
standard library and ``call_read``'s pure check helpers, so a board that reads :data:`PROMPT_VERSION` does not pay for
the builder.

**Why.** A filer that tags no debt total in its facts but tags a current line only, or pays interest, has debt the
facts cannot sum, so its leverage and ROIC stay unknown. Its debt note states the total. Design: the Fable review of
16 Nov 2026 (``/mnt/project-files/RevenueChaser/fundamentals/2026-11-16_2010_debt-note-fable-review.md`` §2) and avo's
decisions of 16 Nov 20:48 (``2026-11-16_2048_debt-note-decisions.md``); IFRS 20-F filers were added to the scope on
16 Nov 23:34 ("ikisini de yap").

**The answer** keeps money as the note displays it plus its ``scale``; the model never multiplies. ``total_usd`` is
the one derived value: the total less finance leases (decision 5: reported, never counted), times the scale, filled
only for a ``stated`` answer in USD (decision 7: another currency is stored, not used).
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from datetime import date
from itertools import combinations

from .call_read import numbers_in, numbers_written, quoted

#: ``debt.note-2`` (avo, 24 Nov 2026 23:49, card D5 "A"): ``-1``'s answers agreed with Compustat ``dltt + dlc`` within
#: 2 % for 13 of 54 companies (review plan step 4, homesrv 25 Nov 2026). Two faults: the scale (IPGP's "$21,723" of a
#: note in thousands read as dollars, CMTL's thousands read as millions) and one facility read as the whole (CAL's
#: revolver alone). Version 2 says where the scale is and that every borrowing is summed.
PROMPT_VERSION = "debt.note-2"

#: The note blocks read, by exact local name (the 13 Nov census, review §2). us-gaap first, then IFRS.
DISCLOSURES = (
    "DebtDisclosureTextBlock", "LongTermDebtTextBlock", "ShortTermDebtTextBlock",
    "ConvertibleDebtDisclosureTextBlock", "ConvertibleDebtTextBlock", "NotesPayableTextBlock",
    "NotesPayableDisclosureTextBlock", "ConvertibleNotesTextBlock", "ConvertibleNotesDisclosureTextBlock",
    "ConvertibleNotesPayableTextBlock", "ConvertibleNotesPayableDisclosureTextBlock", "LineOfCreditTextBlock",
    "LineOfCreditFacilityTextBlock", "CreditFacilitiesTextBlock", "RevolvingCreditFacilityTextBlock",
    "MortgageNotesPayableDisclosureTextBlock", "SubordinatedBorrowingsDisclosureTextBlock",
    "DisclosureOfBorrowingsExplanatory", "DisclosureOfDetailedInformationAboutBorrowingsExplanatory",
    "DisclosureOfLongTermBorrowingsExplanatory",
)
#: Read only when a company has none of :data:`DISCLOSURES`.
TABLES = ("ScheduleOfDebtTableTextBlock", "ScheduleOfDebtInstrumentsTextBlock", "ScheduleOfShortTermDebtTextBlock",
          "ScheduleOfLineOfCreditFacilitiesTextBlock", "LongTermDebtTableTextBlock", "ConvertibleDebtTableTextBlock")
#: Never read, whatever else the name says: an investment the company holds, a receivable, a maturity schedule.
DENY = ("Securities", "Investment", "Receivable", "CreditLoss", "Allowance", "TroubledDebt", "TransferOf",
        "FairValue", "Extinguishment", "Conversion", "IssuanceCost", "InterestExpense", "BorrowingCosts",
        "DebtToEquity", "Maturities")
#: The forms read. A 40-F's notes are in an exhibit the cutter does not parse (decision 3: stays unknown).
FORMS = ("10-K", "10-K/A", "10-KT", "10-KT/A", "20-F", "20-F/A")
#: One company is one call: a total cannot be merged across chunks, so a longer note is skipped, never split.
MAX_CHARS = 60_000

STATUSES = ("stated", "none_stated", "not_in_text")
SCALES = (1, 1_000, 1_000_000, 1_000_000_000)
#: Two parts that should add to a total may differ by this share (rounding in the note).
TOLERANCE = 0.01

SYSTEM = (
    "You read the debt note of a company's annual report and return its total borrowings as ONE JSON object.\n"
    "Read only the text you are given. Use the column for the balance sheet date in the header, never a prior year.\n"
    "Count only what the company OWES: notes, bonds, loans, term loans, convertible notes, commercial paper, drawn "
    "credit lines and finance lease liabilities. Never count investments it holds, receivables, guarantees, undrawn "
    "facility limits, operating leases or interest.\n"
    "Use the carrying amount (net of discount and issuance costs) when the note shows it; use principal only when no "
    "carrying amount is given. When the note already gives a total, use it; do not add its lines again.\n"
    "Give money exactly as the note displays it, with its scale (1, 1000, 1000000 or 1000000000 for \"in thousands\", "
    "\"in millions\" and so on). Never multiply, never estimate.\n"
    "The scale is stated once for the whole note or table, in its heading or caption, e.g. \"(in thousands)\", "
    "\"($ in millions)\", \"(000s)\". It applies to every number under it, including a number written as \"$7,000\". "
    "Use scale 1 only when the text states no scale and writes amounts in whole dollars. \"$7.0 million\" is 7.0 "
    "with scale 1000000.\n"
    "total_debt is the sum of EVERY borrowing the note lists at balance_date: term loans, drawn revolvers, notes, "
    "bonds, convertibles, finance leases. A sentence about one facility is the total only when the note lists no "
    "other borrowing.\n"
    "Fields:\n"
    "  status: \"stated\" (a total is readable), \"none_stated\" (the note says nothing is outstanding) or "
    "\"not_in_text\" (the text gives no balances)\n"
    "  balance_date: YYYY-MM-DD, the date of the column you read\n"
    "  currency: ISO 4217 code, as the note states it\n"
    "  scale: 1, 1000, 1000000 or 1000000000\n"
    "  total_debt: number or null, all borrowings at balance_date, current plus non-current, finance leases included\n"
    "  long_term, current: numbers or null, the two parts when the note splits them\n"
    "  finance_leases: number or null, the finance lease liabilities inside total_debt\n"
    "  basis: \"carrying\" or \"principal\"\n"
    "  quote: the line or lines of the note that carry the total, verbatim, at most 300 characters\n"
    "Return JSON only."
)

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")


def system_prompt() -> str:
    return f"{SYSTEM}\n\nPrompt version: {PROMPT_VERSION}."


def denied(local_name: str) -> bool:
    return any(word in str(local_name) for word in DENY)


def choose(rows: list[dict]) -> list[dict]:
    """The rows of one company's newest annual report that are read: its allowed top-level disclosures, else its
    allowed top-level tables, in document order. Empty when the form is not read or nothing is allowed."""
    rows = [r for r in rows if r.get("top_level") and r.get("form") in FORMS and not denied(r.get("local_name"))]
    for allowed in (DISCLOSURES, TABLES):
        picked = [r for r in rows if r.get("local_name") in allowed]
        if picked:
            return sorted(picked, key=lambda r: (str(r.get("document")), r.get("seq") or 0))
    return []


def balance_date(rows: list[dict]) -> date | None:
    """The one period end the chosen blocks share, or None when one is missing or two differ."""
    ends = {r.get("period_end") for r in rows}
    if len(ends) != 1 or None in ends:
        return None
    end = next(iter(ends))
    return end if isinstance(end, date) else date.fromisoformat(str(end)[:10])


def why_skipped(rows: list[dict]) -> str | None:
    """Why a company's chosen blocks are not sent, or None when they are: no block, no shared balance date, one name
    under two contexts with different text (a combined registrant), or a note over :data:`MAX_CHARS`."""
    if not rows:
        return "no debt note"
    if balance_date(rows) is None:
        return "no single balance date"
    texts: dict[str, set] = {}
    for r in rows:
        texts.setdefault(str(r.get("local_name")), set()).add(str(r.get("text") or "").strip())
    if any(len(t) > 1 for t in texts.values()):
        return "two registrants"
    if len(build_user("", "", rows)) > MAX_CHARS:
        return "note too long"
    return None


def build_user(name: str, form: str | None, rows: list[dict]) -> str:
    """The one message: a header, then each block once (an exact duplicate is dropped), in document order."""
    end = balance_date(rows)
    parts = [f"Company: {name}", f"Form: {form or ''}", f"Balance sheet date: {end.isoformat() if end else ''}", ""]
    seen: set[str] = set()
    for r in rows:
        text = str(r.get("text") or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        parts += [f"=== {r.get('local_name')} ===", text, ""]
    return "\n".join(parts).rstrip() + "\n"


def _num(v):
    """A finite number >= 0, None for null; ``False`` for anything else (a reply that cannot be used)."""
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        return False
    return float(v)


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= TOLERANCE * max(abs(a), abs(b), 1.0)


def parse(raw) -> dict | None:
    """The reply as a checked answer, or None when it cannot be used (never raises).

    Checked: a JSON object, a known status and scale, a date, a currency code, every money field a number >= 0 or
    null, ``stated`` with a total above 0, ``long_term + current`` within 1% of the total when both are given, and
    finance leases not above the total. ``not_in_text`` and ``none_stated`` are answers, not failed replies.
    """
    if isinstance(raw, str):
        from .sec_locator import strip_fence  # here: the module loads only the standard library
        raw = strip_fence(raw)
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or data.get("status") not in STATUSES:
        return None
    status = data["status"]
    money = {k: _num(data.get(k)) for k in ("total_debt", "long_term", "current", "finance_leases")}
    if any(v is False for v in money.values()):
        return None
    if status == "stated" and money["total_debt"] == 0 and not money["long_term"] and not money["current"] \
            and not money["finance_leases"]:
        status = "none_stated"      # a stated total of 0 is the note saying nothing is outstanding (LA2-F4)
    if status != "stated":
        return {"status": status, "total_usd": None}
    scale, day = data.get("scale"), str(data.get("balance_date") or "")
    currency = str(data.get("currency") or "").strip().upper()
    if isinstance(scale, bool) or scale not in SCALES or not _DAY.match(day) or not _CURRENCY.match(currency):
        return None
    try:
        date.fromisoformat(day)
    except ValueError:
        return None
    total = money["total_debt"]
    if not total:
        return None
    if money["long_term"] is not None and money["current"] is not None \
            and not _close(money["long_term"] + money["current"], total):
        return None
    if money["finance_leases"] is not None and money["finance_leases"] > total * (1 + TOLERANCE):
        return None
    # Decision 5: finance leases are reported, never counted. A total that is only leases gives no figure.
    borrowings = total - (money["finance_leases"] or 0.0)
    return {"status": status, "balance_date": day, "currency": currency, "scale": int(scale), **money,
            "basis": "principal" if data.get("basis") == "principal" else "carrying",
            "quote": str(data.get("quote") or "")[:300],
            "total_usd": borrowings * scale if currency == "USD" and borrowings > 0 else None}


#: The words a note states its scale with, per scale (the system prompt's examples, and "$'000", "000's omitted",
#: "$MM").
_SCALE_WORDS = {1_000: re.compile(r"thousand|\(\s*0{3}'?s?\s*\)|(?:\$|USD|£|€)\s*'?0{3}'?s?\b|in 0{3}'?s?\b|"
                                  r"0{3}'?s?\s+omitted",
                                  re.IGNORECASE),
                1_000_000: re.compile(r"million|\bmn\b|\$\s*m{1,2}\b", re.IGNORECASE),
                1_000_000_000: re.compile(r"billion|\bbn\b", re.IGNORECASE)}
#: Zero-width characters too: some filings put U+200B between cells, which ``\s`` does not match (#2327).
_SPACES = re.compile(r"[\s\u200b\u200c\u200d\u2060\ufeff]+")
#: An amount written in a sentence ("up to $2.0 million"): it names no table scale, so it is left out before the
#: scale words are looked for.
_PROSE_AMOUNT = re.compile(r"\d[\d.,]*\s*(?:thousand|million|billion|mn|bn)\b", re.IGNORECASE)
_HEADER_DATE = re.compile(r"^Balance sheet date: (\d{4}-\d{2}-\d{2})$", re.MULTILINE)
#: A 52/53-week year ends on a weekday, while its note labels the column with the month end.
_DATE_SLACK_DAYS = 7
#: Only the first this many numbers of a quote are searched for a sum (2**12 subsets at most).
_MAX_PARTS = 12
#: A sum of written parts may differ from the total by rounding only. A prior-year column mixed into the sum can
#: still pass; the debt.note reread's dry run counts it.
_SUM_SLACK = 0.001
#: A rate ("5.25% notes") is never a part.
_RATE = re.compile(r"\d[\d.,]*\s*%")
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")


def _summed(total: float, quote: str) -> bool:
    """Whether ``total`` is, within :data:`_SUM_SLACK`, the sum of two or more numbers the quote writes (years left
    out): the prompt asks for the sum of every borrowing, and a note without a total line is the common case."""
    nums = [n for n in numbers_in(_RATE.sub(" ", _YEAR.sub(" ", quote))) if n > 0][:_MAX_PARTS]
    for size in range(2, len(nums) + 1):
        if any(abs(sum(c) - total) <= _SUM_SLACK * total for c in combinations(nums, size)):
            return True
    return False


def _same_day(a: str, b) -> bool:
    try:
        return abs((date.fromisoformat(a) - date.fromisoformat(str(b))).days) <= _DATE_SLACK_DAYS
    except ValueError:
        return False


#: A label word (letters, digits glued to them: "B-2", "2L"), a footnote mark "(1)", a rate, a number, or an empty
#: table cell (a dash standing alone), which reads as 0.
_TOKEN = re.compile(r"\(\d{1,2}\)|[^\W_]*[^\W\d_][^\W_]*(?:-[^\W_]+)*|(?<![^\W_])[-\u2012-\u2015]+(?![^\W_])"
                    r"|(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:\s*%)?")
#: A rate or a year ("5.25% notes due 2028") is part of a row's label, never one of its columns.
_LABEL_NUMBER = re.compile(r"^(?:.*%|(?:19|20)\d{2})$")
#: Read as a space: "$" glued to a dash ("$—") and the zero-width characters some filings put between cells (#2327).
_GAP = re.compile(r"[$\u200b\u200c\u200d\u2060\ufeff]")
#: The ways a quote joins two places of the note: "...", ". . .", "…", "[...]".
_ELLIPSIS = re.compile(r"\s*\[?\s*(?:(?:\.\s*){2}\.|…)\s*\]?\s*")


def _tokens(text: str) -> list:
    """Words, marks, rates and years (as text, lower case) and numbers (floats) of ``text``, punctuation left out.
    Lines are not kept: the note store writes one table cell per line (``sec_notes._BREAK_TAGS``)."""
    out: list = []
    for t in _TOKEN.findall(_GAP.sub(" ", unicodedata.normalize("NFKC", str(text or "")).lower())):
        if t[0] not in ".0123456789":
            out.append(0.0 if t[0] in "-\u2012\u2013\u2014\u2015" else t)
        else:
            out.append(t.replace(" ", "") if _LABEL_NUMBER.match(t) else float(t.replace(",", "")))
    return out


def _segment_end(quote: list, note: list, i: int) -> int:
    """Where ``quote`` ends when it matches ``note`` from ``note[i]``, else -1. After a number is matched, the later
    numbers of the same row (up to the next word: a prior-year column) may be skipped. The first number of a row is
    never skipped, so a quote of the prior-year column alone does not match (#2571)."""
    j, in_row = 0, False
    while j < len(quote):
        if i >= len(note):
            return -1
        a, b = quote[j], note[i]
        if type(a) is type(b) and (a == b if isinstance(a, str) else abs(a - b) <= 1e-9 * max(a, 1.0)):
            # A small whole number right after a word ("Tranche 2", a flattened footnote "1") may be the label's.
            label = isinstance(a, float) and 0 < a < 100 and a == int(a) and j > 0 and isinstance(quote[j - 1], str)
            i, j, in_row = i + 1, j + 1, isinstance(a, float) and not label
        elif in_row and isinstance(b, float):
            i += 1
        else:
            return -1
    return i


def _in_note_by_columns(quote: str, message: str) -> bool:
    """Whether the quote is in the note once skipped columns are allowed: each "..." part, in order, is the note's
    words and numbers with only later columns of a row left out (#2571: the model quotes the current year of a
    two-column table). A part never starts at a later column of a row either."""
    note, at = _tokens(message), 0
    parts = [p for p in (_tokens(s) for s in _ELLIPSIS.split(quote)) if p]
    for part in parts:
        starts = (i for i in range(at, len(note)) if not (i and isinstance(note[i], float)
                                                           and isinstance(note[i - 1], float)))
        end = next((e for e in (_segment_end(part, note, i) for i in starts) if e >= 0), -1)
        if end < 0:
            return False
        at = end
    return bool(parts)


#: A total written with its own scale word in the quote ("$200.0 million").
_SCALED_AMOUNT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(thousand|million|billion|mn|bn)\b", re.IGNORECASE)
_SCALE_OF = {"thousand": 1_000, "million": 1_000_000, "mn": 1_000_000, "billion": 1_000_000_000,
             "bn": 1_000_000_000}


def _scale_in_quote(answer: dict, quote: str) -> int | None:
    """The scale the quote writes the total with, e.g. 1,000,000 for "$200.0 million" when the total is
    200.0, else None (#2571, Teradyne): such a quote states its own scale, whatever the table caption says."""
    total = answer.get("total_debt") or 0.0
    for num, word in _SCALED_AMOUNT.findall(quote):
        if total and abs(float(num.replace(",", "")) - total) <= 1e-9 * max(total, 1.0):
            return _SCALE_OF[word.lower()]
    return None


def why_unsupported(answer: dict, message: str) -> str:
    """Why a ``stated`` answer is not supported by the message it answered, or "" when it is (#2356, LA2-F1)."""
    quote = str(answer.get("quote") or "")
    # Spacing aside: a model writes "$ 5,379.3" for the table's "$5,379.3".
    if not quote or not (quoted(_SPACES.sub("", quote), _SPACES.sub("", message))
                         or _in_note_by_columns(quote, message.split("\n\n", 1)[-1])):
        return "quote not in the note"
    parts = [answer.get("long_term"), answer.get("current")]
    total = answer.get("total_debt")
    if not numbers_written([total], quote) and not (None not in parts and numbers_written(parts, quote)) \
            and not _summed(total, quote):
        return "the total is not in the quote"
    scale = answer.get("scale") or 1
    body = message.split("\n\n", 1)[-1]           # the note, not the header ("Company: Thousand Oaks ...")
    words = _PROSE_AMOUNT.sub(" ", body)
    stated = {s for s, pattern in _SCALE_WORDS.items() if pattern.search(words)}
    # A note that names no scale says nothing either way (its caption may sit outside the block, #2357); a note
    # that names others but not the answer's contradicts it, an unscaled answer included (IPGP).
    in_quote = _scale_in_quote(answer, quote)
    if (in_quote is not None and in_quote != scale) or (in_quote is None and stated and scale not in stated):
        return "the scale is not the note's"
    header = _HEADER_DATE.search(message)
    if header and not _same_day(header.group(1), answer.get("balance_date")):
        return "another column than the balance sheet date"
    return ""


def check(answer: dict | None, message: str) -> dict | None:
    """``answer`` (:func:`parse`'s) checked against the message it answered (#2356, LA2-F1, LA2-F2, LA2-M1-r).

    A ``stated`` answer the note does not support keeps its fields and its reason (``unsupported``) but loses its
    ``total_usd``, the one value a board reads (``module_fundamentals.debt.note_debt``), so it never becomes a debt
    figure: the quote must be in the note, the total (or both parts) written in the quote, a scale the note does not
    contradict, and the date the header's balance sheet date. Never repaired.
    """
    if answer is None or answer.get("status") != "stated":
        return answer
    why = why_unsupported(answer, message)
    return {**answer, "total_usd": None, "unsupported": why} if why else answer
