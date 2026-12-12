"""Per-board settings (issue #40): one registry of every board knob, its kind, its config default and its bounds.

A value is read from the board's config module at call time. A board in ``settings_store.SAVEABLE`` (Fundamentals,
live-funnel plan PR 3) keeps its saved overrides in the ops store: ``save``, ``reset`` and ``history`` write and read
them; every other board runs on its config defaults (#860). ``validate`` checks a change set against the bounds and
the cross-rules.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from revenuechaser.core import settings_store



class SettingsError(ValueError):
    """A change set that broke one or more rules (``.messages`` names each)."""

    def __init__(self, messages: list[str]):
        super().__init__("; ".join(messages))
        self.messages = list(messages)


@dataclass(frozen=True)
class Setting:
    key: str
    kind: str                                   # "int" | "float" | "text" (``value_text``, #360)
    default: Callable[[], float | str]          # read from config at call time
    lo: float | None = None
    hi: float | None = None
    choices: Callable[[], tuple] | None = None  # closed set (overrides lo/hi)
    label: str = ""


def _comov_cfg():
    from revenuechaser.module_comovement import config
    return config


def stored_sessions() -> int:
    """Trading sessions of SPY that Co-movement reads (read-only): D01 over its 2y span since the #379 D01 switch
    (``module_comovement.ohlc.sessions_held``); 504 when the store has none (a fresh checkout) or cannot be read."""
    try:
        from revenuechaser.module_comovement import ohlc
        n = ohlc.sessions_held("SPY")
    except Exception:  # noqa: BLE001 - table absent on a fresh store
        n = 0
    return n if n > 0 else 504


def _comov_rules(v: dict) -> list[str]:
    """Cross-rules for Co-movement, over the values as they would be saved."""
    cfg = _comov_cfg()
    out: list[str] = []
    window = int(v["WINDOW"])
    # Below SHORT_WINDOW the run scales MIN_OBS / MIN_PERIODS itself and skips
    # the lagged test, so the stored values only need to be sane on their own.
    cap = max(window, cfg.SHORT_WINDOW)
    if not v["MIN_OBS"] <= cap:
        out.append(f"MIN_OBS must be between {cfg.MIN_OBS_LO} and WINDOW ({cap}); "
                   f"got {int(v['MIN_OBS'])}")
    if not v["MIN_PERIODS"] <= v["MIN_OBS"]:
        out.append(f"MIN_PERIODS must be between {cfg.MIN_PERIODS_LO} and MIN_OBS "
                   f"({int(v['MIN_OBS'])}); got {int(v['MIN_PERIODS'])}")
    if window >= cfg.SHORT_WINDOW:
        avail = stored_sessions()
        if window + v["OOS_HOLDOUT"] > avail:
            out.append(f"WINDOW + OOS_HOLDOUT must not exceed the {avail} stored "
                       f"sessions; got {window} + {int(v['OOS_HOLDOUT'])}")
    return out


def _comov_specs() -> dict[str, Setting]:
    cfg = _comov_cfg()
    return {
        "WINDOW": Setting("WINDOW", "int", lambda: _comov_cfg().WINDOW,
                          choices=lambda: tuple(_comov_cfg().WINDOW_OPTIONS),
                          label="Default window (sessions)"),
        "MIN_OBS": Setting("MIN_OBS", "int", lambda: _comov_cfg().MIN_OBS,
                           lo=cfg.MIN_OBS_LO, label="Minimum observations"),
        "OOS_HOLDOUT": Setting("OOS_HOLDOUT", "int", lambda: _comov_cfg().OOS_HOLDOUT,
                               lo=cfg.OOS_HOLDOUT_LO, hi=cfg.OOS_HOLDOUT_HI,
                               label="Out-of-sample holdout (sessions)"),
        "WINSOR_K": Setting("WINSOR_K", "float", lambda: _comov_cfg().WINSOR_K,
                            lo=cfg.WINSOR_K_LO, hi=cfg.WINSOR_K_HI,
                            label="Winsorize at (sigma)"),
        "MIN_PERIODS": Setting("MIN_PERIODS", "int", lambda: _comov_cfg().MIN_PERIODS,
                               lo=cfg.MIN_PERIODS_LO, label="Pairwise minimum overlap"),
        "BENCH_STALE_SESSIONS": Setting(
            "BENCH_STALE_SESSIONS", "int", lambda: _comov_cfg().BENCH_STALE_SESSIONS,
            lo=cfg.BENCH_STALE_LO, hi=cfg.BENCH_STALE_HI, label="Benchmark lag (sessions)"),
        "OPERATING_ONLY": _operating_only(lambda: _comov_cfg().OPERATING_ONLY),
    }


TYPE_FILTER_CHOICES = (0, 1)


def _operating_only(default: Callable[[], int]) -> Setting:
    """A board's type filter (PR 2): 1 screens operating companies only, 0 every type of Tiers A and B."""
    return Setting("OPERATING_ONLY", "int", default, choices=lambda: TYPE_FILTER_CHOICES,
                   label="Security types: 1 = operating companies only, 0 = every type (funds, SPACs, ...)")


