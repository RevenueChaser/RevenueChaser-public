"""Fundamental Analysis — HTML renderer, on the shared theme (light and dark, #840).

Mirrors the Swing/Hunter layout: topbar, narrative summary, banner, universal
filters (Market Cap / Earnings / sector / theme / search) plus gate tabs
(Triple / Dual+ / All), a card grid, and auditable tooltip modals.

The rows live outside the HTML (K10, #383 R3 slice 0): ``render_fundamental_board`` returns the page and its
payload, the page fetches ``/view/module_fundamentals/payload.json``; ``render_fundamental_dashboard`` is the
one-file page with the rows inlined (tests, the hostile-fixture guard).
"""
from __future__ import annotations

import html as _html

from revenuechaser.core import universe as _universe
from revenuechaser.core.gics_map import sector_path
from revenuechaser.core.html_safe import ESC_JS, esc, fill, script_json
from revenuechaser.core.reporting_common import (
    FILTERS_CSS,
    FILTERS_JS,
    PAYLOAD_JS,
    THEME_CSS,
    THEME_JS,
    filters_bar_html,
    filters_meta,
    help_html,
    provider_health_html,
    universe_provenance_html,
    watchlist_html,
)
from revenuechaser.core.scan_quality import no_data_hint, regime_parts
from revenuechaser.module_fundamentals.pipeline import NON_USD_DROP

# The board's own rules, on the shared theme's tokens (#840). ``THEME_CSS`` defines every ``var(--…)`` below in
# both schemes, so the cards follow the shell instead of staying dark inside a light page. The names kept here are
# local aliases of shared tokens, so the rules underneath read as they did: ``--panel`` / ``--panel2`` are the two
# card surfaces (``--card`` / ``--card-2``), ``--text`` the body colour (``--fg``), ``--green`` / ``--red`` the
# pass / fail colours (``--pos`` / ``--neg``), and ``--neon`` the selection colour (``--accent``) -- which is what
# it marked: the ticked rule boxes and the active tab's count. ``--rcf-pop-bg`` is the filter bar's popover, whose
# own fallback is a dark literal. The same aliasing is what the 13F board does (#761).
CSS = """
:root{--panel:var(--card);--panel2:var(--card-2);--text:var(--fg);--green:var(--pos);--red:var(--neg);
--neon:var(--accent);--rcf-pop-bg:var(--card)}
*{box-sizing:border-box}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
body{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;font-size:14px;line-height:1.5}
.wrap{max-width:100%;margin:0 auto;padding:20px 24px 60px}
.topbar{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;border-bottom:1px solid var(--border);padding-bottom:12px;margin-bottom:14px}
.topbar h1{margin:0;font-size:22px;letter-spacing:-.4px}
.topbar .sub{color:var(--muted);margin-top:2px;font-size:13px}
.summary{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:10px 14px;margin-bottom:18px;color:var(--muted);font-size:12.5px;line-height:1.7}
.summary b{color:var(--text);font-weight:600}
.summary .on{color:var(--green);font-weight:700}
.summary .off{color:var(--red);font-weight:700}
.badge{display:inline-block;padding:2px 8px;border-radius:20px;font-size:11px;font-weight:700}
.b-sector{background:var(--panel2);color:var(--muted)}
.b-index{background:var(--accent-soft);color:var(--accent)}
.b-dist{background:var(--neg-soft);color:var(--red)}
.banner{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin-bottom:18px}
.stat{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:12px 14px}
.stat .v{font-size:22px;font-weight:800}
.stat .l{color:var(--text);font-size:12px;font-weight:600;margin-top:2px}
.stat .d{color:var(--muted);font-size:11px}
.controls{display:flex;flex-direction:column;gap:8px;margin-bottom:16px}
.frow{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.flbl{color:var(--muted);font-size:12px;font-weight:600}
.toggles{display:flex;flex-wrap:wrap;gap:14px;align-items:center}
.tog{display:flex;align-items:center;gap:6px;color:var(--text);font-size:12.5px;cursor:pointer}
.tog input{accent-color:var(--neon);width:15px;height:15px}
.notice{background:var(--panel);border:1px solid var(--border);border-left:3px solid var(--amber);border-radius:8px;padding:8px 12px;color:var(--muted);font-size:12.5px}
.tabs{display:inline-flex;background:var(--panel);border:1px solid var(--border);border-radius:8px;overflow:hidden;flex-wrap:wrap}
.tab{padding:0 14px;height:44px;line-height:44px;cursor:pointer;font-weight:600;font-size:13px;color:var(--muted);border-right:1px solid var(--border);user-select:none}
.tab:last-child{border-right:none}
.tab.on{background:var(--panel2);color:var(--text)}
.tab .cnt{color:var(--muted);font-size:11px;font-weight:400}
.tab.on .cnt{color:var(--neon)}
select,input[type=text],input[type=number]{background:var(--input-bg);border:1px solid var(--input-border);color:var(--text);border-radius:6px;height:44px;padding:0 10px;font:500 13px/1 inherit}
input[type=text]{flex:1;min-width:200px}
.count{color:var(--muted);font-size:12px;margin-left:auto;white-space:nowrap}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
.card{position:relative;background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:12px;display:flex;flex-direction:column;gap:7px}
.watch-corner{position:absolute;top:6px;right:6px}
.watch-corner .rc-watch{margin:0}
.head{display:flex;flex-wrap:wrap;gap:5px;align-items:center;padding-right:50px;min-height:22px}
.tick{font-size:13px;line-height:1.3;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tick b{font-size:14px;letter-spacing:-.2px}
.tick .sep{color:var(--muted)}
.metrics{display:grid;grid-template-columns:repeat(2,1fr);gap:4px}
.m{background:var(--panel2);border-radius:8px;padding:5px 4px;text-align:center;min-width:0}
.m .k{font-size:11px;color:var(--muted);letter-spacing:.3px;text-transform:uppercase}
.m .val{font-weight:700;font-size:11.5px;overflow-wrap:break-word;line-height:1.15}
.gates{display:flex;gap:6px;border-top:1px solid var(--panel2);padding-top:8px}
.event{color:var(--amber);font-size:11px;line-height:1.35}
.audit{display:flex;flex-wrap:wrap;gap:6px}
.b-audit{border:0;cursor:pointer;font-family:inherit;min-height:28px}
.a-restatement{background:var(--neg-soft);color:var(--red)}
.a-late_filing{background:var(--panel2);color:var(--amber)}
.a-officer_change{background:var(--accent-soft);color:var(--accent)}
.audit-detail{color:var(--muted);font-size:11px;line-height:1.4;border-top:1px dashed var(--border);padding-top:4px}
.event .when{color:var(--muted)}
.prov{color:var(--muted);font-size:11px;line-height:1.3}
.adr-warn{color:var(--amber);font-size:11px;white-space:nowrap}
.gate{flex:1;min-height:44px;background:var(--panel2);color:var(--muted);border:1px solid var(--border);border-radius:6px;padding:5px 0;cursor:pointer;font-weight:700;font-size:12px}
.gate.on{color:var(--green);border-color:color-mix(in srgb,var(--pos) 40%,transparent)}
.gate.off{color:var(--red)}
.gate.unk{color:var(--amber)}
.empty{color:var(--muted);padding:40px;text-align:center}
footer{color:var(--muted);font-size:11px;margin-top:28px;border-top:1px solid var(--border);padding-top:14px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px}
.modal{display:none;position:fixed;inset:0;background:var(--scrim);z-index:50;align-items:center;justify-content:center}
.modal.open{display:flex}
.modal .box{background:var(--panel);border:1px solid var(--border);border-radius:12px;width:min(560px,92vw);max-height:80vh;overflow:auto;padding:18px 20px}
.modal h3{margin:0 0 4px;font-size:16px}
.modal .sub{color:var(--muted);font-size:12px;margin-bottom:12px}
.rule{display:flex;align-items:center;gap:10px;padding:7px 0;border-top:1px solid var(--panel2);font-size:13px}
.rule:first-of-type{border-top:none}
.mark{width:18px;text-align:center;font-weight:700}
.m-ok{color:var(--green)} .m-no{color:var(--red)} .m-unk{color:var(--muted)}
.rule .lbl{flex:1;color:var(--text)}
.rule .th{color:var(--muted);font-size:11px}
.rule .act{color:var(--text);font-variant-numeric:tabular-nums;text-align:right}
.close{margin-top:12px;width:100%}
/* #67: the Turnaround tab, a table that stacks on a phone */
.views{margin-bottom:14px}
.tab{background:none;border:0;border-right:1px solid var(--border);font-family:inherit}
.turn-note{color:var(--muted);font-size:12.5px;margin-bottom:10px}
.turn{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--border);border-radius:10px;font-size:13px}
.turn th{color:var(--muted);font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.3px;padding:8px 10px;border-bottom:1px solid var(--border);text-align:center;white-space:nowrap}
.turn td{padding:7px 10px;border-top:1px solid var(--panel2);text-align:center;font-variant-numeric:tabular-nums;white-space:nowrap}
.turn th:first-child,.turn td:first-child{text-align:left}
.turn th:last-child,.turn td:last-child{text-align:right}
.turn td.tk{display:flex;align-items:center;gap:6px}
.turn td.tk .rc-watch{margin:0}
.turn .yes{color:var(--green);font-weight:700}
.turn .no{color:var(--muted)}
.turn .neg{color:var(--red)}
.turn tr.pool td{color:var(--muted)}
.turn .st-sel{color:var(--green);font-weight:700}
.turn .st-pool{color:var(--amber)}
.turn td:last-child{white-space:normal;max-width:200px}
.pool-btn{margin-top:10px;height:44px;padding:0 14px;background:var(--panel);color:var(--text);border:1px solid var(--border);border-radius:6px;font:600 13px/1 inherit;cursor:pointer}
.b-comm{background:var(--panel2);color:var(--amber);margin-left:4px}
/* #1351: revenue by country, ours beside Compustat's (a card button and a table in the modal) */
.b-geo{border:0;cursor:pointer;font-family:inherit;min-height:28px;background:var(--panel2);color:var(--text)}
.b-geo .ok{color:var(--green)}
.geo-sum{color:var(--muted);font-size:12.5px;margin:-10px 0 18px}
.geo-sum b{color:var(--text);font-weight:600}
.geo{width:100%;border-collapse:collapse;font-size:13px}
.geo th{color:var(--muted);font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.3px;padding:6px 8px;border-bottom:1px solid var(--border);text-align:center;white-space:nowrap}
.geo td{padding:6px 8px;border-top:1px solid var(--panel2);text-align:center;font-variant-numeric:tabular-nums;white-space:nowrap}
.geo th:first-child,.geo td:first-child{text-align:left;white-space:normal}
.geo th:last-child,.geo td:last-child{text-align:right}
.geo .agree{color:var(--green);font-weight:700}
.geo .near{color:var(--amber);font-weight:700}
.geo .far{color:var(--red);font-weight:700}
.geo .nc{color:var(--muted)}
.geo .pend{color:var(--muted);border-bottom:1px dotted var(--amber)}
.geo .weak{color:var(--amber);font-size:11px;font-weight:600}
.geo-note{color:var(--muted);font-size:11px;line-height:1.4;margin-top:8px}
@media (max-width:760px){
  .geo,.geo tbody{display:block;width:100%}
  .geo thead{display:none}
  .geo tr{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));column-gap:8px;border-top:1px solid var(--border);padding:6px 0}
  .geo td{display:flex;flex-direction:column;border:0;padding:2px 0;min-width:0;white-space:normal}
  .geo td.area{grid-column:1 / -1;font-weight:600}
  .geo td:nth-child(2){text-align:left}
  .geo td:nth-child(3){text-align:center}
  .geo td::before{content:attr(data-label);color:var(--muted);font-size:11px;text-transform:uppercase;font-weight:400}
  .geo td.area::before{content:none}
}
@media (max-width:760px){
  .tab{height:28px;line-height:28px;padding:0 10px}
  .pool-btn{height:28px;width:100%}
  .turn,.turn tbody{display:block;width:100%}
  .turn thead{display:none}
  .turn tr{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);column-gap:16px;border-top:1px solid var(--border);padding:6px 10px}
  .turn td{display:flex;justify-content:space-between;gap:8px;border:0;padding:2px 0;text-align:right;min-width:0;white-space:normal}
  .turn td.tk,.turn td:last-child{grid-column:1 / -1}
  .turn td::before{content:attr(data-label);color:var(--muted);font-size:11px;text-transform:uppercase;text-align:left}
  .turn td.tk::before{content:none}
  .turn td.tk{justify-content:flex-start;font-size:14px}
}
"""


