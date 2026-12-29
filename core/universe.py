"""The shared classification universe — one ticker set for every board.

Co-movement, Value Chain and Relatedness must all read the *same* set so a ticker
present in one board is present in all (and `company_profile` can join them per
ticker). The single source of truth is the identity spine; this module is the only
place the membership rule lives.

The rule has two parts:

* **the membership** — avo's own list, the live spine's `my_universe` (avo, 5 Nov
  2026), the same list the prices store keeps since #417; where the spine holds no
  such table, the older rule it replaced: the spine's Tiers A and B (avo, 29 Oct
  2026). There is no market-cap floor either way: `mc_min` defaults to 0, so every
  member is kept, NULL-cap names included. A caller that wants a floor of
  its own still passes one (`--floor`, the Co-movement setting);
* **the security type is data, not a cut** (avo, 30 Oct 2026, PR 2) — the universe
  is its membership whole, funds, ETFs, SPACs, preferreds, warrants and units included.
  A board that screens operating companies asks for them (`operating_only=True`): the
  names the identity master types as `identity.types.EXCLUDED_TYPES` (Identity R4,
  #87) leave that board's set at every cap. A ticker with no master row, a NULL type,
  or a type that is not excluded (`unknown`, `other`, ...) stays even then: an untyped
  name is never hidden, only counted (`unknown_type`). Each board's default is
  `BOARD_OPERATING_ONLY`, the set it read before PR 2.

The types come from the spine alone (#860: the old `security_master` is gone).
`_security_types` is the one seam for them.

**The source** (build plan PR 5; the only one since #642 PR 6): the identity spine through ``rcdata.read``. The
members are avo's ``my_universe`` list (the spine's listed names, Tier A and B, where it holds no list), with the
spine's name, sector, industry and security type, and the same two-part rule applied to them. A fund the list took
from the spine's ``etf`` table has no ``security`` row; its row is the list's own, typed ``etp`` (#2163, ``_list_only``); the market cap and
price come from the prices store (PR 7, ``rcdata.read.latest_market``) only (#860). The index badges of ``filter_fields`` come
from the spine's current membership (``index_registry``). No spine file reads as no names; ``source_state`` says why.
"""
from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING

from .identity.types import EXCLUDED_TYPES, OPERATING_TYPES

if TYPE_CHECKING:
    from .gics_map import GicsPath

#: The tiers the old rule reads (avo, 29 Oct 2026), used when the spine holds no ``my_universe`` list.
LISTED_TIERS = ("A", "B")
#: Every tier, read when avo's list decides: it may name a Tier D company (no exchange in the SEC file), and the
#: list is then the only filter.
ALL_TIERS = ("A", "B", "C", "D")

# No market-cap floor (avo, 29 Oct 2026): membership is the whole limit, and nothing else.
# The parameter stays, so a caller can still ask for a floor of its own; 0 keeps NULL-cap names too.
DEFAULT_MC_MIN = 0.0

# The boards' universe is the spine's (#642 PR 6: ``RC_UNIVERSE_SOURCE`` and the old ``equity_universe`` path are gone).
SPINE = "spine"
logger = logging.getLogger(__name__)

UNIVERSE_META_KEY = "__meta__"

# Each board's type filter default (PR 2, the plan's table): True screens operating companies only (the set the
# board read before PR 2), False the whole A+B universe. A board with an editable setting (``OPERATING_ONLY`` in
# ``core.board_settings``) reads this as its default; the others pass it as they call. Every board whose own record
# names ``identity.universe`` (its ``READS``, or its planned reads) has an entry, so a default is a decision, never
# the ``.get`` fallback (a test pins it). It used to be read off the Settings inventory's ``equity_universe`` rows,
# a table #860 removed (#642 N1).
BOARD_OPERATING_ONLY = {
    "module_fundamentals": True,
    "module_swing_potential": True,
    "module_asymmetric_growth": True,
    "module_relatedness": True,
    "module_value_chain": True,
    "module_financials": True,       # the comps peer ladder reads balance sheets
    "module_oipd": True,
    "module_lifecycle": True,        # a fund or a SPAC has no fallen business to read
    "module_chart_setups": True,     # a chart rule about a company's news and buyers, not a fund's
    "module_comovement": False,      # return correlation means something for ETFs too
    "module_sec_13f": False,         # 13F holdings hold ETFs
    "module_sector_rotation": False,  # it screens its own sector ETF list, so a type cut would remove its subject
}

