"""The seconds a refusal's ``Retry-After`` header asks for: the one reader of it (#2244 xs2-35-I1).

What differs on purpose stays with each caller: its cap, its jitter, its own backoff when the header says nothing, and
whether it reads the header on a 429 only. OpenFIGI's ``ratelimit-reset`` is another header
(``core/providers/openfigi._wait_seconds``), and Kalshi's reader keeps an uncapped point in time, not a wait
(``rcdata/build/kalshi_macro_odds.retry_after``).
"""
from __future__ import annotations

import email.utils
import math
from datetime import datetime, timezone


def seconds(resp) -> float | None:
    """``Retry-After`` of ``resp`` in seconds, sent as a number or as an HTTP date (RFC 9110). None when there is none or
    it is neither: a ``nan`` would raise in ``time.sleep``. Below 0 when the date is past or the number is: the
    caller says what that means."""
    raw = str((getattr(resp, "headers", None) or {}).get("Retry-After") or "").strip()
    try:
        wait = float(raw)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        wait = ((when if when.tzinfo else when.replace(tzinfo=timezone.utc)) - datetime.now(timezone.utc)).total_seconds()
    return wait if math.isfinite(wait) else None
