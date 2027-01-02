"""Which companies stand on several screener boards at the same time, and why each board has them (#3544).

Each board's own last run is read (``core/v2_envelope``) and only its picks count: a board that ranks or keeps every company it
scanned says nothing by holding one. Nothing is scored here, and the page says that the count is not tested. The boards are
not independent witnesses: two read a company's figures, two its price, and Lifecycle reads both.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from revenuechaser.app import company, live_list, runners
from revenuechaser.core import v2_envelope
from revenuechaser.module_asymmetric_growth import v2_split as ag_split

LEAST = 2           # boards: one alone is that board's own page
CELL = 20           # letters a cell has room for
OLD_DAYS = 7        # a board this many days behind the newest one is marked
FIGURES, PRICE, BOTH = "company figures", "price", "figures and price"


def _fundamentals(data: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in data.get("rows") or []:
        gates = r.get("gates") or {}
        out[r["ticker"]] = [name for key, name in (("rule_of_40", "Rule of 40"), ("quality", "Quality"))
                            if (gates.get(key) or {}).get("passed")] or ["Listed"]
    for r in data.get("turnaround") or []:
        out.setdefault(r["ticker"], []).append("Turnaround")
    return out


def _asymmetric_growth(data: dict) -> dict[str, list[str]]:
    company._expect(data.get("schema"), ag_split.VIEW_SCHEMA)
    keys = data["keys"]
    pairs = list(zip(*(data["columns"][keys.index(k)] for k in ("ticker", "tier")))) if keys else []
    pairs += [(card.get("ticker"), card.get("tier")) for card in data["odd"].values()]
    return {t: [{2: "Strong", 3: "Balanced"}[tier]] for t, tier in pairs if t and tier in (2, 3)}


def _swing(data: dict) -> dict[str, list[str]]:
    names = {"minervini": "Minervini", "weinstein": "Weinstein", "qullamaggie": "Qullamaggie"}
    out = {r["ticker"]: [names.get(m, m) for m in r.get("methods") or []] or ["Setup"] for r in data.get("rows") or []}
    for r in data.get("reclaims") or []:
        out.setdefault(r["ticker"], []).append("Back over 50-day")
    return out


def _lifecycle(data: dict) -> dict[str, list[str]]:
    return {r["ticker"]: [r["column"].capitalize()] for r in data.get("rows") or [] if r.get("column") in ("aligned", "turning")}


def _chart_setups(data: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for key, name in (("episodic_pivot", "Episodic Pivot"), ("squeeze", "Squeeze"), ("ema200_touch", "EMA 200 touch")):
        for r in data.get(key) or []:
            out.setdefault(r["ticker"], []).append(name)
    return out


#: ``(key, name, what it reads, its file in ``runners``, its picks)``, in the order of the columns.
BOARDS = (
    ("fundamentals", "Fundamentals", FIGURES, "FUNDAMENTALS_LATEST", _fundamentals),
    ("growth", "Asymmetric Growth", FIGURES, "ASYMMETRIC_GROWTH_LATEST", _asymmetric_growth),
    ("lifecycle", "Lifecycle", BOTH, "LIFECYCLE_LATEST", _lifecycle),
    ("swing", "Swing Potential", PRICE, "SWING_LATEST", _swing),
    ("setups", "Chart Setups", PRICE, "CHART_SETUPS_LATEST", _chart_setups),
)
HELP = [
    "Each row is a company that at least two screener boards list in their last run, with each board's own reason for it.",
    "What counts as listed: Fundamentals, a pass of the Rule of 40 or Quality, or Turnaround. Asymmetric Growth, the Balanced and "
    "Strong tiers. Lifecycle, Aligned and Turning, not Desert. Swing Potential, a setup or a close back over the 50-day average. "
    "Chart Setups, any of its three lists.",
    "The boards do not count as separate opinions. Fundamentals and Asymmetric Growth read the same company figures, Swing Potential "
    "and Chart Setups the same prices, and Lifecycle both. \"Figures and price\" keeps the companies that one board of each kind lists.",
    "Not here: SEC 13F, LEAPS, Sector Rotation and the Earnings Radar pick no companies of their own; they show every one they hold.",
]


def _reason(why: list[str] | None) -> tuple[str | None, str]:
    """The board's reasons in full, and as the cell has room for them."""
    if not why:
        return None, live_list.MISSING
    full = ", ".join(why)
    return full, full if len(full) <= CELL else f"{why[0]} +{len(why) - 1}"