def _fmt_int(v) -> str:
    return "0" if v is None else f"{int(v):,}"


def _theme_catalog() -> dict:
    """The pinned theme run's catalog for the Theme facet (store read; empty on a fresh store)."""
    try:
        return _universe.theme_catalog()
    except Exception:  # noqa: BLE001 - a missing or unreadable catalog never fails a render
        return {}


# ── v2 parts (claude-coordinator plan repos/revenuechaser/board_fundamentals/plans/
# 2026-12-09_2351_claude-b_v2-fundamentals-board-plan.md, steps 1 and 2b) ──
# ``fund-head`` carries what the v1 page reads outside the rows: the run payload's own keys (summary, funnel, data
# quality, provider health, turnaround summary, dates) and the filter bar's meta, read by the same calls ``_render``
# makes. ``fund-countries`` carries each row's revenue by country, which the envelope's default view leaves out: on
# 8 Dec 2026 it was 246,630 B of the envelope's 1,642,126 B text, over the 1.5 MB line (``v2_envelope``).
V2_HEAD_PART = "fund-head"
V2_COUNTRIES_PART = "fund-countries"
V2_MATRIX_PART = "fund-matrix"
_ROW_LISTS = ("candidates", "turnaround", "turnaround_pool", "fund_matrix", "long_term")
_DETAIL_KEYS = ("countries",)


def v2_matrix_part(payload: dict) -> dict:
    """``{"fund-matrix": ...}`` (``matrix.build``): the live funnel's input, or nothing for a run without one."""
    m = (payload or {}).get("fund_matrix")
    return {V2_MATRIX_PART: m} if m else {}