# board -> (spec factory, cross-rule). The factory runs at call time so bounds
# come from the board's config, never from a copy made at import.
def _swing_cfg():
    from revenuechaser.module_swing_potential import config
    return config


def _swing_specs() -> dict[str, Setting]:
    """Swing's editable thresholds (#384 SW-S4): the numeric screen/score knobs of its config.

    Structural windows (``ATR_PERIOD``, ``CONSISTENCY_LOOKBACK``, the OHLC TTL) stay in config: they change
    what the board measures, not which names pass. ``ABOVE_52W_LOW``/``WITHIN_52W_HIGH`` are the Minervini
    template's own numbers and stay config-only too.
    """
    cfg = _swing_cfg()

    def default(name: str):
        return lambda: getattr(_swing_cfg(), name)

    return {
        "MIN_PRICE": Setting("MIN_PRICE", "float", default("MIN_PRICE"),
                             lo=cfg.MIN_PRICE_LO, hi=cfg.MIN_PRICE_HI,
                             label="Minimum price ($)"),
        "MIN_DOLLAR_VOLUME": Setting("MIN_DOLLAR_VOLUME", "float", default("MIN_DOLLAR_VOLUME"),
                                     lo=cfg.MIN_DOLLAR_VOLUME_LO, hi=cfg.MIN_DOLLAR_VOLUME_HI,
                                     label="Minimum daily dollar volume ($)"),
        "RS_MIN": Setting("RS_MIN", "float", default("RS_MIN"),
                          lo=cfg.RS_MIN_LO, hi=cfg.RS_MIN_HI,
                          label="Relative strength rating, ranks only: percentile among the scanned names (0-100)"),
        "VOL_CONFIRM": Setting("VOL_CONFIRM", "float", default("VOL_CONFIRM"),
                               lo=cfg.VOL_CONFIRM_LO, hi=cfg.VOL_CONFIRM_HI,
                               label="Breakout volume vs 20-day average (x)"),
        "BREAKOUT_HIGH_PCT": Setting("BREAKOUT_HIGH_PCT", "float", default("BREAKOUT_HIGH_PCT"),
                                     lo=cfg.BREAKOUT_HIGH_PCT_LO, hi=cfg.BREAKOUT_HIGH_PCT_HI,
                                     label="Overhead breakout (share of the 52-week high)"),
        "MOVE_MIN": Setting("MOVE_MIN", "float", default("MOVE_MIN"),
                            lo=cfg.MOVE_MIN_LO, hi=cfg.MOVE_MIN_HI,
                            label="Preceding move over 1-3 months (share)"),
        "ADR_MIN": Setting("ADR_MIN", "float", default("ADR_MIN"),
                           lo=cfg.ADR_MIN_LO, hi=cfg.ADR_MIN_HI,
                           label="Average daily range (share)"),
        "W_PROX": Setting("W_PROX", "float", default("W_PROX"),
                          lo=cfg.W_PROX_LO, hi=cfg.W_PROX_HI,
                          label="Rank weight: 52-week proximity"),
        "W_CONS": Setting("W_CONS", "float", default("W_CONS"),
                          lo=cfg.W_CONS_LO, hi=cfg.W_CONS_HI,
                          label="Rank weight: trend consistency"),
        "STOP_ATR": Setting("STOP_ATR", "float", default("STOP_ATR"),
                            lo=cfg.STOP_ATR_LO, hi=cfg.STOP_ATR_HI,
                            label="Stop distance (x average true range)"),
        "TARGET_R": Setting("TARGET_R", "float", default("TARGET_R"),
                            lo=cfg.TARGET_R_LO, hi=cfg.TARGET_R_HI,
                            label="Target (x the risk)"),
        "OPERATING_ONLY": _operating_only(default("OPERATING_ONLY")),
    }


def _swing_rules(v: dict) -> list[str]:
    """Cross-rules for Swing, over the values as they would be saved.

    ``ranking.composite`` divides by the weights it was given, so any weights still give a number; the one
    thing that must stay true is that momentum (``W_12_1``, 0.50) remains the board's largest tilt, i.e. the
    two editable weights together never outweigh it. The target may sit under the stop distance: a sub-1R
    target is a choice, not an error.
    """
    total = float(v["W_PROX"]) + float(v["W_CONS"])
    if total > 1.0 + 1e-9:
        return [f"W_PROX + W_CONS must not exceed 1 (momentum is the largest tilt); got {total:g}"]
    return []


