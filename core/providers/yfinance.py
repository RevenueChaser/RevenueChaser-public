"""yfinance client: the counted, retried Yahoo reads (earnings trend, earnings dates, FX history) and their health.

The statement and ``.info`` readers (``get_financials``, ``get_info``) went with #645: no board asks Yahoo for
statements any more, and the float build calls the library's ``Ticker.get_info`` itself.
"""
from __future__ import annotations

import contextlib
import logging
import threading
from datetime import date
from typing import Any

import pandas as pd

from ..config import to_float
from . import spend, yf_session
from .result import ProviderHealth, ProviderResult

logger = logging.getLogger(__name__)

# Every Yahoo read, and the ones that raised (Common K3): a failed read is counted for the
# board banner, not only logged. A run reads it with ``health()`` after ``reset_health()``.
_HEALTH = ProviderHealth("yfinance")

# The runs counting on this thread (#299). This module's counter is one global, and the dashboard runs two job
# workers, so a board that reset it would zero another board's run in flight; a run opens its own
# ``health_scope`` instead and reads only its own calls. Thread-local, because a job holds one thread.
_SCOPES = threading.local()

# The threads whose caller keeps its own book on the day's ledger (#1277). The builder counts each Yahoo read it
# asks for with ``ctx.count`` (``rcdata/build/fundamentals/fx_rates.py``, ``estimates.py``) and writes the same
# ``provider_calls_daily`` row this module's spend count writes, so counting here as well doubled the day and
# ``rcdata.caps`` stopped a build at half the reads it should allow. This is ``UWClient``'s door in the shape a
# module-level client can have it (``unusual_whales.py``: installing the observers takes the counting over).
# Thread-local, like ``_SCOPES`` and for the same reason: a job holds one thread, and the dashboard runs two job
# workers, so a process-wide flag would silence the other worker's reads too.
_OWNED = threading.local()

def health() -> dict:
    """The Yahoo reads since the last ``reset_health()``, in the shared provider-health shape."""
    return _HEALTH.health()


def reset_health() -> None:
    _HEALTH.reset()


def _count(error: str | None = None, endpoint: str = "") -> None:
    """Count one Yahoo read for the shared global, for every scope open on this thread, and for the day's spend.

    The day's counter (``providers/spend.py``, #166) is the one ``rcdata.caps`` reads and the Spend card renders,
    and its unit for Yahoo is one **read**, not one HTTP request -- the same unit the builder's Yahoo source
    counts in (``rcdata/build/sources/yahoo.py``), because the library fetches its own cookie and crumb and a
    read may be several requests. Both halves of the app and the builder therefore add up in one row.

    A caller inside :func:`spend_owned_by_caller` counts that row itself, so the day's counter is left alone here
    (#1277). The banner's counters are not: a read is a read, whoever books its spend.
    """
    _HEALTH.call(error=error, endpoint=endpoint)
    for health in getattr(_SCOPES, "stack", ()):
        health.call(error=error, endpoint=endpoint)
    if not getattr(_OWNED, "depth", 0):
        spend.count("yfinance", calls=1, failures=1 if error is not None else 0)


def attempt(call, endpoint: str = "", empty=None, count: bool = True) -> tuple[Any, str | None]:
    """One Yahoo read, as ``(value, error text or None)``: counted for the banner and retried once after a 401.

    **Every** yfinance read in the tree belongs here, for two reasons.

    * It is counted through :func:`_count`, so the read lands in the module global **and** in every
      ``health_scope`` open on this thread (#299). A caller that counts on ``_HEALTH`` itself is invisible to
      the scope its own board opened.
    * Yahoo's HTTP 401 "Invalid Crumb" is cured by one session reset, and until it is, every later read of the
      process fails the same way (#402). ``yf_session.recover`` decides and resets; this is what calls it.
      #402 built that cure for ``load_ohlc``, which went with the old bar path, so ``recover`` was left with no
      caller at all and the cure was inert (measured on ``main`` c2b2c88, 20 Nov 2026).

    yfinance does not always raise a refusal: a refused ``history`` comes back as an empty frame with the 401 on
    the ``yfinance`` logger. Pass ``empty`` — a predicate over the value — to have such an answer consult
    ``recover`` too, so an empty-because-refused read is retried and an empty-because-no-data read is not (only
    a pending 401 makes ``recover`` say yes).

    The error text is the caller's to render; a failed read is counted with it either way.

    ``count=False`` buys the session reset and the retry **without** the counting, for the one caller that
    decides for itself what the read was worth: Swing's ``.info`` refetch keeps an expired payload and counts
    that as a failed read (#80, #259), which this cannot see, because the answer came back fine.
    """
    started = yf_session.clock()
    try:
        value = call()
    except Exception as exc:  # noqa: BLE001 - every yfinance read is network
        if not yf_session.recover(started, exc):
            return _failed(exc, endpoint, count)
        try:
            value = call()
        except Exception as exc:  # noqa: BLE001 - the retry after the reset is the last one
            return _failed(exc, endpoint, count)
    else:
        if empty is not None and _is_empty(empty, value) and yf_session.recover(started):
            try:
                value = call()
            except Exception as exc:  # noqa: BLE001
                return _failed(exc, endpoint, count)
    if count:
        _count(endpoint=endpoint)
    return value, None