def v2_head_part(payload: dict) -> dict:
    """``{"fund-head": ...}``: the run payload without its row lists, plus ``filters`` (the K1 filter meta),
    ``scan_line`` (NorthStar N3: the data's day and the stored funnel's counts, ``""`` without a valid funnel) and
    ``universe_spine``, what v1's provenance line reads beside the payload (``universe_provenance_html``)."""
    from revenuechaser.core import funnel as funnel_mod
    head = {k: v for k, v in (payload or {}).items() if k not in _ROW_LISTS}
    head["filters"] = filters_meta("fundamentals", earnings_mode="filter", themes=_theme_catalog())
    head["scan_line"] = funnel_mod.scan_line(funnel_mod.from_dict(head.get("funnel_steps")), head.get("data_as_of"))
    # The version the scorer runs now, so v2 says "scored before" the way v1 does (report.py stale_payload).
    from . import config as _config
    head["scorer_version"] = _config.SELECTION_VERSION
    if head.get("long_term_summary"):       # #61: absent on a payload stored before the list
        from .long_term import dates_line
        head["long_term_dates"] = dates_line(head)
    if (spine := _universe.spine_provenance()) is not None:
        head["universe_spine"] = {**spine, "market_caps": _universe.has_market_caps()}
    return {V2_HEAD_PART: head}


def v2_split(data: dict | None) -> tuple[dict | None, dict]:
    """The envelope's default view of the K10 payload and its detail part; the payload file itself is not touched.

    The view is ``data`` with ``countries`` left out of every row of every list; the part is
    ``{"fund-countries": {"tickers": {TICKER: countries}}}``, fetched once on the first row click.
    shortcut: one part for every ticker (about 30 kB gzip expected for 324 rows); shard it like Relatedness'
    ``peers-<nnn>`` if it passes the 50 kB part line.
    """
    if data is None:
        return None, {}
    view: dict = {}
    detail: dict = {}
    for key, value in data.items():
        if not isinstance(value, list):
            view[key] = value
            continue
        rows = []
        for row in value:
            if isinstance(row, dict) and any(k in row for k in _DETAIL_KEYS):
                if row.get("ticker") and row.get("countries") is not None:
                    detail[row["ticker"]] = row["countries"]
                row = {k: v for k, v in row.items() if k not in _DETAIL_KEYS}
            rows.append(row)
        view[key] = rows
    return view, {V2_COUNTRIES_PART: {"tickers": detail}}


def _summary_html(s: dict, data_quality: dict | None = None) -> str:
    regime_cls, regime, momentum = regime_parts(s.get("regime"))
    spy_price = s.get("spy_price")
    spy_sma200 = s.get("spy_sma200")
    spy_3m = s.get("spy_3m_return")
    filtered = s.get("filtered_universe")
    passing = s.get("passing") or {}
    top_n = s.get("top_n")
    distorted = s.get("distorted_count")

    spy_part = ""
    if spy_price is not None and spy_sma200 is not None:
        spy_part = f" (SPY {spy_price:,.0f} {'&gt;' if spy_price > spy_sma200 else '&lt;'} 200DMA {spy_sma200:,.0f})"

    spy_3m_part = ""
    if spy_3m is not None:
        sign = "+" if spy_3m >= 0 else ""
        spy_3m_part = f" SPY 3mo <b>{sign}{spy_3m * 100:.1f}%</b>."

    elim = []
    if s.get("out_of_universe") is not None:
        elim.append(f"out-of-universe {_fmt_int(s.get('out_of_universe'))}")
    if s.get("data_short") is not None:
        elim.append(f"data&lt;252d {_fmt_int(s.get('data_short'))}")
    if s.get("no_edgar"):
        elim.append(f"no EDGAR {_fmt_int(s.get('no_edgar'))}")
    # The F1 data-health drops, each named (#386 review): never folded into "data<252d".
    health = s.get("health_drops") or {}
    sectors = " / ".join(s.get("excluded_sectors", ("Financial Services", "Real Estate")))
    for key, text in (("sector_excluded", sectors), ("edgar_fetch_failed", "EDGAR read failed"),
                      ("stale_annual", "stale annual report"),
                      ("annual_not_in_sec_data", "annual report filed, figures not in SEC data"),
                      ("ro40_barrier", "Rule of 40 above 150")):
        if health.get(key):
            elim.append(f"{text} {_fmt_int(health.get(key))}")
    if s.get("momentum_only"):
        elim.append(f"Momentum only (no Rule of 40 or Quality pass) {_fmt_int(s.get('momentum_only'))}")
    if s.get("hygiene") is not None:
        # Plan 2026-11-16 E: this count is the price / dollar-volume floor (``screen_common.prefilter``), not the
        # price-hygiene gates of #116, which only flag.
        elim.append(f"liquidity filter (price, dollar volume) {_fmt_int(s.get('hygiene'))}")
    elim_part = f" Eliminated: {' · '.join(elim)}." if elim else ""
    stale_n = s.get("stale_ohlc") or 0
    if stale_n or s.get("spy_stale"):
        bits = ([f"{_fmt_int(stale_n)} tickers"] if stale_n else []) + (["SPY"] if s.get("spy_stale") else [])
        elim_part += (f" Prices store behind (no bar of the latest session; last stored bars used): "
                      f"{_html.escape(' + '.join(bits))}.")
    if s.get("spy_behind"):
        # avo L1 (18 Nov 2026): no SPY bar of the latest session, so RS reads SPY's newest stored one.
        elim_part += (f" <b>Prices behind</b>: the 6-month RS is scored as of SPY's "
                      f"{_html.escape(str(s['spy_behind']))} session (the store has no bar of the latest one).")
    if s.get("ifrs_quality_unjudged"):
        # avo K1 (18 Nov 2026): until the IFRS debt read is served, these filers cannot pass Quality.
        elim_part += (f" Quality not judged for {_fmt_int(s['ifrs_quality_unjudged'])} IFRS filers "
                      "(a Quality input, usually debt, is not read).")
    if s.get("spy_missing"):
        # Fundamentals review 17 Nov (as Swing review F2): with no SPY bar of the latest session the 6-month RS rule
        # is unknown on every card, so no name passes Momentum on this Fetch.
        elim_part += (" <b>SPY has no bar of the latest session</b>: the 6-month RS rule is unknown, so no name "
                      "passes Momentum on this Fetch.")
    # The F5 blind spots (#58): a card with no amber event line is either clean or one the store cannot answer for.
    # The counters cover the shown cards (counted after top_n); a payload from before they existed has neither key.
    dq = data_quality or {}
    n_filings, n_cik = int(dq.get("no_submissions") or 0), int(dq.get("no_cik") or 0)
    n_stale = int(dq.get("stale_submissions") or 0)          # review F2: rows the daily sync stopped refreshing
    if n_filings or n_cik or n_stale:
        from . import config as _config
        shown = f" of the {_fmt_int(top_n)} shown" if top_n else ""
        parts = ([f"{_fmt_int(n_filings)} with no filings on record"] if n_filings else []) +                 ([f"{_fmt_int(n_cik)} with no CIK"] if n_cik else []) +                 ([f"{_fmt_int(n_stale)} with an 8-K list not checked in the last "
                  f"{_config.CORPORATE_EVENT_CHECK_MAX_AGE_DAYS} days"] if n_stale else [])
        elim_part += (f" No corporate-event check{shown}: {' · '.join(parts)}"
                      " (a card without an amber event line is not proven event-free for these).")
    # #46: what the extraction could not read. The measure is the unit on the money facts, never the accounting
    # standard — a non-USD filer is usually an IFRS filer, but an IFRS filer may still tag USD — so the line says
    # exactly what was counted. A MEASURED 0 is a result and is shown as 0; a 0 with no stored row carrying the
    # measure is not a result, because a stored row is never re-extracted, so the line says that instead (#102
    # review): the count fills once the #52 re-extraction has run.
    n_non_usd = int((dq.get("dropped") or {}).get(NON_USD_DROP) or 0)
    units = ", ".join(str(u) for u in (dq.get("non_usd_units") or []))
    measured = int(dq.get("non_usd_measured") or 0)
    if n_non_usd or measured:
        noun = "name reports" if n_non_usd == 1 else "names report"
        non_usd_part = (f" {_fmt_int(n_non_usd)} {noun} in a currency other than USD and could not be scored"
                        + (esc(f" ({units})") if units else "") + ".")
    else:
        non_usd_part = (" Reporting currency not measured yet: no re-extraction has run since the measure"
                        " landed, so no filer's currency has been read (#52).")
    dist_part = f" [DISTORTED] {_fmt_int(distorted)}." if distorted else ""

    return (
        '<div class="summary">'
        f'<span class="{regime_cls}">Regime {_html.escape(regime)}</span>{spy_part} — {momentum}. '
        f'{_fmt_int(filtered)} stocks in the filtered universe; '
        f'{_fmt_int(passing.get("rule_of_40"))} pass the Rule of 40. '
        'Layer 1: three quality-growth methods (Rule of 40 / Quality / Momentum) filter. '
        'Layer 2: survivors ranked by rules passed, then Rule of 40; DISTORTED last at an equal count. '
        f'Strongest <b>{_fmt_int(top_n)}</b> names.{spy_3m_part}{elim_part}{non_usd_part}{dist_part}'
        '</div>'
    )