def _fund_cfg():
    from revenuechaser.module_fundamentals import config
    return config


def _fund_specs() -> dict[str, Setting]:
    """Fundamentals' editable inputs: the 7-A prefilter's two floors and the type filter (PR 2), the seven rule
    thresholds (live-funnel PR 3) and the sector cut (PR 4)."""
    cfg = _fund_cfg()

    def default(name: str):
        return lambda: getattr(_fund_cfg(), name)

    return {
        "MIN_PRICE": Setting("MIN_PRICE", "float", default("MIN_PRICE"),
                             lo=cfg.MIN_PRICE_LO, hi=cfg.MIN_PRICE_HI, label="Minimum price ($)"),
        "MIN_DOLLAR_VOLUME": Setting("MIN_DOLLAR_VOLUME", "float", default("MIN_DOLLAR_VOLUME"),
                                     lo=cfg.MIN_DOLLAR_VOLUME_LO, hi=cfg.MIN_DOLLAR_VOLUME_HI,
                                     label="Minimum daily dollar volume ($)"),
        "OPERATING_ONLY": _operating_only(default("OPERATING_ONLY")),
        # Live-funnel plan PR 3: the seven slider thresholds, bounded by the sliders' ranges. DIST_52W_MAX is on its
        # config scale (0-0.5); the page's slider shows 1 - DIST_52W_MAX (Grok correction 5).
        **{k: Setting(k, "float", default(k), lo=lo, hi=hi, label=label) for k, lo, hi, label in FUND_THRESHOLDS},
        # Live-funnel PR 4 (avo J1): 1 drops the sector before any EDGAR read, 0 scores it.
        **{k: Setting(k, "int", _cut_default(sector), choices=lambda: (0, 1),
                      label=f"Drop {sector}: 1 = drop, 0 = score it") for k, sector in FUND_SECTOR_CUTS.items()},
    }


def _cut_default(sector: str) -> Callable[[], int]:
    return lambda: int(sector in _fund_cfg().EXCLUDED_SECTORS)


#: (key, lo, hi, label) of the seven thresholds; ``FUND_GRID`` the decimals each may carry, the ``fund-matrix``
#: rounding (``module_fundamentals/matrix.py``): a value off that grid could sit between a rounded value and its raw
#: one, so a Save refuses it (Grok correction 1).
FUND_THRESHOLDS = (
    ("RO40_MIN", 0.0, 200.0, "Rule of 40: revenue growth + FCF margin at least"),
    ("GROWTH_MIN", 0.0, 2.0, "Quality: revenue growth at least"),
    ("ROIC_MIN", 0.0, 2.0, "Quality: ROIC at least"),
    ("GM_MIN", 0.0, 1.0, "Quality: gross margin at least"),
    ("ND_EBITDA_MAX", 0.0, 10.0, "Quality: net debt / EBITDA below"),
    ("DIST_52W_MAX", 0.0, 0.5, "Momentum: at most this far under the 52-week high"),
    ("RS_6M_MIN", -0.5, 2.0, "Momentum: 6-month return vs SPY above"),
)
FUND_THRESHOLD_KEYS = tuple(k for k, _, _, _ in FUND_THRESHOLDS)
#: avo J1 (11 Dec 2026): the sector cut, one 0/1 setting per excluded sector (the store holds numbers only).
FUND_SECTOR_CUTS = {"CUT_FINANCIALS": "Financial Services", "CUT_REAL_ESTATE": "Real Estate"}
FUND_GRID = {"RO40_MIN": 1, "GROWTH_MIN": 3, "ROIC_MIN": 3, "GM_MIN": 3, "ND_EBITDA_MAX": 2, "DIST_52W_MAX": 3,
             "RS_6M_MIN": 3}


def _fund_rules(v: dict) -> list[str]:
    return [f"{k} must have at most {d} decimals; got {v[k]!r}" for k, d in FUND_GRID.items()
            if k in v and abs(round(float(v[k]), d) - float(v[k])) > 1e-9]


def _no_rules(_v: dict) -> list[str]:
    return []