def read(call, endpoint: str = "", default=None, empty=None, count: bool = True):
    """:func:`attempt` without the error text: the value, or ``default`` when the read failed."""
    value, error = attempt(call, endpoint=endpoint, empty=empty, count=count)
    return default if error is not None else value


def _failed(exc: BaseException, endpoint: str, count: bool = True) -> tuple[None, str]:
    """Count one failed Yahoo read and give its text back to the caller."""
    text = str(exc)[:200] or type(exc).__name__
    logger.debug("yfinance %s: %s", endpoint or "read", text)
    if count:
        _count(error=text, endpoint=endpoint)
    return None, text


def _is_empty(empty, value) -> bool:
    """``empty(value)``; a predicate that itself raises means "not empty", never a crash in a read path."""
    try:
        return bool(empty(value))
    except Exception:  # noqa: BLE001 - a broken predicate must not fail the read
        return False


@contextlib.contextmanager
def spend_owned_by_caller():
    """The reads this thread makes inside the block are **not** counted on the day's spend ledger (#1277).

    For the one caller that keeps its own book in the same ``provider_calls_daily`` row: a builder dataset, which
    counts every read it asks for with ``ctx.count`` before it asks. Without this the read was counted twice --
    once by the dataset, once here -- and the counter ``rcdata.caps`` reads for the day caps ran at double, so a
    build stopped at half the reads its cap allowed and the Spend card overstated the day.

    This is ``UWClient``'s contract (``unusual_whales.py``: a caller that installs the observers owns the
    counting) for a module-level client: a block instead of an instance. It changes nothing else -- the module
    global, every open ``health_scope`` and the retry behaviour are exactly what they are outside the block, so a
    board banner still shows the reads. The blocks nest, and the block ends with its body, an exception included.
    """
    depth = getattr(_OWNED, "depth", 0)
    _OWNED.depth = depth + 1
    try:
        yield
    finally:
        _OWNED.depth = depth


@contextlib.contextmanager
def health_scope(provider: str = "yfinance"):
    """One run's own Yahoo call accounting, isolated from every other board's (#299).

    Yields a :class:`~revenuechaser.core.providers.result.ProviderHealth` that counts the reads this thread makes
    inside the block, and nothing else: the shared global keeps counting everything. The board hands
    ``health.health()`` to its payload, which ``provider_health_html`` turns into the amber banner.
    """
    health = ProviderHealth(provider)
    stack = getattr(_SCOPES, "stack", None)
    if stack is None:
        stack = _SCOPES.stack = []
    stack.append(health)
    try:
        yield health
    finally:
        stack.remove(health)


# The four ``earningsTrend`` blocks D14 stores (#323), as yfinance's ``Ticker.get_<block>`` methods name them.
TREND_BLOCKS = ("earnings_estimate", "revenue_estimate", "eps_trend", "eps_revisions")
# The fifth key of an answer that has them: the day each period ends, ``{"endDate": {"0q": "2027-01-31", ...}}``.
PERIOD_END = "period_end"


def _period_ends(ticker) -> dict[str, str]:
    """``{period: ISO day}`` of Yahoo's ``endDate``, from the ``earningsTrend`` answer the four blocks were just read from.

    The library's ``get_*`` methods drop the field, so its cache on the ticker's ``Analysis`` is read: a list of
    periods in yfinance 1.7.0, ``{methodology: module}`` since 1.8.0. No request. A private name: when it moves there are
    no days, a day that is not a date is left out, and the estimates are kept either way.
    """
    try:
        trend = ticker._analysis._earnings_trend
        if isinstance(trend, dict):
            trend = trend[None]["trend"]
        return {item["period"]: item["endDate"] for item in trend[:4] if _is_day(item.get("endDate"))}
    except Exception:  # noqa: BLE001 - an extra field never costs the answer
        return {}


