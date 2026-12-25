"""What the Co-movement board writes for v2 (claude-coordinator ``repos/revenuechaser/board_comovement/plans/2026-12-23_
2005_claude-a_v2-comovement-board-plan.md``, PR A): the packed rows of the payload file plus ``head``, everything v1's
page shows outside the group rows, its texts as plain text.

The envelope is always the default setting. Another setting of the four controls (universe, market, horizon, window)
is a part of the same shape, computed on a press (``app/runners.run_comovement_variant``) and removed by the board's
next run. Detail is no setting: every payload carries all its levels.
"""
from __future__ import annotations

from revenuechaser.core.html_safe import plain
from revenuechaser.module_comovement import config, report

#: The version of ``head``: bump it when a key changes its meaning.
HEAD_VERSION = 1
#: The stem of a setting's part key: ``co-v-<view>-<market>-<horizon>-<window>`` (its size class:
#: ``core/v2_envelope.VIEW_PART_PREFIXES``).
PART_STEM = "co-v"


def setting_problem(view: str, benchmark: str, horizon: int, window: int) -> str | None:
    """Why these four values are no setting of the board, or ``None``."""
    if view not in config.VIEWS:
        return "bad universe"
    if benchmark not in config.BENCHMARKS:
        return "bad market"
    if window not in config.WINDOW_OPTIONS:
        return "bad window"
    if horizon not in config.HORIZONS:
        return "bad horizon"
    if window < config.SHORT_WINDOW and horizon != 1:
        return report._LOCK_REASON
    return None


def part_key(view: str, benchmark: str, horizon: int, window: int) -> str:
    return f"{PART_STEM}-{view}-{benchmark}-{horizon}-{window}"


def _control(control: dict) -> dict:
    out = {"key": control["key"], "label": control["label"], "info": plain(control["info"]),
           "now": plain(control["now"]) or None}
    if control["options"] is not None:
        extra = control["extra"]
        out["selected"] = control["selected"]
        out["options"] = [{"value": value, "label": label, "hint": hint or None,
                           "title": extra.get(value, {}).get("title"),
                           "disabled": bool(extra.get(value, {}).get("disabled"))}
                          for value, label, hint in control["options"]]
    return out


def _funnel(about: dict, steps: list[dict]) -> list[dict]:
    """The About panel's funnel rows: ``kind`` is ``step``, ``minus`` (``n`` is negative), ``note`` or ``total``. A
    note keeps its ``link`` (the tab where its cause is shown)."""
    links = [s.get("link") if s.get("kind") == "note" else None for s in steps] or [None] * len(about["rows"])
    return [{"kind": kind or "step", "label": plain(label), "n": n, **({"link": link} if link else {})}
            for (kind, label, n), link in zip(about["rows"], links)]


def head(payload: dict, filters: bool = True) -> dict:
    """What v1's page shows outside the group rows. ``filters`` (the filter bar's meta and the theme catalogue) rides
    in the envelope only: it is the same for every setting."""
    fx = report._facts(payload)
    about, eff = fx["about"], fx["eff"]
    steps = payload.get("funnel_steps") or []
    out = {
        "head_version": HEAD_VERSION,
        "setting": {"view": fx["view"], "benchmark": fx["benchmark"], "horizon": fx["horizon"],
                    "window": eff["window"]},
        "as_of": payload.get("as_of"),
        "config_hash": payload.get("config_hash"),
        "prices_through": fx["through"],
        "sync_text": plain(fx["sync"]),
        "sub": plain(fx["sub"]),
        "limits": fx["limits"],
        "funnel_line": [{"label": label, "n": n, "after": after.strip(" ·") or None}
                        for label, n, after in about["steps"]],
        "clustered": about["clustered"],
        "about": [{"key": key, "title": title, "text": None if text is None else plain(text),
                   **({"funnel": _funnel(about, steps)} if text is None else {})}
                  for key, (title, text) in about["texts"].items()],
        "help": plain(fx["help"]),
        "alerts": [plain(a) for a in fx["alerts"]],
        "controls": [_control(c) for c in fx["controls"]],
        "short_window": config.SHORT_WINDOW,
        "lock_reason": report._LOCK_REASON if eff["locked"] else None,
        "cuts": fx["cuts"],
        "cut_words": fx["cut_words"],
        "applied": fx["applied"],
        "etf_used": fx["used"] or None,
        "oos": payload.get("oos") or {},
        "oos_info": plain(fx["oos_info"]),
        "oos_note": payload.get("oos_note"),
        "co_none": plain(fx["co_none"]),
        "co_rule": {"min_r": config.NEIGHBOUR_MIN_R, "min_n": config.NEIGHBOUR_MIN_N, "top": config.NEIGHBOUR_TOP},
        "beta_share": report.BETA_SHARE,
        "tight_r": report.TIGHT_R,
        "empty_text": plain(report.EMPTY_HTML),
        "provider_health": payload.get("provider_health"),
        "source": payload.get("source"),
    }
    if filters:
        out["filters"] = fx["meta"]
    return out


def view(payload: dict, data: dict | None, filters: bool = True) -> dict:
    """The envelope's ``data`` (or, without ``filters``, a setting's part): ``data``, the payload file's packed rows as
    :func:`report.render_comovement_board` returns them, plus ``head``. A setting that clusters nothing has no rows."""
    rows = {"schema": report.PAYLOAD_SCHEMA, **report._pack_rows([])} if data is None else data
    return {**rows, "head": head(payload or {}, filters)}


def one(data: dict, ticker: str) -> dict | None:
    """One company out of the envelope's ``data`` (``report._pack_rows``), read back: its groups' own fields, whether it
    is in the core of each, its name row and its co-movers as ``[ticker, r]`` (``co`` is None when the run carries no
    such list for it, ``co_run`` says whether the run carries any). No member lists: a loose group can hold most of the
    names. None when no group holds the company."""
    if "ticker" not in data["name_keys"]:              # a run that clustered nothing
        return None
    place = data["name_keys"].index("ticker")
    at = next((i for i, name in enumerate(data["names"]) if name[place] == ticker), None)
    core = {group: core for group, name, core in data["members"] if name == at} if at is not None else {}
    if not core:
        return None

    def word(code):
        return None if code is None else data["vocab"][code]

    name = {key: value if key not in report._VOCAB_KEYS else
            [word(v) for v in value] if isinstance(value, list) else word(value)
            for key, value in zip(data["name_keys"], data["names"][at])}
    pairs = next((row[1:] for row in data.get("co") or [] if row[0] == at), None)
    return {
        "groups": {group: data["groups"][group] for group in core}, "core": core, "name": name,
        "co_run": "co" in data,
        "co": pairs and [[data["names"][i][place], r / 1000] for i, r in zip(pairs[::2], pairs[1::2])],
        "head": {key: data["head"].get(key) for key in ("cuts", "cut_words", "co_rule", "co_none")},
    }
