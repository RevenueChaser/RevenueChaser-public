"""Saved views of the v2 screens (RC-public #2187; avo 13 Dec 2026 "4B": kept on the server, "8A": deletable).

A view is a name and a small JSON object that one v2 screen knows how to apply (its sort, tab, filters, layout...).
It is stored in the ops store's append-only ``board_setting_change`` table under the board ``v2_views:<screen>``:
the key is the view's name, ``value_text`` its JSON, and a delete appends a NULL row, so every save and delete stays
in the history. No board reads these rows: ``settings_store.SAVEABLE`` does not name them, so no scan or job sees one.

``validate`` is the trust boundary: the page's own checks are a courtesy. A view is data only; it is never executed,
formatted into SQL or used as a path, and the page applies it field by field with a fallback for any bad value.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata

#: The v2 screens that keep views, and the keys each screen's ``screen`` object may carry. A new screen is one line.
SCREENS: dict[str, frozenset[str]] = {
    "dashboard": frozenset({"layout", "hidden"}),
    "module_fundamentals": frozenset({"tab", "sort", "filters", "query", "thresholds", "hidden"}),
    "module_swing_potential": frozenset({"tab", "sort", "filters", "query", "thresholds", "hidden"}),
    "module_asymmetric_growth": frozenset({"tab", "sort", "filters", "query", "thresholds", "hidden"}),
    "module_lifecycle": frozenset({"tab", "sort", "filters", "query", "thresholds", "hidden"}),
    "module_chart_setups": frozenset({"tab", "sort", "filters", "query", "thresholds", "hidden"}),
    "module_value_chain": frozenset({"filters", "query", "focal", "allEvidence"}),
    "module_relatedness": frozenset({"filters", "query", "focal", "allPeers", "sort"}),
    "module_comovement": frozenset({"filters", "setting", "level", "only", "sort"}),
    "module_sec_13f": frozenset({"filters", "query", "sort", "showEmpty", "tab", "mode", "filer", "window", "type",
                                 "etf", "etfQuarter", "congressQuery", "insiderQuery", "insiderTrades"}),
    "module_oipd": frozenset({"filters", "query", "focal", "tab", "measure"}),
    "module_financials": frozenset({"filters", "query", "focal"}),
    "module_news": frozenset({"page", "tab"}),
    "module_sector_rotation": frozenset({"page", "group", "theme", "weeks", "tab", "sort", "universe", "period", "scale", "look",
                                         "start", "end"}),
    "module_spx_gamma": frozenset({"folds"}),
    "module_credit_report": frozenset({"folds"}),
    "module_earnings_radar": frozenset({"tab", "page", "sort", "filters", "hidden", "window"}),
    "module_leaps": frozenset({"tab", "product", "side", "leveraged", "list", "floor", "query", "sort"}),
    "module_on_boards": frozenset({"tab", "page", "list", "query", "sort"}),
    "module_volatility": frozenset({"tab", "page", "list", "query", "sort"}),
    "module_watchlists": frozenset({"list", "tab"}),
}
PREFIX = "v2_views:"
NAME_MAX = 40
VIEW_BYTES_MAX = 8 * 1024
VIEWS_MAX = 30
DEFAULT_NAME = "default"
#: A value that the page puts into a door path (the door's own segment rule, ``v2/door/proxy.py`` ``_SEGMENT``).
_SEGMENT = re.compile(r"[A-Za-z0-9_:+-]+(?:\.[A-Za-z0-9_:+-]+)*\Z")
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
_KEY = re.compile(r"[A-Za-z0-9_]{1,40}\Z")
#: A sorted column may name a day (SEC 13F's ``sh_2026-09-30``).
_SORT_KEY = re.compile(r"[A-Za-z0-9_-]{1,40}\Z")
#: ``FilterState`` (v2/web/src/screener/filters.ts): its keys; each value is checked for its shape, not its meaning.
_FILTER_KEYS = frozenset({"rules", "index", "mc", "gics", "theme", "earn", "earnFilter", "q"})
_EARN_KEYS = frozenset({"any", "0", "1", "2", "3", "4", "unknown"})
NUM_MAX = 1e15
GRID_COLS = 12
GRID_Y_MAX = 200
GRID_H_MAX = 60
GRID_ITEMS_MAX = 20
HIDDEN_MAX = 40
TEXT_MAX = 60


class ViewError(ValueError):
    """A view that broke one or more rules (``.messages`` names each)."""

    def __init__(self, messages: list[str]):
        super().__init__("; ".join(messages))
        self.messages = list(messages)


def board(screen: str) -> str:
    return PREFIX + screen


def clean_name(raw) -> str:
    """The name as stored, or a ``ViewError``: 1-40 characters after trim, letters (any script), digits, space and
    ``._-``, starting with a letter or digit, and never "Default" (the screen's own view, not a saved one)."""
    name = unicodedata.normalize("NFC", raw).strip() if isinstance(raw, str) else ""
    errors = []
    if not 1 <= len(name) <= NAME_MAX:
        errors.append(f"name must be 1-{NAME_MAX} characters")
    elif not name[0].isalnum() or not all(c.isalnum() or c in " ._-" for c in name):
        errors.append("name may hold letters, digits, space and . _ - only, and starts with a letter or digit")
    elif name.casefold() == DEFAULT_NAME:
        errors.append('"Default" is the screen\'s own view; pick another name')
    if errors:
        raise ViewError(errors)
    return name


def _text(v, what: str, errors: list[str], *, segment: bool = False, allow_none: bool = False) -> None:
    if v is None and allow_none:
        return
    if not isinstance(v, str) or len(v) > TEXT_MAX or (segment and not _SEGMENT.match(v)):
        errors.append(f"{what} must be {'an id' if segment else 'text'} of at most {TEXT_MAX} characters"
                      + (" or null" if allow_none else ""))


def _num(v, *, allow_none: bool = False) -> bool:
    """A finite JSON number within +-1e15 (a bool is not a number), or None when allowed."""
    if v is None:
        return allow_none
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(v) and abs(v) <= NUM_MAX
    except OverflowError:                       # an int too large for a float
        return False


def _int_in(v, lo: int, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _layout(items, errors: list[str]) -> None:
    if not isinstance(items, list) or not 1 <= len(items) <= GRID_ITEMS_MAX:
        errors.append(f"layout must be a list of 1-{GRID_ITEMS_MAX} panels")
        return
    for n, it in enumerate(items):
        if not isinstance(it, dict) or set(it) != {"i", "x", "y", "w", "h"}:
            errors.append(f"layout[{n}] must be exactly {{i, x, y, w, h}}")
            continue
        if not isinstance(it["i"], str) or not _ID.match(it["i"]):
            errors.append(f"layout[{n}].i must be a panel id")
        if not (_int_in(it["x"], 0, GRID_COLS - 1) and _int_in(it["w"], 1, GRID_COLS)
                and it["x"] + it["w"] <= GRID_COLS):
            errors.append(f"layout[{n}]: x in 0-{GRID_COLS - 1}, w in 1-{GRID_COLS}, x + w at most {GRID_COLS}")
        if not (_int_in(it["y"], 0, GRID_Y_MAX) and _int_in(it["h"], 1, GRID_H_MAX)):
            errors.append(f"layout[{n}]: y in 0-{GRID_Y_MAX}, h in 1-{GRID_H_MAX}")
    ids = [it.get("i") for it in items if isinstance(it, dict)]
    if len(ids) != len(set(map(str, ids))):
        errors.append("layout names a panel twice")


def _thresholds(v, errors: list[str]) -> None:
    if v is None:
        return
    ok = isinstance(v, dict) and len(v) <= 30 and all(
        isinstance(k, str) and _KEY.match(k) and _num(x) for k, x in v.items())
    if not ok:
        errors.append("thresholds must be null or at most 30 slider ids with finite numbers")


def _choice(v) -> bool:
    return v is None or (isinstance(v, dict) and set(v) == {"key", "label", "level"}
                         and all(isinstance(v[k], str) and len(v[k]) <= TEXT_MAX for k in ("key", "label"))
                         and _int_in(v["level"], 0, 9))


def _filters(v, errors: list[str]) -> None:
    if not isinstance(v, dict) or not set(v) <= _FILTER_KEYS:
        errors.append(f"filters must be an object with keys from {sorted(_FILTER_KEYS)}")
        return
    bad = []
    rules = v.get("rules", {})
    if not (isinstance(rules, dict) and len(rules) <= 20
            and all(isinstance(k, str) and _KEY.match(k) and isinstance(x, bool) for k, x in rules.items())):
        bad.append("rules")
    for key in ("index", "q"):
        if key in v and not (isinstance(v[key], str) and len(v[key]) <= TEXT_MAX):
            bad.append(key)
    mc = v.get("mc", {"b": [], "min": None, "max": None})
    if not (isinstance(mc, dict) and set(mc) == {"b", "min", "max"} and isinstance(mc["b"], list) and len(mc["b"]) <= 5
            and all(isinstance(b, str) and _KEY.match(b) for b in mc["b"])
            and _num(mc["min"], allow_none=True) and _num(mc["max"], allow_none=True)):
        bad.append("mc")
    for key in ("gics", "theme"):
        if not _choice(v.get(key)):
            bad.append(key)
    if "earn" in v and not (isinstance(v["earn"], str) and v["earn"] in _EARN_KEYS):
        bad.append("earn")
    if "earnFilter" in v and not isinstance(v["earnFilter"], bool):
        bad.append("earnFilter")
    if bad:
        errors.append(f"filters: bad {', '.join(bad)}")


def _sort(v, errors: list[str]) -> None:
    if v is None:
        return
    if (not isinstance(v, dict) or set(v) != {"key", "direction"} or v["direction"] not in ("asc", "desc")
            or not isinstance(v["key"], str) or not _SORT_KEY.match(v["key"])):
        errors.append('sort must be null or {key, direction: "asc"|"desc"}')


def _hidden(v, pattern: re.Pattern, errors: list[str], name: str = "hidden") -> None:
    """The panels or columns the ADD menu took off the screen (#2198), or the folds that stand open: ids, each once."""
    if (not isinstance(v, list) or len(v) > HIDDEN_MAX or not all(isinstance(k, str) and pattern.match(k) for k in v)
            or len(set(v)) != len(v)):
        errors.append(f"{name} must be a list of at most {HIDDEN_MAX} ids, each once")


def _setting(v, errors: list[str]) -> None:
    """Co-movement's four controls. The page puts them in a door path; the dashboard's route knows which exist."""
    if v is None:
        return
    if (not isinstance(v, dict) or set(v) != {"view", "benchmark", "horizon", "window"}
            or not all(isinstance(v[k], str) and _ID.match(v[k]) for k in ("view", "benchmark"))
            or not all(_int_in(v[k], 1, 9999) for k in ("horizon", "window"))):
        errors.append("setting must be null or {view, benchmark, horizon, window}")


def _dump(view) -> str:
    return json.dumps(view, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def validate(screen: str, view) -> dict:
    """The view as stored, or a ``ViewError`` naming every broken rule. ``screen`` must be in ``SCREENS``."""
    allowed = SCREENS[screen]
    if not isinstance(view, dict) or set(view) != {"v", "screen"} or type(view["v"]) is not int or view["v"] != 1:
        raise ViewError(['view must be exactly {"v": 1, "screen": {...}}'])
    body = view["screen"]
    if not isinstance(body, dict):
        raise ViewError(["view.screen must be an object"])
    errors: list[str] = []
    extra = set(body) - allowed
    if extra:
        errors.append(f"{screen} views do not keep {sorted(extra)}")
    checks = {
        "layout": lambda v: _layout(v, errors),
        "tab": lambda v: _text(v, "tab", errors,
                               segment=screen in ("module_watchlists", "module_sec_13f", "module_leaps",
                                                  "module_oipd", "module_news", "module_sector_rotation", "module_on_boards",
                                                  "module_volatility")),
        "page": lambda v: _text(v, "page", errors, segment=True),
        "measure": lambda v: _text(v, "measure", errors, segment=True),
        "list": lambda v: _text(v, "list", errors, segment=True),
        "product": lambda v: _text(v, "product", errors, segment=True),
        "side": lambda v: _text(v, "side", errors, segment=True),
        "floor": lambda v: None if _int_in(v, 0, 10**9) else errors.append("floor must be a whole number of dollars"),
        "leveraged": lambda v: None if isinstance(v, bool) else errors.append("leveraged must be true or false"),
        "focal": lambda v: _text(v, "focal", errors, segment=True, allow_none=True),
        "query": lambda v: _text(v, "query", errors),
        "congressQuery": lambda v: _text(v, "congressQuery", errors),
        "insiderQuery": lambda v: _text(v, "insiderQuery", errors),
        "insiderTrades": lambda v: _text(v, "insiderTrades", errors, segment=True),
        "mode": lambda v: _text(v, "mode", errors, segment=True),
        "window": lambda v: _text(v, "window", errors, segment=True),
        "filer": lambda v: _text(v, "filer", errors, segment=True, allow_none=True),
        "type": lambda v: _text(v, "type", errors, segment=True, allow_none=True),
        "etf": lambda v: _text(v, "etf", errors, segment=True, allow_none=True),
        "etfQuarter": lambda v: _text(v, "etfQuarter", errors, segment=True, allow_none=True),
        "group": lambda v: _text(v, "group", errors, segment=True),
        "theme": lambda v: _text(v, "theme", errors),          # a theme's own name, spaces and all
        "weeks": lambda v: None if _int_in(v, 1, 99) else errors.append("weeks must be 1-99"),
        "universe": lambda v: _text(v, "universe", errors, segment=True),
        "period": lambda v: _text(v, "period", errors, segment=True),
        "scale": lambda v: _text(v, "scale", errors, segment=True),
        "look": lambda v: _text(v, "look", errors, segment=True),
        "start": lambda v: _text(v, "start", errors, segment=True),
        "end": lambda v: _text(v, "end", errors, segment=True),
        "sort": lambda v: _sort(v, errors),
        "hidden": lambda v: _hidden(v, _ID if screen == "dashboard" else _KEY, errors),
        "folds": lambda v: _hidden(v, _KEY, errors, "folds"),
        "filters": lambda v: _filters(v, errors),
        "thresholds": lambda v: _thresholds(v, errors),
        "allEvidence": lambda v: None if isinstance(v, bool) else errors.append("allEvidence must be true or false"),
        "allPeers": lambda v: None if isinstance(v, bool) else errors.append("allPeers must be true or false"),
        "showEmpty": lambda v: None if isinstance(v, bool) else errors.append("showEmpty must be true or false"),
        "only": lambda v: None if isinstance(v, bool) else errors.append("only must be true or false"),
        "level": lambda v: None if _int_in(v, 0, 9) else errors.append("level must be 0-9"),
        "setting": lambda v: _setting(v, errors),
    }
    for key in sorted(set(body) & allowed):
        checks[key](body[key])
    if not errors:
        try:
            if len(_dump(view).encode()) > VIEW_BYTES_MAX:
                errors.append(f"view is over {VIEW_BYTES_MAX} bytes")
        except (ValueError, OverflowError, UnicodeEncodeError):   # NaN or inf somewhere, a lone surrogate
            errors.append("view holds a value that is not plain JSON")
    if errors:
        raise ViewError(errors)
    return view


def views(screen: str) -> dict[str, dict]:
    """The live views of ``screen`` by name (newest save wins, a delete drops it). The page orders them."""
    from revenuechaser.core import settings_store
    from revenuechaser.rcdata import ops
    folded = settings_store.fold(ops.setting_changes(board(screen)))
    out = {}
    for name in folded:
        try:
            out[name] = json.loads(folded[name])
        except (TypeError, ValueError):       # a row the page cannot apply is left out, never an error for the rest
            continue
    return out


def save(screen: str, name, view, *, by: str) -> int:
    """Store ``view`` under ``name`` (a new row; an existing name is replaced, its old row kept in the history)."""
    from revenuechaser.rcdata import ops
    errors: list[str] = []
    for check in (lambda: clean_name(name), lambda: validate(screen, view)):   # every broken rule, not the first
        try:
            check()
        except ViewError as exc:
            errors += exc.messages
    if errors:
        raise ViewError(errors)
    name = clean_name(name)
    live = views(screen)
    # shortcut: the cap is checked before the insert, outside its transaction; two saves at once could pass 30 by one.
    # One user saves by hand, so it is best-effort; move it into ops.setting_change if views ever get a second writer.
    if name not in live and len(live) >= VIEWS_MAX:
        raise ViewError([f"at most {VIEWS_MAX} saved views per screen; delete one first"])
    return ops.setting_change(board(screen), {name: _dump(view)}, by=by)


def delete(screen: str, name, *, by: str) -> int | None:
    """Append a NULL row for ``name``; ``None`` when no live view has that name (nothing written)."""
    from revenuechaser.rcdata import ops
    name = unicodedata.normalize("NFC", name).strip() if isinstance(name, str) else ""
    if name not in views(screen):
        return None
    return ops.setting_change(board(screen), {name: None}, by=by)
