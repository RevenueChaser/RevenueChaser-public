"""One Lifecycle scan (#65): the stored universe, its price history and statements, to the board's payload.

Store only: no provider is asked. ``as_of`` is the newest session the prices store holds in full (SPY's), never later
than the latest complete one, so an evening run before the nightly build shows the day it has, under that day's date.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone

from revenuechaser.core import calendar, funnel, fundamentals_layer, job_control, screen_common
from revenuechaser.core import universe as _universe
from revenuechaser.core.config import to_float
from revenuechaser.core.gics_map import canonical_sector, is_unclassified
from revenuechaser.core.index_registry import annotate_cards
from revenuechaser.core.scan_quality import no_data_payload
from revenuechaser.core.taxonomy import assign_themes
from revenuechaser.module_lifecycle import config, engine
from revenuechaser.rcdata import read

logger = logging.getLogger(__name__)

# ``(key, label, by design)`` in the order a name can leave; a by-design step is the rule, the rest are data gaps.
DROPS = (
    ("excluded_types", "Not an operating company (fund, SPAC, preferred, unit, warrant)", True),
    ("sector_excluded", f"Excluded sector ({', '.join(config.EXCLUDED_SECTORS)})", True),
    ("sector_unknown", "No sector on record", False),
    ("adr_no_cap", "Depositary receipt: no market cap can be computed yet", False),
    ("no_cap", "No market cap on record", False),
    ("cap_range", f"Market cap outside ${config.MIN_MARKET_CAP / 1e6:,.0f}M to ${config.MAX_MARKET_CAP / 1e9:,.0f}B", True),
    ("second_class", "A less traded share class of the same company", True),
    ("no_bars", "No stored daily price", False),
    ("stale_bars", "No price on the board's session (a halt or a gap)", False),
    ("short_bars", f"Fewer than {config.MIN_BARS} daily prices", True),
    ("not_fallen", f"Less than {config.MIN_FALL:.0%} below the peak", True),
    ("paid_out", f"Less than {config.MIN_FALL:.0%} below the peak once dividends are counted", True),
    ("new_low", f"A new low within the last {config.BASE_MONTHS} months", True),
)


def _session(now=None) -> date | None:
    stored = screen_common.bars_reference_session()
    return None if stored is None else min(stored, calendar.latest_complete_session(now))


def _universe_drop(row: dict, excluded: set[str]) -> str | None:
    if row["ticker"] in excluded:
        return "excluded_types"
    sector = canonical_sector(row.get("sector"))
    if not sector or is_unclassified(sector):
        return "sector_unknown"
    if sector in config.EXCLUDED_SECTORS:
        return "sector_excluded"
    cap = to_float(row.get("market_cap"))
    if cap is None:
        return "adr_no_cap" if row.get("security_type") == "adr" else "no_cap"
    return None if config.MIN_MARKET_CAP <= cap <= config.MAX_MARKET_CAP else "cap_range"


def _splits(facts: dict[str, dict]) -> dict[str, list[date]]:
    """Ex-dates of the applied splits, by ticker."""
    by_id = {f["security_id"]: t for t, f in facts.items()}
    out: dict[str, list[date]] = {}
    for a in read.actions(by_id):
        if a["action"] == "split" and a["applied"]:
            out.setdefault(by_id[a["security_id"]], []).append(a["ex_date"])
    return out


def _iso(day) -> str | None:
    return None if day is None else day.isoformat()


def _change(now: float, before: float | None) -> float | None:
    return now / before - 1 if before else None


def build_row(row: dict, facts: dict, records, splits, as_of: date, cik: str | None = None) -> dict:
    """One listed name's payload row; ``cik`` is the spine's, for a company without stored statements."""
    annual, quarterly, meta = records or ([], [], {})
    b = engine.business(annual, quarterly, splits, as_of)
    state = engine.chart(facts)
    close, peak, trough = facts["close"], facts["peak"], facts["trough"]
    return {
        "ticker": row["ticker"], "name": row.get("name") or "", "sector": canonical_sector(row["sector"]),
        "industry": row.get("industry") or "", "themes": assign_themes(row["ticker"]),
        "market_cap": to_float(row["market_cap"]), "price": close,
        "change_1d": _change(close, facts["close_1d"]), "change_1w": _change(close, facts["close_1w"]),
        "column": engine.column(state, b["stage"]), "chart": state, **b,
        "fall_now": close / peak - 1, "fall_trough": trough / peak - 1, "fall_with_dividends": facts["tr_ratio"] - 1,
        "x_trough": close / trough, "base_months": engine.months_between(facts["trough_session"], as_of),
        "peak": peak, "peak_day": _iso(facts["peak_session"]), "trough": trough,
        "trough_day": _iso(facts["trough_session"]), "from_high": close / facts["high252"] - 1,
        "sma150": facts["sma150"], "sma200": facts["sma200"], "sma200_before": facts["sma200_before"],
        "first_day": _iso(facts["first_session"]), "relisted": _iso(facts["relisted"]),
        "spin_off": _iso(facts["spin_off"]), "odd_prints": facts["spikes"], "dollar_volume": facts["dollar_volume"],
        "security_id": facts["security_id"], "cik": meta.get("cik") or cik,
    }


def _one_class(rows: list[dict], facts: dict[str, dict], ciks: dict[str, str]) -> tuple[list[dict], list[str]]:
    """One row a company: of its share classes the one that trades the most dollars, before any price rule is asked. A
    class that hardly trades never stands in for a main class that fails the rule (#3077)."""
    def traded(ticker: str) -> float:
        return (facts.get(ticker) or {}).get("dollar_volume") or 0
    best: dict[str, str] = {}
    for r in rows:
        key = str(ciks.get(r["ticker"]) or r["ticker"])
        if key not in best or traded(r["ticker"]) > traded(best[key]):
            best[key] = r["ticker"]
    keep = set(best.values())
    return [r for r in rows if r["ticker"] in keep], [r["ticker"] for r in rows if r["ticker"] not in keep]


def _steps(total: int, dropped: dict[str, list[str]], shown: int) -> list[dict]:
    steps = [funnel.step("universe", "Universe, all stored names", total, "start")]
    for key, label, by_design in DROPS:
        names = sorted(dropped.get(key, []))
        if names:
            steps.append(funnel.step(key, label, len(names), "drop", by_design=by_design,
                                     tickers=names[:funnel.MAX_TICKERS]))
    steps.append(funnel.step("listed", "Listed on the board", shown, "result"))
    return steps


def _payload(rows: list[dict], steps: list[dict], *, as_of: date | None, checked: int = 0, outage: bool = False) -> dict:
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data_as_of": _iso(as_of), "selection_version": config.SELECTION_VERSION, "no_data": False,
        "checked": checked, "prices_outage": outage,
        "counts": {c: sum(1 for r in rows if r["column"] == c) for c in engine.COLUMNS},
        "stages": {s: sum(1 for r in rows if r["stage"] == s) for s in engine.STAGES},
        "funnel_steps": steps, "rows": rows,
    }