# The excluded types, grouped into the funnel rows boards show for them:
# ``(count key, row label, types)``. Disjoint, and together exactly EXCLUDED_TYPES
# (a test pins it), so a new excluded type cannot be added without a funnel row.
TYPE_GROUPS = (
    ("funds_etfs", "Funds / ETFs", frozenset({"cef", "etp"})),
    ("spacs", "SPACs", frozenset({"spac"})),
    ("other_securities", "Preferred / warrants / units",
     frozenset({"preferred", "warrant", "unit"})),
)


def source_state() -> dict:
    """``{requested, effective, reason, variable}`` of the universe source: always the spine since #642 PR 6.
    ``reason`` says why it gives no rows, if it does not: no ``spine.duckdb`` yet, or ``spine/security``'s newest
    check that is not a skip did not build it (changed or unchanged)."""
    from ..rcdata import ops, serving
    reason = None
    if not serving.live_path(SPINE).exists():
        reason = "no spine.duckdb yet"
    else:
        last = ops.latest_unskipped_check("spine/security")
        if last is None:
            reason = "spine/security has not built yet"
        elif last["result"] not in ("changed", "unchanged"):
            reason = f"spine/security's last check {last['result']}"
    return {"requested": SPINE, "effective": SPINE, "reason": reason, "variable": None}


def universe_source() -> str:
    """``"spine"``: the one source the boards read (#642 PR 6)."""
    return SPINE


