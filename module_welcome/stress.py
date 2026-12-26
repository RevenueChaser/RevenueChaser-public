"""Cross-asset derivatives stress (RC-public #64, slice 2): one block of the Welcome board's v2 market part.

avo, 7 Dec 2026 12:13 Amsterdam (card answer): "Welcome v2'de tek blok". The formula is issue 64's V1, checked in
slice 1 against the K6 report of 2026-08-15 (composite 0.40, Low): the positions of 2026-08-11 give 0.393.

- Per contract, ``net = long - short`` of the group the leg reads (TFF leveraged money, Disaggregated managed
  money), futures only, one row per week: its newest positions date (the CFTC reports
  two a week since 14 Dec 2026, #3020).
- ``level_z = (net - mean) / std`` over the ``window_weeks`` rows ending with and including that week (sample std).
- A leg is the median of ``abs(level_z)`` over its contracts on the newest week **all** of them carry; the composite
  is the legs' weighted sum. Magnitude, not direction: a risk regime, not a signal.
- A leg that is missing, too short for the window, or older than the need's own ``max_lag`` (``market.cot_stress``
  in the catalog, the one owner of a freshness number) makes the regime ``DEGRADED`` and the composite ``None``:
  never a normal-looking number (issue 64, "No silent fallback").

The contracts, the thresholds, the weights and the window are ``rules_v2.yaml``: v1 plus the futures it lacked, fixed
before any value of the wider set was computed. The need names the same contracts (a test holds the two together).
Store-only: the rows come from the market serving file through the need, nothing here fetches and nothing is written to
the board's file.
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from pathlib import Path

from revenuechaser.rcdata import needs

logger = logging.getLogger(__name__)

NEED = "market.cot_stress"
#: The rules version the block is scored with. ``rules_v1.yaml`` stays as the registered record and the benchmark.
VERSION = "v2"
#: v1's contracts by report: its file names none, it took whatever the need held, which was these four.
V1_CONTRACTS = {"tff": ("042601", "043602", "020601"), "disagg": ("067651",)}
DEGRADED = "DEGRADED"
SOURCE = "CFTC Commitments of Traders, futures only (TFF leveraged money; Disaggregated managed money)"
#: Calendar days read back: the window's weeks plus a margin for a missed or late week.
_MARGIN_WEEKS = 26


def rules(version: str = VERSION) -> dict:
    """The versioned rules. JSON-form YAML, so the standard library reads it (see the file's own note)."""
    return json.loads(Path(__file__).with_name(f"rules_{version}.yaml").read_text(encoding="utf-8"))


def contracts(leg: dict) -> list[str]:
    """The contract codes a leg of the rules is scored over; every one of them is required."""
    return list(leg.get("contracts", V1_CONTRACTS[leg["report"]]))


def regime(composite: float | None, rule: dict) -> str:
    """The regime word of a composite; ``DEGRADED`` when there is no composite."""
    if composite is None:
        return DEGRADED
    for r in rule["regimes"]:
        if r["below"] is None or composite < r["below"]:
            return r["regime"]
    raise ValueError("rules: the last regime must have no upper bound")


def _nets(rows: list[dict]):
    """``{report: DataFrame}``, one column per contract code, one row per positions date, value ``long - short``.

    The table is keyed on the source as well, so the newest fetch of a ``(series, date)`` wins, as in the build.
    """
    import pandas as pd
    if not rows:
        return {}
    df = pd.DataFrame([r for r in rows if r.get("value") is not None])
    if df.empty:
        return {}
    df = df.sort_values("fetched_at" if "fetched_at" in df else "series_id")
    parts = df["series_id"].str.split(":", expand=True)
    df["report"], df["code"] = parts[1], parts[2]
    df["sign"] = parts[3].str.contains("_long").map({True: 1.0, False: -1.0})
    df = df.drop_duplicates(["series_id", "obs_date"], keep="last")
    df["obs_date"] = pd.to_datetime(df["obs_date"])
    df["signed"] = df["value"].astype(float) * df["sign"]
    out = {}
    for report, g in df.groupby("report"):
        # min_count=2: a date with only the long or only the short side is no net, never a one-sided number.
        net = g.pivot_table(index="obs_date", columns="code", values="signed", aggfunc="sum").sort_index()
        both = g.pivot_table(index="obs_date", columns="code", values="signed", aggfunc="count").sort_index()
        out[report] = net.where(both == 2)
    return out


def legs(rows: list[dict], rule: dict) -> list[dict]:
    """Each leg of the rules: its z, its as-of week and each contract's signed ``level_z`` on that week (``None`` for
    a contract that is missing or short)."""
    import pandas as pd
    window = int(rule["window_weeks"])
    nets = _nets(rows)
    out = []
    for leg in rule["legs"]:
        wide = nets.get(leg["report"])
        item = {"leg": leg["leg"], "label": leg["label"], "what": leg["what"], "weight": leg["weight"],
                "z": None, "as_of": None, "contracts": []}
        if wide is not None and not wide.empty:
            # A named contract with no row is an empty column, so the leg has no z: never a median over fewer.
            wide = wide.reindex(columns=contracts(leg))
            # The window counts weeks, so a week with two reports is one row (#3020): its newest with every contract,
            # else its newest. The complete rows stand last, so ``tail`` takes one of them where the week has any.
            both = pd.concat([wide, wide.dropna()])
            wide = both.groupby(both.index.to_period("W")).tail(1).sort_index()
            z = (wide - wide.rolling(window, min_periods=window).mean()) / wide.rolling(
                window, min_periods=window).std(ddof=1)
            med = z.abs().median(axis=1, skipna=False).dropna()
            if not med.empty:
                day = med.index[-1]
                item.update(z=round(float(med.iloc[-1]), 4), as_of=day.date().isoformat(),
                            contracts=[{"code": c, "z": round(float(z.loc[day, c]), 4)} for c in wide.columns])
            else:
                # Too short for the window, or a contract missing: the newest net week, so the block shows how old;
                # no net week at all (one side of every contract stored) leaves as_of None.
                dated = wide.dropna(how="all")
                if not dated.empty:
                    day = dated.index[-1]
                    item.update(as_of=day.date().isoformat(), contracts=[
                        {"code": c, "z": None if pd.isna(z.loc[day, c]) else round(float(z.loc[day, c]), 4)}
                        for c in wide.columns])
        out.append(item)
    return out


def stress_part(rows: list[dict], reference: date, rule: dict | None = None) -> dict | None:
    """The block's part from the need's rows, judged against ``reference`` (the session the answer counted from).

    ``None`` when no row is stored at all (a widget with nothing stored has no part); ``DEGRADED`` with no composite
    when any leg is missing, short or stale.
    """
    rule = rule or rules()
    if not rows:
        return None
    spec = needs.NEEDS[NEED]
    items = legs(rows, rule)
    reasons = []
    for item in items:
        if item["as_of"] is None:
            item["stale"] = True
            reasons.append(f"{item['label']}: no rows")
            continue
        try:
            lag = needs.lag_in(spec.max_lag_unit, date.fromisoformat(item["as_of"]), reference)
        except ValueError:      # a day outside the calendar's holiday table: the lag cannot be counted, so stale
            lag = None
        item["stale"] = lag is None or lag > spec.max_lag
        if item["z"] is None:
            short = ", ".join(c["code"] for c in item["contracts"] if c["z"] is None)
            reasons.append(f"{item['label']}: {short} missing or with fewer than {rule['window_weeks']} weeks")
        elif item["stale"]:
            reasons.append(f"{item['label']}: positions of {item['as_of']} are older than {spec.max_lag} "
                           f"{spec.max_lag_unit}")
    composite = None if reasons else round(sum(i["weight"] * i["z"] for i in items), 4)
    dated = [i["as_of"] for i in items if i["as_of"]]
    return {"as_of": min(dated) if dated else None, "reference": reference.isoformat(),
            "source": SOURCE, "rules_version": rule["version"], "window_weeks": rule["window_weeks"],
            "composite": composite, "regime": regime(composite, rule), "degraded_reasons": reasons,
            "regimes": rule["regimes"], "legs": items,
            "note": "Size of speculative positioning against its own two years, not its direction: a risk regime, "
                    "not a signal."}


def part(day: date) -> dict | None:
    """The block's part for ``day`` (New York): the need's rows over the window, then :func:`stress_part`.

    An unreadable need is no part, the way the other widgets treat it: the board keeps rendering.
    """
    rule = rules()
    start = day - timedelta(weeks=int(rule["window_weeks"]) + _MARGIN_WEEKS)
    try:
        ans = needs.ask(NEED, as_of=day, start=start, end=day)
    except Exception as exc:  # noqa: BLE001 - the stress block not answering must not stop the other parts
        logger.warning("welcome stress: %s could not be read: %s", NEED, exc)
        return None
    return stress_part(ans.rows, ans.freshness.get("reference") or day, rule)