def run_scan(now=None) -> dict:
    """The board's payload. ``checked`` is the number of names whose price history was read; ``prices_outage`` says that
    too many of them had no price on the session to trust the day (a frozen record must refuse it)."""
    universe, _ = _universe.universe_with_stats()
    as_of = _session(now)
    if not universe:
        return {**no_data_payload(_payload([], [], as_of=as_of), "no_universe_stored"),
                "no_data_message": "No stored list of companies could be read. The nightly build brings it."}
    if as_of is None:
        return {**no_data_payload(_payload([], [], as_of=None), "no_prices_stored"),
                "no_data_message": "No stored daily prices yet. The nightly build brings them."}
    excluded = _universe.excluded_tickers()
    dropped: dict[str, list[str]] = {}
    asked = []
    for row in universe:
        reason = _universe_drop(row, excluded)
        if reason:
            dropped.setdefault(reason, []).append(row["ticker"])
        else:
            asked.append(row)

    facts: dict[str, dict] = {}
    for i in range(0, len(asked), config.CHUNK):
        job_control.checkpoint()
        facts.update(read.peak_facts([r["ticker"] for r in asked[i:i + config.CHUNK]], as_of))
    ciks = {str(r["ticker"]).upper(): r["cik"] for r in read.identity([r["ticker"] for r in asked])}
    companies, second = _one_class(asked, facts, ciks)
    if second:
        dropped["second_class"] = second
    fallen = []
    for row in companies:
        reason = engine.price_drop(facts.get(row["ticker"]), as_of)
        if reason:
            dropped.setdefault(reason, []).append(row["ticker"])
        else:
            fallen.append(row)
    missing = len(dropped.get("stale_bars", [])) + len(dropped.get("no_bars", []))
    outage = missing > config.OUTAGE_SHARE * len(companies)

    names = [r["ticker"] for r in fallen]
    records = fundamentals_layer.records_many(names, config.ANNUAL_YEARS, config.QUARTERS) if names else {}
    splits = _splits({t: facts[t] for t in names})
    rows = [build_row(r, facts[r["ticker"]], records.get(r["ticker"]), splits.get(r["ticker"], ()), as_of,
                      ciks.get(r["ticker"])) for r in fallen]
    rows.sort(key=engine.order)
    annotate_cards(rows)
    logger.info("lifecycle: %d of %d names listed as of %s", len(rows), len(universe), as_of)
    return _payload(rows, _steps(len(universe), dropped, len(rows)), as_of=as_of, checked=len(asked), outage=outage)