def _geo_summary_html(g: dict | None) -> str:
    """#1351, avo's decision 2 (one summary row): revenue by country over every card, ours against Compustat's."""
    if not g or not g.get("companies"):
        return ""
    nc = [f"{_fmt_int(g.get(k))} {label}" for k, label in (("no_compustat", "with no Compustat row"),
                                                          ("region", "regions"), ("state", "US states"),
                                                          ("no_peer", "filer's own labels")) if g.get(k)]
    return ('<div class="geo-sum">Revenue by country: <b>' + _fmt_int(g.get("companies")) + '</b> companies, '
            + _fmt_int(g.get("areas")) + ' areas; <b>' + _fmt_int(g.get("agree")) + ' of '
            + _fmt_int(g.get("compared")) + '</b> countries within 2% of Compustat'
            + ('; <b>' + _fmt_int(g.get("regions_agree")) + ' of ' + _fmt_int(g.get("regions_compared"))
               + '</b> regions' if g.get("regions_compared") else '')
            + (esc("; not compared: " + ", ".join(nc)) if nc else "") + '.</div>')


MODULE = "module_fundamentals"


def render_fundamental_dashboard(payload: dict) -> str:
    """The one-file page: the board with its rows inlined, so it boots with no fetch (tests, the guard)."""
    return _render(payload, inline=True)[0]


def render_fundamental_board(payload: dict) -> tuple[str, dict | None]:
    """The page and its K10 payload (``{"rows": [...]}``), or ``None`` when there is no row to fetch.

    The HTML holds no row: it fetches the payload from ``/view/module_fundamentals/payload.json``. A board with
    no rows keeps its server-rendered empty / no-data message (DF111) and needs no payload file.
    """
    return _render(payload, inline=False)