#: The control board's universe (Settings / Data, design v28): which sets of names the board's Fetch and Fill presses
#: ask for, and which named groups a narrowed press asks for besides them. Each is a bit mask, so one row holds the
#: whole choice: a set's bit in the order of ``rcdata.needs.screen.UNIVERSE_SETS`` (A, the funds of B, the rest of B),
#: a group's in the order of ``rcdata.build.base.SCOPE_GROUPS``. A press drafts; Apply saves here (Karar 86 A).
UNIVERSE_SET_BITS = {"A": 1, "E": 2, "R": 4}
UNIVERSE_INCLUDE_BITS = {"anchors": 1, "watchlist": 2, "cover_classes": 4}


def _universe_specs() -> dict[str, Setting]:
    every_set, every_group = sum(UNIVERSE_SET_BITS.values()), sum(UNIVERSE_INCLUDE_BITS.values())
    return {
        "UNIVERSE_SETS": Setting("UNIVERSE_SETS", "int", lambda: every_set,
                                 choices=lambda: tuple(range(1, every_set + 1)),
                                 label="Universe sets (bits: 1 A operating, 2 B ETF + CEF, 4 B the rest)"),
        "UNIVERSE_INCLUDE": Setting("UNIVERSE_INCLUDE", "int", lambda: every_group,
                                    choices=lambda: tuple(range(0, every_group + 1)),
                                    label="Named groups a narrowed press asks for (bits: 1 benchmarks, "
                                          "2 stock watch list, 4 other classes)"),
    }


def _universe_rules(v: dict) -> list[str]:
    return []


def _llm_specs() -> dict[str, Setting]:
    """The LLM jobs' pairs (#404). ``llm_jobs`` hands them over as plain data and never imports this module:
    every LLM job calls it, and this one reaches every board, which would cost CI a full run per board change."""
    from revenuechaser.core import llm_jobs
    return {f["key"]: Setting(f["key"], f["kind"], f["default"], choices=f["choices"], label=f["label"])
            for f in llm_jobs.setting_fields()}


def _llm_rules(v: dict) -> list[str]:
    from revenuechaser.core import llm_jobs
    return llm_jobs.rules(v)


def _rel_specs() -> dict[str, Setting]:
    from revenuechaser.module_relatedness import settings
    return settings.specs()


def _rel_rules(v: dict) -> list[str]:
    from revenuechaser.module_relatedness import settings
    return settings.rules(v)


SPEC: dict[str, tuple[Callable[[], dict[str, Setting]], Callable[[dict], list[str]]]] = {
    "module_comovement": (_comov_specs, _comov_rules),
    "module_fundamentals": (_fund_specs, _fund_rules),
    "module_swing_potential": (_swing_specs, _swing_rules),
    "module_settings": (_universe_specs, _universe_rules),
    # The profile writer (#360): two text settings, the pair and the credential checked by the rules.
    "module_relatedness": (_rel_specs, _rel_rules),
    # One pair per LLM job (#404, decision (b)): two text settings each, the rules as #360's.
    "llm_writers": (_llm_specs, _llm_rules),
}


def boards() -> list[str]:
    return sorted(SPEC)


def _specs(board: str) -> dict[str, Setting]:
    if board not in SPEC:
        raise KeyError(f"no settings for board {board!r}")
    return SPEC[board][0]()


def _coerce(spec: Setting, raw):
    """Value of the spec's kind (a number, or a stripped string for ``text``), or ``None`` when ``raw`` is not one."""
    if spec.kind == "text":
        return raw.strip() if isinstance(raw, str) and raw.strip() else None
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        f = float(raw)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    if spec.kind == "int":
        return int(f) if f == int(f) else None
    return f


def _typed(spec: Setting, value):
    v = _coerce(spec, value)
    return spec.default() if v is None else v


def defaults(board: str) -> dict:
    return {k: s.default() for k, s in _specs(board).items()}


def values(board: str) -> dict:
    """``{"values": effective, "defaults": config defaults, "overridden": [keys]}``.

    The overrides come from :mod:`core.settings_store`, the one reader of a saved value (only a board in its
    ``SAVEABLE`` has any), each read as its spec's kind.
    """
    eff = defaults(board)
    specs = _specs(board)
    saved = {k: _typed(specs[k], v) for k, v in settings_store.overrides(board).items() if k in eff}
    return {"values": {**eff, **saved}, "defaults": dict(eff), "overridden": sorted(saved)}


def describe(board: str) -> list[dict]:
    """One row per editable key for a settings UI: its effective ``value``, the
    config ``default``, whether it is ``overridden``, its kind, bounds and (for a
    closed set) ``choices``. Read-only; the bounds are the ones ``validate`` uses."""
    vals = values(board)
    out = []
    for key, spec in _specs(board).items():
        out.append({
            "key": key, "label": spec.label or key, "kind": spec.kind,
            "value": vals["values"][key], "default": vals["defaults"][key],
            "overridden": key in vals["overridden"],
            "lo": spec.lo, "hi": spec.hi,
            "choices": list(spec.choices()) if spec.choices is not None else None,
        })
    return out


