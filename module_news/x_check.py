"""The X lane's option tweets checked against our own option data (avo, 11 Nov 2026 08:55 Amsterdam: "these are raw,
I need curated processed informational. When it says spx option bla bla, we need to show that option flow from our
sources").

An X row of kind ``option`` names a contract in its ``option`` field (``SPY 759C 11/20exp $1.8M ...``). ``contract``
turns that into the OCC symbol. The row's ``x_check`` (JSON text) is what the cards render: ``facts``, ``chip``,
``badge``, ``chart_svg``, ``price_move``.

The Unusual Whales check that wrote ``x_check`` (``run``, ``check``) went with UW's subscription on 6 Dec 2026
(#2248 xs3-28-I2): the News job had stopped calling it. A new check comes with the options lane's prints source.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from revenuechaser.module_news import x_lane

NY = ZoneInfo("America/New_York")
MIN_PREMIUM = 25_000          # a tweet is about a block print; this keeps UW's 50 newest prints to the large ones
# Index options trade under their weekly root; the tweets write the index name.
_ROOTS = {"SPX": "SPXW", "NDX": "NDXP", "RUT": "RUTW"}
_CONTRACT = re.compile(r"\$?([A-Z]{1,6})\s+\$?(\d+(?:\.\d+)?)\s*([CP])\b(?:[^\d/]{0,6}(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?)?",
                       re.I)


def contract(text: str, published_at: float) -> dict | None:
    """``{"ticker", "strike", "right", "expiry", "occ"}`` from text like ``SPY 759C 11/20exp``, or None without an
    expiry. A month/day before the tweet's own day is next year's."""
    m = _CONTRACT.search(text or "")
    if not m or not m.group(4):
        return None
    ticker, strike, right = m.group(1).upper(), float(m.group(2)), m.group(3).upper()
    day = datetime.fromtimestamp(published_at, NY).date()
    year = int(m.group(6)) % 100 + 2000 if m.group(6) else day.year
    try:
        expiry = date(year, int(m.group(4)), int(m.group(5)))
        if not m.group(6) and expiry < day:
            expiry = date(year + 1, expiry.month, expiry.day)
    except ValueError:
        return None
    occ = f"{_ROOTS.get(ticker, ticker)}{expiry:%y%m%d}{right}{round(strike * 1000):08d}"
    return {"ticker": ticker, "strike": strike, "right": right, "expiry": expiry.isoformat(), "occ": occ}


def session_day(published_at: float) -> str:
    return datetime.fromtimestamp(published_at, NY).date().isoformat()


def _int(n: float) -> str:
    return f"{int(round(n)):,}"


def money(v: float) -> str:
    """``$1.82M`` / ``$450k`` / ``$900``."""
    v = float(v or 0)
    if v >= 1e6:
        return f"${v / 1e6:.2f}M"
    if v >= 1e3:
        return f"${v / 1e3:.0f}k"
    return f"${v:.0f}"


def _hm(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(x_lane.AMS).strftime("%H:%M")


def facts(state: dict | None) -> str:
    """The one line the board shows under an option tweet, or "" when there is nothing to say."""
    s = state or {}
    status = s.get("status")
    if status == "seen":
        side = max(("ask", "bid", "mid"), key=lambda k: s.get(k) or 0)
        share = round(100 * (s.get(side) or 0) / max(1, s.get("contracts") or 0))
        word = {"ask": "ask (buy)", "bid": "bid (sell)", "mid": "mid"}[side]
        when = _hm(s["first"]) if s["first"] == s["last"] else f"{_hm(s['first'])}–{_hm(s['last'])}"
        line = (f"UW confirmed: {s['trades']} trades · {_int(s['contracts'])} contracts · "
                f"{money(s['premium'])} · {share}% {word} · {when}")
        if s.get("oi_change") is not None:
            oi = s["oi_change"]
            line += (f" · next-day OI {'+' if oi >= 0 else '−'}{_int(abs(oi))} "
                     f"({'opening' if oi > 0 else 'closing'})")
        return line
    if status == "not_seen":
        return f"No trade over {money(MIN_PREMIUM)} in UW on this contract at the time of the tweet"
    if status == "pending":
        return "Waiting for the UW check"
    if status == "failed":
        return "Could not get the UW check"
    return ""


def chip(state: dict | None) -> str:
    """``SPY 759C 20.11`` for a parsed contract, else ""."""
    s = state or {}
    if not s.get("occ"):
        return ""
    strike = f"{s['strike']:g}"
    return f"{s['ticker']} {strike}{s['right']} {s['expiry'][8:10]}.{s['expiry'][5:7]}"


def _yaxis(ticks: list[tuple[float, str]], w: float) -> tuple[str, str]:
    """A y axis for a stretched SVG: faint grid lines in the SVG and the labels as HTML to its right (``.ya``, top in
    px), so the text keeps its size at any width."""
    grid = "".join(f'<line class="gr" x1="0" y1="{y}" x2="{w:.0f}" y2="{y}"/>' for y, _ in ticks)
    labels = "".join(f'<span class="ya" style="top:{y:.1f}px">{html.escape(t)}</span>' for y, t in ticks)
    return grid, labels


def chart_svg(state: dict | None, published_at: float) -> str:
    """The card's print chart: one bar a print over time, its height the premium, a buy (ask) above the line and a
    sell (bid) below it, mid prints as short grey ticks, and a dashed line at the tweet. Each bar's ``<title>`` is its
    hover text; the times under it are the chart's two ends. "" when there are no prints."""
    pts = (state or {}).get("pts") or []
    if not pts:
        return ""
    lo = min(min(p[0] for p in pts), published_at)
    hi = max(max(p[0] for p in pts), published_at)
    pad = max(300.0, (hi - lo) * 0.06)
    lo, hi = lo - pad, hi + pad
    top = max(p[2] for p in pts) or 1.0
    w, h, mid = 600.0, 72.0, 36.0

    def x(t):
        return round((t - lo) / (hi - lo) * w, 1)

    bars = []
    for at, size, prem, side in sorted(pts, key=lambda p: p[2]):          # big prints drawn last, on top
        tip = f"{_hm(at)} · {_int(size)} contracts · {money(prem)} · " + {"ask": "ask (buy)", "bid": "bid (sell)",
                                                                          "mid": "mid"}[side]
        if side == "mid":
            bars.append(f'<rect class="pm" x="{x(at) - 1.5}" y="{mid - 4}" width="3" height="8" rx="1.5">'
                        f'<title>{tip}</title></rect>')
            continue
        bh = max(3.0, (mid - 4) * prem / top)
        y = mid - 1 - bh if side == "ask" else mid + 1
        bars.append(f'<rect class="{"pa" if side == "ask" else "pb"}" x="{x(at) - 2}" y="{round(y, 1)}" width="4" '
                    f'height="{round(bh, 1)}" rx="2"><title>{tip}</title></rect>')
    tx = x(published_at)
    grid, labels = _yaxis([(3.0, money(top)), (mid, "0"), (h - 3, money(top))], w)
    return (f'<figure class="xc"><div class="plot"><svg viewBox="0 0 {w:.0f} {h:.0f}" preserveAspectRatio="none" '
            f'role="img" aria-label="The contract\'s trades: buys above, sells below, the dashed line the '
            f'tweet moment">{grid}'
            f'<line class="xb" x1="0" y1="{mid}" x2="{w:.0f}" y2="{mid}"/>'
            f'<line class="xt" x1="{tx}" y1="0" x2="{tx}" y2="{h:.0f}"/>{"".join(bars)}</svg>{labels}</div>'
            f'<figcaption><span>{_hm(lo)}</span><span class="lg"><i class="pa"></i>buy <i class="pb"></i>sell '
            f'<i class="xt"></i>tweet</span><span>{_hm(hi)}</span></figcaption></figure>')