def spine_provenance() -> dict | None:
    """The spine the boards read: ``{built_at, source_as_of}``, or None while there is no spine file.

    ``built_at`` is when the live ``spine.duckdb`` was built (its swap, ``YYYY-MM-DD HH:MM UTC``), from the file itself:
    any dataset of the kind rebuilds the whole file, so ``spine/security``'s own check can read "unchanged" for the
    build that made it (real-data check, PR 6). ``source_as_of`` is the day of the SEC file in it. A value the file
    does not hold is None."""
    import duckdb
    from datetime import datetime, timezone
    from ..rcdata import serving
    if not serving.live_path(SPINE).exists():
        return None
    built = as_of = None
    try:
        con = serving.open_read(SPINE)
    except (serving.ServingFileMissing, duckdb.Error):  # no file, or one DuckDB cannot open: never fail a header
        return {"built_at": None, "source_as_of": None}
    try:
        built = con.execute(f"SELECT max(built_at) FROM {serving.VERSION_TABLE}").fetchone()[0]
        as_of = con.execute("SELECT max(source_as_of) FROM security").fetchone()[0]
    except duckdb.Error:  # a file without the table: say less, never fail a board header
        pass
    finally:
        con.close()
    return {"built_at": (datetime.fromtimestamp(built, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                         if built is not None else None),
            "source_as_of": as_of.isoformat() if as_of is not None else None}


def _universe_ids() -> list[dict]:
    """The spine rows the universe is made of: avo's own list where the live spine holds one (every tier it
    names), else the spine's Tiers A and B whole.

    Its own function so that ``has_universe`` asks the same question as ``_spine_universe`` (Fable review of
    PR 6): the gate used to test Tiers A and B alone, so a list naming only a Tier C or D name left the
    "Loading universe…" gate closed over a board that had rows. A list member with no ``security`` row comes from
    the list itself (``_list_only``, #2163).
    """
    from . import spine_reads
    kept = spine_reads.my_universe_tickers()
    ids = spine_reads.universe(LISTED_TIERS if kept is None else ALL_TIERS)
    if kept is None:
        return ids
    return sorted([r for r in ids if r["ticker"] in kept] + _list_only(), key=lambda r: r["ticker"])


def _list_only() -> list[dict]:
    """The funds of avo's list that the spine has no ``security`` row for (#2163): the list takes ETFs from the
    spine's ``etf`` table, which holds funds ``security`` does not (VOO, IVV, QQQ). Each in the ``security`` row's
    shape, typed ``etp``, the spine's word for a fund (the list writes ``etf``, which ``EXCLUDED_TYPES`` does not
    hold), so an operating-only board still leaves it out. Only fund kinds: any other name with no ``security`` row
    stays out (step 0 found none). [] without a list."""
    from . import spine_reads
    from ..rcdata.build.spine.my_universe import FUNDS
    if spine_reads.my_universe_tickers() is None:
        return []
    listed = {r["ticker"] for r in spine_reads.universe(ALL_TIERS)}
    return [{"ticker": r["ticker"], "name": r.get("name") or "", "security_type": "etp",
             "kind": r.get("kind")}
            for r in spine_reads.my_universe() if r.get("ticker") and r["ticker"] not in listed
            and r.get("kind") in FUNDS]


def _stock_filter_active(board: str | None) -> bool:
    """Whether the per-board stock filter switch is on; a switch store that cannot answer reads as off."""
    if not board:
        return False
    try:
        from ..rcdata import ops
        return bool(ops.stock_filter_on(board))
    except Exception:  # noqa: BLE001 - a switch read never fails a board render
        logger.debug("stock filter switch read failed for %r", board, exc_info=True)
        return False


def stock_filter_caught() -> set[str]:
    """The stock tickers avo's list marks as failing the stock filter (``stock_filter_pass`` is False).

    Only ``kind == "stock"`` rows with an explicit False flag: funds, trusts and rows whose flag is NULL are never
    caught. The list is read through ``spine_reads`` (cached per spine file); no switch is consulted here.
    """
    from . import spine_reads
    if spine_reads.my_universe_tickers() is None:
        return set()
    return {r["ticker"] for r in spine_reads.my_universe()
            if r.get("ticker") and r.get("kind") == "stock" and r.get("stock_filter_pass") is False}


def _spine_universe(board: str | None = None) -> list[dict]:
    """The universe rows: identity from ``rcdata.read``; market cap and price from the prices store
    (``read.latest_market``), NULL where it has none; ``quote`` is always None (the old quote table is gone, #860).
    The cap is the issuer's (every listed common class, no preferred, note or warrant: #2987), a fund's its own: one
    trust's CIK files many funds. ``class_cap`` is the share class's own, for a sum over tickers (:func:`by_class`).
    No spine file yet: no rows.

    **Which names.** avo's own list when the live spine holds one (``my_universe``, the same list the prices store
    keeps since #417): every tier it names, the list alone. Without that table -- a spine built before schema 5 --
    the old rule, the spine's Tiers A and B whole. The list is read once a render
    (``spine_reads.my_universe_tickers``), and every caller below goes through this function, so the boards, the
    funnel of ``universe_counts`` and the peer ladder can never read different sets.

    **Stock filter.** With ``board`` given and its ``stock-filter-<board>`` switch on, a ``kind == "stock"`` row
    whose list row has ``stock_filter_pass is False`` is dropped; funds, trusts and a NULL flag stay. ``board=None``
    drops nothing (the wide universe the filters and health checks read). The switch is checked per call, never
    memoized; a switch read error reads as off.
    """
    from . import spine_reads
    ids = _universe_ids()
    if not ids:
        return []
    listed_kinds = None
    caught = stock_filter_caught() if _stock_filter_active(board) else set()
    if spine_reads.my_universe_tickers() is not None:
        listed_kinds = {r["ticker"]: r.get("kind") for r in spine_reads.my_universe() if r.get("ticker")}
    latest = spine_reads.latest_market(r["ticker"] for r in ids)
    out = []
    for r in ids:
        n = latest.get(r["ticker"]) or {}
        cap = n.get("market_cap") if r.get("security_type") in EXCLUDED_TYPES else n.get("issuer_market_cap")
        kind = listed_kinds.get(r["ticker"]) if listed_kinds is not None else None
        if kind is None:
            kind = "etf" if r.get("security_type") in EXCLUDED_TYPES else "stock"
        if kind == "stock" and r["ticker"] in caught:
            continue
        out.append({"ticker": r["ticker"], "market_cap": cap, "class_cap": n.get("market_cap"),
                    # The cap that belongs to the company's own net income and equity (#3321): without an Up-C's units.
                    "income_cap": cap and cap - (n.get("partner_market_cap") or 0),
                    "price": n.get("price"), "quote": None,
                    "name": r.get("name") or "", "sector": r.get("sector") or "",
                    "industry": r.get("industry") or "", "industry_group": None, "sub_industry": None,
                    "ggroup": r.get("ggroup") or None, "gind": r.get("gind") or None,
                    "gsubind": r.get("gsubind") or None, "security_type": r.get("security_type"),
                    "kind": kind,
                    # Where the business is (ISO alpha-2, spine 10): Compustat's own country, else the SEC
                    # business address. None is unknown, never "not US" (``build/spine/security.bridge_country``).
                    "country": r.get("country") or None})
    return out


def _at_floor(cap, mc_min: float) -> bool:
    """The one cap rule: ``COALESCE(market_cap, 0) >= mc_min``.

    ``_by_cap`` (the universe) and ``universe_counts`` (the funnel) both ask through this, so the funnel can never
    report a different set than the boards read. It matters at ``mc_min`` 0, the default since the floor went: a
    NULL cap reads as 0 and the name is kept, where the old funnel counted it out as ``no_market_cap``.
    """
    return (cap or 0) >= mc_min


def _by_cap(rows: list[dict], mc_min: float) -> list[dict]:
    """``COALESCE(market_cap, 0) >= mc_min ORDER BY market_cap DESC`` (NULLs last), as the store query does."""
    kept = [r for r in rows if _at_floor(r.get("market_cap"), mc_min)]
    return sorted(kept, key=lambda r: (r.get("market_cap") is None, -(r.get("market_cap") or 0), r["ticker"]))


def _security_types() -> dict[str, str]:
    """``ticker -> security_type`` from the spine; ``{}`` when it has none (no type filter). Every type decision
    below derives from this one function.
    """
    from . import spine_reads
    rows = [r for r in spine_reads.identity_all() if r.get("ticker")]
    spine = {r["ticker"]: r["security_type"] for r in rows}
    for r in _list_only():                             # a security row's type wins, a NULL one does not
        if spine.get(r["ticker"]) is None:
            spine[r["ticker"]] = r["security_type"]
    return spine


def excluded_tickers() -> set[str]:
    """Tickers whose identity-master type is excluded, at any market cap."""
    return {t for t, ty in _security_types().items() if ty in EXCLUDED_TYPES}


def classification_universe(mc_min: float = DEFAULT_MC_MIN, *, operating_only: bool = False,
                            kinds=(), board: str | None = None) -> list[str]:
    """The universe's tickers (every member, every type) with ``COALESCE(market_cap, 0) >= mc_min``.

    Cap-descending. ``operating_only=True`` (a board that screens operating companies) drops the names whose
    identity-master type is excluded (``identity.types.EXCLUDED_TYPES``); untyped names stay. ``kinds`` (the
    spine's ``stock`` / ``etf`` / ``trust``) keeps only those kinds when given. ``board`` applies that board's
    stock filter switch (``core.universe._spine_universe``); None is the wide universe.
    """
    excluded = excluded_tickers() if operating_only else set()
    wanted_kinds = set(kinds)
    return [r["ticker"] for r in _by_cap(_spine_universe(board=board), mc_min)
            if r["ticker"] not in excluded and not (operating_only and r.get("security_type") in EXCLUDED_TYPES)
            and not (wanted_kinds and r.get("kind") not in wanted_kinds)]


def classification_universe_rows(mc_min: float = DEFAULT_MC_MIN, *, operating_only: bool = False,
                                 kinds=(), board: str | None = None) -> list[dict]:
    """The ``classification_universe`` slice with the columns a board needs, not just the ticker.

    Same floor, same type filter and same cap-descending order as :func:`classification_universe`; one row per
    name: ``ticker``, ``market_cap``, ``sector`` (the stored label, not normalised), ``industry`` and
    ``security_type`` (the type seam's, None for an untyped name: the data a board filters on, PR 2), and the spine's
    GICS codes ``ggroup`` / ``gind`` / ``gsubind`` (K6; Compustat's only, None on a manual or SIC row). FIN-3's
    comps peer ladder is the reader; it ranks on ``industry`` then ``sector`` and never on the codes (pinned by
    ``test_the_ladder_ignores_the_finer_gics_codes``).

    The old ``industry_group`` / ``sub_industry`` names stay absent: the codes are the finer levels.
    """
    rows = _by_cap(_spine_universe(board=board), mc_min)
    types = _security_types()
    wanted_kinds = set(kinds)
    return [{"ticker": r["ticker"],
             "market_cap": r.get("market_cap"),
             "sector": r.get("sector") or "",
             "industry": r.get("industry") or "",
             "ggroup": r.get("ggroup"), "gind": r.get("gind"), "gsubind": r.get("gsubind"),
             "security_type": types.get(r["ticker"])}
            for r in rows if not (operating_only and (types.get(r["ticker"]) in EXCLUDED_TYPES
                                                      or r.get("security_type") in EXCLUDED_TYPES))
            and not (wanted_kinds and r.get("kind") not in wanted_kinds)]


def universe_counts(mc_min: float = DEFAULT_MC_MIN, *, board: str | None = None) -> dict:
    """The universe funnel every board states: all caps, the floor slice, the types.

    ``scanned_total`` is the whole spine (the "Scanned Universe" number, the same
    on every board). A NULL market cap is counted apart, never as "below floor",
    so a missing cap is visible instead of silently shrinking the slice.

    Only names at or above the floor are split by type, so no name is counted
    twice::

        scanned_total        = below_floor + no_market_cap + floor_total
        floor_total          = funds_etfs + spacs + other_securities + operating_total
        classification_total = floor_total

    The type groups are the slice's **type mix**, not names left out (PR 2: the universe is A+B whole).
    ``classification_total`` is what the boards read (``len(classification_universe(mc_min))``) and
    ``operating_total`` what an operating-only board reads (``operating_only=True``), at every ``mc_min``:
    both ask through ``_at_floor``, so the funnel's last lines and the universe are the same sets.
    A NULL cap counts as 0, so at ``mc_min`` 0 — the default since the floor went — such a name is kept and
    ``no_market_cap`` is 0; above 0 it is out, and ``no_market_cap`` says how many were left out that way.
    ``unknown_type`` counts, among the
    kept names, those whose type is not an operating type (no master row, NULL,
    ``unknown``, ``other``): kept, but their type is not established.

    With ``board`` and its stock filter switch on, the counts are of the post-filter universe and
    ``stock_filter_caught`` is the number of caught stocks dropped from the floor slice; with the switch off (or no
    board) no such key is added and the funnel is unchanged.
    """
    spine = _spine_universe(board=board)
    caps = [x.get("market_cap") for x in spine]
    r = {"n": len(spine), "ok": sum(1 for c in caps if _at_floor(c, mc_min)),
         "low": sum(1 for c in caps if c is not None and c < mc_min),
         "nocap": sum(1 for c in caps if c is None and not _at_floor(c, mc_min))}
    at_floor = [x for x in spine if _at_floor(x.get("market_cap"), mc_min)]
    floor_total = int(r.get("ok") or 0)

    types = _security_types()
    group_n = {key: 0 for key, _label, _types in TYPE_GROUPS}
    unknown_type = 0
    for row in at_floor:
        ty = types.get(row["ticker"])
        group = next((key for key, _label, members in TYPE_GROUPS if ty in members), None)
        if group:
            group_n[group] += 1
        elif ty not in OPERATING_TYPES:
            unknown_type += 1
    out = {"scanned_total": int(r.get("n") or 0),
           "floor_total": floor_total,
           **group_n,
           "classification_total": floor_total,
           "operating_total": floor_total - sum(group_n.values()),
           "unknown_type": unknown_type,
           "below_floor": int(r.get("low") or 0),
           "no_market_cap": int(r.get("nocap") or 0),
           "floor": mc_min}
    if _stock_filter_active(board):
        unfiltered = _spine_universe()
        at_floor_unfiltered = sum(1 for x in unfiltered if _at_floor(x.get("market_cap"), mc_min))
        out["stock_filter_caught"] = at_floor_unfiltered - floor_total
    return out


def has_universe() -> bool:
    """Whether the universe the boards read holds any name, asked of the same rows the boards get
    (``_universe_ids``). Opus review M1 (PR 6): the "Loading universe…" gate and AG's no-card Refresh asked the old
    table directly, which is empty under the spine."""
    return bool(_universe_ids())


def has_market_caps() -> bool:
    """Whether any listed name has a market cap (``_spine_universe``)."""
    return any(r.get("market_cap") is not None for r in _spine_universe())


def load_cached_universe(board: str | None = None) -> list[dict]:
    rows = _spine_universe(board=board)
    out = []
    for r in rows:
        rec = {
            "ticker": r["ticker"],
            "market_cap": r.get("market_cap"),
            "class_cap": r.get("class_cap"),
            "income_cap": r.get("income_cap"),
            "sector": r.get("sector") or "",
            "price": r.get("price"),
            "name": r.get("name") or "",
            "industry": r.get("industry") or "",
            "industry_group": r.get("industry_group") or "",
            "sub_industry": r.get("sub_industry") or "",
            "quote": r.get("quote"),
            "security_type": r.get("security_type"),
            # The spine's country of the business (spine 10), the non-US test's input on Asymmetric Growth:
            # None where neither Compustat nor the SEC header places the name, which is unknown, not "not US".
            "country": r.get("country"),
        }
        if isinstance(rec["quote"], str):
            try:
                rec["quote"] = json.loads(rec["quote"])
            except (json.JSONDecodeError, TypeError):
                rec["quote"] = {}
        out.append(rec)
    return out


def by_class(rows: list[dict]) -> list[dict]:
    """The rows with ``market_cap`` the share class's own, for a board that adds caps up: with the issuer's cap on
    each ticker GOOG and GOOGL count Alphabet twice (#3047). ``rcdata.read.latest_market`` reads both caps off rows
    that have the class's own, so a row with an issuer cap has a class cap too; a row without one is left as it is."""
    return [{**r, "market_cap": r["class_cap"]} if r.get("class_cap") is not None else r for r in rows]


def universe_with_stats(*_args, board: str | None = None, **_kwargs) -> tuple[list[dict], dict]:
    """``(load_cached_universe(board=board), stats)``: the screeners' universe and the funnel's stats about it,
    never a fetch.

    It takes the place of the old Yahoo universe pull (``core/universe_fetch``, gone with the old store, #860), whose
    other arguments the callers still pass and this ignores: the universe is the spine's, built by the builder.
    ``board`` applies that board's stock filter switch.
    """
    rows = load_cached_universe(board=board)
    return rows, {"raw_total": len(rows), "out_of_universe": None, "cached": True, "partial": False,
                  "empty_store": not rows, "universe_generated_at": None, "universe_refreshed_by": None}


_SUFFIX_RE = re.compile(r"\s+\(\d+\)$")
# The GICS sector spellings the Morningstar names replaced (#266); stored theme runs may still label a coarse theme so.
_LEGACY_GICS_SECTORS = frozenset({"information technology", "consumer discretionary", "consumer staples",
                                  "financials", "health care", "materials"})
# The id suffix of a sector coarse theme (``<run>:sec-<slug>``, ``module_relatedness.themes.sector_coarse_id``, #108):
# its coarse level IS the sectors, so ``theme_catalog`` keeps those names.
SECTOR_COARSE_PREFIX = "sec-"


def current_theme_run(strict: bool = False) -> str | None:
    """The id of the pinned (``is_current``) Relatedness theme run, or None (none pinned, or a fresh store).

    The one lookup (C23): ``module_relatedness.themes.current_run_id`` and the filter fields use it. A filter
    never breaks a board, so a failed read is None; ``strict=True`` (the Relatedness guards that refuse to
    rebuild or prune the current run) lets the error through instead of reading as "no current run"."""
    from revenuechaser.module_relatedness.store_reads import pinned_run_id
    try:
        return pinned_run_id()
    except Exception:  # noqa: BLE001 - table absent on a fresh store
        if strict:
            raise
        return None


def theme_catalog(run: str | None = None) -> dict[str, dict]:
    """``theme_id -> {label, level, parent}`` for the pinned Relatedness run (or ``run``, when the caller
    already looked it up).

    The one Theme vocabulary for every board's filter (ADR-2); legacy keyword
    themes are not part of it (decision C-D1). Until the themes are regenerated
    (filters plan T1–T3), two display fixes stop the harm the user saw
    ("Financials (2)", "Health Care (4)"):

    * a coarse theme labelled with a sector name reads as its largest medium
      child instead — a theme that just repeats the Sector filter adds nothing.
      A run built with sector coarses (ids ``<run>:sec-<slug>``, #108 card
      "Sektörden coarse") keeps its sector names: there the coarse level is
      the sectors by design;
    * a " (n)" disambiguation suffix is dropped when the bare label is unique
      at its level.
    """
    from .gics_map import SECTORS_11, UNCLASSIFIED

    run = run or current_theme_run()
    if not run:
        return {}
    from revenuechaser.module_relatedness.store_reads import catalog_rows
    try:
        rows = catalog_rows(run)
    except Exception:  # noqa: BLE001 - optional control, never fatal
        return {}
    cat = {r["theme_id"]: {"label": (r.get("label") or "").strip(),
                           "level": r.get("level") or "",
                           "parent": r.get("parent_id") or "",
                           "size": int(r.get("size") or 0)} for r in rows}
    # A theme labelled like the sector unknown bucket repeats the Sector filter too: the legacy ``Other``
    # (stored runs) and the master's ``Unclassified``. A run built before the rename may still carry the GICS
    # spellings, so those count as sector names as well.
    sectors = ({s.lower() for s in SECTORS_11} | _LEGACY_GICS_SECTORS | {"other", UNCLASSIFIED.lower()})
    for tid, t in cat.items():
        if t["level"] != "coarse" or tid.startswith(f"{run}:{SECTOR_COARSE_PREFIX}"):
            continue
        if _SUFFIX_RE.sub("", t["label"]).lower() in sectors:
            kids = [c for c in cat.values() if c["parent"] == tid and c["level"] == "medium"]
            if kids:
                t["label"] = max(kids, key=lambda c: c["size"])["label"]
    for level in ("coarse", "medium", "fine"):
        same = [t for t in cat.values() if t["level"] == level]
        bare = [_SUFFIX_RE.sub("", t["label"]) for t in same]
        for t, b in zip(same, bare):
            if bare.count(b) == 1:
                t["label"] = b
    return {tid: {"label": t["label"], "level": t["level"], "parent": t["parent"]}
            for tid, t in cat.items()}


def _theme_ids_by_ticker(catalog: dict[str, dict], run: str | None = None) -> dict[str, list[str]]:
    """Ticker -> the ids of its fine themes and their medium and coarse parents."""
    run = run or current_theme_run()
    if not run or not catalog:
        return {}
    from revenuechaser.module_relatedness.store_reads import member_tickers_of_run
    try:
        rows = member_tickers_of_run(run)
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, set[str]] = {}
    for r in rows:
        tid = r["theme_id"]
        while tid and tid in catalog:
            out.setdefault(r["ticker"], set()).add(tid)
            tid = catalog[tid]["parent"]
    return {t: sorted(ids) for t, ids in out.items()}