def _read(board: tuple) -> tuple[dict, dict[str, list[str]], bool]:
    """The board's line of the strip, its picks, and whether it could be read for good (a failed read is asked again)."""
    key, name, reads, file, picks = board
    try:
        envelope = company._envelope(getattr(runners, file))
        found, day = picks(envelope["data"] or {}), str(envelope.get("data_asof") or "")[:10]
    except company.NoFile:
        return {"label": name, "value": live_list.MISSING, "note": "has not run yet", "warn": True, "day": None}, {}, True
    except Exception as exc:  # noqa: BLE001 - one board that cannot be read is said, and the others stand
        return ({"label": name, "value": live_list.MISSING, "note": company._why(exc), "warn": True, "day": None}, {},
                isinstance(exc, company.OldFile))
    return {"label": name, "value": f"{len(found):,}", "note": None, "warn": False, "day": day or None}, found, True


def answer() -> tuple[dict, bool]:
    """The page, and whether it may be kept."""
    read = [(board, *_read(board)) for board in BOARDS]
    days = [date.fromisoformat(line["day"]) for _, line, _, _ in read if line["day"]]
    strip, picked = [], {}
    for board, line, found, _ in read:
        if line["day"]:
            day = date.fromisoformat(line["day"])
            old = (max(days) - day).days > OLD_DAYS
            line |= {"note": f"{live_list.day_words(day)}, {'older than the others' if old else board[2]}", "warn": old}
        strip.append({k: line[k] for k in ("label", "value", "note", "warn")})
        for ticker, why in found.items():
            picked.setdefault(ticker, {})[board[0]] = why
    picked = {t: on for t, on in picked.items() if len(on) >= LEAST}
    kind, answered = {board[0]: board[2] for board in BOARDS}, len(days)
    about, rows = live_list.who(picked), []
    for ticker, on in picked.items():
        reads = {kind[key] for key in on}
        cells = {"n": len(on), "both": int({FIGURES, PRICE} <= reads)}
        words = {"n": f"{len(on)} of {answered}"}
        for key, *_ in BOARDS:
            why = on.get(key)
            cells[key], words[key] = _reason(why)
            if why and words[key] != cells[key]:
                cells[f"title.{key}"] = cells[key]
        rows.append(live_list.row(ticker, about[ticker], cells, words))
    rows.sort(key=lambda r: (-r["cells"]["n"], -r["cells"]["both"], -(r["cells"]["cap"] or 0), r["t"]))
    return {
        "ok": True, "title": "On several boards", "asof": max(days).isoformat() if days else None,
        "scope": "companies that at least two screener boards list now",
        "caution": "Not tested: whether companies on several boards do better has not been measured.",
        "message": None if rows else "No company stands on two boards now." if days else "No screener board has a run to read yet.",
        "strip": strip,
        "columns": [
            live_list.column("t", "Company", detailKey="name"),
            live_list.column("n", "Boards", kind="number", firm=True),
            *(live_list.column(key, name, sortable=False) for key, name, *_ in BOARDS),
            *live_list.TAIL,
        ],
        "scale": None,
        "sort": {"key": "n", "direction": "desc"},
        "picks": [
            {"key": "tab", "label": "Boards", "options": [
                live_list.choice("all", "2 or more boards"),
                *(live_list.choice(str(n), f"{n} or more", {"key": "n", "min": n}) for n in (3, 4))]},
            {"key": "page", "label": "Kind", "options": [
                live_list.choice("all", "Any two"), live_list.choice("both", "Figures and price", {"key": "both", "min": 1})]},
        ],
        "rows": rows, "help": HELP, "source": "The last run of each board",
    }, all(good for *_, good in read)


def files() -> tuple:
    """What the answer is made from, by time and size."""
    stamps = []
    for *_, file, _ in BOARDS:
        try:
            st = v2_envelope.envelope_path(Path(getattr(runners, file))).stat()
            stamps.append((st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            stamps.append(None)
    return (*stamps, *live_list.files("spine", "prices", "fundamentals"))