def get(board: str, key: str):
    """The config default for ``key``."""
    specs = _specs(board)
    if key not in specs:
        raise KeyError(f"unknown setting {key!r} for board {board!r}")
    return specs[key].default()


def is_custom(board: str) -> bool:
    return bool(values(board)["overridden"])


def _plain_number(v: float) -> str:
    """A bound or a value as plain digits: ``:g`` would print 50000000 as '5e+07'."""
    return f"{v:.0f}" if float(v) == int(v) else f"{v:g}"


def _range_text(spec: Setting) -> str:
    if spec.choices is not None:
        return "one of " + ", ".join(str(c) for c in spec.choices())
    if spec.lo is not None and spec.hi is not None:
        return f"between {_plain_number(spec.lo)} and {_plain_number(spec.hi)}"
    if spec.lo is not None:
        return f"at least {_plain_number(spec.lo)}"
    return "a number"


def validate(board: str, changes: dict) -> list[str]:
    """Messages for every rule ``changes`` would break; ``[]`` when valid.

    Per-key bounds first; cross-rules run over the merged values (stored +
    changes) only when every changed key is individually valid.
    """
    specs = _specs(board)
    if not isinstance(changes, dict) or not changes:
        return ["no changes given"]
    msgs: list[str] = []
    clean: dict = {}
    for key, raw in changes.items():
        spec = specs.get(key)
        if spec is None:
            msgs.append(f"unknown setting {key!r}; editable: {', '.join(sorted(specs))}")
            continue
        v = _coerce(spec, raw)
        if v is None:
            kind = {"int": "a whole number", "text": "a text"}.get(spec.kind, "a number")
            msgs.append(f"{key} must be {kind} {_range_text(spec)}; got {raw!r}")
            continue
        if spec.choices is not None:
            if v not in spec.choices():
                msgs.append(f"{key} must be {_range_text(spec)}; got {v}")
                continue
        else:
            if spec.lo is not None and v < spec.lo or spec.hi is not None and v > spec.hi:
                msgs.append(f"{key} must be {_range_text(spec)}; got {_plain_number(v)}")
                continue
        clean[key] = v
    if msgs:
        return msgs
    merged = values(board)["values"]
    merged.update(clean)
    return SPEC[board][1](merged)


def save(board: str, changes: dict, *, by: str) -> int | None:
    """Validate ``changes`` and append them as one change set; its id, or None when nothing would move. A value
    equal to the default is stored as NULL ("back to the default"), so a no-op Save cannot move a model version.
    ``SettingsError`` names every broken rule; nothing is written then."""
    if board not in settings_store.SAVEABLE:
        raise SettingsError([f"{board} has no saved settings"])
    msgs = validate(board, changes)
    if msgs:
        raise SettingsError(msgs)
    specs, vals = _specs(board), values(board)
    rows: dict = {}
    for key, raw in changes.items():
        v = _coerce(specs[key], raw)
        stored = None if v == vals["defaults"][key] else v
        if stored != (vals["values"][key] if key in vals["overridden"] else None):
            rows[key] = stored
    if not rows:
        return None
    from revenuechaser.rcdata import ops
    return ops.setting_change(board, rows, by=by)


def reset(board: str, *, by: str) -> int | None:
    """Every overridden key back to its default, as one change set; None when nothing was overridden."""
    if board not in settings_store.SAVEABLE:
        raise SettingsError([f"{board} has no saved settings"])
    over = values(board)["overridden"]
    if not over:
        return None
    from revenuechaser.rcdata import ops
    return ops.setting_change(board, {k: None for k in over}, by=by)


def history(board: str, limit: int = 20) -> list[dict]:
    """The change sets of ``board``, newest first: ``{change_id, at, by, changes: [{key, from, to}]}``; ``from`` and
    ``to`` are the effective values (None in the store reads as the default)."""
    defaults_now = defaults(board) if board in SPEC else {}
    now: dict = {}
    sets: dict[int, dict] = {}
    for r in settings_store.changes(board):
        k = r["key"]
        before = now.get(k, defaults_now.get(k))
        value = settings_store.stored(r)
        after = defaults_now.get(k) if value is None else value
        now[k] = after
        cs = sets.setdefault(r["change_id"], {"change_id": r["change_id"], "at": r["at"], "by": r["by"], "changes": []})
        cs["changes"].append({"key": k, "from": before, "to": after, "default": value is None})
    return sorted(sets.values(), key=lambda c: -c["change_id"])[:limit]