def _render(payload: dict, inline: bool) -> tuple[str, dict | None]:
    payload = payload or {}
    candidates = payload.get("candidates") or []
    passing = payload.get("passing") or {}
    distorted_count = payload.get("distorted_count") or 0
    # #386 F2/F3: rows stored before v6 (a Refresh of an old Fetch) carry no rule toggles and no new keys.
    from . import config as _config
    stale_payload = payload.get("selection_version") != _config.SELECTION_VERSION

    summary = payload.get("summary") or {}
    if not summary:
        summary = {
            "regime": payload.get("regime"),
            "filtered_universe": payload.get("universe_total"),
            "passing": passing,
            "distorted_count": distorted_count,
            "top_n": len(candidates),
        }
    summary_html = _summary_html(summary, payload.get("data_quality"))
    geo_summary = _geo_summary_html(payload.get("country_summary"))
    # avo O1 (18 Nov 2026): the funnel on the page, "failed" and "could not be judged" as separate steps.
    from revenuechaser.core import funnel as funnel_mod
    funnel_html = funnel_mod.funnel_panel_html(funnel_mod.from_dict(payload.get("funnel_steps")),
                                               panel_id="fundamentals-funnel")
    universe_prov = universe_provenance_html(
        payload.get("universe_generated_at"), payload.get("universe_refreshed_by"),
        partial=bool(payload.get("universe_partial")))

    # The rows the shared filter bar reads (#383 C1c): a copy of each candidate plus the store's
    # ``gics`` + ``theme_ids``. A store read only, so a Refresh stays network-free; the stored payload is never mutated.
    rows = [dict(c) for c in candidates]
    fields = _universe.filter_fields([c.get("ticker") for c in rows])
    for c in rows:
        f = fields.get(c.get("ticker"))
        if f:
            c["gics"] = f["gics"]
            c["theme_ids"] = f["theme_ids"]
        else:
            c["gics"] = sector_path(c.get("sector") or "Unclassified", c.get("industry") or "")
            c["theme_ids"] = []
    meta = script_json(filters_meta("fundamentals", earnings_mode="filter",
                                    themes=_theme_catalog()))


    # The grid starts with a placeholder the client replaces; only the empty / no-data message is server-side (DF111).
    if payload.get("no_data"):
        hint = no_data_hint(str(payload.get("no_data_reason") or ""))
        cards = ('<div class="empty"><b>' + _html.escape(str(payload.get("no_data_message") or "No data."))
                 + '</b>' + (" " + _html.escape(hint) if hint else "") + '</div>')
    elif not rows:
        cards = '<div class="empty">No names matched the rules.</div>'
    else:
        cards = '<div class="empty">Loading the scan…</div>'

    # #67: the turnaround list and its pool ride in the same payload file.
    turn = {"turnaround": payload.get("turnaround") or [], "turnaround_pool": payload.get("turnaround_pool") or []}
    if payload.get("long_term"):            # #61: v2's third tab; v1 does not read it
        turn["long_term"] = payload["long_term"][:_config.LT_SHOWN]
    data = {"rows": rows, **turn} if rows or any(turn.values()) else None
    # Inline: the rows ride in the page. No rows: an empty boot, so the page keeps its message and fetches nothing.
    boot = (data or {"rows": []}) if (inline or data is None) else None     # None: the page fetches the payload

    JS = ESC_JS + PAYLOAD_JS + r"""
var MOD = __MOD__;
var BOOT = __BOOT__;
var DATA = [];
var GATES = {};
var PERIODS = {};
var ANCHORS = {};
var META = __META__;
var RULES = ["rule_of_40","quality","momentum"];
var RULE_ON = __RULE_ON__;
var RCF = null;
function pass(c){ return RCF ? RCF.pass(c) : true; }
function ruleState(c, k){
  var g = (c.gates || {})[k];
  if(!g) return "unknown";
  if(k === "rule_of_40"){
    var r = (g.rules || [])[0];
    var p = (r === undefined || r === null) ? null : r.passed;     // true / false / null (#386 F2)
    return p === true ? "pass" : (p === false ? "fail" : "unknown");
  }
  if(g.passed) return "pass";
  var rs = g.rules || [];
  for(var i = 0; i < rs.length; i++){
    if(rs[i].passed === null || rs[i].passed === undefined) return "unknown";   // an input is missing (#151)
  }
  return "fail";
}
function rulePasses(c){
  for(var i = 0; i < RULES.length; i++){
    var k = RULES[i];
    // Card 3 (avo): a card shows when it PASSES every ticked rule; an unknown is not a pass (#386 F2).
    if(RULE_ON[k] && ruleState(c, k) !== "pass") return false;
  }
  return true;
}
function setRule(k, on){ RULE_ON[k] = !!on; render(); }
function usd(v){
  if(v === null || v === undefined) return "N/A";
  var a = Math.abs(v), s = v < 0 ? "-" : "";
  if(a >= 1e9) return s + "$" + (a/1e9).toFixed(2) + "B";
  if(a >= 1e6) return s + "$" + (a/1e6).toFixed(1) + "M";
  if(a >= 1e3) return s + "$" + (a/1e3).toFixed(1) + "K";
  return s + "$" + Math.round(a);
}
// A share price keeps its cents: 5.57 is not $6 (#3077).
function price(v){
  return v == null ? "N/A" : "$" + Number(v).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
}
function fmtPct(v){ return (v == null) ? "N/A" : (v*100).toFixed(1) + "%"; }
// G6: the period Quality reads ("TTM to 2026-06-30", "FY to 2025-12-31"; ``long``: "trailing year to",
// "fiscal year to"); "" when none is known.
function qualityAsOf(c, long){
  var ttm = c.quality_basis === "TTM" && c.quality_period_end;
  var end = ttm ? c.quality_period_end : (c.quality_period_end || c.anchor_period_end);
  if(!end) return "";
  return (ttm ? (long ? "trailing year to " : "TTM to ") : (long ? "fiscal year to " : "FY to ")) + end;
}
// avo C1 (17 Nov 2026): the card's one period ended more than fiscal_year.STALE_DAYS ago (the build decides).
function oldAnchor(c){ return !!c.old_period; }
// D2 (avo, 10 Dec 2026): the price's 1-day and 1-week change under it; a missing one is left out.
function priceMoves(c){
  var p = [];
  if(c.d1 != null) p.push("1D " + (c.d1 >= 0 ? "+" : "") + fmtPct(c.d1));
  if(c.w1 != null) p.push("1W " + (c.w1 >= 0 ? "+" : "") + fmtPct(c.w1));
  return p.length ? ' <span class="when">· ' + p.join(" · ") + '</span>' : "";
}
// avo N1 (18 Nov 2026): the card face says how long ago its one period ended ("ended 10 mo ago").
function periodAge(c){
  var e = c.quality_period_end || c.anchor_period_end;
  var ms = e ? Date.now() - Date.parse(e) : NaN;
  if(!(ms >= 0)) return "";
  return ' <span class="when">· ended ' + Math.round(ms / (30.44 * 864e5)) + ' mo ago</span>';
}
// The two halves of the Rule of 40, the one figure of it the gate button does not carry.
function growthMargin(c){
  if(c.rev_growth_ttm == null && c.fcf_margin == null) return "N/A";
  return fmtPct(c.rev_growth_ttm) + " / " + fmtPct(c.fcf_margin);
}
function cell(k, v){ return '<div class="m"><div class="k">'+k+'</div><div class="val">'+v+'</div></div>'; }
function cardHtml(c){
  var t = rcEsc(c.ticker);
  var name = rcEsc(c.name);
  var sector = rcEsc(c.sector);
  var distTag = c.distorted ? '<span class="badge b-dist">DISTORTED</span>' : "";
  // Plan 2026-11-16 G: an anchor year that ended more than two years ago is marked, not hidden (DMAC FY2018).
  var oldTag = oldAnchor(c) ? '<span class="badge b-dist" title="The period the rules read ended '
    + rcEsc(c.quality_period_end || c.anchor_period_end) + ': its rules are unknown">OLD YEAR</span>' : "";
  var gates = RULES.map(function(k){
    var g = (c.gates || {})[k] || {};
    var lbl = {rule_of_40:"Ro40", quality:"Q", momentum:"M"}[k];
    var st = ruleState(c, k);
    var cls = st === "pass" ? "on" : (st === "fail" ? "off" : "unk");
    return '<button class="gate ' + cls + '" data-ticker="' + t + '" data-gate="' + k + '" onclick="openGate(this)">' + lbl + ' ' + rcEsc(g.score) + '</button>';
  }).join("");
  var indexBadges = (c.index || []).map(function(i){ return '<span class="badge b-index">'+rcEsc(i)+'</span>'; }).join("");
  // #386 F5: the corporate-event flag, a display-only note under the metrics (the item codes of the filer's 8-Ks).
  var ev = c.corporate_event || null;
  var evItems = (ev && ev.items) || [];
  var evLine = evItems.length
    ? '<div class="event" title="Corporate event: an 8-K item that breaks the comparability of the fundamentals">'
      + '8-K items ' + evItems.map(function(i){ return rcEsc(i); }).join(" · ")
      + (ev.last_filing_date ? ' <span class="when">' + rcEsc(ev.last_filing_date) + '</span>' : '')
      + '</div>'
    : "";
  // Review F3 (G6): on the layer, the day the newest statement was filed and the facts last read.
  var st = c.statements || null;
  var stLine = (st && st.source === "layer" && (st.filed || st.read))
    ? '<div class="prov">SEC statements'
      + (st.filed ? ' filed ' + rcEsc(st.filed) : '') + (st.filed && st.read ? ',' : '')
      + (st.read ? ' read ' + rcEsc(st.read) : '') + '</div>'
    : "";
  // Audit Analytics badges (avo, 2 Dec 2026): one per kind, its newest month; a tap lists the events. Display only.
  var au = c.audit || [];
  var auLabel = {restatement:"Restatement", late_filing:"Late filing", officer_change:"CEO/CFO change"};
  var auKinds = [];
  au.forEach(function(e){ if (auKinds.indexOf(e.kind) < 0) auKinds.push(e.kind); });
  var auLine = auKinds.length
    ? '<div class="audit">' + auKinds.map(function(k){
        var last = au.filter(function(e){ return e.kind === k; })[0];
        return '<button class="badge b-audit a-' + k + '" aria-expanded="false" onclick="toggleAudit(this)"'
          + ' title="Audit Analytics; the feed runs about two months behind">' + auLabel[k] + ' · '
          + rcEsc(String(last.date).slice(0, 7)) + '</button>';
      }).join("") + '</div>'
      + '<div class="audit-detail" hidden>' + au.slice(0, 6).map(function(e){
          return rcEsc(e.date) + ' ' + rcEsc(e.form || "") + (e.action ? ' ' + rcEsc(e.action) : '')
            + ((e.flags || []).length ? ' (' + e.flags.map(rcEsc).join(", ") + ')' : '');
        }).join("<br>") + '</div>'
    : "";
  var watch = rcWatchButtons(c.ticker);
  return '<div class="card">'
    + (watch ? '<div class="watch-corner">' + watch + '</div>' : '')
    + '<div class="head">'
    + (sector ? '<span class="badge b-sector">'+sector+'</span>' : '')
    + indexBadges + distTag + oldTag + '</div>'
    + auLine
    + '<div class="tick"><b>' + t + '</b>'
    + (name ? '<span class="sep"> • </span>'+name : '') + '</div>'
    // avo, 14 Nov 2026 12:07 Amsterdam ("Yap"): four cells, not seven. The Rule of 40, Quality and Momentum
    // scores were a second printing of the three gate buttons right below, which carry the same figure plus the
    // pass / fail / unknown colour and open the rules. The Rule of 40's basis and Quality's "as of" year were
    // likewise already in those windows, so nothing on the card is lost; the two halves of the Rule of 40 were
    // only here, and keep a cell of their own.
    + '<div class="metrics">'
    + cell("Period", rcEsc(c.period) + periodAge(c))
    + cell("Growth / FCF margin", growthMargin(c))
    + cell("Price", price(c.price) + priceMoves(c))
    // Plan decision B: an ADR's cap ignores the depositary ratio.
    + cell("Mkt cap", usd(c.market_cap) + (c.adr ? ' <span class="adr-warn" title="ADR: the cap is the issuer\'s'
        + ' and ignores the depositary ratio">⚠ ADR</span>' : ''))
    // avo F1 (17 Nov 2026): ROIC on the card; P/E and P/B left it.
    + cell("ROIC", c.roic == null ? "N/A" : fmtPct(c.roic))
    + '</div>'
    + evLine
    + stLine
    + geoLine(c)
    + '<div class="gates">' + gates + '</div>'
    + '</div>';
}
// #1351: revenue by country. The card carries one button; the table opens in the modal.
var CUR = {USD: "$", EUR: "€", GBP: "£", JPY: "¥", TRY: "₺", CNY: "CN¥", CAD: "C$", AUD: "A$", HKD: "HK$", INR: "₹", KRW: "₩"};
function money(unit, v){
  if(v === null || v === undefined) return "—";
  var sym = CUR[unit];
  var a = Math.abs(v), s = v < 0 ? "-" : "", n;
  if(a >= 1e9) n = (a/1e9).toFixed(2) + "B";
  else if(a >= 1e6) n = (a/1e6).toFixed(1) + "M";
  else if(a >= 1e3) n = (a/1e3).toFixed(1) + "K";
  else n = String(Math.round(a));
  return s + (sym ? sym : rcEsc(unit || "") + " ") + n;
}
function geoLine(c){
  var g = c.countries;
  if(!g || !(g.rows || []).length) return "";
  var sm = g.summary || {};
  var tail = sm.compared ? ' · <span class="ok">' + Number(sm.agree) + '/' + Number(sm.compared) + ' within 2%</span>' : '';
  return '<div class="audit"><button class="badge b-geo" data-ticker="' + rcEsc(c.ticker) + '" onclick="openCountries(this)"'
    + ' title="Revenue by country: the annual report beside Compustat">Countries · ' + Number(sm.areas || g.rows.length)
    + tail + '</button></div>';
}
var GEO_WHY = {no_compustat: "no row", region: "region", state: "US state", no_peer: "no peer"};
var GEO_TIP = {no_compustat: "Compustat has no single-area row of this year (another code or a multi-area segment)",
               region: "Not compared: Compustat has no one region code for this label (Asia Pacific, EMEA)",
               state: "A US state: part of the United States",
               no_peer: "The filer's own label: no Compustat row can match it"};
function geoDiff(r){
  return geoMark(r) + (r.weak ? ' <span class="weak" title="Weaker evidence: 75% of the pairs for this label agreed within 2% when measured, against about 90% for the other regions">weak</span>' : '');
}
function geoMark(r){
  if(r.kind === "agree") return '<span class="agree">&#10003;' + (r.diff == null ? '' : ' ' + (r.diff*100).toFixed(1) + '%') + '</span>';
  if(r.kind === "differ"){
    var d = r.diff == null ? "—" : (r.diff >= 0 ? "+" : "") + (r.diff*100).toFixed(1) + "%";
    return '<span class="' + (r.diff != null && Math.abs(r.diff) <= 0.10 ? 'near' : 'far') + '">' + d + '</span>';
  }
  var why = GEO_WHY[r.kind] || "—";
  return '<span class="' + (r.kind === "region" ? 'pend' : 'nc') + '" title="' + rcEsc(GEO_TIP[r.kind] || "") + '">' + why + '</span>';
}
function openCountries(btn){
  var t = btn.getAttribute("data-ticker");
  var c = null;
  for(var i = 0; i < DATA.length; i++){ if(DATA[i].ticker === t){ c = DATA[i]; break; } }
  var g = c && c.countries;
  if(!g) return;
  var sm = g.summary || {};
  var nc = [];
  [["no_compustat","no Compustat row"],["region","regions"],["state","US states"],["no_peer","filer's own"]].forEach(function(p){
    if(sm[p[0]]) nc.push(Number(sm[p[0]]) + " " + p[1]);
  });
  document.getElementById("m-title").textContent = "Revenue by country";
  document.getElementById("m-sub").textContent = t + " — fiscal year to " + g.period_end + " · " + Number(sm.areas) + " areas · "
    + Number(sm.agree) + " of " + Number(sm.compared) + " countries within 2% of Compustat"
    + (sm.regions_compared ? " · " + Number(sm.regions_agree) + " of " + Number(sm.regions_compared) + " regions" : "")
    + (nc.length ? " · not compared: " + nc.join(", ") : "");
  var unit = g.unit || "USD";
  var rows = (g.rows || []).map(function(r){
    return '<tr><td class="area" title="' + rcEsc(r.member) + '">' + rcEsc(r.label) + '</td>'
      + '<td data-label="Annual report">' + money(unit, r.value) + '</td>'
      + '<td data-label="Compustat"' + ((r.compustat_countries || []).length ? ' title="Its region code plus its own rows for ' + rcEsc(r.compustat_countries.join(", ")) + '"' : '') + '>' + (r.compustat == null ? '<span class="nc">—</span>' : money(unit, r.compustat)) + '</td>'
      + '<td data-label="Difference">' + geoDiff(r) + '</td></tr>';
  }).join("");
  document.getElementById("m-rules").innerHTML = '<table class="geo"><thead><tr><th>Area</th><th>Annual report</th>'
    + '<th>Compustat</th><th>Difference</th></tr></thead><tbody>' + rows + '</tbody></table>'
    + '<div class="geo-note">Annual report: the inline XBRL of the newest 10-K or 20-F. Compustat: its segment of that '
    + 'fiscal year that covers this one country, or for a region its one region code plus its own rows for countries '
    + 'inside that region we do not list (Americas: weaker evidence). '
    + '&#10003; within 2%. Asia Pacific and EMEA are not compared: Compustat has no one code for them.</div>';
  document.getElementById("modal").classList.add("open");
}
function fmtVal(unit, v){
  if(v === null || v === undefined) return "N/A";
  if(unit === "pct") return (v*100).toFixed(1) + "%";
  if(unit === "pct_high") return (v*100).toFixed(1) + "% of high";
  if(unit === "ratio") return Number(v).toFixed(2) + "×";
  if(unit === "pp") return (v >= 0 ? "+" : "") + (v*100).toFixed(1) + " pp";
  if(unit === "pts") return Number(v).toFixed(1);
  if(unit === "bool") return v ? "Yes" : "No";
  return String(v);
}
function toggleAudit(btn){
  var detail = btn.parentNode.nextElementSibling;
  var open = detail.hidden;
  detail.hidden = !open;
  btn.parentNode.querySelectorAll(".b-audit").forEach(function(b){ b.setAttribute("aria-expanded", String(open)); });
}
function openGate(btn){
  var t = btn.getAttribute("data-ticker");
  var g = btn.getAttribute("data-gate");
  var gate = (GATES[t]||{})[g];
  if(!gate) return;
  var period = PERIODS[t] || "";
  // avo D1 (17 Nov 2026): one period per card, so every gate's window names the card's one period.
  if(ANCHORS[t]) period = ANCHORS[t];
  document.getElementById("m-title").textContent = gate.name;
  document.getElementById("m-sub").textContent = t + " — " + gate.score + (gate.passed ? " (PASS)" : (gate.rules.some(function(r){ return r.passed === false; }) ? " (FAIL)" : " (UNKNOWN)")) + (period ? " · " + period : "");
  var rules = gate.rules.map(function(r){
    var ok = r.passed;   // true / false / null (unknown: an input is missing)
    var cls = ok === null ? 'm-unk' : (ok ? 'm-ok' : 'm-no');
    var mark = ok === null ? '?' : (ok ? '&#10003;' : '&#10007;');
    return '<div class="rule"><span class="mark '+cls+'">'+mark+'</span>'
      + '<span class="lbl">'+rcEsc(r.label)+'</span>'
      + '<span class="th">'+rcEsc(r.threshold)+'</span>'
      + '<span class="act">'+rcEsc(fmtVal(r.unit, r.actual))+'</span></div>';
  }).join("");
  document.getElementById("m-rules").innerHTML = rules;
  document.getElementById("modal").classList.add("open");
}
function closeModal(){ document.getElementById("modal").classList.remove("open"); }
// The search box re-renders every card; typing waits for a 150 ms pause instead of rebuilding on each key.
var renderTimer = null;
function renderSoon(){ clearTimeout(renderTimer); renderTimer = setTimeout(render, 150); }
function render(){
  if(!DATA.length){ document.getElementById("count").textContent = "0 names shown"; return; }   // keep the server-side empty / no-data message (DF111)
  var q = document.getElementById("q").value.trim().toLowerCase();
  var out = DATA.filter(function(c){
    if(!rulePasses(c)) return false;
    if(!pass(c)) return false;
    if(q && (c.ticker.toLowerCase().indexOf(q) < 0 && (c.name||"").toLowerCase().indexOf(q) < 0)) return false;
    return true;
  });
  document.getElementById("count").textContent = out.length + " names shown";
  document.getElementById("grid").innerHTML = out.length
    ? out.map(cardHtml).join("")
    : '<div class="empty">No names match the current filters.</div>';
}
// #67: the Turnaround tab (the fiscal-year turn list; selected names first, then the pool with its reasons).
var TURN = [], TURN_POOL = [], TURN_SHOW_POOL = false;
var TURN_WHY = {base: "growth base", event: "8-K 2.01", fyshift: "FY change", oneoff: "one-off",
                ebit_floor: "EBIT under -30%", no_ebit: "no EBIT"};
function yn(v){ return v ? '<span class="yes">&#10003;</span>' : '<span class="no">&mdash;</span>'; }
function pts(v){ return v == null ? "&mdash;" : (v >= 0 ? "+" : "") + Number(v).toFixed(1); }
function turnRow(c, pool){
  var m = c.ebit_margin_fy0;
  var watch = rcWatchButtons(c.ticker);
  var status = pool
    ? '<span class="st-pool">Pool &middot; ' + (c.reasons || []).map(function(r){ return rcEsc(TURN_WHY[r] || r); }).join(", ") + '</span>'
    : '<span class="st-sel">Selected</span>';
  function td(label, v){ return '<td data-label="' + label + '">' + v + '</td>'; }
  return '<tr' + (pool ? ' class="pool"' : '') + '><td class="tk">' + (watch || '') + '<b>' + rcEsc(c.ticker) + '</b></td>'
    + td("Mkt cap", usd(c.market_cap))
    + td("Sector", '<span>' + rcEsc(c.sector || "—") + (c.commodity ? '<span class="badge b-comm" title="Energy or Basic Materials: the turn may be the cycle\'s">commodity</span>' : '') + '</span>')
    + td("FCF turns +", yn(c.fcf_turn)) + td("Margin +3 pts", yn(c.margin_up3)) + td("Ro40 +10", yn(c.ro40_up10))
    + td("FY0 EBIT margin", m == null ? "&mdash;" : '<span' + (m < 0 ? ' class="neg"' : '') + '>' + fmtPct(m) + '</span>')
    + td("Ro40 change", pts(c.ro40_change))
    + td("FY0", c.fy0 == null ? "&mdash;" : "FY" + rcEsc(c.fy0))
    + td("Status", status) + '</tr>';
}
function renderTurn(){
  var box = document.getElementById("turn-table");
  if(!TURN.length && !TURN_POOL.length){
    box.innerHTML = '<div class="empty">No turnaround list yet: run a Fetch.</div>';
    return;
  }
  box.innerHTML = '<table class="turn"><thead><tr><th>Ticker</th><th>Mkt cap</th><th>Sector</th>'
    + '<th>FCF turns +</th><th>Margin +3 pts</th><th>Ro40 +10</th><th>FY0 EBIT margin</th><th>Ro40 change</th>'
    + '<th>FY0</th><th>Status</th></tr></thead><tbody>'
    + TURN.map(function(c){ return turnRow(c, false); }).join("")
    + (TURN_SHOW_POOL ? TURN_POOL.map(function(c){ return turnRow(c, true); }).join("") : "")
    + '</tbody></table>'
    + (TURN_POOL.length ? '<button class="pool-btn" onclick="togglePool()">' + (TURN_SHOW_POOL ? 'Hide' : 'Show')
       + ' the pool (' + TURN_POOL.length + ')</button>' : '');
}
function togglePool(){ TURN_SHOW_POOL = !TURN_SHOW_POOL; renderTurn(); }
function setView(v){
  var turn = v === "turn";
  document.getElementById("board-view").hidden = turn;
  document.getElementById("turn-view").hidden = !turn;
  document.getElementById("tab-board").classList.toggle("on", !turn);
  document.getElementById("tab-turn").classList.toggle("on", turn);
  document.getElementById("tab-board").setAttribute("aria-selected", String(!turn));
  document.getElementById("tab-turn").setAttribute("aria-selected", String(turn));
  if(turn) renderTurn();
}
function init(){
  RCF = RCFilters.mount({root: "#rc-filters", rows: DATA, meta: META, onChange: function(){ render(); }});
  render();
}
function boot(d){
  DATA = (d && d.rows) || [];
  TURN = (d && d.turnaround) || [];
  TURN_POOL = (d && d.turnaround_pool) || [];
  GATES = {};
  PERIODS = {};
  ANCHORS = {};
  DATA.forEach(function(c){
    GATES[c.ticker] = c.gates || {}; PERIODS[c.ticker] = c.period || ""; ANCHORS[c.ticker] = qualityAsOf(c, true);
  });
  init();
}
function start(){
  if(BOOT){ boot(BOOT); return; }
  document.getElementById("count").textContent = "Loading…";
  rcPayload(MOD).then(boot, function(e){
    document.getElementById("count").textContent = "The scan did not load (" + e.message + "). Press Refresh.";
  });
}
"""

    JS = fill(JS, {"__MOD__": script_json(MODULE),
                   "__BOOT__": script_json(boot),
                   "__RULE_ON__": script_json({} if stale_payload else
                                              {"rule_of_40": False, "quality": False, "momentum": False}),
                   "__META__": meta})
    # #386 F2.8/F2.9: the rule toggles a card must pass; avo M1 (18 Nov 2026): none ticked on open, every card shows. A payload scored before v6
    # renders no toggles and one notice instead.
    if stale_payload:
        rules_row = ('<div class="notice">Scored before v6 (data-health gates and the rule toggles). '
                     'Run a Fetch to rescore.</div>')
    else:
        rules_row = (
            '<div class="frow"><span class="flbl">Rules</span><div class="toggles">'
            '<label class="tog"><input type="checkbox" id="rule-rule_of_40" '
            'onchange="setRule(\'rule_of_40\', this.checked)"> Rule of 40</label>'
            '<label class="tog"><input type="checkbox" id="rule-quality" '
            'onchange="setRule(\'quality\', this.checked)"> Quality</label>'
            '<label class="tog"><input type="checkbox" id="rule-momentum" '
            'onchange="setRule(\'momentum\', this.checked)"> Momentum</label>'
            '</div></div>')

    # Review F3 (G6): the store the last Fetch read its statements from. A payload stored before G6 has no key and
    # read the old store.
    on_layer = payload.get("statements_source") == "layer"
    statements_from = ("<b>SEC company facts</b> in the fundamentals layer, re-read on each filing day" if on_layer
                       else "<b>SEC EDGAR</b>")
    statements_foot = ("SEC company facts (10-K + 10-Q), the fundamentals layer" if on_layer
                       else "SEC EDGAR (10-K + 10-Q)")
    help_block = help_html(
        "A quality-growth scan of US-listed stocks through three methods: the <b>Rule of 40</b> "
        "(revenue growth plus margin), <b>Quality</b> and <b>Momentum</b>. Tick the rules a card must pass; "
        "<b>DISTORTED</b> rows have figures that need a manual look. "
        f"Statements come from {statements_from}, prices from the <b>prices layer</b> (daily bars). <b>Fetch</b> runs the scan "
        "and stores the scores. <b>Refresh</b> shows the last Fetch's stored result with no network "
        "call and no re-scoring. "
        "<b>Countries</b> on a card: the newest annual report's revenue by country, beside Compustat's figure for "
        "the same country and fiscal year (✓ within 2%); a region beside Compustat's one region code for it "
        "(Americas marked weaker evidence; Asia Pacific and EMEA not compared). "
        # #867 (avo 15 Nov 2026): the note-length rule, formerly MAX_NOTE_CHARS = 6_000 (removed by #866).
        "<b>Filing notes sent to the LLM</b> (Relatedness profiles): the segment note "
        "(<code>SegmentReportingDisclosureTextBlock</code>) and the concentration note "
        "(<code>ConcentrationRiskDisclosureTextBlock</code>) of the newest annual report, read from "
        "<code>filing_note</code>, parts joined in document order, go <b>whole, no cap</b>; the largest "
        "measured segment note is 64,294 characters (15 Nov 2026).")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Fundamental Analysis</title>