#: The row's verification pill: (class, icon, label, hover text). Icon and word carry it, never the color alone.
_BADGES = {
    "seen": ("ok", "✓", "UW confirmed", "Unusual Whales has a trade on this contract at the time of the tweet"),
    "not_seen": ("no", "✗", "not in UW", f"No trade over {money(MIN_PREMIUM)} in Unusual Whales on this contract "
                                         "at the time of the tweet"),
    "pending": ("wait", "◷", "UW waiting", "Unusual Whales has not been asked yet"),
    "failed": ("warn", "!", "UW failed", "Unusual Whales did not answer in three tries"),
    "no_contract": ("wait", "–", "contract unreadable", "The tweet has no expiry and strike together; it could not "
                                                        "be looked up in UW"),
}
_X_ID = ("id", "✓", "X id", "The time in the tweet's X id matched the time of the mail")


def badge(state: dict | None) -> tuple[str, str, str, str]:
    """Every stored X row passed the X-id time check (``x_lane.status_time``); an option row says what UW found instead."""
    return _BADGES.get((state or {}).get("status"), _X_ID)


def _price(v: float) -> str:
    return f"{v:,.2f}"


def price_at(px: list, at: float) -> float | None:
    """The close of the last bar that started at or before ``at``."""
    got = None
    for t, close in px or []:
        if t > at:
            break
        got = close
    return got


