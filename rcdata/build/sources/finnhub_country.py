"""Country risk premiums from Finnhub ``/country`` (#1859): one call when the newest stored snapshot is a month old.

Series ``CRP_<ISO alpha-2>``: the country's risk premium as a **fraction** (the source says ``0.88`` for 0.88 per
cent; the series holds ``0.0088``), on the day it was fetched. The Financials DCF adds it to the cost of equity
(``core/risk_free.stored_country_premium``). The source's own total premium is not stored: it is the US total plus
this number, and a row where that does not hold is left out (:func:`rows_of`).

A snapshot is stored only when it looks whole (:func:`refusal`); a cut or shifted answer stores nothing, so the
snapshot before it stays the newest. Terms: ``build/finnhub.py``.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .. import base

SOURCE, DATASET_DIR = "finnhub", "country"
PATH = "/country"
#: A snapshot is asked for again after this many days; the premiums move once or twice a year.
DUE_DAYS = 30
#: A row is kept when the premium is a fraction in this range and the total less the premium is the US total.
MAX_PREMIUM = 0.5
TOLERANCE = 0.0002
#: A snapshot without one of these is not a whole answer.
ANCHORS = ("US", "CA", "GB", "DE", "JP", "HK", "CN", "IN", "BR")
#: A snapshot may hold at most this much fewer countries than the one before it.
MIN_SHARE = 0.9


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def rows_of(body) -> tuple[dict[str, float], list[str]]:
    """``({code: premium as a fraction}, the codes left out)`` of one answer; a code met twice is left out whole."""
    items = [it for it in body if isinstance(it, dict)] if isinstance(body, list) else []
    us = next((_number(it.get("equityRiskPremium")) for it in items if it.get("code2") == "US"), None)
    kept: dict[str, float] = {}
    dropped: list[str] = []
    for it in items:
        code = it.get("code2")
        premium, total = _number(it.get("countryRiskPremium")), _number(it.get("equityRiskPremium"))
        if premium is None and total is None:
            continue                                   # a country the source gives no premium: not a bad row
        ok = (isinstance(code, str) and len(code) == 2 and code.isalpha() and code.isupper() and us is not None
              and premium is not None and total is not None and 0 <= premium / 100 <= MAX_PREMIUM
              and abs((total - premium - us) / 100) <= TOLERANCE)
        if not ok or code in kept or code in dropped:
            kept.pop(code, None) if isinstance(code, str) else None
            dropped.append(str(code))
            continue
        kept[code] = round(premium / 100, 6)
    return kept, sorted(set(dropped))


def refusal(kept: dict[str, float], before: int) -> str | None:
    """Why a snapshot is not stored, or None. ``before`` is the count of the snapshot it would follow (0: none)."""
    missing = [c for c in ANCHORS if c not in kept]
    if missing:
        return f"the answer lacks {', '.join(missing)}"
    if len(kept) < MIN_SHARE * before:
        return f"{len(kept)} countries, the snapshot before held {before}"
    return None


def _snapshots() -> list[Path]:
    return sorted((base.raw_root() / SOURCE / DATASET_DIR).glob("????-??-??.json"))


def fetch(ctx, as_of: date) -> list[Path]:
    from ....core import credentials
    from .. import finnhub
    from ..market_series import save_raw
    stored = _snapshots()
    if stored and (as_of - date.fromisoformat(stored[-1].stem)).days < DUE_DAYS:
        return []
    if not credentials.key_for(finnhub.PROVIDER):
        ctx.issue("missing_key", SOURCE, credentials.missing_message(finnhub.PROVIDER))
        return []
    try:
        answer = finnhub.get(ctx, PATH)
    except base.ProviderStop as e:
        # The stop is already in the shared pace file. Raised on, it would end the run of every other source of
        # this dataset (it is a BaseException); as a source error it is this source's issue and the rest go on.
        raise base.SourceError(f"finnhub stopped: {e}") from e
    kept, dropped = rows_of(answer.json())
    before = len(rows_of(json.loads(base.read_raw(stored[-1])))[0]) if stored else 0
    why = refusal(kept, before)
    if why:
        raise base.SourceError(f"finnhub /country not stored: {why}")
    if dropped:
        ctx.issue("bad_row", f"{SOURCE}/{DATASET_DIR}", f"left out: {', '.join(dropped)}"[:300])
    path = base.raw_root() / SOURCE / DATASET_DIR / f"{as_of.isoformat()}.json"
    save_raw(ctx, path, answer.content, as_of, finnhub.BASE + PATH)
    return [path]


def backfill(ctx, start: date, end: date) -> list[Path]:
    return fetch(ctx, end)                             # the source serves today's list only


def parse(text: str, meta: dict) -> list[dict]:
    day = date.fromisoformat(meta["as_of"])
    return [{"series_id": f"CRP_{code}", "obs_date": day, "value": value, "frequency": "monthly"}
            for code, value in sorted(rows_of(json.loads(text))[0].items())]
