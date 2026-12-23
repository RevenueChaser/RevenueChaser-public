"""The Hiring tile (#1866): the largest companies' certified H-1B applications over the last four quarters.

Information only, outside the score. The counts are the store's (``rcdata/build/sources/dol.py``): one a ticker and
fiscal quarter, 0 included. The quarters are uneven, so a year is compared with the same four quarters a year earlier.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

logger = logging.getLogger(__name__)

#: The change needs at least this many applications a year earlier: 1 to 4 would read +300%.
MIN_BEFORE = 5


def by_ticker(today: date | None = None) -> dict[str, dict]:
    """``{ticker: {count, before, to}}``; ``before`` is None without a comparable year. A company with no
    application in the four quarters is left out, and so is everyone when a quarter is missing or the newest is older
    than the need allows. ``{}`` and a warning when the store cannot be read, never a failed board."""
    try:
        from revenuechaser.rcdata import read
        from revenuechaser.rcdata.build.sources.dol import PREFIX
        from revenuechaser.rcdata.needs.catalog import NEEDS
        max_lag = next(n.max_lag for n in NEEDS.values() if n.filter_prefix == PREFIX)
        rows = read.market_series(prefix=PREFIX)
    except Exception as exc:  # noqa: BLE001 - the tile is an extra: the board is drawn without it
        logger.warning("AG hiring counts unread: %s: %s", type(exc).__name__, exc)
        return {}
    if not rows:
        return {}
    newest = max(r["obs_date"] for r in rows)
    if (today or date.today()) - newest > timedelta(days=max_lag):
        return {}
    quarters = _quarters_back(newest, 8)
    held: dict[str, dict[date, float]] = {}
    for r in rows:
        held.setdefault(r["series_id"][len(PREFIX):], {})[r["obs_date"]] = r["value"]
    out = {}
    for ticker, values in held.items():
        now, before = ([values.get(q) for q in part] for part in (quarters[:4], quarters[4:]))
        if None in now or not sum(now):
            continue
        base = None if None in before or sum(before) < MIN_BEFORE else int(sum(before))
        out[ticker] = {"count": int(sum(now)), "before": base, "to": newest.isoformat()}
    return out


def _quarters_back(newest: date, n: int) -> list[date]:
    """The ends of ``n`` quarters, newest first; each is the day before the first day of the one after it."""
    out = [newest]
    while len(out) < n:
        out.append(date(out[-1].year, out[-1].month - 2, 1) - timedelta(days=1))
    return out
