"""What v2's Backtest screen draws, web and phone alike (#2325): every text is made here, so the two cannot say different
things. The word of a run is worked out on each read, from its stored numbers and today's number of tries."""
from __future__ import annotations

from datetime import datetime, timezone

from scipy import stats

from . import engine, rules, run, selfcheck, store, verdict
from .costs import TABLE
from .panel import FIRST_RULE_YEAR, HALF_YEAR, LAST_YEAR

TITLE = "Backtest"
SUB = "Write a rule and see whether companies that met it did better than the whole list on the same days, after trading costs."
TONES = {verdict.HELD: "pos", verdict.WORSE: "neg"}
MONTHS = (LAST_YEAR - FIRST_RULE_YEAR + 1) * 12
HELP = [
    f"The list is every US common share on NYSE, NYSE American or Nasdaq on that day, {FIRST_RULE_YEAR} to {LAST_YEAR}, companies that "
    "left later included. No floor on price, size or volume; ADRs are out.",
    "Prices are Compustat's. Many companies dropped before 2004 are not in our Compustat file; they come from CRSP, which also says who "
    "stood on an exchange each day. For those our check only shows that they are matched, not that a second source agrees.",
    "A company that meets the rule at a close is bought at the next day's close with one equal stake and sold after the days you picked. "
    "If it still meets the rule then, it is kept for another round.",
    "It is measured against the whole list bought on the same days and held as long. A trade costs "
    f"{100 * TABLE[1][-1]:.1f} % of the stake in the largest companies, {100 * TABLE[1][0]:.1f} % in the smallest and "
    f"{100 * TABLE[0][0]:.1f} % in the smallest before {HALF_YEAR}, by its size on the day of the trade.",
    "Every rule that shows a result counts as a try, for good: the more rules are tried, the better the best one looks by luck, so the "
    "bar rises. Tries in your head or on another site are not counted.",
    f"Years after {LAST_YEAR} are not in the file. They stay closed for the tests that need years nobody has looked at.",
]
FOOT = (f"Compustat and CRSP through WRDS · {FIRST_RULE_YEAR} to {LAST_YEAR} · share type and blank-check code are today's, not that day's · "
        "not advice")


def _pct(x: float, digits: int = 2) -> str:
    text = f"{100 * x:+.{digits}f} %".replace("-", "−")
    return text[1:] if not text.strip("+−0. %") else text


def _day(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).strftime("%d %b %Y")


def _tries(n: int) -> str:
    return f"{n} {'try' if n == 1 else 'tries'}"


def _judged(row: dict, tries: int, current: tuple | None = None) -> dict:
    """The words of one run in the list and over its result."""
    m = row["result"]
    now = verdict.word(m, max(tries, 1))
    was = verdict.word(m, max(row["tries_then"], 1))["word"]
    try:
        rule = rules.parse(row["rule"]).as_dict()
    except rules.RuleError:                              # a rule of an older catalogue: its result stands, its pickers are gone
        rule = None
    out = {"key": row["rule_key"], "rule": rule, "sentence": m["sentence"], "word": now["word"], "why": now["why"],
           "was": f"was “{was}” at {_tries(row['tries_then'])}" if was != now["word"] else None,
           "tone": TONES.get(now["word"], "neutral"), "ran": _day(row["run_at"]), "at": row["run_at"], "gap": None, "t": None, "gap_n": None, "t_n": None,
           "current": (row["panel"], row["engine"]) == current}
    if m["testable"]:
        out |= {"gap": _pct(m["gap"]), "t": f"{m['t']:.1f}".replace("-", "−"), "gap_n": m["gap"], "t_n": m["t"]}
    return out


