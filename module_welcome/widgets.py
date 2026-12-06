"""The Welcome board's v2 widget parts (#1820): the macro and market widgets of the Dashboard, one part each.

avo, 6 Dec 2026 (card in the Brain thread, "B: Welcome işine ekle"): the widgets are fed by the Welcome job, not by
a board of their own. Each part is a job-computed slice, small (``v2_envelope.WARN_PART_GZIP_BYTES``), with its own
as-of date and source; no long history goes into a part (at most the ``SPARK_DAYS`` line the Welcome tiles draw).
The part key is the web widget's id, as for the six board widgets (#1788).

Store-only: every part is read from the board's own file through ``store_reads``; nothing here fetches.
"""
from __future__ import annotations

from revenuechaser.module_welcome import build, store_reads

BREADTH = "macro-breadth"


def _pct(n: int, of: int) -> float | None:
    return round(100.0 * n / of, 1) if of else None


def breadth_part(rows: list[dict]) -> dict | None:
    """The breadth widget's part from the stored sessions (oldest first); ``None`` when nothing is stored."""
    if not rows:
        return None
    last = rows[-1]
    return {
        "as_of": str(last["session_date"]),
        "source": "prices store (daily bars, split basis) over the board universe's operating companies",
        "universe": last["universe"], "names": last["names"],
        "advancers": last["advancers"], "decliners": last["decliners"],
        "above_50d": last["above_50d"], "above_50d_of": last["above_50d_of"],
        "pct_above_50d": _pct(last["above_50d"], last["above_50d_of"]),
        "near_high": last["near_high"], "near_high_of": last["near_high_of"],
        "pct_near_high": _pct(last["near_high"], last["near_high_of"]),
        "rule": {"ma_sessions": build.MA_SESSIONS, "high_sessions": build.HIGH_SESSIONS,
                 "near_high": build.NEAR_HIGH},
        "line": {"session_date": [str(r["session_date"]) for r in rows],
                 "pct_above_50d": [_pct(r["above_50d"], r["above_50d_of"]) for r in rows],
                 "ad_net": [r["advancers"] - r["decliners"] for r in rows]},
    }


def parts() -> dict[str, dict]:
    """``{key: payload}`` of every widget part the board has data for; a widget with nothing stored has no part."""
    out = {}
    breadth = breadth_part(store_reads.breadth_rows(build.SPARK_DAYS))
    if breadth is not None:
        out[BREADTH] = breadth
    return out


def payload(parts_: dict[str, dict], generated_at: str) -> dict:
    """The Welcome envelope's ``data``: an index of the parts, not the parts themselves."""
    return {"generated_at": generated_at,
            "parts": {key: part.get("as_of") for key, part in sorted(parts_.items())}}
