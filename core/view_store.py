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

#: The v2 screens that keep views, and the keys each screen's ``screen`` object may carry. A new screen is one line.
SCREENS: dict[str, frozenset[str]] = {
    "dashboard": frozenset({"layout"}),
    "module_fundamentals": frozenset({"tab", "sort", "filters", "query", "thresholds"}),
    "module_value_chain": frozenset({"filters", "query", "focal", "allEvidence"}),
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
#: ``FilterState`` (v2/web/src/screener/filters.ts): its top-level keys; values are checked for shape, not meaning.
_FILTER_KEYS = frozenset({"rules", "index", "mc", "gics", "theme", "earn", "earnFilter", "q"})
GRID_COLS = 12
GRID_Y_MAX = 200
GRID_H_MAX = 60
GRID_ITEMS_MAX = 20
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
    name = raw.strip() if isinstance(raw, str) else ""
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


def _thresholds(v, errors: list[str]) -> None:
    if v is None:
        return
    ok = isinstance(v, dict) and len(v) <= 30 and all(
        isinstance(k, str) and _KEY.match(k) and isinstance(x, (int, float)) and not isinstance(x, bool)
        and math.isfinite(x) for k, x in v.items())
    if not ok:
        errors.append("thresholds must be null or at most 30 slider ids with finite numbers")


def _filters(v, errors: list[str]) -> None:
    if not isinstance(v, dict) or not set(v) <= _FILTER_KEYS:
        errors.append(f"filters must be an object with keys from {sorted(_FILTER_KEYS)}")


def _sort(v, errors: list[str]) -> None:
    if v is None:
        return
    if (not isinstance(v, dict) or set(v) != {"key", "direction"} or v["direction"] not in ("asc", "desc")
            or not isinstance(v["key"], str) or len(v["key"]) > TEXT_MAX):
        errors.append('sort must be null or {key, direction: "asc"|"desc"}')


def validate(screen: str, view) -> dict:
    """The view as stored, or a ``ViewError`` naming every broken rule. ``screen`` must be in ``SCREENS``."""
    allowed = SCREENS[screen]
    if not isinstance(view, dict) or set(view) != {"v", "screen"} or view.get("v") != 1:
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
        "tab": lambda v: _text(v, "tab", errors, segment=screen == "module_watchlists"),
        "list": lambda v: _text(v, "list", errors, segment=True),
        "focal": lambda v: _text(v, "focal", errors, segment=True, allow_none=True),
        "query": lambda v: _text(v, "query", errors),
        "sort": lambda v: _sort(v, errors),
        "filters": lambda v: _filters(v, errors),
        "thresholds": lambda v: _thresholds(v, errors),
        "allEvidence": lambda v: None if isinstance(v, bool) else errors.append("allEvidence must be true or false"),
    }
    for key in sorted(set(body) & allowed):
        checks[key](body[key])
    text = json.dumps(view, separators=(",", ":"), ensure_ascii=False, allow_nan=False) if not errors else ""
    if text and len(text.encode()) > VIEW_BYTES_MAX:
        errors.append(f"view is over {VIEW_BYTES_MAX} bytes")
    if errors:
        raise ViewError(errors)
    return view


def views(screen: str) -> dict[str, dict]:
    """The live views of ``screen`` by name (newest save wins, a delete drops it), names sorted A-Z."""
    from revenuechaser.core import settings_store
    from revenuechaser.rcdata import ops
    folded = settings_store.fold(ops.setting_changes(board(screen)))
    out = {}
    for name in sorted(folded, key=str.casefold):
        try:
            out[name] = json.loads(folded[name])
        except (TypeError, ValueError):       # a row the page cannot apply is left out, never an error for the rest
            continue
    return out


def save(screen: str, name, view, *, by: str) -> int:
    """Store ``view`` under ``name`` (a new row; an existing name is replaced, its old row kept in the history)."""
    from revenuechaser.rcdata import ops
    name = clean_name(name)
    view = validate(screen, view)
    live = views(screen)
    if name not in live and len(live) >= VIEWS_MAX:
        raise ViewError([f"at most {VIEWS_MAX} saved views per screen; delete one first"])
    return ops.setting_change(board(screen), {name: json.dumps(view, separators=(",", ":"), ensure_ascii=False)},
                              by=by)


def delete(screen: str, name, *, by: str) -> int | None:
    """Append a NULL row for ``name``; ``None`` when no live view has that name (nothing written)."""
    from revenuechaser.rcdata import ops
    name = name.strip() if isinstance(name, str) else ""
    if name not in views(screen):
        return None
    return ops.setting_change(board(screen), {name: None}, by=by)