def _is_day(value) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


def get_earnings_trend(ticker: str) -> ProviderResult:
    """A ticker's analyst estimates (E0 D14, #323): ``{block: {field: {period: value}}}`` for ``TREND_BLOCKS``,
    each block as ``get_<block>(as_dict=True)`` gives it (periods ``0q``, ``+1q``, ``0y``, ``+1y``; a missing value
    is NaN). An answer with estimates also has ``PERIOD_END``, when Yahoo says which day each period ends
    (:func:`_period_ends`): "0q" alone does not say which quarter it is.

    yfinance 1.7.0 reads all four blocks from ONE quoteSummary ``earningsTrend`` request, cached on the ticker's
    ``Analysis`` (``scrapers/analysis.py``); the PC's installed version is checked by the M1 probe
    (``module_earnings_radar/inputs/estimates.probe``). ``ok`` with empty blocks when Yahoo has none, ``failed``
    when the read raised. Counted as one call in ``health()``.
    """
    import yfinance as yf

    endpoint = f"{ticker}.earningsTrend"

    def ask() -> dict:
        t = yf.Ticker(ticker)
        blocks = {name: getattr(t, f"get_{name}")(as_dict=True) for name in TREND_BLOCKS}
        ends = _period_ends(t) if any(isinstance(v, dict) and v for v in blocks.values()) else {}
        return {**blocks, PERIOD_END: {"endDate": ends}} if ends else blocks

    # Through ``attempt`` (#2352 PD-rc-a-2-F5): counted in the board's scope and retried once after a 401.
    blocks, error = attempt(ask, endpoint=endpoint,
                           empty=lambda b: not b or all(not isinstance(v, dict) or not v for v in b.values()))
    if error is not None:
        return ProviderResult("failed", {}, {"error": error, "attempts": 1}, endpoint)
    return ProviderResult("ok", {k: v if isinstance(v, dict) else {} for k, v in blocks.items()}, None, endpoint)



def get_earnings_dates(ticker: str, limit: int = 60) -> ProviderResult:
    """A ticker's report days with Yahoo's EPS estimate, reported EPS and surprise (#1643): ``[{report_date,
    eps_estimate, eps_reported, surprise_pct}]``, newest first, ``report_date`` the New York day as ``YYYY-MM-DD``.

    yfinance's ``get_earnings_dates(limit)`` (measured 1 Dec 2026, ORCL: 49 quarters from 2014, columns ``EPS
    Estimate``, ``Reported EPS``, ``Surprise(%)``, the index the report time). A coming report has no reported EPS
    (NaN, kept as None). ``ok`` with no rows when Yahoo has none, ``failed`` when the read raised.
    """
    import yfinance as yf

    endpoint = f"{ticker}.earnings_dates"
    frame, error = attempt(lambda: yf.Ticker(ticker).get_earnings_dates(limit=limit), endpoint=endpoint,
                           empty=lambda f: f is None or f.empty)
    if error is not None:
        return ProviderResult("failed", [], {"error": error, "attempts": 1}, endpoint)
    rows = []
    if frame is not None and not frame.empty:
        for stamp, rec in frame.iterrows():
            ts = pd.Timestamp(stamp)
            day = (ts.tz_convert("America/New_York") if ts.tzinfo else ts).date().isoformat()
            rows.append({"report_date": day, "eps_estimate": to_float(rec.get("EPS Estimate")),
                         "eps_reported": to_float(rec.get("Reported EPS")),
                         "surprise_pct": to_float(rec.get("Surprise(%)"))})
    return ProviderResult("ok", rows, None, endpoint)


#: yfinance's words for "Yahoo answered, and lists no analyst action" (``scrapers/quote.py``, 1.7.0 to 1.9.0). It raises
#: them like a failure; every other exception and an empty frame (a refusal it swallowed) is no answer.
NO_UPGRADES = "No upgrade/downgrade history found"
#: Yahoo's own words, in the HTTP 404 yfinance only logs, for a symbol it holds no company data of (554 of 3,515 asked on
#: 31 Dec 2026): an answer too, and the same one.
NOT_COVERED = "No fundamentals data found"