def spine_gics(tickers: list[str] | None = None) -> dict[str, GicsPath]:
    """Ticker -> the spine's classification (sector, industry) of its listed names (Tier A/B).

    This is the one reader the screeners use for a sector, never the vendor ``.info`` sector (R5, #88). The sector is
    a Morningstar name (an older GICS spelling is normalised); a blank or legacy ``Other`` sector or industry reads
    ``Unclassified``. No spine file gives ``{}``.
    """
    from ..rcdata import read
    from . import spine_reads
    from .gics_map import GicsPath, UNCLASSIFIED, canonical_sector, is_unclassified

    listed = ("A", "B")
    if tickers is not None:
        # named tickers are read by name: per-ticker callers must not scan the whole universe
        wanted = sorted({(t or "").upper() for t in tickers})
        if not wanted:
            return {}
        found = read.identity(wanted)
    else:
        found = spine_reads.universe(listed)
    rows = [r for r in found if r.get("tier") in listed]
    out: dict[str, GicsPath] = {}
    for r in rows:
        t = r["ticker"]
        industry = (r.get("industry") or "").strip()
        out[t] = GicsPath(canonical_sector(r.get("sector")),
                          UNCLASSIFIED if not industry or is_unclassified(industry) else industry)
    return out


def gics_of(ticker: str, spine: dict[str, GicsPath]) -> GicsPath:
    """The spine classification of one ticker; a name the spine has no row for is ``Unclassified`` (no vendor guess)."""
    from .gics_map import GicsPath, UNCLASSIFIED

    return spine.get((ticker or "").upper()) or GicsPath(UNCLASSIFIED, UNCLASSIFIED)