<script>{THEME_JS}</script><style>{THEME_CSS}</style>
<style>{CSS}</style>
{FILTERS_CSS}
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div>
      <h1>Fundamental Analysis</h1>
      <div class="sub">Rule of 40 · Quality · Momentum — quality-growth scan</div>
      {universe_prov}
    </div>
  </div>

  {provider_health_html(payload.get("provider_health"))}
  {help_block}
  

  {summary_html}
  {geo_summary}
  {funnel_html}

  <div class="banner">
    <div class="stat"><div class="v">{payload.get("universe_total") or 0}</div><div class="l">Scanned Universe</div><div class="d">US-listed · all caps</div></div>
    <div class="stat"><div class="v">{distorted_count or 0}</div><div class="l">DISTORTED</div><div class="d">manual review</div></div>
  </div>

  <div class="views tabs" role="tablist">
    <button class="tab on" id="tab-board" role="tab" aria-selected="true" onclick="setView('board')">Quality-growth <span class="cnt">{len(candidates):,}</span></button>
    <button class="tab" id="tab-turn" role="tab" aria-selected="false" onclick="setView('turn')">Turnaround <span class="cnt">{len(payload.get("turnaround") or []):,}</span></button>
  </div>

  <div id="turn-view" hidden>
    <div class="turn-note">Fiscal year FY0 against FY-1, market cap $300M-$5B. <b>Selected</b>: at least 2 of the 3 signals, no one-off flag, FY0 EBIT margin at or above -30%. <b>Pool</b>: enough signals, but flagged or under the floor. Momentum is not read.</div>
    <div id="turn-table"></div>
  </div>

  <div id="board-view">
  <div class="controls">
    {rules_row}
    <div class="frow">
      <input type="text" id="q" placeholder="Search ticker / company" oninput="renderSoon()" />
      <span class="count" id="count"></span>
    </div>
  </div>

  {filters_bar_html("rc-filters")}

  <div class="grid" id="grid">{cards}</div>
  </div>

  <footer>
    <span>Fundamentals: {statements_foot} · Price: the prices layer (daily bars) · No SA confirmation. For information only, not financial advice.</span>
  </footer>
</div>
<div class="modal" id="modal">
  <div class="box">
    <h3 id="m-title"></h3>
    <div class="sub" id="m-sub"></div>
    <div id="m-rules"></div>
    <button class="close" onclick="closeModal()">Close</button>
  </div>
</div>
<script>{FILTERS_JS}</script>
{watchlist_html("fundamentals")}
<script>
{JS}
document.getElementById("modal").addEventListener("click", function(e){{ if(e.target === this) closeModal(); }});
start();
</script>
</body>
</html>""", (None if inline else data)