class _Said(logging.Handler):
    """What this thread's reads said on the ``yfinance`` logger (warnings and errors) while the block runs."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.messages: list[str] = []
        self._thread = threading.get_ident()

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread == self._thread:               # another board's read may fail at the same moment
            self.messages.append(record.getMessage())

    def __enter__(self) -> "_Said":
        logging.getLogger("yfinance").addHandler(self)
        return self

    def __exit__(self, *exc) -> None:
        logging.getLogger("yfinance").removeHandler(self)


def get_upgrades_downgrades(ticker: str) -> ProviderResult:
    """A ticker's dated analyst actions (#3449), oldest first: ``[{graded_at, firm, to_grade, from_grade, action,
    target_action, target, prior_target}]``, ``graded_at`` UTC as ``YYYY-MM-DDTHH:MM:SS``. A price target Yahoo has none
    of comes as 0 and is None here.

    One quoteSummary ``upgradeDowngradeHistory`` request. ``ok`` with no rows when Yahoo says it lists none or does not
    cover the symbol, ``failed`` when the read raised or came back empty, which yfinance does with an HTTP error: then the
    text is what yfinance logged."""
    import yfinance as yf

    endpoint = f"{ticker}.upgrades_downgrades"

    said: list[str] = []

    def ask():
        with _Said() as log:
            try:
                got = yf.Ticker(ticker).get_upgrades_downgrades()
            except Exception as exc:  # noqa: BLE001 - only the one that is an answer stays here
                if NO_UPGRADES in str(exc):
                    return []
                raise
        said[:] = log.messages
        if (got is None or getattr(got, "empty", False)) and any(NOT_COVERED in m for m in said):
            return []
        return got

    frame, error = attempt(ask, endpoint=endpoint, empty=lambda f: f is None or getattr(f, "empty", False))
    if error is None and (frame is None or getattr(frame, "empty", False)):
        error = "an empty answer, which is how yfinance gives an HTTP error" + (f": {said[-1][:200]}" if said else "")
    if error is not None:
        return ProviderResult("failed", [], {"error": error, "attempts": 1}, endpoint)

    def text(value) -> str | None:
        return str(value).strip() or None if isinstance(value, str) else None

    rows = []
    for stamp, rec in (frame.iterrows() if len(frame) else ()):
        ts = pd.Timestamp(stamp)
        rows.append({"graded_at": None if pd.isna(ts) else ts.strftime("%Y-%m-%dT%H:%M:%S"),
                     "firm": text(rec.get("Firm")), "to_grade": text(rec.get("ToGrade")),
                     "from_grade": text(rec.get("FromGrade")), "action": text(rec.get("Action")),
                     "target_action": text(rec.get("priceTargetAction")),
                     "target": to_float(rec.get("currentPriceTarget")) or None,
                     "prior_target": to_float(rec.get("priorPriceTarget")) or None})
    return ProviderResult("ok", sorted(rows, key=lambda r: r["graded_at"] or ""), None, endpoint)


def get_fx_history(currency: str, start: str | None = None) -> ProviderResult:
    """Yahoo's daily close of ``<currency>USD=X`` (#535): ``{day: usd_per_unit}``, the whole history when ``start`` is
    None, else from ``start`` (ISO day). A NaN close is left out. ``ok`` with an empty dict when Yahoo has no rows,
    ``failed`` when the read raised. Counted as one call in ``health()``."""
    import math

    import yfinance as yf

    endpoint = f"{currency}USD=X.history"

    def call():
        t = yf.Ticker(f"{currency}USD=X")
        f = t.history(start=start, auto_adjust=False) if start else t.history(period="max", auto_adjust=False)
        if f is not None and not f.empty and "Close" not in f:
            raise ValueError("the answer has no Close column")  # counted as a failed read, not a crash
        return f
    frame, error = attempt(call, endpoint=endpoint, empty=lambda f: f is None or f.empty)
    if error is not None:
        return ProviderResult("failed", {}, {"error": error, "attempts": 1}, endpoint)
    closes = {} if frame is None or frame.empty else {
        ts.date().isoformat(): float(v) for ts, v in frame["Close"].items()
        if v is not None and not math.isnan(float(v))}
    return ProviderResult("ok", closes, None, endpoint)
