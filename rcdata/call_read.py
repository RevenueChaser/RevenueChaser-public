"""The question ``earnings.call`` (#1915): an earnings call read into fixed fields, each with its source sentence.

This is the pure half: the message, the prompt, the parse and the check against the text. The SEC reading service
asks it (``rcdata/build/sec_reads/earnings_call.py``); the company and News pages, the R8 pilot's H6 (guide against
what happened) and, after a measured test, Earnings Radar read the answer. Like ``sec_debt_note`` it imports nothing
but the standard library, so a reader of :data:`PROMPT_VERSION` does not pay for the builder.

**Why.** avo, 7 Dec 2026 14:46 Amsterdam: "çağrı okuma işini aç". The Fable and Grok reviews of 7 Dec
(claude-coordinator ``board_earnings_radar/reviews/2026-12-07_0230_r8-transcripts_fable-r1.md`` §2 step 4 and §4,
``2026-12-07_0300_r8-transcripts_grok-round1-answer.md`` §4 and §7.4) found that word counts catch none of what moved
the calls they read: the guide and its direction, one-offs, segment misses, questions left unanswered and figures
only an analyst states. A model reads them into fixed fields; every item names where it came from.

**The message** numbers every source: the call's earnings release (the 8-K EX-99.1 of the same quarter, when it is
stored) paragraph by paragraph as ``[R1]``, ``[R2]`` ..., then every turn of the call as ``[T0]``, ``[T1]`` ... with
its role (operator, ir, management, analyst) and speaker. Release first: a headline guide is in the release, often
before the call.

**Nothing is taken on trust** (:func:`check`). An item is kept only when its ``quote`` is in the text of the source it
names (case and spacing aside), every number it carries is written in that quote, and its source has the role the
field needs (an unanswered question asked by an analyst and answered by
management). Who said it is never asked: the code writes the turn's ``speaker`` and ``role`` on the item. A failed item is dropped with its reason, never repaired; a field the text does not support stays
empty. A call that says its prepared remarks were published separately keeps the guide its answers give, quoted like any other
(#2719: taking the release only cost IBM and OZK 13 right guide items, and IBM's remarks were in the call).

**Not shown before the audit.** 30 calls, seeded, are checked against their text by a Claude session; more than 5 %
wrong numbers and no board shows the answers (issue #1915, "Rules").
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from datetime import date, timedelta

#: ``-2`` (avo, 7 Dec 2026 16:01 Amsterdam, "uygula", after the Fable + Grok idea round): the reported revenue and EPS
#: (the reader's calibration against Compustat), the non-GAAP reconciliation, dated promises and the status of the
#: previous call's promises, and a label on each unanswered question. ``-1`` was never run.
#: ``-3`` (the 30-call audit of 7 Dec 2026, claude-coordinator ``board_earnings_radar/logs/2026-12-07_1700_*``:
#: 1.6 % wrong numbers, all a range kept as one point; 4.4 % wrong labels): ranges kept whole (``spread``,
#: ``value_high``, ``words``), a direction only with its comparison, capital actions are actions, not balances, a
#: one-off is this quarter's, a KPI is a result, ``reported`` only from a release; IR turns may carry the guide.
#: ``-4`` (#1931, the TradingAgents review of 7 Dec 2026: its real runs estimated a prior-year figure and called a
#: beat a miss when the release was missing): a call with no paired release says so in the message
#: (:data:`NO_RELEASE_NOTE`) and the prompt, so reported numbers and a beat or miss never come from memory.
#: ``-5`` (#2719, avo 25 Dec 2026: one reading of a call for the News card and Earnings Radar R8): five of his six
#: questions; the analysts' hard questions are asked on their own (#2889). New: the three main numbers against last year,
#: the reason, the risks, and how management speaks before and in the answers. Gone, because no page showed them: the long
#: KPI list (the audits of 25 Dec found full-year figures standing as the quarter's), ``reported``, ``reconciliation``,
#: analyst figures, capital actions and one-offs.
PROMPT_VERSION = "earnings.call-5"
#: The version of the rules that keep or drop an item, here and in ``against_read``; an answer holds it in ``checked``
#: (#2790). Raise it with every such change: the prompt's version does not move with the check. No value: before 2.
CHECK_VERSION = 6

#: The line a message carries when no release is paired (#1931). It is not a numbered source, so nothing cites it.
NO_RELEASE_NOTE = ("Note: no release is given for this quarter. Never write a reported figure, a prior-year "
                   "figure or a beat or miss from memory.")

#: One call is one message: the fields cannot be merged across chunks, so a longer call is skipped, never split.
MAX_CHARS = 160_000
#: The release is cut at a paragraph boundary past this length (a release's tail is tables and safe harbor).
RELEASE_MAX_CHARS = 40_000
#: The most checked items one field keeps, in the order the model gave them; an item that fails its check takes no
#: place. 40 is a bound on a runaway answer, not a page's length (lists ran to 41 valid items, 24 Dec 2026).
MAX_ITEMS = 40
#: How many release paragraphs around the named one a quote may stand in or run over.
NEAR_LINES = 8
#: How many it may run over: a row with a paragraph for every sign, figure and bracket has four a column.
ROW_LINES = 2 * NEAR_LINES
#: Why an item past its list's cap is left out: not a failed check, so ``checked`` does not count it.
OVER = "over MAX_ITEMS"
#: How the reason of an item starts that its own label, not the text, left out.
OWN_LABEL = ("kind: ", "told_as: ", "settled: ", "a split into")
#: The lists avo asked for short (25 Dec 2026): the first ones that pass their check.
CAPS = {"key_numbers": 3, "cause": 3, "risks": 5}

ROLES = ("operator", "ir", "management", "analyst", "unknown")
BASES = ("gaap", "adjusted", "unspecified")
DIRECTIONS = ("raise", "cut", "reaffirm", "withdraw", "mixed", "initiate", "none")
#: The span a key number covers. ``unclear`` when the text does not settle it, so a page says so.
PERIODS = ("quarter", "year_to_date", "full_year", "unclear")
CHANGES = ("departure", "appointment", "interim", "transition")
UNANSWERED_LABELS = ("no_number", "range_only", "follow_up", "deflected", "unclear")
#: The close of a purchase or a sale of the company itself ("the transaction is expected to close in the first half"). The model
#: calls it another party's plan for its approvals; the prompt names it as a promise.
_DEAL = r"(?:acqui(?:re|sitions?)|mergers?|transactions?|deals?|divestitures?|sale|investment)"
_DEAL_CLOSES = re.compile(rf"\b{_DEAL}\b[^.;]{{0,200}}\bclos(?:e|es|ing)\b(?! to\b)|\bclos(?:e|es|ing)\b(?! to\b)[^.;]{{0,200}}\b{_DEAL}\b"
                          r"|\bcomplet(?:e|es|ing|ion)\b[^.;]{0,60}\b(?:sale|acquisition|merger|divestiture)\b", re.I)
_OTHERS_DEAL = re.compile(rf"\b(?:customer|competitor|supplier|distributor|vendor|peer|rival|government|tenant)s?\b|\b(?:their|its) (?:\w+ )?{_DEAL}\b", re.I)
#: What the model says an item is before it writes it. A number's parts, praise, a worry management waves off, a question that
#: was settled and another company's plan are told apart there, and :func:`_shape` takes them out.
KINDS = {"cause": ("kind", ("event", "one_off", "price", "volume", "demand", "mix", "product", "customer", "cost", "efficiency",
                            "market", "currency"), ("parts", "praise")),
         "risks": ("told_as", ("going_wrong", "may_go_wrong"),
                   ("over", "no_concern", "asked_only", "controlled", "usual", "own_rule", "if_only", "open")),
         "unanswered": ("settled", ("no", "partly"), ("yes", "true")),
         "promises": ("kind", ("action",), ("figure", "other_party", "no_commitment"))}
PROMISE_STATUSES = ("kept", "slipped", "dropped", "not_mentioned")
#: The list fields, in the order the answer holds them.
LIST_FIELDS = ("guide", "not_in_guide", "key_numbers", "cause", "risks", "unanswered", "management_change", "promises",
               "promise_status", "roles_differ")
TONES = ("much_weaker", "weaker", "mixed", "stronger", "much_stronger", "not_stated")
TONE_FIELDS = ("tone_prepared", "tone_answers")

SYSTEM = (
    "You read one company's earnings call and its earnings release and return ONE JSON object of fixed fields.\n"
    "Read only the text you are given; never use what you know about the company. Every source is numbered: [R<n>] "
    "is a paragraph of the release, [T<n>] a turn of the call, with its role in brackets (operator, ir, management, "
    "analyst) and the speaker. An [F<n>] line is an officer-change filing: read it, never name it as a source.\n"
    "Every item names its source (\"R3\" or \"T12\") and a quote: words copied EXACTLY from that one source, at most "
    "300 characters, containing every number of the item. Write numbers as the quote writes them (0.93, 560, 26.6); "
    "put the scale in unit (\"USD\", \"USD million\", \"USD billion\", \"%\", \"bp\"). Never compute, convert or "
    "estimate a number. Leave a field empty when the text does not state it.\n"
    "Ranges stay ranges: \"0.93 to 0.98\" is low 0.93, high 0.98; \"12.2 plus or minus 5%\" is low = high = 12.2 "
    "with spread 5 and spread_unit \"%\"; \"at least 5\" is low 5 and high null, \"below 500\" low null and high 500; \"1 to 2 basis points\" is low 1, high 2 and no spread; a range only in words around one number (\"mid- to high-6%\") has low and "
    "high null and the words in words. Never keep one end of a range as the whole.\n"
    "Fields:\n"
    "  guide: list of the company's forward guidance: {metric (revenue, EPS, operating margin, ...), period "
    "(\"Q3 FY2026\", \"FY2026\"), low, high (numbers; equal for a point guide; null when not stated), unit, basis "
    "(\"gaap\", \"adjusted\" or \"unspecified\"), currency (ISO code or \"\"), spread, spread_unit, words, source, "
    "quote}. Metric and period as the quote names them. When the figure is a segment's, a division's or another company's "
    "(one being bought), metric begins with its name (\"UK bank: cost-income ratio\"), also when only the sentences before "
    "say whose it is. An annualized rate says so in metric. Release first, then management and IR turns: every line of the guide for the quarter and the year, then long-term "
    "targets, and guides told only in words. The list is empty only when the company says nothing of where a figure is going. Do not repeat on "
    "a call turn what the release guides with the same numbers.\n"
    "  guide_direction: {moves, value, source, quote}: the guide against the company's EARLIER guide for the SAME period. First "
    "moves, at most 6, the whole company's figures first: the lines of the guide that the text itself says were changed: {metric, of "
    "(company, or part when it is one segment's, region's or product's), was (the earlier figure, or the words that say it was changed: "
    "\"previously 5%\", \"we are raising\"), now, for_company (better: more revenue, profit, margin or cash, or less cost; worse; or "
    "same: a range that only got narrower around its middle, or a figure now pointed to one end of a range that stands)}. A guide for a new period, and a figure that only stands above last year's or above the "
    "quarter just reported, is no move. Then value: raise, cut, mixed (some of the company's figures better AND some worse), reaffirm (\"we "
    "continue to expect\", \"no change to our targets\", also when the company keeps its guide and only one small line of it moved), withdraw, initiate (every figure is the first guide for its period, and management "
    "does not call it a raise or a cut), none "
    "(only when guide is empty; it takes no quote).\n"
    "  not_in_guide: list of what management says the guide leaves OUT (\"excludes any effect of the merger\"): {item, source, "
    "quote}. What the guide includes or assumes is no item.\n"
    "  key_numbers: the 3 numbers that matter most for this quarter, most important first, at most 3: RESULTS, never an "
    "expectation: {name, period, value (the level, or null when only a change is stated), value_high (the top of a "
    "range, else null), unit, change (the change against the SAME PERIOD LAST YEAR, only when the quote states it, else "
    "null), change_unit, prior (the figure of the same period last year, in the same unit, only when the quote states it, "
    "else null), source, quote}. Every item should carry change or prior: when the text gives the number several times, "
    "quote the sentence that says how it stood against last year, else the table row that holds both figures. Take the "
    "numbers the company is judged by: first the whole company's revenue, then its EPS or profit as reported, then the one "
    "figure this quarter turned on (margin, orders, backlog, users, cash); no plant or capacity detail. period is the span the figure covers: quarter, year_to_date, full_year or unclear; read it "
    "from the quote, from the sentences before it or from the heading of its table, never from the call being about a "
    "quarter: a fourth-quarter release often gives the full year beside the quarter. When the text gives both, take the "
    "quarter's. A balance on the quarter's last day is quarter. Never a change against the previous quarter.\n"
    "  why: {sales, profit}: notes for the next field, at most 40 words each: what management says, anywhere in the release and in the whole "
    "prepared speech, made the whole company's sales go up or down, and what made its profit, EPS or margin go up or down, with the source numbers. Look past the sentence that "
    "only splits the number: who bought more or less, what was launched, lost, delayed, dearer, refunded or charged. \"nothing said\" when it gives no reason.\n"
    "  cause: why results grew or fell in management's own words, at most 3, taken from why: {subject (what moved, with "
    "its segment's name when the sentence is about a segment), direction (up or down: the way the "
    "subject itself moved), source, quote, reason (at most 200 characters, only from its quote), kind}. The first item is why the whole "
    "company's revenue or sales moved, the next ones profit or margin, or the largest segment: look for it in the release AND in the prepared speech, "
    "where the reason often stands some sentences after the number. kind, decided last, says what the reason "
    "is: event (a site opened, a law, a strike, a storm), one_off (a charge, a gain, an adjustment, an unusual quarter last year), price, volume (units, traffic, users, "
    "balances), demand (also an end market, such as data centers or autos, or a group of customers that buys more), mix, product (a launch, a better product or assortment, share won, an acquisition, a sale of assets), "
    "customer (a contract, an order, a delivery put off), cost (input prices, headcount, pay, a "
    "cost program), efficiency (productivity, a better process, fixed costs spread over more sales), market (interest rates, the stock market, the economy), currency; or parts, "
    "when a sum is only split (sales into volume and price, comparable sales into traffic and ticket), when the quote only says which product or market sold more or less (\"higher sales of X in market Y\") or names ONLY the company's own segments, regions, product lines or lines of the income statement and nothing that says why THEY moved "
    "(\"driven by 10% growth in segment X\", \"due to lower SG&A\"), or praise (\"disciplined execution\"). A quote "
    "that names a part and a reason has the reason's kind. When a quote has only parts, take instead the sentence that says why the largest part moved: what brought the "
    "traffic, the volume or the segment's growth. Subject, direction and reason must fit together: sales that rose less than hoped because of weak demand are \"sales growth\", down.\n"
    "  risks: what management itself says is going wrong or may go wrong for the business from here on, at most 5, the "
    "largest first: {risk (at most 200 characters, only from its quote), source, quote, ahead (what it will cost the company from here on, in at most 12 words, as "
    "management tells it: sales, profit, cash or time; \"nothing said\" when it only explains the past quarter, or no harm is named), told_as, since (when it "
    "began or was first told, as the text says it: \"July\", \"discussed last quarter\", \"first 2027 outlook\", \"\" when nothing is said), new (true when since lies in this quarter or later, or the harm is "
    "first told in this call, such as with a first outlook, a new delay or a cost larger than told before; false when it was there before or since is empty)}. "
    "Regulators' findings, delays, lost customers, weaker demand, rising costs: a thing that would cost the company sales, "
    "profit, cash or time. Few are better than five: many calls name one or two. told_as is how management itself tells it, decided "
    "from ahead: going_wrong (it hurts now and goes on), may_go_wrong (management itself expects or fears that it will hurt), over (it explains the past quarter, or is behind the company), "
    "no_concern (management says it does not hurt the company, is a strength or a chance, or demand is above supply), controlled (solved, "
    "secured or fully offset), asked_only (the worry is the analyst's), usual (a season's swing, a one-time gain that does not come back, timing between quarters, a legal, accounting or closing "
    "caution, \"no assurance\", \"can be volatile\"), own_rule (what the company itself forbids, requires, planned or chose, such as spending on its growth), if_only (a made-up "
    "case told to explain something), open (a matter the company itself has not decided yet, a task still to do). Only going_wrong and may_go_wrong are risks.\n"
    "  unanswered: list of analyst questions management did not answer: {topic, question_source (an analyst turn), "
    "question_quote (the part that was not answered), answer_source (the management turn that should have answered), "
    "answer_quote, given, settled, label}. Most questions are answered; name only those a listener would call dodged. First read EVERY management turn up to the "
    "next question, and look whether a later turn or the prepared speech answers it. given: what all those turns DO say about what was asked, in at most 15 words, \"nothing\" when they say "
    "nothing. settled, decided from given: yes, partly or no. It is yes when given holds a direction, a time, a reason, a list of what matters or a rough size "
    "(\"flattish\", \"small hundreds of millions\", \"30% to 40%\") and the analyst did not ask for an exact number or date, and when the main part of a question of several parts is "
    "answered; no when given is \"nothing\", a refusal (\"we don't break that out\") or another subject. Only no and partly are items. label: no_number (the question asks for a number or a date and the answer has "
    "none), range_only (a number was asked, only a range so wide came that it settles nothing), follow_up (\"we'll come back to you\"), deflected "
    "(speaks of something else or declines), unclear (speaks of it and settles nothing).\n"
    "  management_change: list of CEO, CFO or other officer changes, also a new officer who speaks for the "
    "first time in the role: {role, change (departure, appointment, "
    "interim, transition), person, effective (date or text as stated, or \"\"), source, quote}.\n"
    "  promises: list of non-numeric commitments with a date or period (\"plant online by year-end\", \"deal closes "
    "in H2\"): {kind, promise (with its condition, if it has one), due (as stated), source, quote}. kind is action (something the "
    "company itself will do by then), figure (a number it expects: that is a guide), other_party (a customer's, supplier's or regulator's plan) or no_commitment; "
    "only action is a promise. A hope (\"we're hopeful\"), "
    "\"as soon as we can\", a planning assumption or a financial guide is no promise.\n"
    "  promise_status: for each PREVIOUS PROMISE [P<n>] listed, if any: {ref (\"P1\"), status (kept, slipped, "
    "dropped, not_mentioned), source, quote}; not_mentioned takes no source or quote.\n"
    "  call_format: {prepared_separately (true when the call says its prepared remarks were published separately and "
    "only Q&A follows), source, quote (for a true value)}.\n"
    "  tone_prepared, tone_answers: {value, quotes: [1 to 3 of {source, quote}]}: how management speaks of the business "
    "AHEAD in its prepared speech (before the first analyst turn), and in its answers to analysts: much_weaker, weaker, "
    "mixed, stronger, much_stronger, or not_stated when it does not say. mixed means that management itself names good AND bad things ahead that "
    "both matter for the whole company (growth, but a main market that stays weak, a product in trouble or costs that keep rising); one small caution among confident answers "
    "is stronger, and a worse past quarter alone is not weaker. Only management's own words in this call; no "
    "comparison with another call, no guess about the share price.\n"
    "  roles_differ: list of the turns you cite whose role in brackets is wrong by what the turn says (an analyst's turn "
    "that is management answering): {source, role (operator, ir, management or analyst), quote (the words that show "
    "it)}.\n"
    "When no release is given, no reported, prior-year or consensus figure and no beat or miss comes from memory: only "
    "what a call turn says, quoted.\n"
    "Return JSON only."
)

#: The call's year and quarter in the message's head (:func:`build_user`).
_CALL = re.compile(r"^Call: (\d{4})Q([1-4])\b", re.M)
_SOURCE = re.compile(r"^[RT]\d{1,4}$")
_LINE = re.compile(r"^\[([RTPF]\d{1,4})\] (?:\(([a-z]+)\) )?(.*)$")
_NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?|\.\d+")
#: A figure's scale, right behind it, in words or as the letter the releases write ("$7.1B").
_SCALE_WORD = re.compile(r"\s*(?:(?i:(thousand|million|billion|trillion)s?)\b|([MB])\b)")
#: The rest of a range whose scale is said once, at its end ("$0.9 to $1.1 billion").
_RANGE_REST = re.compile(rf"\s*(?:to|-|–)\s*[^\w\s]?(?:{_NUMBER.pattern})")
_SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12, "M": 1e6, "B": 1e9}
_PERCENT = re.compile(r"\s*\)?\s*(?:%|percent\b)", re.I)
_SPACE = re.compile(r"\s+")
#: A line tag of the message copied into a quote ("Gross profit [R385] $ 76,155").
_TAG = re.compile(r"\s*\[[RTPF]\d{1,4}\]\s*")
#: The characters around a cut that falls inside a number (:func:`_splits_number`).
_INSIDE = re.compile(r"\d[.,]?\d")
#: The longest quote an answer keeps, in characters.
MAX_QUOTE = 300
#: A range written in the quote: two numbers joined by to / - / and / or, "plus or minus", or a worded band. A page
#: that has one point of such a quote shows the quote, not the point (the audit's six wrong numbers, :func:`a_range`).
_RANGE = re.compile(r"\d[\d.,]*\s*(?:%|percent|million|billion|bp)?\s*(?:to|-|\u2013|and|or)\s*\$?\d"
                    r"|\$\d[\d.,]*\s*,\s*\$\d|plus or minus|\u00b1|\b(?:low|mid|high)-(?:\s*to\s*(?:low|mid|high)-)?\s*\d", re.IGNORECASE)
#: The one shape of :data:`_RANGE` that is never a range: a change and the level it led to, "77% to $18 billion".
_PCT_TO_LEVEL = re.compile(r"\d[\d.,]*\s*(?:%|percent)\s*to\s*\$\d", re.IGNORECASE)
#: The words of a move, up or down.
_UP = (r"increas(?:ed?|es|ing)|grew|grow(?:th|n|s|ing)?|r[oi]sen?|rises|up|gain(?:ed|s)?|improv(?:ed|ement|es|ing)"
       r"|expan(?:ded|sion)|surg(?:ed?|es|ing)")
_DOWN = r"decreas(?:ed?|es|ing)|declin(?:ed?|es|ing)|down|fell|dropp?(?:ed)?|contract(?:ed|ion)|reduc(?:ed|tion)"
_ABOUT = r"(?:approximately|about|around|nearly|almost|roughly|over|more than|slightly|another|(?:US)?\$|RMB|BRL|\s)*"
#: The move's word right before the figure ("declined 26%", "growth of $0.55"), or a few words and then "by" ("reduced
#: revenue from X by nearly 50%"). "Lower margin of 20%" and "down at 74%" may be levels, so they get no sign.
_MOVED = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\b(?:\s+(?:by|of)\b"
                    rf"|(?:(?!\b(?:to|driven|led|offset|helped|supported|impacted|fueled)\b)[^\d,;.$]){{1,50}}?\bby\b)?"
                    rf"\s*{_ABOUT}$", re.I)
_UP_WORD = re.compile(rf"\b(?:{_UP}|higher|stronger|strength|record|accelerat\w*)\b", re.I)
_DOWN_WORD = re.compile(rf"\b(?:{_DOWN}|lower|weak\w*|soft\w*|slow\w*|headwinds?|pressur\w*)\b", re.I)
#: "Revenue grew to $40 million, or 8%": the move's word stands before the level, the figure after it.
_MOVED_TO = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\s+to\s+{_ABOUT}[\d.,]+\s*(?:thousand|million|billion)?,?"
                       rf"\s*(?:or\s+)?{_ABOUT}$", re.I)
#: "A decrease of $105 million, or 70%": one move, told in money and in percent.
_MOVED_OR = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\s+(?:of\s+|by\s+)?{_ABOUT}[\d.,]*\d\s*(?:thousand|million|billion)?,?"
                       rf"\s*or\s+{_ABOUT}$", re.I)
#: "Grew 5% sequentially and 12% year over year": one move's word for two figures, with no other such word between.
_MOVED_AND = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\s+(?:by\s+)?{_ABOUT}\d[\d.,]*\s*(?:%|percent)?"
                        rf"(?:(?!\b(?:{_UP}|{_DOWN})\b)[^\d;.]){{1,40}}?\band\s+{_ABOUT}$", re.I)
#: "An increase of 18% and 22%, respectively": the word before the first of two.
_MOVED_BOTH = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\s+of\s+{_ABOUT}\d[\d.,]*\s*(?:%|percent)?\s+and\s+{_ABOUT}$", re.I)
_RESPECTIVELY = re.compile(r"\s*(?:%|percent)?,?\s*respectively\b", re.I)
#: The word right behind the figure: "12% above last year's weak quarter", "an 8% decrease".
_SIDE_AFTER = re.compile(
    r"[-\s]*(?:%|percent(?:age points?)?|basis[- ]points?|bps?|points|cents|thousand|million|billion)?"
    r"(?:\s+(?:year[- ](?:over|on)[- ]year|y/?o/?y|organic|constant[- ]currency|reported|annual|net|sales|revenue|"
    rf"comparable|adjusted))*\s+(?:(?P<up>above|ahead of|higher|better|{_UP})|(?P<down>below|behind|lower|worse|fewer|{_DOWN}))\b",
    re.I)
#: "Revenue was higher by 8% year over year", "better than the same quarter a year ago by 350 basis points": the word before the figure.
_HIGHER_BY = re.compile(rf"\b(?:(?P<up>higher|better)|(?P<down>lower|worse))(?P<than> than [^\d;.]{{1,60}}?)? by\s*{_ABOUT}$", re.I)
#: "Growth accelerating to 30%", "gross margin of 29.9%, +80 bps": a rate of growth, and a plus sign.
_GROWTH_AT = re.compile(rf"(?P<up>\bgrowth (?:accelerat|slow|moderat|decelerat)\w* to\s*{_ABOUT}|(?<![\w%)])\+\s?[$€£]?)$|(?P<down>(?!))", re.I)
#: What a figure is held against that is no year: "+3% vs guidance".
_AGAINST_A_PLAN = re.compile(r"\s*(?:%|percent|basis points|bps?|points|thousand|million|billion)?\s*(?:higher |lower |better |worse )?(?:than|from|relative to|vs\.?|versus|above|below|ahead of|against|compared (?:to|with)) "
                             r"(?:(?!year)[\w'’-]+ ){0,4}?(?:guid\w*|outlook|plan|budget|consensus|expect\w*|estimates?|forecasts?|targets?|model|street|analysts?|mid-?point|range)\b", re.I)
#: A number that is better when it is higher, and what makes such a name another number's: of any other name "improved by 20 basis points" has no side.
_BETTER_WHEN_HIGHER = re.compile(r"\b(?:revenues?|sales|margins?|income|profits?|earnings|eps|ebitda|ebit|ffo|cash flows?|bookings|orders|backlog|production|volumes?|deliveries|users|customers|deposits)\b", re.I)
_NOT_THE_HIGHER = re.compile(r"\bloss|\bcosts?\b|expens|\bcharge|\btax rate|\bdays\b|\bmarketing\b|s?g&a|administrative|opex|\bpercentage of|\bratio\b|\bas a (?:%|percent)", re.I)
_BETTER = re.compile(r"\b(?:improv\w*|better|worse)\b", re.I)
#: A profit's name: its figure in brackets is a loss, which a cost's or a payment's is not. A name that says "loss" has the side in it, and a tax is a cost.
_PROFIT = re.compile(r"\b(?:income|earnings|profit|eps|ebitda|ebit|ffo|cash flows?|margins?)\b", re.I)
_NO_PROFIT = re.compile(r"\bloss|(?<!before )\bincome tax|\btax(?:es)? (?:expense|provision|benefit|rate)|\bexpense|\bcosts?\b", re.I)
_PERIOD_NAME = re.compile(r"\b(?:Q[1-4]|[1-4]Q)(?:\s?['’]?\d\d)?\b|\b(?:FY\s?)?20[1-3]\d\b|\bFY\s?\d\d\b", re.I)
_OR_LOSS = re.compile(r"\(\s*loss(?:es)?\s*\)", re.I)
#: What the company says it does to its guide ("we are lowering our full-year outlook"), by the direction that denies, and the words
#: that speak for that direction after all. "Increased uncertainty ... outlook" and "after raising guidance in July" say neither.
_OTHER_WAY = {side: (re.compile(rf"\b(?:we|company|management)(?:['’](?:re|ve)| are| is| have| has)?(?: now| also| again| therefore)? (?:{verbs}) "
                             r"(?:our|its|the) (?:[\w'’-]+ ){0,6}?(?:guidance|outlook|forecast)\b", re.I),
                  re.compile(rf"\b(?:{words})", re.I))
           for side, verbs, words in (
               ("raise", "lower(?:ed|s|ing)?|reduc(?:e|ed|es|ing)|cut(?:s|ting)?|trim(?:s|med|ming)?", "rais|increas|lift|higher|above|better|improv|cost|expens|capital|capex|loss|tax|charge"),
               ("cut", "rais(?:e|ed|es|ing)|increas(?:e|ed|es|ing)|lift(?:ed|s|ing)?", "lower|reduc|cut|trim|below|down|weak|less|worse|cost|expens|capital|capex|loss|tax|charge"))}
#: The same period of last year, the one comparison a key number's ``change`` may have.
_LAST_YEAR = re.compile(
    r"year[- ]+(?:over|on)[- ]+year|\by/?o/?y\b|\by/y\b|(?:prior|last|previous)[- ](?:fiscal )?year(?![- ]end)|"
    r"a year (?:ago|earlier)|year[- ](?:ago|earlier)|"
    r"\b(?:(?:compared|in comparison) (?:to|with)|relative to|versus|vs\.?|from|over) (?:[$€£]?\d[\d.,]*\s*(?:%|percent|cents|thousand|million|"
    r"billion)? (?:in|for) )?(?:the )?(?:same (?:quarter|period)|"
    r"(?:(?:three|3) months|(?:fiscal )?quarter|period) ended (?P<ended>[a-z]+\.? \d\d?, 20[1-3]\d)|(?:fiscal )?(?P<year>20[1-3]\d)\b(?! (?:new|customers|stores|units|employees|locations|levels?)\b))", re.I)
#: A quarter a change is measured from, by its name; ``year`` or ``before`` when its year is said with it. Only the
#: call's own quarter of a named year is last year's; "up 8% from Q1" is a change within the year.
_NAMED_QUARTER = re.compile(
    r"\b(?:(?:compared|in comparison) (?:to|with)|versus|vs\.?|from|over|than|against) (?:[$€£]?\d[\d.,]*\s*(?:%|percent|cents|thousand|"
    r"million|billion)? (?:in|for) )?(?:the |our )?(?:(?P<before>(?:fiscal (?:year )?|fy)?(?:20)?\d\d|(?:last|prior|previous) "
    r"year)(?:['’]s)? )?(?:fiscal )?(?:(?P<word>first|second|third|fourth|march|june|september|december)[- ](?:fiscal )?quarter|"
    r"q(?P<digit>[1-4])\b)(?P<year>,? (?:of )?(?:the )?(?:(?:fiscal (?:year )?|fy)?20\d\d|(?:fiscal |fy)\d\d|"
    r"(?:last|prior|previous) (?:fiscal )?year|a year (?:ago|earlier)))?", re.I)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
#: A call's own fiscal year and quarter, and the day that quarter ended, when the text says it.
Call = tuple[int, int, date | None]
_NTH = {"first": 1, "second": 2, "third": 3, "fourth": 4}
#: A change against the quarter before, or against the last balance sheet.
_SEQUENTIAL = re.compile(r"\bsequential|\blinked[- ]quarter|\btrailing quarter|\bannuali[sz]ed\b(?! (?:recurring|revenue|run))|quarter[- ](?:over|on)[- ]quarter|\bq/?o/?q\b|\bq/q\b|(?:prior|previous|last|preceding) quarter|"
                         r"\bfrom (?:january|february|march|april|may|june|july|august|september|october|november|december)\b(?! 20)", re.I)
#: The last balance sheet of the year before: last year's own quarter only in a fourth quarter.
_YEAR_END = re.compile(r"\byear[- ]end\b|\b(?:end|close) of (?:the )?(?:last|prior|previous) (?:fiscal )?year\b(?!(?:['’]s)?[- ](?:\w+ )?"
                       r"(?:quarter|period))", re.I)
#: The day a quarter ended, as a release names it.
_QUARTER_ENDED = re.compile(r"\b(?:(?:three|3) months|quarter|period) ended ([a-z]+\.? \d\d?, 20[1-3]\d)\b", re.I)
#: "2Q25", "Q2'25", "Q2 25": one way of naming a quarter.
_SHORT_QUARTER = re.compile(r"\b(?:([1-4])Q|Q([1-4]))\s?['’]?(?:20)?([1-3]\d)\b", re.I)
#: A number told a second time a share, between a figure and its period ("$37 million, or $1.05 per diluted share, in ...").
_RIGHT_AGAINST = re.compile(r"\s*(?:%|percent|thousand|million|billion)?(?:,?\s*or\s*[$€£]?[\d.,]+\s*(?:%|percent|thousand|million|billion)?,?)?(?: (?:increase|decrease|decline|"
                            r"growth|improvement|rise|drop|reduction))?,? (?:as )?(?:compared (?:to|with)|from|versus|vs\.?|over)(?: (?!and\b|second\b|prior\b|previous\b)[a-z]+){0,4}\s*[$€£(]*", re.I)
_A_SHARE = re.compile(r" (?:per|a) (?:(?:basic|diluted|common) )?share(?: (?:reported|earned))?(?= (?:in|for|reported)\b)", re.I)
_PER_SHARE = re.compile(r",?\s*(?:or\s+)?[^\w\s]*\d[\d.,]*\)?\s+(?:per|a) (?:(?:basic|diluted|common)(?: and \w+)? )?share\b,?", re.I)
#: Words that say a risk is no news, and those that say it only when the model names no recent start: "we will continue to expense"
#: may tell of a delay heard first in this call.
_KNOWN = re.compile(r"\b(?:as we(?:'ve| have)? (?:\w+ )?(?:discussed|said|noted|mentioned|shared|described)|previously|"
                    r"for (?:several|many|some|a few|the past|the last))\b", re.I)
_GOES_ON = re.compile(r"\b(?:continu(?:es?|ed|ing)|remain(?:s|ed|ing)?|ongoing|still)\b", re.I)
#: Words that say only that nobody knows, that it is so every year, or that the harm is not expected: a caution, not a risk. The
#: model calls these ``may_go_wrong`` too. No list of harm words stands beside it: tried on round 2's calls (26 Dec 2026), it lost one risk in four.
_CAUTION = re.compile(
    r"\b(?:higher or lower|no (?:assurance|guarantee)|can(?:'t|not) (?:predict|assure)|(?:may|might) not (?:result|close|occur)|"
    r"subject to (?:\S+ ){0,2}conditions|outside this range|(?:be|some) volatil\w*|(?<!been )seasonally (?:lower|softer|weaker|slower)|"
    r"(?:reflecting|due to|with|expect) (?:normal|typical|usual) (?:\w+ )?seasonality|toughest quarter|(?:typically|usually|normally) (?:does )?(?:soft|slow|weak|declin|drop|lower|dip)\w*|"
    r"tougher Q[1-4]|for whatever reason|people (?:might|may) have questions|remains a factor(?: in\b|$)|(?:no|not expect(?:ing)?(?: any| a)?|not see(?:ing)?(?: any| a)?|don't (?:expect|see)(?: any| a)?|without) "
    r"(?:\w+ )?(?:risks?|delays?|impacts?|disruptions?|pressure|slowdown)|(?:inflation|tariffs?|pressures?|headwinds?|costs?) (?:(?!not )\w+ ){0,2}(?:eas|abat|moderat|improv)(?:e|es|ed|ing)|"
    r"lower (?:\w+ )?(?:costs?|expenses?|tax rate))\b|^if we (?:\w+ )?(?:fall|fail|do not|don't)\b", re.I)
#: What follows a caution's words and makes a risk of the line after all: "no impact this year but a $300 million hit to 2027 sales".
_HARM_AFTER = re.compile(r"\b(?:but|however|yet|although)\b|\b(?:will|would|could|may|might) (?:\w+ )?(?:reduce|cut|hurt|weigh|lower|delay|cost|pressure)\b|"
                         r"(?<=cost) (?:alternativ|provid|compet|product|option|supplier|rival|countr|region|generic|import)", re.I)
#: A sum split into its two factors, with nothing that says why either moved ("volume plus 230 basis points of price").
_SPLIT_SIDES = re.compile(r"volume|pric|transaction|traffic|ticket|unit")
_SPLIT_WORDS = re.compile(
    r"\b(?:driven|primarily|mainly|partially|partly|largely|offset|due|by|to|of|in|on|a|an|the|as|well|both|across|all|and|plus|with|from|more|than|which|were|was|"
    r"higher|lower|increased?|decreased?|declined?|increases|decreases|growth|gains?|positive|favorable|unfavorable|net|sales|average|selling|realized|organic|total|"
    r"volumes?|pric(?:e|es|ing)|transactions?|traffic|tickets?|size|units?|number|products?|categor(?:y|ies)|basis|points?|percent|bps?)\b|[^A-Za-z]+", re.I)
#: What the model writes where a risk's words name no harm from here on.
_NOTHING_AHEAD = re.compile(r"(?:nothing|none(?! of)|no harm|not (?:said|stated|named))\b", re.I)
#: A paragraph that looks ahead: a guide's figure in one that does not may be a result.
_AHEAD = re.compile(r"guidance|outlook|expect|anticipat|forecast|target|project(?:s|ed|ion)|\bwill\b", re.I)
#: A table's cell that says its unit or a note ("100 basis points", "$ 100 (unaudited)"); a year or a list's number opens a label.
_FIGURE_CELL = re.compile(r"\W*(?!20\d\d\s+[a-z]|\d\d?\.\s)\d[\d.,]*\W*(?:[a-z]+\W*){0,2}$", re.I)
#: The end of a row that is one paragraph ("Revenues $ 975 $ 1,025"), or of a title ("Highlights:"); not a footnote's mark.
_ENDS_A_ROW = re.compile(r"\s(?:[$€£]\s*\(?\d[\d.,]*|\(?\d[\d.,]+)\)?\s*(?:%|thousand|million|billion)?$|%\)?$|:$")
#: A number with no currency, percent or scale: a name's, not an amount.
_NAME_NUMBER = re.compile(r"(?<![\d.,$€£])\b\d{3}(?:-\d\d?)?\b(?!-?[\d.,]*\d|\s*(?:%|percent|basis|bps?|thousand|million|billion|items?|people|employees|stores))", re.I)
#: An amount in an answer: "around $4 billion each year", "3% to 4%".
_AMOUNT = re.compile(r"[$€£]\s?\d|\d[\d.,]*\s*(?:%|percent\b|basis points|bps\b|million\b|billion\b)", re.I)
_REFUSED = re.compile(r"too early|more (?:colou?r|detail|to share)|\b(?:won['’]t|can['’]t|cannot|not going to|not ready|not able|don['’]t (?:have|want|give|guide))\b"
                      r"|get back to you|come back to you|(?:not|n['’]t) (?:\w+ )?(?:provid|disclos|giv|put|shar|guid|quantif|comment|break)\w*", re.I)
_PLUS_MINUS = re.compile(r"plus or minus|±|\+/-", re.I)
#: A list's bullet, at the start of a release paragraph.
_BULLET = re.compile(r"\s*([•▪◦●■‣∙·*–-]|l(?= [A-Z]))\s")
_LONE_MARK = re.compile(r"\s*[•▪◦●■‣∙·]\s*")
_NOTE = re.compile(r"unless otherwise", re.I)
#: A guide with one open end, and one that lies outside the range it names ("above the 17% to 20% range").
_MOST = re.compile(r"(?:at most|(?:less|fewer|lower) than|under|below|up to|shy of|"
                   r"south of|as (?:much|high|many) as|(?:maximum|cap) of|[<≤])(?: (?:approximately|about|roughly|around|the|an?|our))*(?: (?:usd|gbp|eur|cad|aud|chf|jpy|inr|rmb|cny|hkd|twd|krw|brl|mxn|sek|nok|dkk)\b)?[\s$€£~(]*$", re.I)
_LEAST = re.compile(r"(?:at least|(?:more|greater|higher|better) than|over|above|north of|exceed\w*|"
                    r"in excess of|upwards? of|beyond|surpass\w*|(?:minimum|floor) of|as (?:low|little|few) as|[>≥])(?: (?:approximately|about|roughly|around|the|an?|our))*(?: (?:usd|gbp|eur|cad|aud|chf|jpy|inr|rmb|cny|hkd|twd|krw|brl|mxn|sek|nok|dkk)\b)?[\s$€£~(]*$", re.I)
_SIDE_BEHIND = re.compile(r"\s*(?:%|percent|thousand|million|billion|x|bps?|basis points|points)?\s*(?:(?P<least>\+(?!\s*/)|-? ?plus\b(?! or minus| another| an?\b| [$€£\d])|or (?:more|better|higher|above|greater)\b)"
                          r"|or (?:less|lower|below|fewer)\b)", re.I)
_NOT = re.compile(r"(?:\b(?:not|no|never|cannot|without)\b|n['’]t\b|\bfrom(?= (?:exceeding|going|rising|falling)))(?!(?: [\w'’-]+)* (?:and|but|which|that|while)\b)"
                  r"(?: [\w'’-]+){0,7}[\s$€£~(]*$", re.I)
_MOVES_UP_TO = re.compile(r"\b(?:ramp|step|go|goes|going|mov|scal|build|back|grow|increas)(?:e|es|ed|s|ing|ping|ped)? up to(?: [a-z]+)*[\s$€£~(]*$|\bback up to(?: [a-z]+)*[\s$€£~(]*$", re.I)
#: A denial anywhere in the quote, and the words that open one end of a guide the model gave as a point.
_DENIED = re.compile(r"\b(?:not|never|cannot|without|no longer|avoid|prevent|keep)\b|n['’]t\b", re.I)
_OPENS = re.compile(r"\b(?:at (?:least|most)|(?:more|greater|less|fewer) than|in excess of|exceed(?:s|ing)?|north of|shy of|above|below|under|(?:of|be) up to|"
                    r"(?<!roll )(?<!turn )(?<!carry )(?<!take )(?<!rolling )(?<!turning )over)(?: (?:approximately|about|the|an?|our))*\s*[$€£]?(?=\d)|"
                    r"\d\s*(?:%|percent|x)?(?:\+(?!\s*/)|-plus\b)", re.I)
#: What :func:`one_end` says of a denied bound.
NEGATED = "negated"
_OUTSIDE = re.compile(r"\b(?:(above|exceeds?|exceeding)|(below|under)) (?:(?:the |our |its )?(?:(high|top|upper)|(low|lower|bottom)) end of )?(?:the |our |its |a )?"
                      r"(?:(?!mid|half|high\b|low\b|and\b|or\b)[a-z-]+ ){0,3}[$€£]?(\d[\d.,]*\d|\d)\s*(?:%|percent|thousand|million|billion)?\s*(?:to|-|–|and)\s*[$€£]?(\d[\d.,]*\d|\d)"
                      r"\s*(?:%|percent|thousand|million|billion)?(?: [a-z]+)? range\b", re.I)
_ADJUSTED = re.compile(r"\bnon-gaap\b|\badjusted\b", re.I)
_NON_GAAP = re.compile(r"\bnon-gaap\b", re.I)
_GAAP = re.compile(r"(?<!non-)\bgaap\b", re.I)
#: Names of numbers, where one stands between another's name and a figure.
_METRIC = re.compile(r"\b(?:revenues?|sales|income|profits?|earnings|eps|ebitda|margins?|loss(?:es)?|orders?|backlog|bookings|cash|costs?|expenses?|volumes?|users|"
                     r"customers|deposits|loans|assets)\b", re.I)
#: A metric that is told on a GAAP and on an adjusted basis, and the head over a table that says which ("Non-GAAP (1)").
_HAS_BASIS = re.compile(r"margin|expens|income|earnings|\beps\b|ebitda|\btax|profit|\bcosts?\b", re.I)
_BASIS_HEAD = re.compile(r"\W*(?:non-)?gaap\W*(?:\d\W*)?$|(?!.*\b(?:not|no|reconcil\w*|provid\w*)\b)(?=.{0,40}\bgaap\b).{0,60}\b(?:guidance|outlook)\W*$", re.I)
#: "One to two points of margin": a small figure written as a word.
_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
#: A level told in words only ("low double digits", "low 20s", "mid- to high-single-digit"): a figure beside it is the model's.
_ONE_LEVEL = (r"(?:very )?(?:low|mid|middle|high|upper)(?:er)?(?:(?:-| )+(?:single|double|triple))?(?:(?:-| )*(?:to|and|or|–)(?:-| )*(?:low|mid|middle|high|upper))?"
              r"(?:-| )+(?:(?:single|double|triple)(?:-| )digits?|teens|(?:twent|thirt|fort|fift)ies|\d0s)\b")
_LEVEL_WORDS = re.compile(rf"\b{_ONE_LEVEL}(?: (?:to|or) (?:the )?{_ONE_LEVEL})?", re.I)
#: A percent told as a place inside it ("mid-7% range", "low- to mid-7%"): no figure either.
_NEAR_A_PERCENT = re.compile(r"\b(?:low|mid|high|upper)(?:-| )(?:to(?:-| )(?:low|mid|high|upper)(?:-| ))?(\d+(?:\.\d+)?)\s?(?:%|percent)", re.I)
#: The fall a level in words is one of: "decline in the" of "decline in the mid-to-high single digits".
_FALLS = re.compile(rf"\b(?:{_DOWN}|declining|decreasing|lower)(?: (?:by|in|at|of|to|the|a|an|approximately|about|around|roughly))*\s*$", re.I)
#: Words of a metric's name that already say it is a move.
_NAMES_A_MOVE = re.compile(r"grow|increas|decreas|declin|reduc|change|expan|improv|saving|step|headwind|tailwind|impact|benefit", re.I)
#: What a company counts or weighs, right behind a figure and its scale ("3.0 billion pounds of copper"): no money.
_COUNTED = re.compile(r"(?:-| )*(?:(?:thousand|million|billion)-to-[\d.,]+-)?(?:(thousand|million|billion|trillion)(?:-| )+)?(?:(?:metric|short|long|troy) )?(shares|pounds?|ounces|barrels|tons|tonnes|gallons|bushels|carats)\b", re.I)
_MONEY = re.compile(r"^(?:[A-Z]{3}\b|[$€£])\s*")
#: Words before a figure that say it is where the guide stood: "up from our prior guide of 20%", not "from subscriptions will grow 30%".
_WAS_AT = re.compile(r"\b(?:from|versus|vs\.?|compared (?:to|with)|prior|previous(?:ly)?)"
                     r"(?: (?:our|the|a|its|prior|previous|earlier|original|guide|guidance|outlook|range|view|of|about|approximately))*[ ~]*$", re.I)
_SHARE_COUNT = re.compile(r"\bshares? (?:count|outstanding)\b", re.I)
_WORD_FIGURE = re.compile(rf"\b({'|'.join(_WORDS[1:])})\b(?= (?:to|or|and) (?:{'|'.join(_WORDS[1:])})\b| (?:(?:percentage|basis|full) )?points?\b| percent\b)", re.I)
#: A word a release's file breaks in two ("Pu rified"), whose quote the model writes whole, or the blank it leaves before a comma.
_IN_LETTERS = re.compile(r"(?<=[A-Za-z]) (?=[A-Za-z])|(?<=\w) (?=[,;]\s)")
_SENTENCE = re.compile(r"(?<=[.!?;])\s+")
#: Words of a number's name that many numbers share.
_PLAIN_WORDS = frozenset(("total", "adjusted", "quarterly", "quarter", "gaap", "consolidated", "reported", "company", "share",
                          "third", "second", "first", "fourth", "diluted", "organic"))
#: What stands between last year's figure and its period: "$(1.51 per share) reported in the prior year quarter".
_AFTER_PRIOR = re.compile(r"^[\s)%]*(?:(?:thousand|million|billion|percent|basis points|bps?|cents|(?:per|a) (?:diluted )?share)[\s),]*)*(?:\s*,(?= (?:in|for|during) ))?\s*"
                          r"(?:(?:reported|recorded|earned|achieved|generated)\s+)?(?:(?:in|for|during|of)\s+)?", re.I)
_OF_WHAT = re.compile(r"\s*(?:thousand|million|billion)?\s+of ((?:[a-z-]+ ){1,4})(?=for )", re.I)
#: A period of last year named before its figure ("compared with third-quarter 2025 profit per share of $4.88"), and what opens its part of the sentence.
_THEN = re.compile(r"\b(?:(?:first|second|third|fourth)[- ](?:fiscal )?quarter|q[1-4]),? ?(?:of )?(?:the )?(?:fiscal (?:year )?|fy)?(?:20[1-3]\d|last year|(?:prior|previous) year)\b|"
                   r"\b(?:the )?(?:same (?:quarter|period)|(?:year-ago|prior[- ]year) (?:quarter|period))\b", re.I)
#: What opens last year's side of a comparison.
_HELD_BESIDE = re.compile(r"\b(?:compared (?:to|with)|versus|vs\.?|against|from|than)\s", re.I)
#: Words that say on which basis a number stands, and those that may stand between a period and its figure beside the number's own.
_BASIS = re.compile(r"\b(?:non-gaap|adjusted|core|operating|underlying|normali[sz]ed|pro forma|organic|comparable|constant[- ]currency|same-store|excluding)\b", re.I)
_LINKS = frozenset("a an the of was were or for in at per share diluted basic net thousand million billion".split())
_NO_QUALIFIER = frozenset("today quarter fiscal year the our and but while with record strong solid announced delivered generated achieved had earning income profit loss net ended month september june march december".split())
_THEN_OPENS = re.compile(r"\b(?:compared (?:to|with)|versus|vs\.?|, and)\s", re.I)
#: Words right before a figure that say something moved from it.
_FROM = re.compile(r"\b(?:from|versus|vs\.?|compared (?:to|with))\s+(?:a |an )?(?:loss of |income of )?[^\w\s]*\s*$", re.I)
#: Lines of a guide that say nothing of better or worse, and those of its costs.
_NEITHER = re.compile(r"\bcap(?:ital )?(?:ex\b|expend\w*|spend\w*|invest\w*)|\b(?:effective )?(?:income )?tax rate|\bshare count|\b(?:diluted )?shares outstanding", re.I)
_OUTLOOK = re.compile(r"outlook|guidance|expect|target", re.I)
_COST = re.compile(r"\b(?:costs?|expens\w*|opex|sg&a|charges?|spend\w*|losses)\b", re.I)
#: One column's head: a quarter with its year, or a year alone.
_COLUMN = re.compile(r"\b(?:F?Q([1-4])|([1-4])Q)[-\s]?(?:FY\s?|fiscal )?['’]?((?:20)?[1-3]\d)\b|\b(?:FY\s?)?(20[1-3]\d)\b", re.I)
_COLUMN_WORD = re.compile(r"\b(?:[qy]/[qy]|yoy|qoq|change|chg)\b", re.I)
#: A change in points behind a figure of a table's row: "(10.4) pts.".
_POINTS = re.compile(r"\s*\)?\s*(?:p?pts?\b|pp\b|bps?\b|points?\b|basis\b)", re.I)
#: What may stand between two columns' heads; other words are a title's or a sentence's ("Q3 2026 Financial Summary").
_BETWEEN_HEADS = re.compile(r"\b(?:at|for|the|to|date|(?:[369]|1[234]|26|39|40|5[23])[- ](?:months|weeks)|(?:thirteen|fourteen|twenty-six|thirty-nine|forty|fifty-two|fifty-three)[- ]weeks|weeks|[qy]/[qy]|yoy|qoq|change|chg|(?:three|six|nine|twelve) months|months|quarters?|years?|ytd|ltm|ttm|ended|ending|fiscal|fy|first|second|third|fourth|full|as of|actual|"
                            r"reported|restated|adjusted|unaudited|audited|(?:non-)?gaap|vs|versus|percent|favorable|unfavorable|increase|decrease|inc|dec|variance|revenues?|sales|of|ago|prior|current|b|w|f|u|"
                            rf"(?:{'|'.join(_MONTHS)})[a-z]*)\b", re.I)
#: Between two heads: the span the next ones are of, and a column of a change.
_SPAN = re.compile(r"\b(?:three|six|nine|twelve|3|6|9|12) months\b|\b(?:[a-z]+-)?[a-z\d]+[- ]weeks\b|\byear[- ]to[- ]date\b|\bytd\b|\bquarters? ended\b|\b(?:fiscal |full )?years? ended\b|\bfull year\b", re.I)
_CHANGE_HEAD = re.compile(r"\s*[$%Δ]?\s*(?:\b(?:[qy]/[qy]|yoy|qoq|change|chg|variance|(?:un)?favorable|increase|decrease|inc|dec|[bf]/\(?[wu])\b)(?:\W{0,3}\b(?:decrease|dec|unfavorable)\b)?|(?:^|\s)[$%Δ](?=\s|$)", re.I)
#: A date in figures over a column: "9/30/2026".
_SLASH_DATE = re.compile(r"\b(1[0-2]|0?[1-9])/(\d\d?)/(?:20)?(\d\d)\b")
#: The last cell of a guidance table's row: "~$16.5 billion No change".
_NO_CHANGE = re.compile(r"\s*\b(?:no change|unchanged)\W*$", re.I)
#: A heading over a table, which is no row's label: "Fourth Quarter 2026 Guidance".
_HEADING = re.compile(r"(?!.*\b(?:prior|previous|old|new|updated|current|revised)\b)(?=.*(?:\bquarter\b|\b20\d\d\b|\bfull[ -]year\b)).*\b(?:guidance|outlook)\W*(?:\d\W*)?$", re.I)
#: A footnote's mark in a row's label: "Net income per share (1)".
_FOOTNOTE = re.compile(r"[a-z]\)? ?\($", re.I)
#: A date's month, over a table's columns or in a sentence.
_MONTH = re.compile(rf"\b({'|'.join(_MONTHS)})[a-z]*\.? \d")
_DAY_BEFORE = re.compile(rf"{_MONTH.pattern}$")
_MONTH_DAY = re.compile(rf"\b(?:{'|'.join(_MONTHS)})[a-z]*\.? \d\d?\b,?", re.I)
#: "Sep-26 Jun-26", "As of June 30": heads that name no year of four digits.
_MONTH_HEAD = re.compile(rf"\b(?:{'|'.join(_MONTHS)})[a-z]*\.?[-'’ ]{{1,2}}\d\d\b(?!,? 20)", re.I)
#: A day over a column that has it alone ("At December 31, 2025"): the heads of a table of one period.
_ONE_DAY = re.compile(rf"\b(?:ended|at|as of) (?:{'|'.join(_MONTHS)})[a-z]*\.? \d\d?,? 20\d\d\b", re.I)
#: The next figure of a quote, a year or a quarter's number aside.
_NEXT_FIGURE = re.compile(r"(?<![\dq.,])(?!20[1-3]\d\b)\d", re.I)
#: Words of an expectation, and of a result: the one nearest before a figure, in its own clause, says which it is.
_FORECAST = re.compile(r"\b(?:expect(?:s|ing)?|anticipat(?:es?|ing)|project(?:s|ing)?|forecast(?:s|ing)?|targets?|targeting|"
                       r"plan(?:s|ning)? (?:to|for)|on track (?:to|for)|we see|guided?|guiding|"
                       r"guidance(?!-)|outlook|will(?! (?:detail|discuss|cover|review|explain|describe|share|walk)\b)|should|likely|estimates?|looking for|range (?:is|of|for)|"
                       r"(?:expected|projected|anticipated) (?:to|at)|(?:is|are) (?:expected|projected|anticipated))\b", re.I)
_RESULT = re.compile(r"\b(?:was|were|grew|rose|fell|declined|decreased|increased|improved|came|report(?:ed|s|ing)|announce[ds]|delivered|generated|"
                     r"achieved|reached|total+ed|recorded|posted|had|ended|finished|exceeded|beat)\b", re.I)
#: A result's verb right behind the figure ("revenue of $5 billion grew 12%").
_RESULT_AFTER = re.compile(r"\s*(?:%|percent|cents|thousand|million|billion)?\s*(?:grew|rose|fell|declined|decreased|increased|"
                           r"improved|came in|beat|exceeded|(?:was|were) (?:up|down|above|below|ahead))\b", re.I)
#: The guidance a result is held against ("above the midpoint of our guidance"): no word of an expectation.
_HELD_AGAINST = re.compile(r"\b(?:above|below|ahead of|exceed\w*|beat(?:ing|s)?|versus|vs\.?|against|in line with|within|than|"
                           r"compared (?:to|with)|(?:high|low|top|upper|lower) end of)\s+(?:[\w'-]+\s+){0,5}?"
                           r"(?:guidance|outlook|forecasts?|targets?|estimates?|range)\b(?: of\b)?", re.I)
#: "Better than expected at $5.2 billion": a result, though it says "expected at".
_THAN_EXPECTED = re.compile(r"\b(?:than|as|what) (?:(?:we|was|were|had|have|originally|previously|initially) ){0,3}(?:expected|anticipated|projected|forecast(?:ed)?|planned|guided)\b", re.I)
_CLAUSE = re.compile(r";|\.(?=\s|$)")
#: Period and year labels a line may name without its quote writing them ("Q3", "FY2026", "2026"); ``against_read`` too.
_PERIOD = re.compile(r"\b(?:[QH][1-4]|FY\s?\d{2,4}|CY\s?\d{2,4}|(?:19|20)\d{2})\b", re.IGNORECASE)
#: A quarter's or a fiscal year's name; a bare 2026 is left, for it may be an amount ("$2015 million").
_QUARTER_NAME = re.compile(r"\b(?:[QH][1-4]|[1-4][QH]|(?:FY|CY)\s?['’]?\d{2,4})\b", re.I)
#: What a result is compared with (``against_read``'s miss and decline rules).
_COMPARED = re.compile(r"year[- ]over[- ]year|\by/?o/?y\b|sequential|versus|\bvs\.?|compared|prior[- ]year|last year|"
                       r"from \$?\d|\bplan\b|guid|expectation|outlook|consensus|a year ago|quarter ago", re.IGNORECASE)
#: Words that name a span longer than the quarter, and words that name the quarter (:func:`quote_period`). A year named
#: for a date or for another year ("fiscal year-end", "last fiscal year") names no span.
_YEAR_SPAN = re.compile(
    r"(?<!last )(?<!prior )(?<!previous )(?<!next )"
    + "".join(rf"(?<!{at} {the})" for at in ("end of", "ending", "exiting", "entering", "into", "start of", "beginning of")
              for the in ("", "the ", "our ", "this "))
    + r"\b(?:(?:full|fiscal|entire|whole)[- ]year\b(?![- ]end)|fiscal 20\d\d\b|for the year\b|(?:twelve|12) months ended\b)")
_YTD_SPAN = re.compile(r"(?<!last )(?<!prior )\b(?:year[- ]to[- ]date|ytd|first half|first (?:six|nine|6|9) months|"
                       r"(?:six|nine|6|9) months ended)\b")
_QUARTER_SPAN = re.compile(r"\bquarter|\bq[1-4]\b|\b(?:three|3) months\b|\bsequential")
#: What follows names the other side of a comparison, but not in "year over year", "over $100 million" or "cash flow
#: from operations"; and a plan or an annualized rate, whose year is not the figure's.
_OTHER_SIDE = re.compile(r"\b(?:compar(?:ed|ison)|versus|vs|than|(?<!year[- ])over(?! \$)|"
                         r"from(?! (?:operat|invest|financ|continuing))|(?!^)in line with|exceed\w*(?! \$)|ahead of)\b")
_PLAN = re.compile(r"guid|outlook|forecast|expect|\bplan|target|annuali[sz]ed")
_FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                       "−": "-", "\u2010": "-", "\u2011": "-", " ": " ", "\u200b": ""})


def system_prompt() -> str:
    return f"{SYSTEM}\n\nPrompt version: {PROMPT_VERSION}."


def role_of(title, speaker) -> str:
    """A turn's role from the provider's title (``Analyst``, ``CEO``, ``Operator``, ``Vice President of Investor
    Relations``); a turn with no title is ``unknown``, never guessed management."""
    t = f" {str(title or '').strip().lower()} "
    s = str(speaker or "").strip().lower()
    if "analyst" in t:
        return "analyst"
    if "operator" in t or s == "operator" or "moderator" in t:
        return "operator"
    if "investor relations" in t or " ir " in t:
        return "ir"
    return "management" if t.strip() else "unknown"


def _one_line(text) -> str:
    return _SPACE.sub(" ", str(text or "")).strip()


def release_paragraphs(text: str) -> list[str]:
    """The release cut into paragraphs (blank lines, else lines), each on one line, cut past
    :data:`RELEASE_MAX_CHARS` at a paragraph boundary."""
    raw = str(text or "")
    parts = re.split(r"\n\s*\n", raw) if "\n\n" in raw.replace("\r", "") else raw.splitlines()
    out, size = [], 0
    for p in parts:
        line = _one_line(p)
        if not line:
            continue
        if out and size + len(line) > RELEASE_MAX_CHARS:
            break
        out.append(line)
        size += len(line)
    return out


def build_user(ticker: str, quarter: str, turns: list[dict], release: dict | None = None,
               previous: list[dict] | None = None, officer_filings: list[dict] | None = None) -> str:
    """The one message: a header, the release's numbered paragraphs (when one is paired), the call's numbered turns.

    ``turns`` are ``earnings_transcript`` rows in the order spoken (``speaker``, ``title``, ``content``); ``release``
    is ``{accession, filing_date, text}`` of the same quarter's EX-99.1, or None. ``previous`` are the promises the
    company's previous read kept (``{promise, due, quote}``), listed as ``[P1]`` ... for the model to mark;
    ``officer_filings`` are its 8-K item 5.02 filings near the call (``{filing_date, accession}``), listed as
    ``[F1]`` ...: an officer change is filed there first, the call only confirms it."""
    head = [f"Ticker: {ticker}", f"Call: {quarter} (fiscal quarter as the provider labels it)"]
    if release:
        head.append(f"Release: {release.get('accession') or ''} filed {release.get('filing_date') or ''}")
    else:
        head += ["Release: none stored for this quarter", NO_RELEASE_NOTE]
    parts = head + [""]
    if release:
        parts.append("=== RELEASE ===")
        parts += [f"[R{i + 1}] {p}" for i, p in enumerate(release_paragraphs(release.get("text") or ""))]
        parts.append("")
    if officer_filings:
        parts.append("=== 8-K ITEM 5.02 (officer change) FILINGS ===")
        parts += [f"[F{i + 1}] filed {f.get('filing_date') or ''} accession {f.get('accession') or ''}"
                  for i, f in enumerate(officer_filings)]
        parts.append("")
    if previous:
        parts.append("=== PREVIOUS PROMISES (from the previous call) ===")
        parts += [f"[P{i + 1}] {_one_line(p.get('promise'))} (due: {_one_line(p.get('due'))}) "
                  f"\"{_one_line(p.get('quote'))}\"" for i, p in enumerate(previous)]
        parts.append("")
    parts.append("=== CALL ===")
    for i, t in enumerate(turns):
        content = _one_line(t.get("content"))
        if not content:
            continue
        speaker = _one_line(str(t.get("speaker") or "").replace(":", " ")) or "unknown"     # ": " ends the name
        parts.append(f"[T{i}] ({role_of(t.get('title'), t.get('speaker'))}) {speaker}: {content}")
    return "\n".join(parts) + "\n"


def sources(message: str) -> dict[str, tuple[str, str]]:
    """``{source id: (role, text)}`` of a message :func:`build_user` wrote; a release paragraph's role is
    ``release``."""
    out: dict[str, tuple[str, str]] = {}
    for line in str(message or "").splitlines():
        m = _LINE.match(line)
        if m:
            sid, role, text = m.group(1), m.group(2), m.group(3)
            kind = {"R": "release", "P": "promise", "F": "filing"}.get(sid[0])
            # A text of the source's own that looks like our tag goes too, as it does from a quote (#2790).
            out[sid] = (kind or role or "unknown", _TAG.sub(" ", text))
    return out


def said(src: dict[str, tuple[str, str]]) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """``(the sources with a turn's words alone, {turn: speaker})``: a quote is somebody's words, never their name."""
    words, who = dict(src), {}
    for sid, (role, text) in src.items():
        if sid.startswith("T"):
            who[sid], _, rest = text.partition(": ")
            words[sid] = (role, rest)
    return words, who


# ── the parse: the reply's shape ─────────────────────────────────────────────────────────────────────────────────

def _num(v):
    """A finite number, None for null; ``False`` for anything else."""
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return float(v) if math.isfinite(v) else False
    except OverflowError:                                                   # a whole number of 400 digits
        return False


def _text(v, n: int = 300) -> str:
    return _one_line(v)[:n] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


def quote_text(v) -> str:
    """A reply's quote without the message's own line tags: they are ours, not the source's words (#2780). A quote
    too long to keep never ends inside a number."""
    quote = _text(_TAG.sub(" ", v[:20 * MAX_QUOTE]) if isinstance(v, str) else v, MAX_QUOTE + 2)
    cut = quote[:MAX_QUOTE]
    return cut.rstrip("0123456789.,") if _splits_number(quote, MAX_QUOTE) else cut


def _source(v) -> str:
    s = str(v or "").strip().upper().strip("[]")
    return s if _SOURCE.match(s) else ""


def _choice(v, allowed) -> str:
    s = str(v or "").strip().lower().replace("&", "_and_").replace("-", "_").replace(" ", "_")
    return s if s in allowed else ""


def _shape(field: str, item) -> tuple[dict | None, str]:
    """One item of a list field in its stored shape, or ``(None, why)``."""
    if not isinstance(item, dict):
        return None, "not an object"
    out = {"source": _source(item.get("source")), "quote": quote_text(item.get("quote"))}
    nums: dict = {}
    if field in KINDS:
        key, kept, out_of_it = KINDS[field]
        said = str(item.get(key) or "").lower().replace("-", "_")
        for w in kept + out_of_it:
            said = said.replace(w.replace("_", " "), w)
        words = re.findall(r"[a-z_]+", said)
        if (kind := next((w for w in words if w in kept + out_of_it), "")) in out_of_it and not (
                kind == "other_party" and _DEAL_CLOSES.search(both := f"{_text(item.get('promise'))}; {out['quote']}")
                and not _OTHERS_DEAL.search(both)):
            return None, f"{key}: {kind}"
        if field == "unanswered" and kind == "partly" and _choice(item.get("label"), UNANSWERED_LABELS) == "range_only":
            return None, f"{key}: a range"                              # partly settled by a range is answered
        if field == "unanswered" and kind == "partly" and _choice(item.get("label"), UNANSWERED_LABELS) == "unclear":
            return None, f"{key}: nothing named"                        # "Yes, that's where we expect it"
    if field == "guide":
        out.update(metric=_text(item.get("metric"), 80), period=_text(item.get("period"), 40),
                   unit=_text(item.get("unit"), 40), basis=_choice(item.get("basis"), BASES) or "unspecified",
                   currency=_text(item.get("currency"), 3).upper())
        out.update(spread_unit=_text(item.get("spread_unit"), 20), words=_text(item.get("words"), 80))
        nums = {"low": _num(item.get("low")), "high": _num(item.get("high")), "spread": _num(item.get("spread"))}
        if not out["metric"] or not out["period"]:
            return None, "no metric or period"
        if nums["low"] is None and nums["high"] is None and not out["words"]:
            return None, "no number"
    elif field == "not_in_guide":
        out["item"] = _text(item.get("item"), 200)
    elif field == "key_numbers":
        out.update(name=_text(item.get("name"), 120), period=_choice(item.get("period"), PERIODS) or "unclear",
                   unit=_text(item.get("unit"), 40), change_unit=_text(item.get("change_unit"), 40))
        nums = {k: _num(item.get(k)) for k in ("value", "value_high", "change", "prior")}
        nums["change"] = nums["change"] or None              # "flat year over year" writes no 0; the level still stands
        if not out["name"] or (nums["value"] is None and nums["change"] is None):
            return None, "no name or number"
    elif field == "cause":
        out.update(subject=_text(item.get("subject"), 120), direction=_choice(item.get("direction"), ("up", "down")),
                   reason=_text(item.get("reason"), 200))
        if not out["subject"] or not out["reason"]:
            return None, "no subject or reason"
        if kind != "price" and not _SPLIT_WORDS.sub(" ", out["reason"]).strip() and len(set(_SPLIT_SIDES.findall(out["reason"].lower()))) > 1:
            return None, "a split into volume and price"
    elif field == "risks":
        out.update(risk=_text(item.get("risk"), 200), new=item.get("new") is True, since=_text(item.get("since"), 60))
        if not out["risk"]:
            return None, "no risk"
        if _NOTHING_AHEAD.match(_text(item.get("ahead"))):
            return None, "told_as: nothing ahead"
        if kind == "may_go_wrong" and (m := _CAUTION.search(out["risk"])) and not _HARM_AFTER.search(out["risk"], m.end()):
            return None, "told_as: a caution"
    elif field == "roles_differ":
        out["role"] = _choice(item.get("role"), ROLES[:-1])
        if not out["role"] or not out["source"].startswith("T"):
            return None, "no turn or role"
    elif field == "unanswered":
        out = {"topic": _text(item.get("topic"), 200),
               "label": _choice(item.get("label"), UNANSWERED_LABELS) or "unclear",
               "question_source": _source(item.get("question_source")),
               "question_quote": quote_text(item.get("question_quote")),
               "answer_source": _source(item.get("answer_source")),
               "answer_quote": quote_text(item.get("answer_quote")), "settled": kind}
        if not all(out[k] for k in ("question_source", "question_quote", "answer_source", "answer_quote")):
            return None, "no question or answer source"
        return out, ""
    elif field == "management_change":
        out.update(role=_text(item.get("role"), 40), change=_choice(item.get("change"), CHANGES),
                   person=_text(item.get("person"), 80), effective=_text(item.get("effective"), 40))
        if not out["change"]:
            return None, "unknown change"
    elif field == "promises":
        out.update(promise=_text(item.get("promise"), 200), due=_text(item.get("due"), 60))
        if not out["promise"] or not out["due"]:
            return None, "no promise or date"
    elif field == "promise_status":
        ref = str(item.get("ref") or "").strip().upper().strip("[]")
        out.update(ref=ref if re.match(r"^P\d{1,3}$", ref) else "",
                   status=_choice(item.get("status"), PROMISE_STATUSES))
        if not out["ref"] or not out["status"]:
            return None, "no ref or status"
        if out["status"] == "not_mentioned":
            return {**out, "source": "", "quote": ""}, ""
    if any(v is False for v in nums.values()):
        return None, "a number is not a number"
    out.update(nums)
    if not out["source"] or not out["quote"]:
        return None, "no source or quote"
    return out, ""


def _direction(d: dict) -> str:
    """The guide's direction by the changes the model lists (``moves``): the whole company's figures decide, a part's only where
    no company figure moved, and a dearer or a cheaper cost line alone is no direction."""
    value = _choice(d.get("value"), DIRECTIONS)
    if "moves" not in d:
        return value
    moves = [m for m in d.get("moves") or [] if isinstance(m, dict) and _text(m.get("was")) and not _NEITHER.search(_text(m.get("metric")))
             and _choice(m.get("for_company"), ("better", "worse"))] if isinstance(d.get("moves"), list) else []
    alone = len(moves) == 1
    moves = [m for m in moves if _choice(m.get("of"), ("company",))] or moves
    sides = {_choice(m["for_company"], ("better", "worse")) for m in moves if not _COST.search(_text(m.get("metric")))}
    if value in ("withdraw", "reaffirm") or not sides:
        return value if value not in ("raise", "cut", "mixed") else ""
    if value == "mixed" and alone:
        return ""                                                       # one line moved, and the model saw more than a raise or a cut
    told = "mixed" if len(sides) == 2 else "raise" if "better" in sides else "cut"
    return "" if {value, told} == {"raise", "cut"} else told            # the two answers contradict each other


def parse(raw) -> dict | None:
    """The reply in its stored shape, or None when it cannot be used (never raises).

    Only the shape is checked here: a JSON object, each list item with its fields, known choices, numbers that are
    numbers. A malformed item or list is dropped with its reason; a malformed whole is None. Whether the quotes are in the
    text is :func:`check`'s, which has the message.
    """
    if isinstance(raw, str):
        from .sec_locator import strip_fence  # here: the module loads only the standard library
        raw = strip_fence(raw)
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError, RecursionError):                         # also a number of 5,000 digits, a list 100,000 deep
        return None
    if not isinstance(data, dict) or not any(k in data for k in (*LIST_FIELDS, "guide_direction")):
        return None
    out: dict = {"prompt_version": PROMPT_VERSION, "dropped": []}
    for field in LIST_FIELDS:
        items = data.get(field) or []
        if not isinstance(items, list):                                     # "cause": "nothing said": the other fields still stand
            out["dropped"].append({"field": field, "index": 0, "why": "not a list"})
            items = []
        kept = []
        for i, item in enumerate(items):
            shaped, why = _shape(field, item)
            if shaped is None:
                out["dropped"].append({"field": field, "index": i, "why": why})
            else:
                kept.append(shaped)
        if field == "cause" and not kept:                   # the split by parts is still more than no reason at all
            first = next((i for i, x in enumerate(items) if isinstance(x, dict) and _choice(x.get("kind"), ("parts",))), None)
            shaped = _shape(field, {**items[first], "kind": ""})[0] if first is not None else None
            if shaped:
                kept.append(shaped)
                out["dropped"] = [d for d in out["dropped"] if (d["field"], d["index"]) != (field, first)]
        out[field] = kept
    d = data.get("guide_direction") if isinstance(data.get("guide_direction"), dict) else {}
    out["guide_direction"] = {"value": _direction(d), "source": _source(d.get("source")),
                              "quote": quote_text(d.get("quote"))}
    f = data.get("call_format") if isinstance(data.get("call_format"), dict) else {}
    out["call_format"] = {"prepared_separately": f.get("prepared_separately") is True, "source": _source(f.get("source")),
                          "quote": quote_text(f.get("quote"))}
    for field in TONE_FIELDS:
        t = data.get(field) if isinstance(data.get(field), dict) else {}
        said_ = t.get("quotes") if isinstance(t.get("quotes"), list) else []
        out[field] = {"value": _choice(t.get("value"), TONES),
                      "quotes": [{"source": _source(q.get("source")), "quote": quote_text(q.get("quote"))}
                                 for q in said_[:3] if isinstance(q, dict)]}
    return out


# ── the check: every item against the text it names ─────────────────────────────────────────────────────────────

def _fold(s: str) -> str:
    return _SPACE.sub(" ", unicodedata.normalize("NFKC", str(s or "")).translate(_FOLD)).strip().lower()


def _splits_number(text: str, at: int) -> bool:
    """Whether position ``at`` of ``text`` lies inside a number: "76|,155", "76,|155", "7|6"."""
    return any(left <= at <= len(text) - right and _INSIDE.fullmatch(text[at - left:at + right])
               for left, right in ((1, 1), (1, 2), (2, 1)))


def _find(part: str, hay: str, at: int = 0) -> int:
    """Where ``part`` stands in ``hay`` from ``at`` on without cutting a number at either end, or -1."""
    while (at := hay.find(part, at)) >= 0:
        if not _splits_number(hay, at) and not _splits_number(hay, at + len(part)):
            return at
        at += 1
    return -1


def quoted(quote: str, text: str, whole_numbers: bool = False) -> bool:
    """Whether ``quote`` is in ``text``, case, spacing, curly quotes and dash kinds aside; an ellipsis splits a
    quote into parts that must each be there, in order. ``whole_numbers``: a quote that cuts a number is not
    ("$ 76" of "$ 76,155", #2790), nor one put together from scraps of under three words out of several sentences ("Revenue ... fell 3%", #2719); not for
    a text whose spaces were taken out (``sec_debt_note``)."""
    hay = _fold(text)
    at = 0
    parts = re.split(r"\s*(?:\.\.\.|…)\s*", _fold(quote))
    scraps = whole_numbers and sum(map(bool, parts)) > 1 and any(0 < len(part.split()) < 3 for part in parts)
    first = None
    for part in parts:
        if not part:
            continue
        found = _find(part, hay, at) if whole_numbers else hay.find(part, at)
        if found < 0:
            return False
        first, at = found if first is None else first, found + len(part)
    if scraps and first is not None and _SENTENCE.search(hay, first, at):
        return False
    return bool(_fold(quote).strip(". …"))


def numbers_in(text: str) -> list[float]:
    return [float(n.replace(",", "")) for n in _NUMBER.findall(str(text or ""))]


def numbers_written(values, quote: str, unit: str = "") -> bool:
    """Every number of ``values`` (None skipped) is written in ``quote``; a sign is the words' business
    ("down 12%"), so the absolute value is what must be there. In a ``unit`` of millions "$1.025 billion" is 1025 too
    ("between $975 million and $1.025 billion"), and in one of billions "plus or minus $100 million" is 0.1."""
    quote = _QUARTER_NAME.sub(" ", quote)                                   # the 2 of "orders grew from Q2" is no amount
    have = numbers_in(quote)
    if unit:
        have += [round(float(m[0].replace(",", "")) * _to_unit(quote[m.end():], unit), 6) for m in _NUMBER.finditer(quote)]
    return all(any(abs(abs(v) - h) <= 1e-9 * max(1.0, h) for h in have) for v in values if v is not None)


#: The roles a field's source may have.
#: IR may carry the guide: on many calls the IR officer reads it (the first pass dropped 25 items as "source is ir").
_COMPANY = ("release", "management", "ir")
_ROLES = {"guide": _COMPANY, "guide_direction": _COMPANY, "not_in_guide": _COMPANY, "key_numbers": _COMPANY,
          "cause": _COMPANY, "risks": _COMPANY,
          "management_change": ("release", "management", "operator", "ir", "analyst"),
          "call_format": ("operator", "ir", "management", "release"), "promises": ("release", "management"),
          "promise_status": ("release", "management"), "roles_differ": ROLES}
#: An analyst who greets a new officer tells a change that is done ("congratulations on your CFO appointment"), not one they ask for.
_POST = r"(?:C[EFOT]O|chief|president|chair\w*)"
_GREETS_AN_OFFICER = re.compile(rf"\bcongrat\w*[^.?!]{{0,40}}\bon (?:(?:your|his|her|their|being|becoming)\b[^,.?!]{{0,50}}\b(?:{_POST}|roles?|appointments?|promotions?|capacit(?:y|ies))"
                                rf"|the\b[^,.?!]{{0,30}}\b(?:{_POST}|new (?:role|position|job)|appointment|promotion))\b"
                                rf"|\b(?:step|mov)(?:s|e|es|ed|ped|ing|ping)? into (?:the|your|this)\b[^,.?!]{{0,40}}\b(?:{_POST}|role|position)\b", re.I)
_NUMS = {"guide": ("low", "high", "spread"), "key_numbers": ("value", "value_high", "change")}


def _lines(quote: str, source: str, src: dict[str, tuple[str, str]]) -> list[str]:
    """The release paragraphs ``quote`` runs over, the nearest to ``source`` that write it; [] when none do. A file wraps its
    lines, breaks a word in two, and may give every cell of a table a paragraph of its own."""
    quote, near = _IN_LETTERS.sub("", quote), [source]
    for step, count in ((-1, NEAR_LINES), (1, NEAR_LINES + ROW_LINES)):
        n: int | None = int(source[1:])
        for _ in range(count):
            if (n := _beside(n, step, src)) is None:
                break
            near.insert(0, f"R{n}") if step < 0 else near.append(f"R{n}")
    at = near.index(source)

    def text(first: int, last: int) -> str:
        return _IN_LETTERS.sub("", " ".join(src[k][1] for k in near[first:last + 1]))

    for first in sorted(range(min(len(near), at + NEAR_LINES + 1)), key=lambda n: abs(n - at)):
        if quoted(quote, text(first, first + ROW_LINES), True) and not quoted(quote, text(first + 1, first + ROW_LINES), True):
            last = next(n for n in range(first, first + ROW_LINES + 1) if quoted(quote, text(first, n), True))
            return near[first:last + 1]
    return []


def _beside(n: int, step: int, src: dict[str, tuple[str, str]]) -> int | None:
    """The number of the release paragraph before (``step`` -1) or after (1) ``R<n>``, or None: a table's empty cells are none."""
    n += step
    while (k := f"R{n}") in src and not _fold(src[k][1]):
        n += step
    return n if k in src else None


def _is_cell(text: str) -> bool:
    """A table's figure, sign or head ("$ 76,155", "100 basis points", "%", "% Chg.", "2026"), not a label ("EPS",
    "2026 Notes", "1. Revenue")."""
    if _COLUMN.search(text) and not re.search(r"[^\W\d_]", _COLUMN_WORD.sub("", _COLUMN.sub("", text))):
        return True                                                     # the columns' heads in one paragraph
    text = _SCALE_WORD.sub("", _NO_CHANGE.sub("", re.sub(r"(?<=[\d)]) ?(?:bps?|pts?)\b", "", text)))
    letters = len(re.findall(r"[^\W\d_]", text))
    if not letters or re.fullmatch(r"\W*(?:n/?[am]|nm\w?)\W*", text, re.I):
        return True
    return letters <= 4 and bool(re.search(r"[\d%$]", text)) or bool(_FIGURE_CELL.match(text))


def _one_row(lines: list[str], src: dict[str, tuple[str, str]]) -> bool:
    """Whether the paragraphs a quote runs over are wrapped prose, or one row of a table: a label, then figures alone.
    Below another label the label may be the last of a stack, whose first figure is another row's (#2786), so the row after
    it has to stand the same way: a label and as many figures."""
    def figures(n: int | None) -> tuple[int, int | None]:
        """How many figures the cells from paragraph ``n`` on hold, and the paragraph after them."""
        count = 0
        while n is not None and _is_cell(src[f"R{n}"][1]):
            count, n = count + len(_NUMBER.findall(src[f"R{n}"][1])), _beside(n, 1, src)
        return count, n

    texts = [src[k][1].strip() for k in lines]
    cells = [_is_cell(t) for t in texts]
    if len(lines) < 2:
        return bool(lines)
    mark = _beside(int(lines[0][1:]), -1, src)
    marks = [n for n in range(int(lines[0][1:]) - NEAR_LINES, int(lines[-1][1:]) + NEAR_LINES) if _LONE_MARK.fullmatch(src.get(f"R{n}", ("", ""))[1])]
    if len(marks) > 1 and mark in marks and not any(map(_BULLET.match, texts)) and all(
            a.endswith(",") or b[:1].islower() or a.isupper() and b.isupper() for a, b in zip([re.sub(r"\b(?:bps|bp|vs|and)\b", "", t) for t in texts],
                                                                                             [re.sub(r"\b(?:bps|bp|vs|and)\b", "", t) for t in texts[1:]])):
        return True                                                     # one bullet's lines, its mark a paragraph of its own
    if not any(cells) and (any(len(re.findall(r"[^\W\d_]{2,}", t)) > 8 for t in texts)
                           or all(t[:1].islower() for t in texts[1:])):     # a narrow column's sentence
        return True
    if cells[0] or not all(cells[1:]):
        return False
    first = int(lines[0][1:])
    before = _beside(first, -1, src)
    above = src[f"R{before}"][1] if before is not None else ""
    if not above or _is_cell(above) or _ENDS_A_ROW.search(_NO_CHANGE.sub("", above)) or _HEADING.match(above) or above.endswith((".", "!", ";")) and len(above.split()) > 3:
        return True
    under = _beside(first, 1, src)
    own, after = figures(under)
    if after is None:
        return own == 0
    if under is not None and own > 1 and after == _beside(under, 1, src) and _ENDS_A_ROW.search(row := src[f"R{after}"][1]):
        return own == len(_NUMBER.findall(row))                 # all figures in one paragraph, as the next row's: "Margin 57.8% 54.1%"
    return own == figures(_beside(after, 1, src))[0]


def _line_stands(line: str, quote: str, text: str) -> bool:
    """Whether a line built from the quote ("reason", "risk") carries no number the quote does not write. A bare one may be a
    product's name ("737", "777-9") that the speaker gave elsewhere in the same ``text``."""
    line = _NAME_NUMBER.sub(lambda m: " " if numbers_written(numbers_in(m[0]), text) else m[0], _PERIOD.sub(" ", line))
    return numbers_written(numbers_in(line), quote)


#: A quote that says by itself that something may go wrong.
_TROUBLE = re.compile(r"\b(?:risks?|headwinds?|pressur\w*|declin\w*|slow\w*|weak\w*|soft\w*|delay\w*|sanction\w*|shut ?down|shortage\w*|uncertain\w*|challeng\w*|"
                      r"concern\w*|dilut\w*|disrupt\w*|loss(?:es)?|worse\w*|tough\w*|difficult\w*|constrain\w*|inventory|hurt\w*|cut(?:s|ting)?)\b", re.I)


_NO_TROUBLE = re.compile(r"\b(?:no|without|despite|improv\w*|eas(?:ed|ing))\b", re.I)


def _retold(words: str, quote: str) -> bool:
    """Whether a guide told only in words is the quote's in other words ("significant growth year over year" of "significant
    growth for the memory business year over year"): most words of each of its parts, and every figure, stand in the quote."""
    parts = words.split("; ") if words else []
    if all(quoted(w, quote) for w in parts) or not numbers_written(numbers_in(words), quote):
        return False
    said, *told = ({w[:6] for w in re.findall(r"[a-z]{4,}", x.lower())} for x in (quote, *parts))
    return len(set().union(*told)) > 1 and all(t and len(t & said) * 3 >= len(t) * 2 for t in told)


def _as_written(field: str, item: dict, src: dict[str, tuple[str, str]]) -> dict:
    """An item whose numbers the model worked out of the quote, put back as the quote writes them: the two ends of a
    "plus or minus" are its middle and its spread, and "1,424" of a table in millions, given as 1.424 billion, is 1,424. Of a line
    longer than its quote ("...; remediation by September 30th") the parts the quote bears out stay."""
    quote, unit = item["quote"], item.get("unit") or ""
    if key := {"risks": "risk", "cause": "reason"}.get(field):
        text = src.get(item["source"], ("", ""))[1]
        parts = item[key].split("; ")
        kept = [part for part in parts if _line_stands(part, quote, text)]
        if not kept and field == "risks" and len(quote) <= 200 and _TROUBLE.search(quote) and not _NO_TROUBLE.search(quote):
            return {**item, key: quote}                     # a figure of the sentence before: the quote tells the risk itself
        return {**item, key: "; ".join(kept)} if kept and len(kept) < len(parts) else item
    if field == "guide":
        item = _guide_ends(_losses(item, "low", "high"), src)
        if item["low"] is None and item["high"] is None and len(quote) <= 160 and _retold(item["words"], quote):
            item = {**item, "words": quote}
    if field == "key_numbers":
        item = _losses(item, "value", "value_high", "prior")
    if field == "guide" and None not in (item["low"], item["high"]) and item["low"] < item["high"] and _PLUS_MINUS.search(quote):
        middle, spread = round((item["low"] + item["high"]) / 2, 6), round((item["high"] - item["low"]) / 2, 6)
        if numbers_written([middle, spread], quote, unit):
            return _counted({**item, "low": middle, "high": middle, "spread": spread, "spread_unit": unit}, middle, spread)
        if "%" in unit and re.search(r"\bbasis points|\bbps?\b", quote, re.I) and numbers_written([middle, round(100 * spread, 3)], quote):
            return {**item, "low": middle, "high": middle, "spread": round(100 * spread, 3), "spread_unit": "bp"}
    if field == "key_numbers" and item["value"] is not None and not numbers_written([item["value"]], quote):
        if (said := _rounded(item["value"], quote, unit)) is not None:            # a table's 1,602.1 beside the sentence's "$1,602 million"
            return {**item, "value": said, "prior": item["prior"] if item["prior"] is None or numbers_written([item["prior"]], quote) else None}
        smaller = {"billion": "million", "million": "thousand"}
        word = next((w for w in smaller if w in unit.lower()), "")
        if word and numbers_written([round(item["value"] * 1000, 3)], quote):
            up = {k: None if item[k] is None else round(item[k] * 1000, 3) for k in ("value", "value_high", "prior")}
            return {**item, **up, "unit": re.sub(word, smaller[word], unit, flags=re.I)}
        # "$345.4 million" of a table in thousands that writes 345,356, the one figure it can be.
        def thousands(v: float | None) -> set[float]:
            told = {float(m[0].replace(",", "")) for m in _NUMBER.finditer(quote) if re.search(r"[$€£]\s*\(?$", quote[:m.start()]) and not _scale(quote[m.end():])}
            return {n for n in told if v is not None and round(n / 1000, _digits(v)) == abs(v)}
        near, then = thousands(item["value"]) if word and _digits(item["value"]) and not re.search(r"\b(?:was|were|is|of|to)\b", quote, re.I) else set(), thousands(item["prior"])
        if len(near) == 1 and min(near) >= 1000 and item["change"] is None and item["value_high"] is None:
            return {**item, "value": math.copysign(near.pop(), item["value"]), "prior": math.copysign(then.pop(), item["prior"]) if len(then) == 1 else None,
                    "unit": re.sub(word, smaller[word], unit, flags=re.I)}
        # "$6.7 billion" given as 6,700,000,000 with a bare unit.
        whole = next((w for w, n in _SCALES.items() if len(w) > 1 and abs(item["value"]) >= n and _unit_scale(unit) is None and _MONEY.match(unit)
                      and any(_scale(quote[m.end():]) == n and float(m[0].replace(",", "")) == round(abs(item["value"]) / n, 6) for m in _NUMBER.finditer(quote))), "")
        if whole:
            down = {k: None if item[k] is None else round(item[k] / _SCALES[whole], 6) for k in ("value", "value_high", "prior")}
            return {**item, **down, "unit": f"{unit} {whole}".strip()}
        if item["change"] is not None and not numbers_written([item["value"]], quote, unit) and numbers_written([item["change"]], quote) and _tells(item["name"], quote, abs(item["change"])):
            return {**item, "value": None, "value_high": None, "prior": None}   # the level is another sentence's; the change is this one's
    return item


def _word_figures(quote: str) -> str:
    """``quote`` with its small figures in digits: "up six percent" is "up 6 percent"."""
    return _WORD_FIGURE.sub(lambda m: str(_WORDS.index(m[1].lower())), quote)


def _losses(item: dict, *keys: str) -> dict:
    """An item whose profit the quote writes as a loss, "$(5.2) million" or a first figure "($0.26)", and the model gave without the
    minus, with it, and so the figure beside it. A remark in brackets is no loss: "$1.09 billion ($2.54 per share)", "gross profit was $50 million (45.2%)"."""
    name = _OR_LOSS.sub(" ", item.get("name") or item.get("metric") or "")
    if not _PROFIT.search(name) or _NO_PROFIT.search(name):
        return item
    quote, lost, sure = item["quote"], [], False
    for k in keys:
        at = _figure(abs(item[k]), quote, "%" in item["unit"], unit=item["unit"]) if item[k] else None
        opened = at and re.search(r"([$€£]\s*)?\(\s*([$€£]\s*)?$", quote[:at.start()])
        # the same figure once more behind the brackets stands on both sides: "$(2) - $2 million"
        if opened and re.match(r"\s*%?\s*\)", quote[at.end():]) and not _figure(abs(item[k]), quote[at.end():], "%" in item["unit"], unit=item["unit"]):
            lost.append(k)
            # a unit behind the brackets, "(5.2)%", is a loss as "$(5.2)" is; "(45.2%)" is a remark
            sure = sure or bool(item[k] < 0 or opened[1] or re.match(r"\s*\)\s*(?:%|percent|thousand|million|billion)", quote[at.end():]) or opened[2] and not re.search(r"\d", _PERIOD_NAME.sub("", quote[:at.start()])))
    out = {**item, **{k: -abs(item[k]) for k in lost}} if sure else item
    low, high = keys[:2]
    return {**out, low: out[high], high: out[low]} if out is not item and None not in (out[low], out[high]) and out[low] > out[high] else out


def _rounded(value: float, quote: str, unit: str) -> float | None:
    """The figure of ``quote`` that is ``value`` told with fewer decimals in the same unit, at least three digits of it, or None."""
    for m in _NUMBER.finditer(quote):
        said, rest = float(m[0].replace(",", "")), quote[m.end():]
        if (said != value and said >= 100 and round(value, _digits(said)) == said and not _COLUMN.fullmatch(m[0])
                and not re.match(r"\s*(?:%|percent|bps?\b|basis)", rest, re.I) and _scale(rest) == (_unit_scale(unit) or None)):
            return said
    return None


def one_end(value: float, quote: str, unit: str = "") -> str:
    """"at least" or "up to" when the words at the figure itself leave one side open, else "": the "over" of "10%
    year-over-year" and the "more than" of the next figure are not this one's. :data:`NEGATED` when the bound is denied ("not
    expected to exceed", "will not fall below"): then the side is the reader's."""
    for at in _written(value, quote, unit):
        if behind := _SIDE_BEHIND.match(quote, at.end()):
            return "at least" if behind["least"] else "up to"
        before = quote[:at.start()]
        if side := "up to" if _MOST.search(before) and not _MOVES_UP_TO.search(before) else "at least" if _LEAST.search(before) else "":
            return NEGATED if _NOT.search(before) else side
    return ""


def _written(value: float, quote: str, unit: str) -> list[re.Match]:
    """Every place where ``quote`` writes a guide's figure, with a percent sign or without as the first one in its unit has."""
    first = _figure(abs(value), quote, "%" in unit, unit=unit)
    return [] if first is None else [
        m for m in _NUMBER.finditer(quote) if float(m[0].replace(",", "")) == float(first[0].replace(",", ""))
        and bool(_PERCENT.match(quote, m.end())) == bool(_PERCENT.match(quote, first.end()))]


def _one_name(text: str) -> str:
    return re.sub(r"\bnet sales\b|\bsales\b", "revenue", re.sub(r"\beps\b", "earnings per share", text.lower()))


def _tells(name: str, quote: str, size: float) -> bool:
    """Whether ``quote`` gives the change ``size`` of the number ``name``: its words stand before the figure, and no other
    number's name between them ("revenue grew 12% while operating income declined" is not operating income's 12%)."""
    at, name = _figure(size, quote, True), re.split(r"\b(?:attributable|available|for|from)\b", _one_name(name))[0]
    words = [w.rstrip("s") for w in re.findall(r"[a-z]{3,}", name) if w not in _PLAIN_WORDS and w not in ("per", "net", "and")]
    before = _one_name(quote[:at.start()]) if at else ""
    if not words or any(w not in before for w in words):
        return False
    lead = re.search(r"([a-z-]+) +$", before[:min(before.rfind(w) for w in words)])
    if lead and lead[1] not in _PLAIN_WORDS and lead[1] not in ("the", "our", "its", "net", "and", "in", "with", "company's", "non-gaap", "overall"):
        return False                                                        # "cost of revenue", "same-store sales", "operating income"
    return not _METRIC.search(before[max(before.rfind(w) + len(w) for w in words):])


def _guide_ends(item: dict, src: dict[str, tuple[str, str]]) -> dict:
    """A guide's open and closed ends, its basis and its unit by the words of its quote: "approximately $1.7 billion" is a
    point, "above the 17% to 20% range" starts at 20, and a count of shares is no money. A side the model gave is never turned
    into the other one: a sentence denies a bound in more ways than a pattern knows."""
    quote, low, high = item["quote"], item["low"], item["high"]
    out = dict(item)
    if (words := _in_words(item)) and (low, high) != (None, None):
        return {**out, "low": None, "high": None, "spread": None, "spread_unit": "", "words": words}
    if (low is None) != (high is None):
        only = high if low is None else low
        said_end = one_end(only, quote, item["unit"])
        # The words name no side, or plainly the other one: the figure alone is sure.
        if not said_end or said_end == ("at least" if low is None else "up to") and not _DENIED.search(quote):
            out["low"] = out["high"] = only
    elif low is not None and low == high and not item["spread"] and not _DENIED.search(quote):
        side = one_end(low, quote, item["unit"]) if _OPENS.search(quote) and len(_written(low, quote, item["unit"])) == 1 else ""
        out["low"], out["high"] = (None if side == "up to" else low), (None if side == "at least" else high)
    near = _NEAR_A_PERCENT.search(quote) if low is not None and low == high and not item["spread"] and "%" in item["unit"] else None
    if near and float(near[1]) == abs(low) and len(_written(low, quote, item["unit"])) == 1:
        out["low"], out["high"], low, high = None, None, None, None         # "mid-7%" is not 7%
        out["words"] = out["words"] if quoted(near[0], out["words"]) else near[0]
    ends = {v for v in (low, high) if v is not None}
    for m in _OUTSIDE.finditer(quote) if ends and not _DENIED.search(quote) else ():
        bounds = [float(x.replace(",", "")) for x in (m[5], m[6])]
        if ends <= set(bounds):
            edge = bounds[1 if m[3] else 0] if m[3] or m[4] else bounds[1 if m[1] else 0]
            out["low"], out["high"] = (edge, None) if m[1] else (None, edge)
    if out["words"] and (out["low"], out["high"]) != (None, None) and not quoted(out["words"], quote):
        out["words"] = ""                                                   # the figure is the guide; the words are the model's
    if out["words"] and (out["low"], out["high"]) == (None, None) and not re.search(rf"\b(?:{_DOWN}|{_UP}|lower|higher|flat)\b", f"{out['words']} {out['metric']}".replace("growth", ""), re.I):
        at = _fold(quote).find(_fold(out["words"]))                         # a fall told in words keeps the word that says so
        if at > 0 and len(_fold(quote)) == len(quote) and _fold(quote).count(_fold(out["words"])) == 1 and (
                fall := _FALLS.search(quote[:at]) or re.search(rf"\b(?:reduce|lower|cut|decrease) (?:our |the |its )?{re.escape(out['metric'])}(?: by)?\s*$", quote[:at], re.I)):
            out["words"] = quote[fall.start():at + len(out["words"])]
    if _MONEY.match(out["unit"]) and None not in (low, high) and not _NAMES_A_MOVE.search(out["metric"]) and (
            moved := re.search(rf"\b(?:(?P<up>increase|grow)|(?P<down>decrease|decline))(?: by)?\s*{_ABOUT}$",
                               quote[:at.start()] if (at := _figure(abs(low), quote, unit=out["unit"])) else "", re.I)):
        out["metric"] += ", increase" if moved["up"] else ", decrease"      # "to increase $50 million to $60 million" is no level
    if out["basis"] == "unspecified" and _HAS_BASIS.search(item["metric"]):
        at = int(item["source"][1:]) if item["source"].startswith("R") else 0
        heads = [t for n in range(at - 12, at) if _BASIS_HEAD.match(t := src.get(f"R{n}", ("", ""))[1])]
        basis_said = item["metric"] if _ADJUSTED.search(item["metric"]) or _GAAP.search(item["metric"]) else quote if _NON_GAAP.search(quote) or _GAAP.search(quote) else " ".join(heads)
        out["basis"] = "unspecified" if not basis_said or _GAAP.search(basis_said) else "adjusted"
    return _counted(out, high, low)


def _in_words(item: dict) -> str:
    """The level a guide's quote tells in words where the model's figures are its own reading of them, else "". A figure that
    stands in the quote by itself is the company's ("low 20s to 25%"), unless it is where the guide stood before; and which of
    two levels is this guide's only the model's own words say."""
    quote, unit = item["quote"], item["unit"]
    said = list(_LEVEL_WORDS.finditer(quote))
    if not said or unit and "%" not in unit and "percent" not in unit.lower():
        return ""
    inside, own = False, False
    for v in (abs(v) for v in (item["low"], item["high"]) if v is not None):
        for m in _NUMBER.finditer(quote):
            if float(m[0].replace(",", "")) == v:
                within = any(s.start() <= m.start() < s.end() for s in said)
                inside, own = inside or within, own or not within and not _WAS_AT.search(quote[:m.start()])
    if own or not inside and numbers_written([item["low"], item["high"]], _LEVEL_WORDS.sub(" ", quote), unit):
        return ""
    if _LEVEL_WORDS.search(item["words"]) and quoted(item["words"], quote):
        return item["words"]
    named = _METRIC.findall(_one_name(quote[:said[0].start()]))
    if len(said) > 1 or named and named[-1].rstrip("s") not in _one_name(item["metric"]):
        return ""                                                           # "margin improves as revenue grows low double digits"
    return said[0][0] if all(_fits(v, said[0][0]) for v in (item["low"], item["high"]) if v is not None) else ""


def _fits(value: float, level: str) -> bool:
    """Whether ``value`` can be the model's reading of ``level``: 12 is a low double digit, a tax rate's 21 no single digit."""
    tens = {"single": (0, 10), "double": (10, 100), "triple": (100, 1000), "teens": (10, 20), "twenties": (20, 30), "thirties": (30, 40),
            "forties": (40, 50), "fifties": (50, 60)}
    ends = [tens.get(w) or (int(w[:-1]), int(w[:-1]) + 10) for w in re.findall(rf"{'|'.join(tens)}|\d0s", level.lower())]
    return bool(ends) and min(a for a, _ in ends) <= abs(value) <= max(b for _, b in ends)


def _counted(item: dict, *values: float | None) -> dict:
    """``item`` with the unit of what its quote counts behind one of ``values``, where the model gave money: "3.0 billion pounds
    of copper" is no "USD billion", and neither is a share count without a word behind it. A money sign before the figure
    leaves it alone, and so does a British company's "900 million pounds"."""
    quote, unit = item["quote"], item.get("unit") or ""
    if not _MONEY.match(unit) or "/" in unit or " per " in unit:
        return item
    for value in values:
        at = _figure(abs(value), quote, unit=unit) if value is not None else None
        if at is None or re.search(r"[$€£]\s*$", quote[:at.start()]):
            continue
        nouns = []
        for m in _written(value, quote, unit):
            rest = _RANGE_REST.match(quote, m.end())
            nouns.append(_COUNTED.match(quote, rest.end() if rest else m.end()))
        noun = nouns[0] if all(nouns) else None                             # "500 million barrels and capex of 500 million"
        what = noun[2].lower() if noun else "shares" if _SHARE_COUNT.search(item["metric"]) and _scale(quote[at.end():]) else ""
        what = "pounds" if what == "pound" else what
        if what and not (what == "pounds" and unit.startswith(("GBP", "£"))):
            def count(u: str) -> str:
                left = _MONEY.sub("", u).strip()
                return left if what in left.lower() else f"{left} {what}".strip()
            spread_unit = item.get("spread_unit") or ""
            return {**item, "unit": count(unit), "currency": "",
                    "spread_unit": count(spread_unit) if _MONEY.match(spread_unit) else spread_unit}
    return item


def _starts_at(item: dict, src: dict[str, tuple[str, str]]) -> dict:
    """A release item whose quote does not stand in the paragraph it names, with the one the quote begins in as its
    ``source``: that one's heading and columns are the quote's."""
    source, quote = item.get("source") or "", item.get("quote") or ""
    if not source.startswith("R") or source not in src or quoted(quote, src[source][1], whole_numbers=True):
        return item
    lines = _lines(quote, source, src)
    if lines and item.get("value") is not None and not _one_row(lines, src):    # several rows: the number's own is the last
        last = next((i for i in range(len(lines) - 2, 0, -1) if not _is_cell(src[lines[i]][1])), 0)
        row = " ".join(src[k][1].strip() for k in lines[last:])
        shared = set(re.findall(r"[a-z]{3,}", row.lower())) & set(re.findall(r"[a-z]{3,}", item["name"].lower().replace("eps", "eps share")))
        if last and shared and _one_row(lines[last:], src) and numbers_written([item["value"]], row):
            return {**item, "source": lines[last], "quote": _SPACE.sub(" ", row)}
    return {**item, "source": lines[0]} if lines else item


def _why_not(field: str, item: dict, src: dict[str, tuple[str, str]], read_as: dict[str, str]) -> str:
    """Why ``item`` is not supported by the text, or "" when it is. ``read_as`` is the role the model read where the
    provider's title is wrong: the source fits its field when either role does, and :func:`_who` marks the item."""
    def fits(sid: str, roles) -> bool:
        return src[sid][0] in roles or read_as.get(sid) in roles

    if field == "unanswered":
        q, a = src.get(item["question_source"]), src.get(item["answer_source"])
        if q is None or a is None:
            return "unknown source"
        if item["label"] == "no_number" and _AMOUNT.search(item["answer_quote"]) and not _REFUSED.search(item["answer_quote"]):
            return "the answer gives a number"
        if not fits(item["question_source"], ("analyst",)) or not fits(item["answer_source"], ("management",)):
            return "question not from an analyst or answer not from management"
        if not quoted(item["question_quote"], q[1], True) or not quoted(item["answer_quote"], a[1], True):
            return "quote not in its source"
        return ""
    if field == "promise_status":
        if src.get(item["ref"], ("",))[0] != "promise":
            return "unknown promise"
        if item["status"] == "not_mentioned":
            return ""
    s = src.get(item["source"])
    if s is None:
        return "unknown source"
    if not fits(item["source"], _ROLES[field]):
        return f"source is {s[0]}"
    quote = item["quote"]
    if field == "management_change" and s[0] == "analyst" and read_as.get(item["source"], "analyst") == "analyst" and (
            item.get("change") == "departure" or "?" in quote or not _GREETS_AN_OFFICER.search(quote)):
        return "source is analyst"
    if not quoted(quote, s[1], whole_numbers=True) and not (
            s[0] == "release" and _one_row(_lines(quote, item["source"], src), src)):
        return "quote not in its source"
    if field == "guide" and item.get("words") and not all(quoted(w, quote) for w in item["words"].split("; ")):
        return "words not in the quote"
    figures = _word_figures(quote) if field == "guide" else quote
    levels = [item.get(k) for k in _NUMS.get(field, ()) if k != "change"]
    if (not numbers_written(levels, figures, item.get("unit") or "") or field == "key_numbers" and not numbers_written([item["change"]], _word_figures(quote))
            or not _line_stands(item.get("reason") or item.get("risk") or "", quote, s[1])):
        return "a number is not in the quote"
    return ""


def _who(item: dict, src: dict[str, tuple[str, str]], who: dict[str, str], read_as: dict[str, str],
         key: str = "source", prefix: str = "") -> dict:
    """``{speaker, role}`` of a call turn an item cites, and ``role_read`` where the model read another role."""
    sid = item.get(key) or ""
    if sid not in who:
        return {}
    out = {f"{prefix}speaker": who[sid], f"{prefix}role": src[sid][0]}
    if sid in read_as:
        out[f"{prefix}role_read"] = read_as[sid]
    return out


def role_differs(item: dict) -> bool:
    """Whether an item cites a turn whose role the model read otherwise than the provider's title (:func:`_who`)."""
    return any(k.endswith("role_read") for k in item)


def _figure(value: float, quote: str, percent: bool = False, unit: str = "") -> re.Match | None:
    """Where ``quote`` writes the figure ``value``: "$1.20", "$.93" and "1200" too, "Q2" and "FY26" not. ``percent``: the
    one that stands before a percent sign, when there is one ("$8 billion, up 8%"). ``unit``: the value is in it, also when
    the quote writes another scale (:func:`_in_unit`)."""
    def same(m: re.Match) -> bool:
        have = float(m[0].replace(",", ""))
        return abs((round(have * _to_unit(quote[m.end():], unit), 6) if unit else have) - value) <= 1e-9 * max(1.0, value)

    at = [m for m in _NUMBER.finditer(quote) if same(m) and not (m.start() and quote[m.start() - 1].isalpha())]
    return next((m for m in at if percent and _PERCENT.match(quote, m.end())), at[0] if at else None)


def _scale(text: str) -> float | None:
    """The scale of the figure that ``text`` follows, or None when none is written."""
    rest = _RANGE_REST.match(text)
    m = _SCALE_WORD.match(text, rest.end() if rest else 0)
    return _SCALES[(m[1] or "").lower() or m[2]] if m else None


def _to_unit(text: str, unit: str) -> float:
    """What a figure is multiplied by to stand in ``unit``; ``text`` is what follows it in the quote."""
    if re.match(r"\s*cents?\b", text, re.I) and re.fullmatch(r"[A-Z]{3}|\$", unit.strip()):
        return 0.01
    own, of = _scale(text), _unit_scale(unit)
    return own / of if own and of else 1.0


def _unit_scale(unit: str) -> float | None:
    return next((v for k, v in _SCALES.items() if len(k) > 1 and k in unit.lower()), None)


def _in_unit(value: float | None, quote: str, unit: str) -> float | None:
    """``value`` in the item's ``unit``: "$970 million" beside a unit of USD billion is 0.97."""
    at = _figure(abs(value), quote) if value is not None else None
    ratio = _to_unit(quote[at.end():], unit) if at else 1.0
    return value if ratio == 1.0 else round(value * ratio, 6)


def move_sign(value, quote: str, percent: bool = False) -> str:
    """``"+"`` or ``"−"`` when ``quote`` names the figure ``value`` as a move, not a level; else ``""``."""
    if value is None or value <= 0:
        return ""
    at = _figure(value, quote, percent)
    m = _MOVED.search(quote[:at.start()]) if at else None
    return "" if m is None else "+" if m["up"] else "−"


def _change_sign(size: float, quote: str, percent: bool) -> str:
    """The sign of a change, from the words that stand at the figure; "" when they do not settle it. A word elsewhere in
    the quote ("last year's weak quarter", "despite headwinds") is about something else."""
    if sign := move_sign(size, quote, percent):
        return sign
    at = _figure(size, quote, percent)
    before = quote[:at.start()] if at else ""
    m = at and (_SIDE_AFTER.match(quote, at.end()) or _MOVED_TO.search(before) or _MOVED_OR.search(before)
                or _MOVED_AND.search(before) or _RESPECTIVELY.match(quote, at.end()) and _MOVED_BOTH.search(before) or _HIGHER_BY.search(before) or _GROWTH_AT.search(before))
    return "" if not m else "+" if m["up"] else "−"


def _list_heading(source: str, src: dict[str, tuple[str, str]]) -> str:
    """The heading of the release list ``source`` is a bullet of ("Third quarter highlights, year over year:"), or ""."""
    text = src[source][1]
    bullet = _BULLET.match(text) if source.startswith("R") else None
    at = int(source[1:])
    while bullet and (above := src.get(f"R{(at := at - 1)}")):
        mark = _BULLET.match(above[1])
        if mark is None:
            return above[1] if above[1].rstrip().endswith(":") or _NOTE.search(above[1]) else ""
        if mark[1] != bullet[1]:
            return ""
    return ""


def _day(text: str) -> date | None:
    """The day "June 30, 2026" names, or None."""
    m = re.match(r"([a-z]{3})[a-z]*\.? (\d\d?), (\d{4})$", text, re.I)
    try:
        return date(int(m[3]), _MONTHS.index(m[1].lower()) + 1, int(m[2])) if m else None
    except ValueError:
        return None


def _short_quarters(text: str) -> str:
    return _SHORT_QUARTER.sub(lambda m: f"Q{m[1] or m[2]} 20{m[3]}", text)


def _to_next_figure(text: str) -> str:
    """``text`` up to its next figure; a year, a quarter's number and a day of a month are none."""
    for m in _NEXT_FIGURE.finditer(text):
        if not _DAY_BEFORE.search(text[max(0, m.start() - 12):m.start() + 1].lower()):
            return text[:m.start()]
    return text


def _compared(text: str, call: Call | None) -> tuple[bool, bool]:
    """``(whether text names the same period of last year, whether it names another period)`` as what is compared with."""
    def named(m: re.Match) -> str:
        nth = int(m["digit"]) if m["digit"] else _NTH.get(m["word"].lower())
        year = re.search(r"\d\d$", m["year"] or m["before"] or "")
        near = call is None or year is None or abs(2000 + int(year[0]) - (call[0] - 1)) <= 1
        own = (m["year"] or m["before"]) and near and (nth is None or call is not None and nth == call[1])
        return " a year ago " if own else " sequential "

    def a_year_ago(ended: str) -> bool:
        """Whether that quarter is the call's own of last year: a year before the day the call's quarter ended, else by the
        calendar."""
        day = _day(ended)
        if day is None or call is None:
            return day is not None
        if call[2] and call[2] > day:
            return 350 <= (call[2] - day).days <= 380
        return day.year == call[0] - 1 and (day.month + 2) // 3 == call[1]

    text = _NAMED_QUARTER.sub(named, _short_quarters(text))
    # A fiscal year's name may run a year ahead of or behind the provider's, not further ("up 8% from 2019").
    near = [call is None or (not m["year"] or abs(int(m["year"]) - (call[0] - 1)) <= 1)
            and (not m["ended"] or a_year_ago(m["ended"])) for m in _LAST_YEAR.finditer(text)]
    year_end = (call is None or call[1] != 4) and _YEAR_END.search(text)
    return any(near), not all(near) or bool(year_end or _SEQUENTIAL.search(text))


def _vs_last_year(size: float, quote: str, percent: bool, call: Call | None, heading: str = "") -> bool:
    """Whether ``quote`` compares the change ``size`` with last year. Beside a change against another quarter, only the
    words between this figure and the next one count; a quote that names no comparison takes its list's ``heading``.
    ``call``: the call's own year, quarter and its last day."""
    quote = _short_quarters(quote)                                          # "down 5% vs. 2Q26" names a quarter, no figure
    at = _figure(size, quote, percent)
    before, rest = (quote[:at.start()], quote[at.end():]) if at else (quote, "")
    if at and _AGAINST_A_PLAN.match(rest):
        return False
    if (by := _HIGHER_BY.search(before)) and by["than"]:                     # "better than our guidance by 350 basis points"
        return not re.search(r"guid|outlook|plan|budget|consensus|expect|estimate|forecast|target", by["than"], re.I) and _compared(by["than"], call) == (True, False)
    if rate := _GROWTH_AT.search(before):                                   # "growth accelerating to 30% (31% in constant currency) year-over-year"
        beside = _compared(_to_next_figure(re.sub(r"\([^)]*\)", "", rest)), call)
        if rate[0][0] != "+" or beside != (False, False) or _compared(quote, call) != (False, False):
            return beside == (True, False)                                  # "+8% Y/Y (+6% in constant currency)"
    last_year, other = _compared(quote, call)
    if heading and not last_year and not other:
        last_year, other = _compared(heading, call)
        return last_year and not other
    if other and at is None:
        return False
    if other:
        # Its own words: "38.4% from $202.7 million in the third quarter of fiscal 2025" names the period behind last year's figure.
        against = _RIGHT_AGAINST.match(rest)
        if against and (then := _NUMBER.match(rest, against.end())) and not _COLUMN.fullmatch(then[0]) and not rest[then.start() - 1].isalpha():
            rest = f"compared to {_AFTER_PRIOR.sub('', rest[then.end():])}"
        last_year, other = _compared(_to_next_figure(_short_quarters(rest)), call)
        own = before[max((m.end() for m in _SENTENCE.finditer(before)), default=0):]
        if not last_year and not other and not _NEXT_FIGURE.search(own):    # "Year-over-year, revenue was up 24%": the first figure of its sentence
            last_year, other = _compared(own, call)
    return last_year and not other


def _last_years(name: str, value: float | None, prior: float, unit: str, quote: str, call: Call | None, heading: str,
                above: str) -> float | None:
    """``prior`` when ``quote`` says that it is the figure of the same period last year, else None: by the words behind it
    ("compared to $0.68 for the third quarter of 2025") or before it ("compared with third-quarter 2025 earnings of"), by its list's ``heading`` ("from $0.29"), or, in a table's row, by
    the years over the two columns (``above``: the text before the row). A loss beside a profit gets its minus."""
    at, figure = _figure(abs(prior), quote, unit=unit), _figure(abs(value), quote, unit=unit) if value is not None else None
    if at and figure and at.start() == figure.start():                      # the same figure both years: "0.87 0.87"
        at = next((m for m in _NUMBER.finditer(quote, figure.end()) if m[0] == figure[0]), at)
    if at is None or figure is None or at.start() == figure.start() or move_sign(1, f"{quote[:at.start()]}1"):
        return None                                                         # "an increase of $3 million from last year"
    between = quote[figure.end():at.start()]
    named = _names_then(f"{name} {unit}", quote[:figure.start()], between, quote[at.end():], call)
    if not named and re.search(r"\band\b(?! (?:an? )?(?:increase|decrease|decline|growth|improvement) of\b)[^\d]*\b(?:was|were|of)\b[^\d]*\d", between):     # "... and net income was $5 million compared to $4"
        return None
    said_now = _OR_LOSS.sub(" ", f"{name} {quote[:figure.start()]}").lower()
    said_then = between[max((m.end() for m in _HELD_BESIDE.finditer(between)), default=0):].lower()
    lost = "loss" in said_now or quote[:figure.start()].endswith("(") or value < 0
    then_lost = "loss" in said_then or re.search(r"[$€£]\s*\($|negative[ $€£]*$", between) or (
        # both figures in the same brackets, the first one no loss: a remark on each ("$104 million ($0.52)"), see _losses
        between.rstrip(" $€£").endswith("(") and quote[at.end():].lstrip().startswith(")")
        and (lost or not quote[:figure.start()].rstrip(" $€£").endswith("("))) or prior < 0
    of = _OF_WHAT.match(quote, at.end())                                    # "$3.89 billion of operating loss for the third quarter"
    then_lost = then_lost or of and "loss" in of[1].lower() or re.search(r"\s[-−][$€£]?$", between)
    named_profit = re.search(r"income|profit|earnings", said_then)
    # A loss in brackets or with its minus beside a plain figure of last year is one beside a profit only in a row, or where the words say so.
    profit_then = value < 0 and (not re.search(r"[a-z]", between, re.I) or named_profit or "loss" not in said_now)
    if lost and not then_lost and not profit_then and (")" in between or value < 0 or named_profit):
        return None                                                         # a loss beside last year's profit
    if then_lost and (value < 0 or not lost):
        prior = -abs(prior)
    rest = _PER_SHARE.sub(" ", _short_quarters(re.sub(r" ?\(\d\)", "", quote[at.end():])), count=1)
    own = _own_words(quote[:figure.start()])
    if (of := _OF_WHAT.match(rest)) and _bases(of[1]) == _bases(f"{name} {own}") and _qualifiers(name, own) <= _words(of[1]) and all(w in f"{name} {quote[:figure.start()]}".lower() for w in of[1].lower().split()):
        rest = rest[of.end():]                                              # "$3.89 billion of operating income for the third quarter"
    last_year, other = _compared(f"compared to {_AFTER_PRIOR.sub('', _to_next_figure(rest))}", call)
    if last_year or other or named:
        return prior if not other else None
    if _FROM.search(quote[:at.start()]):
        last_year, other = _compared(heading, call) if not _compared(quote, call)[1] else (False, True)
        return prior if last_year and not other else None
    def marked(m: re.Match) -> str:
        return "%" if _PERCENT.match(quote, m.end()) else "points" if _POINTS.match(quote, m.end()) else ""

    # The columns' figures: marked as the value is, a change ("8 %", "(20) bps") and a footnote's number are none.
    notes = {n for m in re.finditer(r"(?<![\d,.])\d(?:,\d)+(?![\d,.])", quote) for n in range(m.start(), m.end())}      # "excluding NCI 2,3"
    figures = [m for m in _NUMBER.finditer(quote) if m.start() in (figure.start(), at.start())
               or not (m.start() in notes or len(m[0]) == 1 and quote[m.end():m.end() + 1] == ")" and _FOOTNOTE.search(quote[:m.start()]))]
    kind = marked(figure) or marked(at)                                     # a row may write its sign behind the last figure only
    row = [m for m in figures if marked(m) == kind or m.start() == figure.start()]
    order = [m.start() for m in row]
    if at.start() not in order or marked(figure) not in ("", kind) or kind == "points" or marked(figure) and not marked(at):
        return None
    if re.search(r"[a-z]", between or quote[at.end():figure.start()], re.I) or re.search(r"(?:^|\s)[-–—]\s*(?=[$€£(\d–—-])", quote[:max(at.end(), figure.end())]):
        return None                                                         # an empty column's dash is not counted: which figure stands where?
    heads, i = _columns(above), order.index(figure.start())
    if i >= len(heads) or call is not None and abs(heads[i][1] - call[0]) > 1:
        return None
    # The value's own pair: the first column of the year before, on the side the table writes last year on, in the value's own group.
    first_other = next((y for _, y, *_ in heads if y != heads[0][1]), heads[0][1])
    side = range(i + 1, len(heads)) if heads[0][1] >= first_other else range(i - 1, -1, -1)
    k = next((n for n in side if heads[n][:2] in ((heads[i][0], heads[i][1] - 1), heads[i][:2])), None)
    if len(row) > len(heads) and heads[-1][0] != "change" or k is None or heads[k][:2] == heads[i][:2] or heads[k][2] != heads[i][2] or k >= len(row) or row[k][0] != at[0]:
        return None
    changes = sum(marked(m) != kind for m in figures if row[0].start() < m.start() < row[k].start())
    return prior if changes == heads[k][3] else None                        # as many changes before it as heads of changes


def _told_shorter(value: float, text: str, unit: str) -> float | None:
    """The figure of ``text`` that is ``value`` with fewer decimals, three digits of it at least ("3.09" beside the model's
    3.087), with ``value``'s sign, or None."""
    for m in _NUMBER.finditer(text):
        said = round(float(m[0].replace(",", "")) * _to_unit(text[m.end():], unit), 6)
        if len(re.sub(r"\D", "", m[0]).lstrip("0")) >= 3 and "." in m[0] and _digits(said) < _digits(value) and round(abs(value), _digits(said)) == said:
            return math.copysign(said, value)
    return None


def _release_rows(src: dict[str, tuple[str, str]]) -> list[tuple[int, str]]:
    """Each release paragraph with two figures or more, a table's label with the cells that follow it in paragraphs of their own."""
    out = []
    for sid, (role, text) in src.items():
        if role != "release":
            continue
        row, n = text, int(sid[1:])
        if not _is_cell(text):
            under = _beside(n, 1, src)
            for _ in range(ROW_LINES):
                if under is None or not _is_cell(src[f"R{under}"][1]):
                    break
                row, under = f"{row} {src[f'R{under}'][1]}", _beside(under, 1, src)
        if len(_NUMBER.findall(row)) > 1:
            out.append((n, row))
    return out


#: Words that many numbers' names share, so they do not say that a row is the number's own.
_ANY_NUMBERS = frozenset("net total gross adjusted gaap non and per for the from company consolidated quarter third second first fourth".split())
#: Words that make a row another number's when the number's own name has none of them ("Operating income" for "net income").
_RIVAL = re.compile(r"\b(costs?|expenses?|tax(?:es)?|deferred|operating|interest|other|dividends?|margins?|gross|basic)\b", re.I)
_OTHER_BASIS = re.compile(r"\badjusted\b|\bnon[- ]?gaap\b")
_ON_GAAP = re.compile(r"(?<!non-)(?<!non)(?<!non )\bgaap\b")
#: Pairs of figures tried in one row at most.
PAIRS = 12


def _elsewhere(it: dict, prior: float | None, change: float | None, percent: bool, call: Call | None,
               src: dict[str, tuple[str, str]], rows: list[tuple[int, str]]) -> tuple[float, float, float, str, str] | None:
    """Last year's figure as another place of the release gives it beside the number ("Net sales $ 333,305 $ 369,041" under the
    two years' columns, for a headline "$333.3 million versus $369.0 million"): ``(last year's in the item's own scale, this
    year's and last year's as that place writes them, the place, its words)``, or None.

    The place shares two words of the number's own name (a per-share row may say "Diluted" alone), and its figures are percents only when the number is one. With ``prior`` the
    pair has to be that one. With a percent ``change`` alone the pair has to work out to it."""
    value, unit = it["value"], it["unit"].lower()
    own = _words(it["name"]) - _ANY_NUMBERS
    if not value or not own or prior is None and not (percent and change):
        return None
    if prior is not None and sum(len(re.sub(r"\D", "", f"{abs(v):.10g}").lstrip("0")) for v in (value, prior)) < 4:
        return None                                                     # "8% against 6%" stands in too many rows
    scales = (1.0, 1e3, 1e6) if re.search("million|billion", unit) else (1.0, 1e3) if "thousand" in unit else (1.0,)
    lines = []
    for n, row in rows:
        label = src[f"R{n - 1}"][1] if not re.search("[a-z]{3}", row, re.I) and f"R{n - 1}" in src else ""
        for line in _SENTENCE.split(row) if re.search(r"[a-z]{3,} [a-z]{2,} [a-z]{2,}", row) else [row]:
            said = f"{label} {line}".strip()
            words = _words(said)
            if (len(own & words) >= min(2, len(own)) or "share" in own and re.search(r"\bdiluted\b|\bper (?:\w+ )?share\b", said, re.I)) and not _anothers(it, said):
                lines.append((len(words - own - _ANY_NUMBERS), n, line, said))
    fewest = None
    for more, n, line, said in sorted(lines):               # the row with the fewest other words first: "Revenue" before "Product revenue"
        figures = {float(m[0].replace(",", "")) for m in _NUMBER.finditer(line)
                   if bool(re.match(r"\)?\s?(?:%|percent)", line[m.end():])) == ("%" in unit)}
        if any(round(x / scale, _digits(value)) == abs(value) for x in figures for scale in scales):
            fewest = more if fewest is None else fewest
            if more > fewest:
                return None                                 # the number's own row does not prove it
        tried = 0
        for scale in scales:
            now = [x for x in figures if round(x / scale, _digits(value)) == abs(value) and (scale == 1 or x >= 100)]
            for x, then in ((x, then) for x in now for then in figures - set(now) if then):
                if prior is not None and round(then / scale, _digits(prior)) != abs(prior):
                    continue
                if prior is None and not _works(abs(x / then - 1) * 100, change):
                    continue
                if (tried := tried + 1) > PAIRS:
                    break
                above = " ".join(src[k][1] for m in range(n - 120, n) if (k := f"R{m}") in src)
                got = _last_years(it["name"], math.copysign(x, value), then, "", line, call, _list_heading(f"R{n}", src), above)
                if got is not None:
                    return math.copysign(prior if prior is not None else round(then / scale, 6), got), x, then, f"R{n}", said
    return None


def _anothers(it: dict, row: str) -> bool:
    """Whether the words of a ``row`` make it a neighbouring number's, or the same number on the other basis."""
    own = {w.lower().rstrip("s") for w in _RIVAL.findall(it["name"])}
    if any(w.lower().rstrip("s") not in own for w in _RIVAL.findall(row)):
        return True
    row, name = _fold(row).lower(), _fold(it["name"]).lower()
    adjusted = bool(_OTHER_BASIS.search(name if _ON_GAAP.search(name) else f"{name} {_fold(it['quote']).lower()}"))
    return bool(_OTHER_BASIS.search(row)) > adjusted or bool(_OTHER_BASIS.search(name) and _ON_GAAP.search(row) and not _OTHER_BASIS.search(row))


def _works(worked: float, change: float) -> bool:
    """Whether ``worked`` out of two figures is the ``change`` told, rounded to its own digits."""
    return abs(worked - abs(change)) <= 0.5 * 10.0 ** -_digits(change) + 1e-6


def _given_back(it: dict, told: tuple[float | None, float | None, str], call: Call | None, src: dict[str, tuple[str, str]],
                rows: list[tuple[int, str]]) -> dict:
    """A key number that its own quote leaves without a comparison, with the model's (``told``: last year's figure, the change and
    its unit) where another place of the release proves it. ``compared_at`` names that place and ``compared_quote`` holds its
    words. Nothing comes back when the quote itself compares with another period, and a change only when the two figures, as the
    model told them or as that place writes them, work out to it."""
    (prior, change, unit), value = told, it["value"]
    percent = "%" in unit or "percent" in unit.lower()
    if it["prior"] is not None or it["change"] is not None or _compared(it["quote"], call)[1] or not (
            found := _elsewhere(it, prior, change, percent, call, src, rows)):
        return it
    then, x, x_then, at, line = found
    out = {**it, "prior": then if prior is not None else None, "compared_at": at, "compared_quote": line if len(line) <= 300 else ""}
    if change and value > 0 and then > 0:
        points = 100 if re.search(r"\bbps?\b|basis", unit, re.I) else 1
        pairs, scale = ((value, then), (x, x_then)), x / value
        worked = ([abs(a / b - 1) * 100 for a, b in pairs] if percent and "%" not in it["unit"] else
                  [abs(value - then) * points, abs(x - x_then) / 10 ** round(math.log10(scale)) * points])
        said = _change_sign(abs(change), _word_figures(it["quote"]), percent)
        if x != x_then and any(_works(w, change) for w in worked) and said in ("", "+" if x > x_then else "−"):
            return {**out, "change": math.copysign(abs(change), x - x_then), "change_unit": unit}
    return out if prior is not None else it


def _names_then(name: str, before: str, between: str, after: str, call: Call | None) -> bool:
    """Whether the words between a figure and last year's name the period before the figure they give ("$7.13, compared with
    third-quarter 2025 profit per share of $4.88"): the same period of last year alone, and the same number on the same basis."""
    against = re.search(r"\b(?:compared (?:to|with)|versus|vs\.?)\s", between, re.I)
    if not against or re.search(r"\d", re.sub(r"^[^\d;]*?\bor [$€£]\s?\d[\d.,]*\d", "", between[:against.start()])):
        return False                                                        # another number stands before the comparison
    part = between[list(_THEN_OPENS.finditer(between))[-1].end():]
    periods = list(_THEN.finditer(part))
    if len(periods) != 1 or _compared(f"compared to {periods[0][0]}", call) != (True, False):
        return False
    own, period = _own_words(before), periods[0]
    ours = f"{name} {own}".lower()
    then, now = (re.findall(r"\b20[1-3]\d\b", x) for x in (period[0], before))
    if then and now and int(then[0]) != max(map(int, now)) - 1:
        return False
    # Between the period and the figure: the number's own words, and the same number told in money first ("$1.7 billion, or").
    behind = re.sub(r"[$€£]?\s?\d[\d.,]*\d\s*(?:thousand|million|billion)?,? or\b", " ", part[period.end():], count=1)
    words = re.findall(r"[a-z][a-z'’-]*", f"{part[:period.start()]} {behind}".lower())
    a_share, second = re.search(r"\beps\b|\bper\b.*\b(?:share|unit|ads)\b", name, re.I), behind != part[period.end():]
    first = re.match(r"\s*(?:thousand|million|billion)?,? or [$€£]?\s?\d", after)
    if second and not a_share or first and a_share or _kind(between) != _kind(after) or not _qualifiers(name, own) <= _words(part):
        return False                                                        # "$36 million, or $1.00 per share": one is a share's
    return (not re.search(r"\d", behind) and all(w in _LINKS or w in ours for w in words)
            and _bases(part) == _bases(ours))


def _kind(after: str) -> str:
    """What stands behind a figure: a percent, a scale, or neither, as behind a share's figure."""
    return "%" if _PERCENT.match(after) else "scale" if _scale(after) or re.match(r"[MB]\b", after) else ""


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", _one_name(text))}


def _qualifiers(name: str, own: str) -> set[str]:
    """The words of the sentence that make a number the narrower one it is: "North America" and "revenue", not "third quarter"."""
    last = max((m.end() for m in _METRIC.finditer(own)), default=0)
    near = set().union(*map(_words, re.findall(r"[^\s,;]+", own[:last])[-4:])) if last else set()
    return (_words(name) & _words(own) | near) - {w.rstrip("s") for w in _LINKS | _PLAIN_WORDS} - _NO_QUALIFIER


def _bases(text: str) -> set[str]:
    return {w.lower() for w in _BASIS.findall(text)}


def _own_words(before: str) -> str:
    """The words before a figure that are its own: since the figure before it, the same number told in money aside ("... were $3.9 billion, or")."""
    before = re.sub(r"[$€£]?\s?\d[\d.,]*\s*(?:thousand|million|billion)?,? or [^\w\s]*$", "", before)
    last = max((m.end() for m in _NUMBER.finditer(before) if not _COLUMN.fullmatch(m[0]) and not re.search(r"q$", before[:m.start()], re.I)), default=0)
    return before[last:]


def _columns(above: str) -> list[tuple[str, int, str, int]]:
    """The ``(quarter, year, span, changes)`` over a table's columns, the last such run of ``above``: "Q1 FY 2027 Q4 FY 2026 Q1 FY 2026",
    "3Q'26 2Q'26 3Q'25", or years alone ("2026 2025"), whose quarter is "". Where every column has its own day ("June 28,
    2026 September 28, 2025", "9/30/2026"), the quarter is the month it ends in. ``span``: the
    months named between the columns ("Nine Months"); ``changes``: how many columns of a change stand before it; a last "change" where such a column follows. [] when the text does not settle them."""
    above = _SLASH_DATE.sub(lambda m: f"{_MONTHS[int(m[1]) - 1]} {m[2]}, 20{m[3]}", above)
    runs: list[list[re.Match]] = []
    for m in _COLUMN.finditer(above):
        near = above[runs[-1][-1].end():m.start()] if runs else ""
        bare = re.sub(r"\(\d\)|\d{1,2},", "", _MONTH_DAY.sub("", near))
        if runs and len(near) <= 60 and not re.search(r"\d|[^\W_]{2,}", _BETWEEN_HEADS.sub("", bare)):
            runs[-1].append(m)
        else:
            runs.append([m])
    run = next((r for r in reversed(runs) if len(r) > 1), None)
    if run is None:
        return []
    # Another table's heads below them, in a form not read here ("Sep-26 Jun-26", "Current Quarter Prior Quarter"): two with no figure between.
    years = [int((m[3] or m[4])[-2:]) for m in run]
    below = [m for one in runs[runs.index(run) + 1:] for m in one if min(years) - 1 <= int((m[3] or m[4])[-2:]) <= max(years) + 1]
    if any(m[1] or m[2] for m in below) or _ONE_DAY.search(above, run[-1].end()):
        return []
    for spans in (below, list(_MONTH_HEAD.finditer(above, run[-1].end()))):
        if any(len(near := above[a.end():b.start()]) <= 30 and not re.search(r"\d|[^\W_]{2,}", _BETWEEN_HEADS.sub("", near)) for a, b in zip(spans, spans[1:])):
            return []
    if re.search(r"\bcurrent (?:quarter|period|year)\W+(?:prior|previous|preceding)\b|\bnon-gaap\W+gaap\b(?=\W*(?:[$€£(\d]|(?:non-)?gaap\b))|(?<!non-)\bgaap\W+(?:adjustments?\W+)?non-gaap\b|\breported\W+(?:adjustments?\W+)?(?:as )?adjusted\b|\blow\W+high\b|\b20[1-3]\d [$€£]\s?\d", above[run[-1].end():], re.I):
        return []
    days = [_column_day(above[max(0, m.start() - 20):m.end()]) for m in run]
    spans, changes, near = [""], [0], [above[a.end():b.start()] for a, b in zip(run, run[1:])]
    for text in near:
        span = _SPAN.findall(text)
        spans.append(span[-1].lower() if span else spans[-1])
        changes.append(changes[-1] + len(_CHANGE_HEAD.findall(text)))
    if not all(days) and len(set(_MONTH.findall(above[max(0, run[0].start() - 60):run[-1].end()].lower()))) > 1:
        return []
    heads = [(str(d.month), d.year) for d in days if d] if all(days) else [(m[1] or m[2] or "", 2000 + int((m[3] or m[4])[-2:])) for m in run]
    # The same head twice is a title's and a column's, or a year over two spans: which figure is whose?
    if any(a == b for a, b in zip(heads, heads[1:])):
        return []
    then = [("change", 0, "", changes[-1])] if _CHANGE_HEAD.match(above[run[-1].end():].lstrip()) else []
    return [(*h, a, n) for h, a, n in zip(heads, spans, changes)] + then


def _column_day(text: str) -> date | None:
    """The day a column's head ends with, ten days back: a quarter that ends on October 3 is September's, as last year's was."""
    m = re.search(rf"\b({'|'.join(_MONTHS)})[a-z]*\.? (\d\d?),? (20[1-3]\d)$", text, re.I)
    day = _day(f"{m[1]} {m[2]}, {m[3]}") if m else None
    return day - timedelta(days=10) if day else None


def _said_elsewhere(name: str, size: float, sign: str, call: Call | None,
                    src: dict[str, tuple[str, str]]) -> bool:
    """Whether the company says the same percent change of the same thing against last year in another sentence ("Alphabet
    revenues growing 25% year over year"), where the quote gives the change alone ("revenues increased 25%")."""
    words = {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", name.lower()) if w not in _PLAIN_WORDS}
    one = rf"(?:^|[,;] |\b(?:total|net|our|the|quarter|quarterly|consolidated|company) ){min(words, default='')}"

    def names(line: str) -> bool:           # all of the name's words; "revenue" alone is not the cloud's revenue
        return all(w in line for w in words) and (len(words) > 1 or bool(re.search(one, line)))

    for role, text in src.values() if words else ():
        for line in _SENTENCE.split(text) if role in _COMPANY else ():
            if (_figure(size, line, True) and names(line.lower())
                    and _vs_last_year(size, line, True, call) and _change_sign(size, line, True) == sign):
                return True
    return False


def _forecast(it: dict) -> bool:
    """Whether the quote states a key number as an expectation: the nearest such word before it, in its own
    clause, is a forecast's."""
    value = it["value"] if it["value"] is not None else it["change"]
    at = _figure(abs(value), it["quote"], unit=it["unit"]) if value is not None else None
    if at is None or _RESULT_AFTER.match(it["quote"], at.end()):
        return False
    before = _HELD_AGAINST.sub(" ", _THAN_EXPECTED.sub(" ", _CLAUSE.split(it["quote"][:at.start()])[-1]))
    last = {kind: max((m.start() for m in kind.finditer(before)), default=-1) for kind in (_FORECAST, _RESULT)}
    return last[_FORECAST] > last[_RESULT]


_ITS_REASON = re.compile(r",? (?:(?:primarily|mainly|largely|principally|partly|partially) )?(?:driven|led|helped|hurt|supported|aided|caused|impacted) by\b"
                         r"|,? (?:partly|partially) offset by\b"
                         r"|,? (?:primarily |mainly |largely |principally )?(?:due to|because|as a result of|reflect(?:s|ed|ing)|result(?:ed|ing|s) from|attributable to|on account of|thanks to)\b", re.I)
_NOT_SO = re.compile(r"\b(?:not|never|no)\b|n['’]t\b", re.I)
#: The denial of the move itself, at most two words before it: "did not increase", "no material growth", "no 10% growth". An
#: "and" or a "but" between them ends it: "no debt and grew".
_DENIED_MOVE = re.compile(rf"(?:\b(?:not(?!\s+only\b)|never|no)|n['’]t)(?:\s+(?!(?:and|but|yet|while)\b)\$?[\w-]+(?:\.\d+)?%?){{0,2}}?\s+(?:{_UP_WORD.pattern}|{_DOWN_WORD.pattern})", re.I)

#: What a move held out against is not the move: "never declined despite increased costs".
_DESPITE = re.compile(r"\b(?:despite|in spite of|notwithstanding|even (?:with|though)|although|while|as|since)\b[^,;]*", re.I)


def _one_way(quote: str) -> str:
    """``up`` or ``down`` when the quote's words name one of the two and not the other, or when the words before its reason do
    ("the increase in operating income resulted from lower expenses"), else ``""``. Words before the reason that deny
    the move ("revenue did not increase because of the strike") give none (#3512)."""
    head = _ITS_REASON.split(quote, maxsplit=1)[0]
    if _DENIED_MOVE.search(head):           # what is left of it says: "grew 10% with no increase in headcount"
        quote = head = _DENIED_MOVE.sub(" ", _DESPITE.sub(" ", head))
    for text in (quote, "" if _NOT_SO.search(head) else head):
        up, down = bool(_UP_WORD.search(text)), bool(_DOWN_WORD.search(text))
        if up != down:
            return "up" if up else "down"
    return ""


def _digits(value: float) -> int:
    """How many decimals a figure is told with."""
    return len(repr(value).partition(".")[2].rstrip("0"))


def _works_out(it: dict, percent: bool) -> float | None:
    """The change with its sign when a table's row gives the level, last year's figure and the change ("$6,760 $5,743 18%",
    "19.9% 20.3% (40) bps") and the three agree, else None. A sentence says itself what a change is against."""
    value, prior, size, quote = it["value"], it["prior"], abs(it["change"]), it["quote"]
    if value is None or not prior or prior < 0 or value < 0:
        return None
    at = [_figure(abs(v), quote, unit=it["unit"]) for v in (value, prior)]
    if None in at:
        return None
    # A sentence's own "a 25.5% increase compared to $12.8 million", whose last year :func:`_last_years` has settled.
    own_size = _figure(size, quote, percent)
    against_it = own_size is not None and own_size.end() <= at[1].start() and _RIGHT_AGAINST.fullmatch(quote[own_size.end():at[1].start()])
    if not against_it and re.search(r"(?!points?\b|pts\b|bps\b|basis\b|percent\b)\b[a-z]{3,}", quote[at[0].end():], re.I):
        return None
    moved, percents = value - prior, "%" in it["unit"]
    # What the roundings of the two figures, as the row writes them, leave open.
    half = 0.5 * 10.0 ** -min(len(m[0].partition(".")[2]) for m in at)
    if percent and not percents:
        own, slack = moved / prior * 100, half * (1 + value / prior) / prior * 100
    elif percents and not percent and re.search(r"\bbps?\b|basis", it["change_unit"], re.I):
        own, slack = moved * 100, 200 * half
    else:
        own, slack = moved, 2 * half
    near = slack + 0.5 * 10.0 ** -_digits(size) + 1e-6
    return None if not moved or abs(abs(own) - size) > near else size if moved > 0 else -size


def _own_of_two(value: float | None, size: float, quote: str, unit: str) -> bool:
    """Whether, of two changes told together ("$6.0 billion or $3.19 per share, an increase of 18% and 22%, respectively"), ``size`` is the one
    of ``value``: the first of the first figure, the second of the second. True where no two are told so."""
    both = re.search(r"(\d[\d.,]*)\s*(?:%|percent|basis points|bps?)?,? and (?:[a-z]+ )?(\d[\d.,]*)\s*(?:%|percent|basis points|bps?)?,? respectively\b", quote, re.I)
    sizes = [float(x.replace(",", "").rstrip(".")) for x in both.groups()] if both else []
    if size not in sizes:
        return True
    levels = [m.start() for m in _NUMBER.finditer(quote, 0, both.start()) if not _COLUMN.fullmatch(m[0]) and (not m.start() or not quote[m.start() - 1].isalpha())
              and not (len(m[0]) == 1 and re.match(r"[MQ]\b", quote[m.end():]))][-2:]
    at = _figure(abs(value), quote, unit=unit) if value is not None else None
    return len(levels) == 2 and sizes[0] != sizes[1] and at is not None and at.start() == levels[sizes.index(size)]


def _mark_number(it: dict, call: Call | None, src: dict[str, tuple[str, str]]) -> str:
    """A key number's span from its quote, and its ``change`` signed by the quote's words. A change that is not against
    last year, or whose side the words do not settle, is taken off: the level still stands. Returns why the whole item
    goes, or ""."""
    quote = it["quote"]
    if _forecast(it):
        return "an expectation, not a result"
    it["period"] = quote_period(quote) or it["period"]                       # the quote's own words win
    if it["prior"] is not None:
        at = int(it["source"][1:]) if it["source"].startswith("R") else 0
        own = src[it["source"]][1] if at else ""
        starts = _fold(own).find(_fold(quote))                              # a whole table may be one paragraph
        above = " ".join([*(src[k][1] for n in range(at - 120, at) if (k := f"R{n}") in src), own[:max(starts, 0)]])
        it["prior"] = _last_years(it["name"], it["value"], it["prior"], it["unit"], quote, call,
                                  _list_heading(it["source"], src), above)
    if it["change"] is not None:
        size, quote = abs(it["change"]), _word_figures(quote)
        percent = "%" in it["change_unit"] or "percent" in it["change_unit"].lower()
        worked = _works_out(it, percent)
        higher = _BETTER_WHEN_HIGHER.search(it["name"]) and not _NOT_THE_HIGHER.search(f"{it['name']} {'loss' if 'loss' in quote.lower() else ''}")
        sign = _change_sign(size, quote if higher else _BETTER.sub("-", quote), percent)     # "net loss improved 8%": up or down?
        if sign and not _own_of_two(it["value"], size, quote, it["unit"]):
            sign = ""
        if sign and not _vs_last_year(size, _A_SHARE.sub("", quote), percent, call, _list_heading(it["source"], src)):
            bare = (percent and not re.search(r"\b(?:from|versus|vs|compared)\b", quote, re.I)
                    and not _SEQUENTIAL.search(_NAMED_QUARTER.sub(" sequential ", quote)) and not _LAST_YEAR.search(quote))
            sign = sign if bare and _said_elsewhere(it["name"], size, sign, call, src) else ""
        it["change"] = worked if worked is not None else None if not sign else -size if sign == "−" else size
    if it["change"] is None:
        it["change_unit"] = ""
    return "a change that is not against last year" if it["value"] is None and it["change"] is None else ""


def _tone(t: dict, field: str, src: dict[str, tuple[str, str]], who: dict[str, str], first: int | None,
          dropped: list[dict]) -> dict:
    """A tone with its quotes checked: management's own words, before the first analyst turn (``first``) or after it.
    A value that keeps no quote is unknown (""), which is not ``not_stated``."""
    after = field == "tone_answers"
    if after and first is None:
        return {"value": "not_stated", "quotes": []}
    value, kept = t.get("value") or "", []
    for i, q in enumerate(t.get("quotes") or [] if value not in ("", "not_stated") else []):
        # The same words in the release and in the speech: the speech's turn is the source.
        if (s := src.get(q["source"])) is None or q["source"] not in who or not quoted(q["quote"], s[1], whole_numbers=True):
            turns = (sid for sid in who if src[sid][0] in ("management", "ir") and (first is None or (int(sid[1:]) > first) == after))
            q = {**q, "source": next((sid for sid in turns if quoted(q["quote"], src[sid][1], whole_numbers=True)), q["source"])}
        s = src.get(q["source"])
        turn = int(q["source"][1:]) if q["source"] in who else None
        why = ("unknown source" if s is None or turn is None else
               f"source is {s[0]}" if s[0] not in ("management", "ir") else
               "not in this part of the call" if first is not None and (turn > first) != after else
               "quote not in its source" if not quoted(q["quote"], s[1], whole_numbers=True) else "")
        if why:
            dropped.append({"field": field, "index": i, "why": why})
        else:
            kept.append({**q, "speaker": who[q["source"]]})
    return {"value": value if kept or value == "not_stated" else "", "quotes": kept}


def a_range(quote: str) -> bool:
    """Whether ``quote`` gives a range (:data:`_RANGE`), a percent change to a dollar level aside (#2266 LA4-F3).
    Read when an item is shown, not stored, so every held answer follows the rule of today (#2363).
    ``against_read._a_range`` leaves out more shapes; here a doubtful one stays a range, so a page shows the quote."""
    at = 0
    while m := _RANGE.search(quote, at):
        if not _PCT_TO_LEVEL.fullmatch(m.group(0)):
            return True
        at = m.end() - 1                    # the level's first digit: it may open a range of its own
    return False


def quote_period(quote: str) -> str:
    """The span a figure's quote itself names, ``full_year`` or ``year_to_date``; "" when its words do not settle it: they
    name none, a quarter too, or a plan."""
    q = _fold(quote)
    said = _OTHER_SIDE.split(q, maxsplit=1)[0]
    if "bringing" in q:         # "Year to date we opened 13 hubs, bringing the network to 46": two figures, two spans
        return ""
    if _QUARTER_SPAN.search(q) or _PLAN.search(said):
        return ""
    if _YTD_SPAN.search(said):                       # first: "the first six months of the fiscal year"
        return "year_to_date"
    return "full_year" if _YEAR_SPAN.search(said) else ""


def _in_release(g: dict, release: list[str], call: Call | None) -> bool:
    """Whether a paragraph of the release (a short one with the next two: a table's cells) names the metric and the period and
    gives the guide's figures in its unit, or its words when it has none."""
    words = [w for w in re.findall(r"[a-z]{4,}|eps", _fold(g["metric"])) if w not in _PLAIN_WORDS]
    names = [w for w in re.findall(r"\b\d{3}\b", g["metric"])]                    # "787 production rate"
    figures = [abs(v) for v in (g.get("low"), g.get("high")) if v is not None]
    unit, period = g.get("unit") or "", _guided(g)[1]
    year, quarter = re.search(r"20\d\d", period), re.search(r"q([1-4])", period)

    def says(value: float, text: str) -> bool:
        for m in _NUMBER.finditer(text):
            rest = text[m.end():]
            of_range = _RANGE_REST.match(rest)
            is_percent = bool(_PERCENT.match(rest, of_range.end() if of_range else 0) or _PERCENT.match(rest))
            scale_missing = _unit_scale(unit) and _scale(rest) is None and len(text.split()) > 25      # not a table's row
            have = round(float(m[0].replace(",", "")) * _to_unit(rest, unit), 6)
            # A table's row says its scale over the columns: "$ 4,000" in millions is 4 billion.
            sizes = (have, have / 1000, have * 1000) if _unit_scale(unit) and _scale(rest) is None else (have,)
            if any(abs(size - value) <= 1e-9 * max(1.0, value) for size in sizes) and is_percent == ("%" in unit) and not scale_missing:
                return True
        return False

    def result(n: int) -> bool:             # a result's bullet, not a row of the outlook's table ("Reported sales growth of 3%")
        text = release[n]
        return (len(text.split()) > 4 and bool(_RESULT.search(text)) and not _AHEAD.search(text)
                and not any(_OUTLOOK.search(t) for t in release[max(0, n - 12):n] if len(t) < 60))

    for n, text in enumerate(release):
        if result(n):
            continue
        last = n + 3
        while last < min(len(release), n + 9) and _is_cell(release[last]) and _is_cell(release[last - 1]):
            last += 1
        near = text if len(text.split()) > 25 else " ".join(release[k] for k in range(n, min(last, len(release))) if not result(k))
        low = _fold(near)
        if sum(w in low for w in words) * 2 < len(words) or not all(w in low for w in names):
            continue
        heads = " ".join(t for t in release[max(0, n - 12):n] if len(t) < 120)
        if not _AHEAD.search(near) and (_RESULT.search(near) or not _OUTLOOK.search(heads)):
            continue                                                        # last quarter's own figure, not the guide's
        if year and year[0] not in f"{near} {heads}" and (re.search(r"\b20\d\d\b", near) or call and int(year[0]) != call[0]):
            continue                                                        # another year's guide
        named = {m[1] or m[3] or str(_NTH[m[2]]) for m in re.finditer(r"\bq([1-4])\b|\b(?:(first|second|third|fourth)|([1-4])(?:st|nd|rd|th))[- ](?:fiscal )?quarter",
                                                              _fold(f"{near} {heads}"))}
        if quarter and named and quarter[1] not in named:                   # another quarter's
            continue
        if all(says(v, near) for v in figures) if figures else quoted(g.get("words") or "", near):
            return True
    return False


def _rounds_to(short: float, long: float) -> bool:
    """Whether ``short`` is ``long`` told with fewer digits ("$179 million" for $179.4 million)."""
    return abs(round(long, _digits(short)) - short) < 1e-9 * max(1.0, abs(short)) and abs(long - short) <= 0.003 * abs(long)


def _guided(g: dict) -> tuple[str, str]:
    """A guide's metric and period, the ways of writing a year or a quarter aside ("fiscal 2026", "FY26", "third quarter")."""
    period = re.sub(r"\b(first|second|third|fourth) quarter\b", lambda m: f"q{_NTH[m[1]]}", _fold(g["period"]))
    period = re.sub(r"full[- ]year|fiscal(?: year)?|\bfy|\bcy|calendar|\b(?:of|the|year)\b", " ", period)
    return _fold(g["metric"]), "".join(re.sub(r"(?<!\d)([1-3]\d)(?!\d)", r"20\1", period).split())


def _mark_guide(guide: list[dict], src: dict[str, tuple[str, str]], call: Call | None) -> None:
    """Each guide item stated on the call gets ``in_release``: whether the release says it too (None when no release is
    paired), and ``release_conflict``: whether the release guides the same metric and period with other numbers, a
    rounding aside ("$179 million" for $179.4 million). A guide figure said only on the call is what the release does not
    have."""
    release = [text for kind, text in src.values() if kind == "release"]
    from_release = {_guided(g): g for g in guide if g.get("from") == "release"}

    def same(a: dict, b: dict, end: str) -> bool:
        x, y = a.get(end), b.get(end)
        if None in (x, y):
            return x is y
        ratio = (_unit_scale(b["unit"]) or 1) / (_unit_scale(a["unit"]) or 1)
        return _rounds_to(x, y * ratio) or _rounds_to(y, x / ratio)

    for g in guide:
        if g.get("from") != "call":
            continue
        other = from_release.get(_guided(g))
        agrees = other is not None and same(g, other, "low") and same(g, other, "high")
        g["release_conflict"] = other is not None and not agrees
        g["in_release"] = (agrees or other is None and _in_release(g, release, call)) if release else None


def check(answer: dict | None, message: str) -> dict | None:
    """``answer`` (:func:`parse`'s) with every item the text does not support moved to ``dropped``.

    ``checked`` counts what was kept and dropped, so the audit and a page can say it.
    """
    if answer is None:
        return None
    src, who = said(sources(message))
    call = _CALL.search(message)
    ended = [d for m in _QUARTER_ENDED.finditer(message) if (d := _day(m[1]))]
    when = (int(call[1]), int(call[2]), max(ended, default=None)) if call else None
    out = dict(answer)
    dropped = list(answer.get("dropped") or [])
    fmt = dict(answer.get("call_format") or {})
    if fmt.get("prepared_separately"):
        s = src.get(fmt.get("source") or "")
        if s is None or not quoted(fmt.get("quote") or "", s[1]):
            dropped.append({"field": "call_format", "index": 0,
                            "why": "unknown source" if s is None else "quote not in its source"})
            fmt = {"prepared_separately": None, "source": "", "quote": ""}
    out["call_format"] = fmt
    read_as = {d["source"]: d["role"] for d in answer.get("roles_differ") or []
               if not _why_not("roles_differ", d, src, {}) and d["role"] != src[d["source"]][0]}
    rows = _release_rows(src) if answer.get("key_numbers") else []
    for field in LIST_FIELDS:
        kept = []
        items = [(i, _as_written(field, item, src) if field in ("guide", "key_numbers", "risks", "cause") else item)
                 for i, item in enumerate(answer.get(field) or [])]
        retold = {i for i, item in items if field == "risks" and item["risk"] == item["quote"] != answer[field][i]["risk"]}
        items.sort(key=lambda x: x[0] in retold)            # one told by its quote takes a free place, never another's
        for i, item in items:
            told = (item["prior"], item["change"], item["change_unit"]) if field == "key_numbers" else None
            if field == "key_numbers":      # a comparison the model worked out goes; the level still stands
                if not numbers_written([item["change"]], _word_figures(item["quote"])):
                    item = {**item, "change": None}
                if not numbers_written([item["prior"]], item["quote"], item["unit"]):
                    item = {**item, "prior": _told_shorter(item["prior"], item["quote"], item["unit"])}
            item = _starts_at(item, src)
            why = _why_not(field, item, src, read_as)
            if not why and field in ("key_numbers", "guide"):
                item = {**item, **{k: _in_unit(item[k], item["quote"], item["unit"])
                                   for k in ("value", "value_high", "prior", "low", "high") if k in item}}
            if field == "risks":                            # ``since`` only helps to say what is new; it has no quote, so it is not stored
                since, item = item.get("since"), {k: v for k, v in item.items() if k != "since"}
                if _KNOWN.search(item["quote"]) or not since and _GOES_ON.search(item["quote"]):
                    item["new"] = False
                if not why and i in retold and any(k["quote"] == item["quote"] for k in kept):
                    why = "told already"
            if not why and field == "key_numbers":
                why = _mark_number(item, when, src)
                item = item if why else _given_back(item, told, when, src, rows)
            if why or len(kept) >= CAPS.get(field, MAX_ITEMS):
                dropped.append({"field": field, "index": i, "why": why or OVER})
                continue
            origin = "release" if item.get("source", "").startswith("R") else "call"
            named = (_who(item, src, who, read_as) if field != "unanswered" else
                     {**_who(item, src, who, read_as, "question_source", "question_"),
                      **_who(item, src, who, read_as, "answer_source", "answer_")})
            if field == "management_change":                # its ``role`` is the officer's post, not the speaker's side
                named.pop("role", None)
            kept.append({**item, "from": origin, **named})
        out[field] = kept
    _mark_guide(out["guide"], src, when)
    for it in out["cause"]:
        it["direction"] = it["direction"] if it["direction"] == _one_way(it["quote"]) else ""
    first = min((int(sid[1:]) for sid, (role, _) in src.items() if sid in who and role == "analyst"), default=None)
    out["qa_start"] = None if first is None else f"T{first}"
    for field in TONE_FIELDS:
        out[field] = _tone(answer.get(field) or {}, field, src, who, first, dropped)
    officers = [text for sid, (kind, text) in sorted(src.items()) if kind == "filing"]
    out["management_change"] = [{**m, "item_502": officers} for m in out["management_change"]]
    d = dict(answer.get("guide_direction") or {})
    if d.get("value") and d["value"] != "none":
        denied, spoken = _OTHER_WAY.get(d["value"], (None, None))
        why = _why_not("guide_direction", d, src, read_as) or (
            "its quote says the other side" if denied and denied.search(d["quote"]) and not spoken.search(d["quote"]) else "")
        if why:
            dropped.append({"field": "guide_direction", "index": 0, "why": why})
            d = {"value": "", "source": "", "quote": ""}
    elif d.get("value") == "none":                          # beside guide rows it is not known, never "no guide"
        d = {"value": "" if out["guide"] else "none", "source": "", "quote": ""}
    out["guide_direction"] = d
    out["dropped"] = dropped
    out["checked"] = {"call_only_guide": sum(1 for g in out["guide"] if g.get("in_release") is False),
                      # a kept call format counts like a dropped one does (#2146), so the two counts add up
                      "kept": sum(len(out[f]) for f in LIST_FIELDS) + (d.get("value") not in ("", "none", None))
                      + bool(fmt.get("prepared_separately")),
                      # what the model itself labelled out (a season's swing, an answered question) is no unsupported item
                      "dropped": sum(1 for x in dropped if x.get("why") != OVER and not str(x.get("why")).startswith(OWN_LABEL)),
                      # kept although the provider gives a cited turn another role than the model read
                      "role_differs": sum(1 for f in LIST_FIELDS if f != "roles_differ" for it in out[f] if role_differs(it)),
                      "release": any(k.startswith("R") for k in src), "rules": CHECK_VERSION}
    return out