def filter_fields(tickers: list[str] | None = None) -> dict[str, dict]:
    """Per-ticker fields the universal dashboard filters need (ADR-2 contract).

    Joins the spine universe (name/sector/industry/market_cap) with the earnings
    calendar (``earnings_date``, epoch seconds, #3021), the index membership via ``annotate_cards``
    (``index_registry``, the spine's)
    and the pinned theme run. Every row carries ``gics`` (the filter path: sector, then the industry group's
    name when there is one, then the GICS industry and sub-industry codes when Compustat gave them, K6) and ``theme_ids`` (all levels; empty = unthemed).
    Tickers not on the spine still get a row so a picker never drops a known
    name.
    """
    from . import earnings_dates, spine_reads
    from .gics_map import UNCLASSIFIED, canonical_sector, sector_path
    from .index_registry import annotate_cards

    by = {r["ticker"]: r for r in _spine_universe()}
    earnings = {t: earnings_dates.epoch(day) for t, day in spine_reads.next_earnings().items()}
    wanted = {(t or "").upper() for t in tickers} if tickers is not None else None
    cards: list[dict] = []
    seen: set[str] = set()
    for t, r in by.items():
        if wanted is not None and t not in wanted:
            continue
        seen.add(t)
        cards.append({
            "ticker": t,
            "name": r.get("name") or t,
            "sector": canonical_sector(r.get("sector")),
            "industry": (r.get("industry") or "").strip(),
            "market_cap": r.get("market_cap"),
            "earnings_date": earnings.get(t),
        })
    if wanted:
        for t in sorted(wanted - seen):
            cards.append({
                "ticker": t, "name": t, "sector": UNCLASSIFIED, "industry": "",
                "market_cap": None, "earnings_date": earnings.get(t),
            })
    run = current_theme_run()
    themes = _theme_ids_by_ticker(theme_catalog(run), run) if run else {}
    for c in cards:
        r = by.get(c["ticker"]) or {}   # the codes ride only in the path: board payloads keep their keys
        c["gics"] = sector_path(c["sector"], c["industry"], r.get("gind"), r.get("gsubind"))
        c["theme_ids"] = themes.get(c["ticker"], [])
    annotate_cards(cards)
    return {c["ticker"]: c for c in cards}


__all__ = ["classification_universe", "universe_with_stats", "classification_universe_rows", "spine_gics", "gics_of",
           "DEFAULT_MC_MIN", "TYPE_GROUPS", "BOARD_OPERATING_ONLY", "excluded_tickers", "filter_fields", "theme_catalog",
           "current_theme_run", "universe_counts", "universe_source", "spine_provenance", "SPINE",
           "stock_filter_caught"]