def price_move(state: dict | None, at: float) -> str:
    """``price 712.40 → 714.10 (+0.24%)``: at the tweet and the session's last bar, or "" without bars."""
    px = (state or {}).get("px") or []
    then = price_at(px, at)
    if not px or then is None or px[-1][0] <= at:
        return f"price {_price(then)}" if then else ""
    last = px[-1][1]
    pct = (last / then - 1) * 100
    sign = "+" if pct >= 0 else "−"
    return f"price {_price(then)} → {_price(last)} ({sign}{abs(pct):.2f}%)"


def price_svg(px: list, marks: list[tuple[float, str]]) -> str:
    """A ticker's session as a line of 5-minute closes, regular hours plus any tweet outside them, each tweet a dot on
    the line (``marks``: epoch and hover text). "" without bars."""
    if not px:
        return ""
    day = datetime.fromtimestamp(px[-1][0], NY)
    open_, close = (datetime(day.year, day.month, day.day, h, m, tzinfo=NY).timestamp() for h, m in ((9, 30), (16, 0)))
    lo = min([open_] + [t - 900 for t, _ in marks])
    hi = max([close] + [t + 900 for t, _ in marks])
    pts = [p for p in px if lo <= p[0] <= hi]
    if len(pts) < 2:
        return ""
    lo, hi = pts[0][0], pts[-1][0]
    pmin, pmax = min(p[1] for p in pts), max(p[1] for p in pts)
    span = (pmax - pmin) or 1.0
    w, h, pad = 600.0, 96.0, 8.0

    def x(t):
        return round((t - lo) / ((hi - lo) or 1) * w, 1)

    def y(v):
        return round(pad + (pmax - v) / span * (h - 2 * pad), 1)

    line = " ".join(f"{x(t)},{y(v)}" for t, v in pts)
    step = w / max(1, len(pts) - 1)
    hits = "".join(f'<rect class="hit" x="{round(x(t) - step / 2, 1)}" y="0" width="{round(step, 1)}" height="{h:.0f}">'
                   f'<title>{_hm(t)} · {_price(v)}</title></rect>' for t, v in pts)
    dots = []                                  # HTML over the stretched SVG, so a dot stays round at any width
    for at, tip in marks:
        v = price_at(pts, at)
        if v is not None and lo <= at <= hi + 300:
            dots.append(f'<i class="tw" style="left:{x(min(at, hi)) / w * 100:.2f}%;top:{y(v):.1f}px" '
                        f'title="{html.escape(tip, quote=True)} · {_price(v)}"></i>')
    first, last = pts[0][1], pts[-1][1]
    trend = "up" if last >= first else "down"
    grid, labels = _yaxis([(y(v), _price(v)) for v in (pmax, (pmax + pmin) / 2, pmin)], w)
    return (f'<figure class="xp"><div class="plot"><svg viewBox="0 0 {w:.0f} {h:.0f}" preserveAspectRatio="none" '
            f'role="img" aria-label="The session\'s 5-minute price, the dots the tweet moments">{grid}'
            f'<polyline class="ln {trend}" points="{line}"/>{hits}</svg>{"".join(dots)}{labels}</div>'
            f'<figcaption><span>{_hm(lo)}</span>'
            f'<span class="lg"><i class="tw"></i>tweet</span><span>{_hm(hi)}</span></figcaption></figure>')