def answer() -> dict:
    """The screen as it opens: what a rule may be, whether one can be run, and every rule tried."""
    state, tries = run.state(), store.tries()
    check = state["check"] if state["checked"] else None                              # never the check of another price file
    current = (state["panel"]["panel"], engine.VERSION) if state["ready"] else None      # a run of these is not run again
    return {
        "ok": True, "title": TITLE, "sub": SUB, "help": HELP, "foot": FOOT, "ready": state["ready"], "why": state["why"],
        "kinds": [{"kind": kind, "name": rules.NAMES[kind], "words": rules.WORDS[kind], "fields": [{"name": f, "choices": list(c)} for f, c in fields.items()]}
                  for kind, fields in rules.CATALOGUE.items()],
        "holds": list(rules.HOLDS), "most": rules.MOST_CONDITIONS,
        "next": f"A new rule that shows a result will be try {tries + 1}; its bar will be at least t {verdict.bar(tries + 1, MONTHS):.1f}.",
        "check": None if check is None else
        f"Self-check: {check['rules']:,} blind rules, {100 * check['over']:.1f} % look special (at most {100 * selfcheck.MOST_OVER:.0f} %), "
        f"their mean gap is {_pct(check['mean'], 3)} a month: {'passed' if check['ok'] else 'FAILED'}"
        f"{' on the second draw' if check.get('draw') == 2 else ''}.",
        "tries": [_judged(row, tries, current) for row in store.newest()],
    }


def one(key: str) -> dict | None:
    """One rule's newest run: the word, its numbers as a table, and the two lines of the chart."""
    row, tries = store.one(key), store.tries()
    if row is None:
        return None
    m, head = row["result"], _judged(row, tries)
    left = [
        ["Purchases", f"{m['trades']:,}", f"{m['rounds']:,} more times kept for another round"],
        ["Under 50 million dollars", f"{100 * m['small'] / max(m['trades'], 1):.0f} %", "of the purchases, by the company's value"],
        ["Companies", f"{m['companies']:,}", ""],
        ["Months with 10 or more held", f"{m['months']} of {MONTHS}", ""],
        ["Left the exchange while held", f"{m['ended']:,}", f"{m['ended_unknown']:,} with an ending nobody recorded"],
        ["Not bought", f"{m['skipped']:,}", "no trade on the day after"],
        ["Left out", f"{m['left_out']:,}", "company-days of the list over a price step no split explains"],
    ]
    out = {"ok": True, **head, "numbers": [], "counts": left, "summary": None, "chart": None, "foot": f"Price file {row['panel']} · run {_day(row['run_at'])}"}
    if not m["testable"]:
        return out
    now = verdict.word(m, max(tries, 1))
    wide = float(stats.t.ppf(0.975, m["months"] / 4)) * m["se"]
    halves = (f"{FIRST_RULE_YEAR} to {HALF_YEAR - 1}", f"{HALF_YEAR} to {LAST_YEAR}")
    curve = row["curve"]
    first, last = curve["rule"][-1], curve["list"][-1]
    out["summary"] = (f"{_pct(m['gap'])} a month against the list after costs ({_pct(m['gap'] - wide)} to {_pct(m['gap'] + wide)}). "
                      f"t {head['t']}, the bar after {_tries(tries)} is {now['bar']:.1f}; the best of {tries} "
                      f"useless {'rule' if tries == 1 else 'rules'} reaches about {max(now['luck'], 0):.1f} by luck.")
    out["numbers"] = [
        ["Gap a month, after costs", _pct(m["gap"]), f"t {head['t']}"],
        ["Gap a month, before costs", _pct(m["gap_gross"]), f"t {m['t_gross']:.1f}".replace("-", "−")],
        ["Costs a month", _pct(m["costs"]).lstrip("+"), f"the gap is gone at {m['gap_gross'] / m['costs']:.1f} times these costs"
         if m["costs"] > 0 and m["gap_gross"] > 0 else ""],
        *([f"Gap a month, {name}", "—" if x is None else _pct(x), ""] for name, x in zip(halves, m["halves"])),
        ["Smallest gap this rule could show", _pct(now["smallest"]).lstrip("+"), "a month, seen 8 times in 10"],
        ["Purchases a year", f"{m['trades'] / (m['months'] / 12):,.0f}", ""],
        ["Largest fall, month ends", _pct(m["fall"], 0), f"the list {_pct(m['list_fall'], 0)}"],
    ]
    out["chart"] = {"months": curve["month"], "rule": curve["rule"], "list": curve["list"],
                    "names": [f"This rule after costs, {first:.1f} times", f"The whole list, {last:.1f} times"],
                    "method": "What 1 grows to, month ends; the same height is the same growth in per cent. Months with fewer than 10 companies "
                              "held are left out, for the rule and the list alike."}
    return out
