"""SEC Form 13F dashboard — true total institutional ownership (all filers).

Renders a sortable, sector-filterable table of per-ticker quarterly totals
sourced from SEC 13F bulk data (includes BlackRock/Vanguard/State Street).

Inputs:
  ``totals`` = ``{ticker: {period: {shares, value, holders, new_holders,
                 exited_holders, top10_pct, hhi, buy_flow, sell_flow}}}``
  ``meta``  = ``{ticker: {"name": str, "sector": str}}``
  ``enrichment`` = ``{ticker: {price, shares_outstanding, shares_source, shares_note, short_pct, short_pct_as_of,
                   split_factor, breaks}}`` (optional): the snapshot inputs, ``enrich.load_inputs`` (D01 closes; the
                   shared shares and FINRA readers, #646 #576; #732: split factors and filer breaks).

Every share count on the board is on today's share basis (#732): a quarter's shares and flows are divided by that
quarter end's split factor (the closes come on that basis already), so a split reads as what it is, not as buying. The
board shows the last ``WINDOW_QUARTERS`` settled quarters (owner, 12 Nov 2026), plus a quarter still arriving after
them.
"""
from revenuechaser.core.reporting_common import (FILTERS_CSS, FILTERS_JS, PAYLOAD_JS, THEME_CSS,
                                                 THEME_JS, THEME_SCALE, THEME_TOKENS, filters_bar_html,
                                                 filters_meta, help_html, notice_html, provider_health_html,
                                                 watchlist_html, write_board)
import logging
import math
from collections import Counter
from collections.abc import Collection
from datetime import date, datetime, timedelta
from pathlib import Path

from revenuechaser.core import universe, v2_widget_parts
from revenuechaser.core.config import OUTPUT_DIR, PLOTLY_CDN_URL
from revenuechaser.core.gics_map import UNCLASSIFIED, canonical_sector, sector_or_unclassified
from revenuechaser.core.html_safe import esc, fill, script_json
from revenuechaser.module_sec_13f import engine

logger = logging.getLogger(__name__)


def _row_sector(raw) -> str:
    """The sector label of a meta row: a Morningstar name, an asset class (crypto, indices) or ``Unclassified``.

    A row stored before the rename (``Information Technology``, ``Health Care``, ``Financials``) reads as its
    Morningstar sector, so it gets the chip of the new sector list instead of a label no chip matches.
    """
    label = sector_or_unclassified(raw)
    known = canonical_sector(label)
    return label if known == UNCLASSIFIED else known


def _kit_rows(entries: list[dict]) -> tuple[list[dict], str | None]:
    """The filter-kit rows (K1 contract) for every ticker on the board, and a notice when the read failed.

    A failed ``filter_fields`` read never fails a render: the rows go out with ticker and name only (KF default).
    """
    names = {e["ticker"]: (e.get("name") or "").strip() or e["ticker"] for e in entries}
    try:
        fields = universe.filter_fields(list(names))
        rows = [fields.get(t) or {"ticker": t, "name": n} for t, n in names.items()]
        return rows, None
    except Exception:  # noqa: BLE001 - the board must render without the store
        return ([{"ticker": t, "name": n} for t, n in names.items()],
                "The filter fields (index, market cap, sector, theme) could not be read, so the filters "
                "have nothing to match on. The board itself is unaffected.")


def _kit_themes() -> dict:
    try:
        return universe.theme_catalog()
    except Exception:  # noqa: BLE001 - an empty catalog just leaves the Theme facet empty
        return {}


# The board's own rules, on the shared theme's tokens (#761): ``THEME_CSS`` defines every ``var(--…)`` here, so the
# board follows the shell's light or dark choice instead of carrying a palette of its own. The aliases on ``:root``
# give the shared filter kit and history box (which read ``--panel``, ``--text``, ``--input`` …) the same tokens.
CSS = """<style>
:root{--panel:var(--card);--panel2:var(--card-2);--text:var(--fg);--input:var(--input-bg);--input-b:var(--input-border);
  --neon:var(--pos);--rcf-pop-bg:var(--card)}
*{margin:0;padding:0;box-sizing:border-box}
body{background:var(--bg);color:var(--fg);font-family:var(--font-sans);padding:var(--sp-5);font-size:13px;
  font-variant-numeric:tabular-nums}
.header{margin-bottom:var(--sp-4);padding-bottom:var(--sp-4);border-bottom:1px solid var(--border)}
.header h1{color:var(--bright);font-size:var(--fs-lg);font-weight:600;letter-spacing:-.01em}
.header .meta{color:var(--muted);font-size:var(--fs-sm);margin-top:var(--sp-1)}
.board-search{margin:10px 0}
.board-search input{background:var(--input-bg);color:var(--fg);border:1px solid var(--input-border);padding:0 12px;
  height:36px;border-radius:var(--r-sm);font:inherit;font-size:var(--fs-sm);width:260px;max-width:100%}
.board-search input:focus{outline:2px solid var(--focus);outline-offset:1px;border-color:var(--focus)}
details.types{background:var(--card);border:1px solid var(--border);border-radius:var(--r-md);margin:0 0 12px}
details.types>summary{cursor:pointer;min-height:var(--touch);display:flex;align-items:center;padding:0 var(--sp-4);
  color:var(--fg);font-weight:600;font-size:var(--fs-base);list-style-position:inside}
details.types>summary:focus-visible{outline:2px solid var(--focus);outline-offset:-2px}
.types-body{padding:0 var(--sp-4) var(--sp-4)}
.types-pick{display:flex;align-items:center;gap:var(--sp-2);flex-wrap:wrap;margin-bottom:var(--sp-2)}
.types-pick label{color:var(--muted);font-size:var(--fs-sm)}
.types-pick select{background:var(--input-bg);color:var(--fg);border:1px solid var(--input-border);
  border-radius:var(--r-sm);font:inherit;font-size:var(--fs-sm);height:var(--touch);padding:0 10px;min-width:200px;
  max-width:100%}
.types-pick select:focus{outline:2px solid var(--focus);outline-offset:1px}
#type-note{color:var(--muted);font-size:var(--fs-sm);line-height:var(--lh-body);margin-top:var(--sp-2)}
#type-chart{width:100%;min-height:360px}
.type-more{width:100%;margin-top:var(--sp-4)}
.kit-count{color:var(--muted);font-size:var(--fs-sm);margin:8px 0 12px;min-height:1.2em}
.kit-hide{display:none}
.more-bar{display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:var(--sp-3);margin:var(--sp-3) 0}
.more-bar button{min-height:var(--touch);padding:0 var(--sp-4);border-radius:var(--r-sm);font:inherit;font-size:var(--fs-sm);
  cursor:pointer;background:var(--card);color:var(--fg);border:1px solid var(--border)}
.more-bar button.link{background:none;border:0;color:var(--muted);text-decoration:underline}
.more-bar button:focus-visible{outline:2px solid var(--focus);outline-offset:1px}
.more-bar button[hidden]{display:none}
table{width:100%;border-collapse:collapse;font-size:12px;background:var(--card);border:1px solid var(--border);
  border-radius:var(--r-md);overflow:hidden}
th{text-align:right;padding:8px;color:var(--muted);font-size:var(--fs-xs);font-weight:600;letter-spacing:.03em;
  border-bottom:1px solid var(--border);background:var(--card-2);cursor:pointer;white-space:nowrap}
th:hover{color:var(--fg)}
th.group{cursor:default;color:var(--muted);text-align:center;text-transform:uppercase;letter-spacing:.06em}
th.sort-asc::after,.chg-sort.sort-asc::after{content:' ▲';color:var(--accent)}
th.sort-desc::after,.chg-sort.sort-desc::after{content:' ▼';color:var(--accent)}
.chg-sort{display:block;margin:2px 0 0 auto;padding:0;border:0;background:none;color:var(--muted);font:inherit;
  font-size:10.5px;font-weight:500;cursor:pointer}
.chg-sort:hover{color:var(--fg)}
td .chg{display:block;font-size:var(--fs-xs);line-height:1.3;margin-top:1px}
th.left,td.left{text-align:left}
td{padding:8px;border-bottom:1px solid var(--border);white-space:nowrap;text-align:right}
td[data-col="sector"]{white-space:normal;width:100px;min-width:100px;max-width:110px;color:var(--muted);font-size:var(--fs-xs);line-height:1.3}
tbody tr:hover{background:var(--hover)}
tr[data-ticker]{cursor:pointer}
.ticker{color:var(--bright);font-weight:600;font-size:16px}
.name{color:var(--muted);font-size:var(--fs-xs);font-weight:400;max-width:160px;overflow:hidden;text-overflow:ellipsis}
td[data-col="ticker"] .tk{display:flex;align-items:center;gap:var(--sp-2);white-space:nowrap}
td[data-col="ticker"] .who{min-width:0}
td[data-col="ticker"] .tline{display:flex;align-items:center}
td[data-col="ticker"] .break-mark{margin:-12px -10px -12px -6px}
@media (pointer:fine){td[data-col="ticker"] .break-mark{width:28px;height:28px;margin:0 0 0 2px}}
/* The "add to list" bookmark (#786 step 5). The glyph comes from the shared component (#770, #796), so the board
   only sizes it: 28 px with a mouse, 44 px on a touch screen. */
td[data-col="ticker"] .rc-watch{margin:0;flex:none}
td[data-col="ticker"] .rc-watch button{min-width:28px;min-height:28px;height:28px;padding:0 4px;border-radius:var(--r-sm)}
td[data-col="ticker"] .rc-watch button svg{width:12px;height:12px}
@media (pointer:coarse){td[data-col="ticker"] .rc-watch button{min-width:36px;min-height:36px;height:36px}}
.pos{color:var(--pos)}.neg{color:var(--neg)}.zero{color:var(--muted)}
.empty{padding:40px;color:var(--muted)}
#modal{position:fixed;inset:0;background:var(--scrim);display:none;align-items:center;justify-content:center;z-index:100}
#modal.open{display:flex}
#modal-card{background:var(--card);border:1px solid var(--border);border-radius:var(--r-lg);box-shadow:var(--elev-2);
  width:min(900px,94vw);max-height:92vh;overflow:auto;padding:var(--sp-4)}
#modal-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
#modal-title{color:var(--bright);font-size:var(--fs-md);font-weight:600}
#modal-close{width:44px;height:44px;background:transparent;border:0;color:var(--muted);font-size:20px;cursor:pointer}
#chart{min-height:380px}
.spin{display:block;width:16px;height:16px;border:2px solid var(--border);border-top-color:var(--accent);border-radius:50%;
  animation:r .7s linear infinite;margin:40px auto}
@keyframes r{to{transform:rotate(360deg)}}
.status{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.status span{display:inline-flex;align-items:center;min-height:28px;padding:0 10px;border-radius:var(--r-pill);
  font-size:var(--fs-sm);font-weight:600}
.status .closed{background:var(--pos-soft);color:var(--pos)}
.status .waiting{background:var(--amber-soft);color:var(--amber)}
.break-mark{display:inline-flex;align-items:center;justify-content:center;width:44px;height:44px;margin:-12px 0 -12px 2px;
  border:0;border-radius:22px;background:transparent;color:var(--amber);cursor:pointer;vertical-align:middle}
.break-mark:hover,.break-mark:focus-visible{background:var(--amber-soft);outline:none}
#breaks{position:fixed;inset:0;background:var(--scrim);display:none;align-items:center;justify-content:center;z-index:110}
#breaks.open{display:flex}
#breaks-card{background:var(--card);border:1px solid var(--border);border-radius:var(--r-lg);box-shadow:var(--elev-2);
  width:min(440px,94vw);max-height:86vh;overflow:auto;padding:var(--sp-4)}
#breaks-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
#breaks-title{color:var(--bright);font-size:15px;font-weight:600}
#breaks-close{width:44px;height:44px;background:transparent;border:0;color:var(--muted);font-size:20px;cursor:pointer}
#breaks-note{color:var(--muted);font-size:var(--fs-sm);margin:4px 0 12px;line-height:1.5}
#breaks-list{list-style:none;display:flex;flex-direction:column;gap:8px}
#breaks-list li{background:var(--amber-soft);border-radius:var(--r-sm);padding:10px 12px;font-size:13px;line-height:1.5;
  white-space:normal}
#breaks-list b{color:var(--bright)}
.warn-box{background:var(--amber-soft);border:1px solid var(--amber);color:var(--fg);border-radius:var(--r-sm);
  padding:12px 16px;margin-bottom:14px;font-size:13px;line-height:1.55}
.warn-box b{color:var(--amber)}
.legend-note{color:var(--muted);font-size:var(--fs-xs);margin-top:8px;line-height:1.5}
.legend-note b{color:var(--fg)}
.warn-mark{color:var(--amber)}
/* Phone (412 px, avo's realme GT2 Pro): each ticker is a full-width card, no sideways scroll. The header goes;
   every cell carries its column name (data-label). The quarters sit in a 3-wide grid (shares over Δ%), the
   snapshot as label / value lines. */
@media (max-width: 640px){
  body{padding:var(--sp-3)}
  .board-search input{width:100%}
  table{display:block;background:none;border:0;overflow:visible}
  thead{display:none}
  tbody{display:flex;flex-direction:column;gap:var(--sp-3)}
  tbody tr[data-ticker]{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0 var(--sp-3);background:var(--card);
    border:1px solid var(--border);border-radius:var(--r-md);padding:var(--sp-3);box-shadow:var(--elev-1)}
  tbody tr[data-ticker]:hover{background:var(--card)}
  td{display:block;border:0;padding:var(--sp-1) 0;text-align:left;white-space:normal;min-width:0}
  td[data-col="ticker"]{grid-column:1/-1;padding-bottom:var(--sp-1);padding-right:50px}
  td[data-col="ticker"] .ticker{font-size:20px}
  /* The bookmark sits in the card's top-right corner, as on Fundamentals (avo 16 Nov 2026 13:03). */
  tbody tr[data-ticker]{position:relative}
  td[data-col="ticker"] .rc-watch{position:absolute;top:6px;right:6px}
  td[data-col="ticker"] .name{max-width:none}
  td[data-col="sector"]{grid-column:1/-1;color:var(--muted);font-size:var(--fs-xs);padding:0 0 var(--sp-2);
    border-bottom:1px solid var(--border);margin-bottom:var(--sp-1)}
  td[data-label]::before{content:attr(data-label);display:block;color:var(--muted);font-size:10.5px;font-weight:600;
    letter-spacing:.03em;text-transform:uppercase}
  td.q{font-size:13px}
  tbody tr.detail{display:block;margin-top:calc(-1 * var(--sp-3))}
  tbody tr.detail td{display:block;border:1px solid var(--border);border-top:0;border-radius:0 0 var(--r-md) var(--r-md)}
  tr.detail .dwrap,tr.detail .dcharts{grid-template-columns:minmax(0,1fr)}
  tbody tr.open{border-radius:var(--r-md) var(--r-md) 0 0}
  tbody tr.open[data-ticker],tbody tr.open[data-ticker]:hover{background:var(--hover)}
  tbody tr.open td{background:none}
  td[data-col="value"],td[data-col="value"]~td{display:flex;justify-content:space-between;align-items:baseline;
    grid-column:span 2;padding:3px 0;font-size:12.5px}
  td[data-col="value"],td[data-col="value"]+td{border-top:1px solid var(--border);margin-top:var(--sp-2);padding-top:var(--sp-2)}
  td[data-col="value"]::before,td[data-col="value"]~td::before{display:inline;font-size:var(--fs-xs);text-transform:none;
    letter-spacing:0;font-weight:500}
}
tr.open td{background:var(--hover)}
tr.detail td{padding:0;background:var(--card-2);white-space:normal;text-align:left;cursor:default}
tr.detail:hover{background:none}
.dwrap{display:grid;grid-template-columns:minmax(0,2fr) minmax(220px,1fr);gap:var(--sp-4);padding:var(--sp-4);align-items:start}
.dcharts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--sp-3);align-items:start}
.mini{background:var(--card);border:1px solid var(--border);border-radius:var(--r-md);padding:var(--sp-2) var(--sp-3);min-width:0}
.mini-head{display:flex;justify-content:space-between;align-items:center;gap:var(--sp-2)}
.mini-title{color:var(--fg);font-size:var(--fs-sm);font-weight:600}
.mini-exp{background:none;border:0;color:var(--accent);font:inherit;font-size:var(--fs-xs);cursor:pointer;min-height:28px;padding:0 4px}
.mini-exp:hover{text-decoration:underline}
.mini-plot{height:170px}
.dstats{display:grid;grid-template-columns:auto auto;gap:4px var(--sp-3);margin:0;font-size:var(--fs-sm)}
.dstats dt{color:var(--muted)}
.dstats dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
.dbreaks{margin-top:var(--sp-3);background:var(--amber-soft);border-radius:var(--r-sm);padding:var(--sp-2) var(--sp-3);font-size:var(--fs-sm)}
.dbreaks-head{color:var(--amber);font-weight:600;margin-bottom:4px}
.dbreak{margin-top:4px}
.dbreak b{color:var(--bright)}
ul.brk{margin:2px 0 0;padding-left:18px;list-style:disc}
ul.brk ul{margin:0;padding-left:18px;list-style:circle;color:var(--muted)}
ul.brk li{margin:1px 0}
ul.brk li::marker{color:var(--amber)}
footer{margin-top:var(--sp-5);padding-top:12px;border-top:1px solid var(--border);color:var(--muted);font-size:var(--fs-xs);
  text-align:center}
</style>"""

JS = """<script>
var FIELDS = {};
var RCF = null;
var SEARCH_Q = '';
var SORT_COL = __DEFAULT_SORT__;
var SORT_ASC = false;
var ROW_COUNT = __ROW_COUNT__;
var NCOLS = __NCOLS__;
var COL_LABELS = __COL_LABELS__;
var TABLE_SNAP = __TABLE_SNAP__;          // snapshot columns drawn in the table; the rest go to the row's detail panel
var DETAIL = {};                          // ticker -> [[label, text, cls, title], ...] for the detail panel          // a cell's header text, shown beside it when a phone stacks the row as a card
var BREAKS = {};
// #167: the rows live in ROWS (payload order); a sort or a filter works on the array, and only VIEW's first SHOWN rows
// are in the DOM, PAGE more per "Show more" (decision C, avo 16 Nov 2026). A row element is built once, when first shown.
var ROWS = [], COLS = [], COLIX = {}, SH_IX = [], VIEW = [], SHOWN = 0, PAGE = 100, ROW_EL = {}, SHOW_EMPTY = false;
var MARK_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" '
  + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3 2 21h20L12 3z"></path>'
  + '<path d="M12 10v4"></path><path d="M12 17.5v.01"></path></svg>';
function breakBullets(lines){
  // One quarter's breaks as a bullet list: "N filers stopped reporting, X shares", the largest filers nested under it.
  var ul = document.createElement('ul'); ul.className = 'brk';
  (lines || []).forEach(function(line){
    var li = document.createElement('li');
    li.appendChild(document.createTextNode(line[0]));
    if((line[1] || []).length){
      var sub = document.createElement('ul');
      line[1].forEach(function(n){ var s = document.createElement('li'); s.textContent = n; sub.appendChild(s); });
      li.appendChild(sub);
    }
    ul.appendChild(li);
  });
  return ul;
}
function openBreaks(ticker){
  // Where the ticker's filer flow breaks (#732), newest first; every string reaches the DOM as text.
  var list = document.getElementById('breaks-list');
  while(list.firstChild){ list.removeChild(list.firstChild); }
  document.getElementById('breaks-title').textContent = ticker + ': where the filer flow breaks';
  var items = BREAKS[ticker] || [];
  for(var i = 0; i < items.length; i++){
    var li = document.createElement('li');
    var b = document.createElement('b');
    b.textContent = items[i][0];
    li.appendChild(b);
    li.appendChild(breakBullets(items[i][1]));
    list.appendChild(li);
  }
  document.getElementById('breaks').classList.add('open');
  document.getElementById('breaks-close').focus();
}
function closeBreaks(){ document.getElementById('breaks').classList.remove('open'); }
function rowVal(r, col){
  if(col === 'ticker'){ return r[0]; }
  if(col === 'sector'){ return r[2] || null; }
  var c = (r[3] || [])[COLIX[col]];
  return (c && c[1] !== null && c[1] !== undefined) ? c[1] : null;
}
// A row with no 13F shares in any quarter shown is dashes from end to end (decision J): hidden unless asked for.
function isEmptyRow(r){
  for(var i = 0; i < SH_IX.length; i++){ var c = (r[3] || [])[SH_IX[i]]; if(c && c[1]){ return false; } }
  return true;
}
function sortTable(col, el){
  if(SORT_COL === col){ SORT_ASC = !SORT_ASC; } else { SORT_COL = col; SORT_ASC = false; }
  document.querySelectorAll('th, .chg-sort').forEach(function(th){ th.classList.remove('sort-asc','sort-desc'); });
  el.classList.add(SORT_ASC ? 'sort-asc' : 'sort-desc');
  ROWS.sort(function(a, b){
    var av = rowVal(a, col), bv = rowVal(b, col);
    if(av === null || bv === null){ return (av === null && bv === null) ? 0 : (av === null ? 1 : -1); }
    var r = (typeof av === 'number' && typeof bv === 'number') ? av - bv : (av < bv ? -1 : (av > bv ? 1 : 0));
    return SORT_ASC ? r : -r;
  });
  applyFilters();
}
// The figure is drawn on the page's theme (#761): its paper, text, grid and series colours are read from the tokens,
// so the chart matches the light or dark board around it. The series keep the ramp colours the figure carries (#767).
// Plotly loads on the first chart, not with the page (#167): the table does not wait for 3.5 MB of script.
var PLOTLY_WAIT = null;
function withPlotly(fn){
  if(window.Plotly){ fn(); return; }
  if(!PLOTLY_WAIT){
    PLOTLY_WAIT = new Promise(function(ok, no){
      var s = document.createElement('script'); s.src = PLOTLY_URL; s.onload = ok;
      s.onerror = function(){ PLOTLY_WAIT = null; no(new Error('chart library not loaded')); };
      document.head.appendChild(s);
    });
  }
  PLOTLY_WAIT.then(fn);
}
function themedFig(fig){
  var cs = getComputedStyle(document.documentElement), v = function(n){ return cs.getPropertyValue(n).trim(); };
  var lay = fig.layout || {}, grid = v('--grid'), muted = v('--muted');
  lay.paper_bgcolor = 'rgba(0,0,0,0)'; lay.plot_bgcolor = 'rgba(0,0,0,0)';
  lay.font = Object.assign({}, lay.font || {}, {color: v('--fg'), family: v('--font-sans')});
  lay.hoverlabel = {bgcolor: v('--card'), bordercolor: v('--border'), font: {color: v('--fg')}};
  Object.keys(lay).forEach(function(k){
    if(/^[xy]axis[0-9]*$/.test(k)){ lay[k] = Object.assign({}, lay[k], {gridcolor: grid, zerolinecolor: grid, linecolor: grid,
      tickfont: {color: muted}}); }
  });
  (lay.annotations || []).forEach(function(a){ a.font = Object.assign({}, a.font || {}, {color: muted}); });
  fig.layout = lay; return fig;
}
// The row's detail panel (avo 12 Nov 2026): two small charts, one y-axis each (shares as bars, holders as a line),
// each with "Click to expand" to the full chart; the snapshot values the table leaves out; and the filer breaks.
// Every string reaches the DOM as text.
function closeDetails(){
  document.querySelectorAll('tr.detail').forEach(function(d){ d.parentNode.removeChild(d); });
  document.querySelectorAll('tr.open').forEach(function(r){ r.classList.remove('open'); });
}
function el(tag, cls, text){ var x = document.createElement(tag); if(cls){ x.className = cls; } if(text !== undefined && text !== null){ x.textContent = text; } return x; }
function miniChart(host, xs, ys, kind, color){
  var cs = getComputedStyle(document.documentElement), v = function(n){ return cs.getPropertyValue(n).trim(); };
  // Finance units (B, M, K) instead of Plotly's SI "G"; quarter labels short ("25 Q1") and slanted so every one fits.
  var top = Math.max.apply(null, ys.map(function(y){ return Math.abs(y || 0); }));
  var div = top >= 1e9 ? 1e9 : top >= 1e6 ? 1e6 : top >= 1e3 ? 1e3 : 1, suf = {1e9: 'B', 1e6: 'M', 1e3: 'K', 1: ''}[div];
  var raw = ys;
  ys = ys.map(function(y){ return y === null || y === undefined ? null : y / div; });
  xs = xs.map(function(x){ return String(x).replace(/^20([0-9][0-9]) /, '$1 '); });
  var tr = kind === 'bar' ? {type: 'bar', x: xs, y: ys, customdata: raw, marker: {color: color},
       hovertemplate: '%{x}: %{customdata:,.0f}<extra></extra>'}
    : {type: 'scatter', mode: 'lines+markers', x: xs, y: ys, customdata: raw, line: {color: color, width: 2},
       marker: {size: 5}, hovertemplate: '%{x}: %{customdata:,.0f}<extra></extra>'};
  Plotly.react(host, [tr], {height: 170, margin: {l: 44, r: 14, t: 6, b: 44}, paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)', showlegend: false, font: {color: v('--muted'), family: v('--font-sans'), size: 10},
    xaxis: {type: 'category', gridcolor: 'rgba(0,0,0,0)', linecolor: v('--grid'), fixedrange: true, tickangle: -40, automargin: true},
    yaxis: {gridcolor: v('--grid'), zerolinecolor: v('--grid'), fixedrange: true, ticksuffix: suf, nticks: 4}},
    {displayModeBar: false, responsive: true, staticPlot: false});
}
function toggleDetail(row){
  var t = row.getAttribute('data-ticker'), was = row.classList.contains('open');
  closeDetails();
  if(was){ return; }
  row.classList.add('open');
  var d = el('tr', 'detail'), td = el('td');
  td.setAttribute('colspan', String(NCOLS));
  var wrap = el('div', 'dwrap');
  var charts = el('div', 'dcharts');
  var boxes = [['Shares, today’s basis', 'bar', 'Shares'], ['Holders', 'line', 'Holders']].map(function(spec){
    var box = el('div', 'mini');
    var head = el('div', 'mini-head');
    head.appendChild(el('span', 'mini-title', spec[0]));
    var b = el('button', 'mini-exp', 'Click to expand');
    b.type = 'button'; b.setAttribute('data-expand', t);
    head.appendChild(b);
    box.appendChild(head);
    var plot = el('div', 'mini-plot');
    plot.appendChild(el('span', 'spin'));
    box.appendChild(plot);
    charts.appendChild(box);
    return [plot, spec];
  });
  wrap.appendChild(charts);
  var side = el('div', 'dside');
  var stats = DETAIL[t] || [];
  if(stats.length){
    var dl = el('dl', 'dstats');
    stats.forEach(function(s){
      var dt = el('dt', null, s[0]), dd = el('dd', s[2] || '', s[1]);
      if(s[3]){ dd.setAttribute('title', s[3]); }
      dl.appendChild(dt); dl.appendChild(dd);
    });
    side.appendChild(dl);
  }
  var br = BREAKS[t] || [];
  if(br.length){
    var bx = el('div', 'dbreaks');
    bx.appendChild(el('div', 'dbreaks-head', '⚠ Where the filer flow breaks'));
    br.forEach(function(item){
      var q = el('div', 'dbreak');
      q.appendChild(el('b', null, item[0]));
      q.appendChild(breakBullets(item[1]));
      bx.appendChild(q);
    });
    side.appendChild(bx);
  }
  wrap.appendChild(side);
  td.appendChild(wrap);
  d.appendChild(td);
  row.parentNode.insertBefore(d, row.nextSibling);
  if(window.rcDetailExtras){ window.rcDetailExtras(td, t); }
  fetch('/api/sec_13f/' + encodeURIComponent(t))
    .then(function(r){ return r.json(); })
    .then(function(res){
      var data = (res && res.fig && res.fig.data) || [];
      boxes.forEach(function(pair){
        var plot = pair[0], spec = pair[1];
        var xs = [], ys = [], color = null;
        data.forEach(function(tr){
          if(tr.name === spec[2] || (spec[2] === 'Holders' && tr.name === 'Holders (filed so far)')){
            (tr.x || []).forEach(function(x, i){ if(xs.indexOf(x) === -1){ xs.push(x); ys.push((tr.y || [])[i]); } });
            color = color || (tr.marker && tr.marker.color) || (tr.line && tr.line.color);
          }
        });
        plot.innerHTML = '';
        if(!xs.length){ plot.appendChild(el('div', 'empty', 'No series data.')); return; }
        withPlotly(function(){ miniChart(plot, xs, ys, spec[1], color || getComputedStyle(document.documentElement).getPropertyValue('--data-1').trim()); });
      });
    })
    .catch(function(){ boxes.forEach(function(p){ p[0].innerHTML = ''; p[0].appendChild(el('div', 'empty neg', 'Failed to load chart.')); }); });
}
function openChart(ticker){
  var modal = document.getElementById('modal');
  modal.classList.add('open');
  document.getElementById('modal-title').textContent = ticker;
  var chart = document.getElementById('chart');
  chart.innerHTML = '<span class="spin"></span>';
  fetch('/api/sec_13f/' + encodeURIComponent(ticker))
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(!d.fig){ chart.innerHTML = '<div class="empty">No series data.</div>'; return; }
      withPlotly(function(){ Plotly.react('chart', themedFig(d.fig), {}, {displayModeBar: true, responsive: true}); });
    })
    .catch(function(){ chart.innerHTML = '<div class="empty neg">Failed to load chart.</div>'; });
}
function closeModal(){ document.getElementById('modal').classList.remove('open'); }
// Top holdings by investor type (#760): the type's stacked shares per quarter, loaded when the section is opened
// and again when the type changes. The pick is remembered in this browser only, if storage allows.
var TYPE_KEY = 'rc.sec13f.type', TYPE_SEQ = 0;
function loadType(tag){
  var host = document.getElementById('type-chart'), note = document.getElementById('type-note'), seq = ++TYPE_SEQ;
  try { localStorage.setItem(TYPE_KEY, tag); } catch(e) {}
  note.textContent = '';
  // Purged before the spinner replaces it: Plotly.react on a host whose nodes were wiped draws nothing.
  var more = [document.getElementById('type-sector'), document.getElementById('type-flow')];
  if(window.Plotly){ Plotly.purge(host); more.forEach(function(m){ if(m){ Plotly.purge(m); } }); }
  more.forEach(function(m){ if(m){ m.innerHTML = ''; } });
  host.innerHTML = '<span class="spin"></span>';
  fetch('/api/sec_13f/types/' + encodeURIComponent(tag))
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(seq !== TYPE_SEQ){ return; }           // a later pick is on its way: this answer is stale
      host.innerHTML = '';
      note.textContent = d.note || d.error || '';
      if(d.fig){ withPlotly(function(){ Plotly.newPlot(host, themedFig(d.fig).data, d.fig.layout, {displayModeBar: false, responsive: true}); }); }
      [[more[0], d.sector_fig], [more[1], d.flow_fig]].forEach(function(p){
        if(p[0] && p[1]){ withPlotly(function(){ Plotly.newPlot(p[0], themedFig(p[1]).data, p[1].layout, {displayModeBar: false, responsive: true}); }); }
      });
    })
    .catch(function(){
      if(seq !== TYPE_SEQ){ return; }
      host.innerHTML = ''; note.textContent = 'The investor-type chart could not be loaded.';
    });
}
function applyFilters(){
  closeDetails();
  var kitOn = !!(RCF && RCF.active()), q = SEARCH_Q.toLowerCase(), empties = 0;
  VIEW = [];
  for(var i = 0; i < ROWS.length; i++){
    var r = ROWS[i], t = r[0], f = FIELDS[t];
    if(q && (t + ' ' + (f && f.name ? f.name : '')).toLowerCase().indexOf(q) === -1){ continue; }
    if(kitOn && f && !RCF.pass(f)){ continue; }
    if(!SHOW_EMPTY && isEmptyRow(r)){ empties++; continue; }
    VIEW.push(r);
  }
  var tbody = document.getElementById('rows');
  while(tbody.firstChild){ tbody.removeChild(tbody.firstChild); }
  SHOWN = 0;
  showMore();
  var line = document.getElementById('kit-count');
  if(line){ line.textContent = (kitOn || q) ? (VIEW.length + ' of ' + ROWS.length + ' names') : ''; }
  var eb = document.getElementById('empties');
  if(eb){
    eb.hidden = !SHOW_EMPTY && !empties;
    eb.textContent = SHOW_EMPTY ? 'Hide rows with no 13F shares' : ('Show ' + empties + ' rows with no 13F shares');
  }
}
function showMore(){
  var tbody = document.getElementById('rows'), frag = document.createDocumentFragment();
  var end = Math.min(VIEW.length, SHOWN + PAGE);
  for(var i = SHOWN; i < end; i++){ frag.appendChild(ROW_EL[VIEW[i][0]] || (ROW_EL[VIEW[i][0]] = makeRow(VIEW[i]))); }
  if(typeof rcWatchSync === 'function'){ rcWatchSync(frag); }   // a row built earlier may show an old list state
  tbody.appendChild(frag);
  SHOWN = end;
  var more = document.getElementById('more');
  if(more){
    var left = VIEW.length - SHOWN;
    more.hidden = left <= 0;
    more.textContent = 'Show ' + Math.min(PAGE, left) + ' more (' + left + ' left)';
  }
}
function initKit(){
  var rows = [];
  for(var k in FIELDS){ if(FIELDS.hasOwnProperty(k)) rows.push(FIELDS[k]); }
  RCF = RCFilters.mount({root: '#rc-filters', rows: rows, meta: META, onChange: applyFilters});
  applyFilters();
}
function build(p){
  // The rows come from the payload route (#429); every string reaches the DOM as text or an attribute, never markup.
  // The filter rows ride the same payload (KF #375), not the HTML, so the page stays small.
  ROWS = ((p && p.rows) || []).slice();
  COLS = (p && p.cols) || [];
  FIELDS = (p && p.fields) || {};
  COLIX = {}; SH_IX = [];
  COLS.forEach(function(c, j){ COLIX[c] = j; if(c.indexOf('sh_') === 0){ SH_IX.push(j); } });
  ROW_EL = {};
  initKit();
}
function makeRow(r){
    var cols = COLS;
    var tr = document.createElement('tr');
    tr.setAttribute('data-ticker', r[0]);
    var tdT = document.createElement('td');
    tdT.className = 'left';
    tdT.setAttribute('data-col', 'ticker');
    tdT.setAttribute('data-val', r[0]);
    // The watch-list pair comes first, one box split in two (avo 12 Nov 2026: icons before the ticker); then the ticker
    // with its ⚠, and the name on a small second line, so the column stays narrow.
    var tk = document.createElement('div');
    tk.className = 'tk';
    tk.insertAdjacentHTML('beforeend', rcWatchButtons(r[0]));
    tdT.appendChild(tk);
    var who = document.createElement('div');
    who.className = 'who';
    var line1 = document.createElement('div');
    line1.className = 'tline';
    var spT = document.createElement('span');
    spT.className = 'ticker';
    spT.textContent = r[0];
    line1.appendChild(spT);
    who.appendChild(line1);
    tk.appendChild(who);
    if(r[4] && r[4].length){ BREAKS[r[0]] = r[4]; }
    if(r[5] && r[4] && r[4].length){
      var mk = document.createElement('button');
      mk.type = 'button';
      mk.className = 'break-mark';
      mk.setAttribute('aria-label', 'Filer breaks for ' + r[0]);
      mk.setAttribute('title', 'Filers started or stopped reporting ' + r[0] + ': open for the list');
      mk.innerHTML = MARK_SVG;
      line1.appendChild(mk);
    }
    if(r[1]){
      var spN = document.createElement('div');
      spN.className = 'name';
      spN.textContent = r[1];
      spN.setAttribute('title', r[1]);
      who.appendChild(spN);
    }
    tr.appendChild(tdT);
    var tdS = document.createElement('td');
    tdS.className = 'left';
    tdS.setAttribute('data-col', 'sector');
    tdS.setAttribute('data-val', r[2]);
    tdS.textContent = r[2];
    tr.appendChild(tdS);
    var cells = r[3] || [];
    var chg = {};
    for(var j = 0; j < cols.length; j++){ if(cols[j].indexOf('ch_') === 0){ chg[cols[j].slice(3)] = cells[j] || []; } }
    for(var j = 0; j < cols.length; j++){
      if(cols[j].indexOf('ch_') === 0) continue;          // drawn under its quarter's shares, not as its own column
      var c = cells[j] || [];
      if(cols[j].indexOf('sh_') !== 0 && TABLE_SNAP.indexOf(cols[j]) === -1){
        (DETAIL[r[0]] = DETAIL[r[0]] || []).push([COL_LABELS[cols[j]] || cols[j], c[0], c[2], c[3]]);
        continue;
      }
      var td = document.createElement('td');
      td.setAttribute('data-col', cols[j]);
      if(COL_LABELS[cols[j]]){ td.setAttribute('data-label', COL_LABELS[cols[j]]); }
      if(cols[j].indexOf('sh_') === 0){ td.className = 'q'; }
      td.setAttribute('data-val', (c[1] === null || c[1] === undefined) ? '' : String(c[1]));
      td.className = ((td.className ? td.className + ' ' : '') + (c[2] || '')).trim();
      if(c[3] !== null && c[3] !== undefined){ td.setAttribute('title', c[3]); }
      td.textContent = (c[0] === null || c[0] === undefined) ? '' : c[0];
      if(cols[j].indexOf('sh_') === 0){
        var d = chg[cols[j].slice(3)];
        if(d){
          var sp = document.createElement('span');
          sp.className = 'chg ' + (d[2] || '');
          sp.setAttribute('data-col', 'ch_' + cols[j].slice(3));
          sp.setAttribute('data-val', (d[1] === null || d[1] === undefined) ? '' : String(d[1]));
          if(d[3] !== null && d[3] !== undefined){ sp.setAttribute('title', d[3]); }
          sp.textContent = (d[0] === null || d[0] === undefined) ? '' : d[0];
          td.appendChild(sp);
        }
      }
      tr.appendChild(td);
    }
    return tr;
}
function fail(e){
  var tbody = document.getElementById('rows');
  while(tbody.firstChild){ tbody.removeChild(tbody.firstChild); }
  var tr = document.createElement('tr');
  var td = document.createElement('td');
  td.className = 'empty';
  td.setAttribute('colspan', String(NCOLS));
  td.textContent = "The rows could not be loaded (" + ((e && e.message) || e) + "). Press Refresh to rebuild the board.";
  tr.appendChild(td);
  tbody.appendChild(tr);
}
function loadRows(){ rcPayload("module_sec_13f").then(build).catch(fail); }
document.addEventListener('DOMContentLoaded', function(){
  var types = document.getElementById('types'), pick = document.getElementById('type-pick');
  if(types && pick){
    try {
      var saved = localStorage.getItem(TYPE_KEY);
      if(saved && Array.prototype.some.call(pick.options, function(o){ return o.value === saved && !o.disabled; })){ pick.value = saved; }
    } catch(e) {}
    types.addEventListener('toggle', function(){ if(types.open && !types.dataset.loaded){ types.dataset.loaded = '1'; loadType(pick.value); } });
    pick.addEventListener('change', function(){ loadType(pick.value); });
  }
  var q = document.getElementById('board-q');
  if(q){
    var wait = null;      // one filter pass per pause in typing, not one per key (#167)
    q.addEventListener('input', function(e){
      SEARCH_Q = e.target.value; clearTimeout(wait); wait = setTimeout(applyFilters, 200);
    });
  }
  document.getElementById('rows').addEventListener('click', function(e){
    var tr = e.target.closest('tr[data-ticker]');
    if(e.target.closest('.rc-watch')){ return; }
    var exp = e.target.closest('[data-expand]');
    if(exp){ openChart(exp.getAttribute('data-expand')); return; }
    if(e.target.closest('tr.detail')){ return; }
    if(e.target.closest('.break-mark')){ if(tr){ openBreaks(tr.getAttribute('data-ticker')); } return; }
    if(tr){ toggleDetail(tr); }
  });
  document.getElementById('more').addEventListener('click', showMore);
  document.getElementById('empties').addEventListener('click', function(){ SHOW_EMPTY = !SHOW_EMPTY; applyFilters(); });
  document.getElementById('modal').addEventListener('click', function(e){ if(e.target === this) closeModal(); });
  document.getElementById('modal-close').addEventListener('click', closeModal);
  document.getElementById('breaks').addEventListener('click', function(e){ if(e.target === this) closeBreaks(); });
  document.getElementById('breaks-close').addEventListener('click', closeBreaks);
  document.addEventListener('keydown', function(e){ if(e.key === 'Escape'){ closeModal(); closeBreaks(); } });
});
if(ROW_COUNT > 0){ loadRows(); }
</script>"""


def _f(v, digits=1, suffix="%", sign=True):
    if v is None:
        return "—"
    return f"{v:+.{digits}f}{suffix}" if sign else f"{v:.{digits}f}{suffix}"


def _fmt_shares(v):
    if v is None:
        return "—"
    v = float(v)
    if abs(v) >= 1e9:
        return f"{v / 1e9:.2f}B"
    if abs(v) >= 1e6:
        return f"{v / 1e6:.2f}M"
    if abs(v) >= 1e3:
        return f"{v / 1e3:.1f}K"
    return f"{v:,.0f}"


def _num(v):
    return "" if v is None else v


def _sign_class(v):
    if v is None:
        return "zero"
    return "pos" if v > 0 else ("neg" if v < 0 else "zero")


def _qlabel(q):
    try:
        y, m = int(q[:4]), int(q[5:7])
        return f"{y} Q{(m - 1) // 3 + 1}"
    except (ValueError, TypeError):
        return q


#: Marks a report period whose filing deadline has not passed, in the column head and the legend (#514).
ARRIVING_MARK = "*"


def _arriving(totals: dict, quarters: list) -> set[str]:
    """The quarters still arriving: any period a cell says is not ``complete``. The flag is the filing deadline
    against today (``rcdata.read``), so it is the same answer for every ticker; a quarter no cell mentions is
    settled by default, which is what an old quarter with no row is."""
    return {q for periods in totals.values() for q in quarters
            if (cell := periods.get(q)) is not None and cell.get("complete") is False}


def arriving(totals: dict, quarters: list) -> set[str]:
    """The quarters still arriving: from the newest period a cell says is not ``complete`` onwards.

    Completeness is a property of the period (its filing deadline against today, ``rcdata.read``), so it is
    monotone: the quarters still arriving are the newest ones. Normalising to that suffix is what keeps this the
    one definition — an interior flag, which only a row with a deadline the store cannot read could produce, would
    otherwise reshape the middle of the board while the legend said nothing (#514 review). One function, called by
    both the entries and the page, because two routes to the same set are free to disagree.
    """
    flagged = {q for periods in totals.values() for q in quarters
               if (cell := periods.get(q)) is not None and cell.get("complete") is False}
    if not flagged:
        return set()
    return set(quarters[quarters.index(min(flagged)):])


#: The settled quarters the board shows: a rolling window, not every quarter since ``engine.START_QUARTER`` (owner,
#: 12 Nov 2026: "A son 6 çeyrek"). The chart keeps every stored quarter.
WINDOW_QUARTERS = 6


def _quarters(totals: dict) -> list:
    """The board's quarter columns: the newest ``WINDOW_QUARTERS`` settled quarters, then any still arriving."""
    qs = set()
    for periods in totals.values():
        qs.update(periods.keys())
    qs = sorted(q for q in qs if q >= engine.START_QUARTER)
    late = arriving(totals, qs)
    keep = set([q for q in qs if q not in late][-WINDOW_QUARTERS:]) | late
    return [q for q in qs if q in keep]


def _on_todays_basis(value, factor):
    """A share count (or a flow) of a quarter end on today's share basis: ÷ that day's split factor (#732)."""
    if value is None or not factor:
        return value
    return value / factor


def _before_on_this_basis(before: dict, now: dict, split: tuple | None):
    """The share count of a holding the quarter before, on this quarter's basis, so a split between the two is no trade
    (#3036). ``split`` is ``core.ownership.splits_between``'s ``(ratio, price move)``, None without one.

    The count stays as filed when the two reports are on one basis already: a filer that restated the count of the
    quarter before (CRWD, 30 Jun 2026), or a foreign line under its ADR's ticker (SBS in VEU). The value of a share
    tells: over a real split it moves as the price as traded did, else it lacks the split."""
    shares = before.get("shares")
    if not split or not shares:
        return shares
    ratio, move = split
    values = (before.get("value"), now.get("value"), now.get("shares"))
    if abs(math.log(ratio)) > 0.1 and all(v and v > 0 for v in values):      # a 1 % stock dividend is below the noise
        own = values[1] / values[2] / (values[0] / shares) / (move or 1 / ratio)      # 1: moved as the price did
        if abs(math.log(own / ratio)) < abs(math.log(own)):
            return shares
    return math.floor(shares * ratio + 1e-4)          # whole shares: a split pays the fraction in cash


def _breaks(raw: list, quarters: list, settled: set, factors: dict, shares_by_q: dict | None = None) -> list[dict]:
    """The filer breaks of the board's settled quarters, one entry per quarter, newest first (#732): how many filers
    started and stopped reporting the ticker, their shares on today's basis, and the largest of them by name.

    A quarter is kept only when the filers that started and stopped hold at least ``BREAK_MARK_SHARE`` of the
    ticker's 13F shares that quarter (``shares_by_q``, today's basis): a large name sees a few small filers come and
    go every quarter, and marking those put the warning on nearly every row (owner, 12 Nov 2026)."""
    by_q: dict[str, dict] = {}
    for b in raw or []:
        q = b.get("period")
        if q not in settled or q not in quarters or b.get("kind") not in ("started", "stopped"):
            continue
        e = by_q.setdefault(q, {"period": q, "started": [], "stopped": []})
        e[b["kind"]].append({"shares": _on_todays_basis(b.get("shares"), factors.get(q)),
                             "filer": b.get("filer_name") or b.get("cik") or "?"})
    for e in by_q.values():
        for kind in ("started", "stopped"):
            e[kind].sort(key=lambda f: -(f["shares"] or 0))
    if shares_by_q is not None:
        def material(e):
            total = shares_by_q.get(e["period"])
            moved = sum(f["shares"] or 0 for k in ("started", "stopped") for f in e[k])
            return bool(total) and moved >= BREAK_MARK_SHARE * total
        by_q = {q: e for q, e in by_q.items() if material(e)}
    return [by_q[q] for q in sorted(by_q, reverse=True)]


def _moved(ticker: str, raw: list, quarters: list, factors: dict) -> dict[str, tuple[float, float]]:
    """``{quarter: (started, stopped)}``: the shares of the filers that started reporting the ticker in the quarter
    (held then, on that quarter's basis) and of those that stopped (held the quarter before, on its basis)."""
    out: dict[str, list[float]] = {}
    for b in raw or []:
        q, kind = b.get("period"), b.get("kind")
        if q not in quarters or kind not in ("started", "stopped") or not b.get("shares"):
            continue
        i = quarters.index(q)
        if kind == "stopped" and i == 0:
            continue
        basis = q if kind == "started" else quarters[i - 1]
        out.setdefault(q, [0.0, 0.0])[0 if kind == "started" else 1] += _on_todays_basis(float(b["shares"]),
                                                                                       factors.get(basis))
    return {q: (v[0], v[1]) for q, v in out.items()}


#: Why a quarter shows no change (#2664): the ticker's share entered the SEC's list of reportable shares then, came back
#: to it or left it (#2849).
REPORTABLE_NOTE = ("the share, or its new CUSIP, became reportable on Form 13F in {}, reportable again, or no longer "
                   "reportable: most holders reported it in only one of the two quarters, so no trade is known")


def _reportable(raw: list) -> set[str]:
    """The quarters in which the ticker's share became reportable (breaks of kind ``reportable``, #2664): what its
    holders add there was held before, so neither a change nor a flow is known."""
    return {b["period"] for b in raw or [] if b.get("kind") == "reportable"}


def _break_mark(raw: list, newest: str | None, factors: dict, shares_by_q: dict) -> bool:
    """The ⚠ beside the ticker (decision H, avo 16 Nov 2026 "Tamam yuzde 5 olsun"): only when the filers that started
    or stopped reporting it in its newest settled quarter hold at least ``BREAK_MARK_NEWEST`` of its 13F shares
    then. Older breaks stay in the row detail and the break list."""
    total = shares_by_q.get(newest) if newest else None
    if not total:
        return False
    moved = sum(_on_todays_basis(float(b.get("shares") or 0), factors.get(newest)) for b in raw or []
                if b.get("period") == newest and b.get("kind") in ("started", "stopped"))
    return moved >= BREAK_MARK_NEWEST * total


BREAK_MARK_NEWEST = 0.05
BREAK_NAMES = 3     # the largest filers named per line of the break list
BREAK_MARK_SHARE = 0.01   # a quarter's breaks are listed from 1% of the ticker's 13F shares (owner, 12 Nov 2026)


def _break_lines(e: dict) -> list[list]:
    """One quarter of the break list as bullets: ``[summary, [largest filer, ...]]``, stopped first (the shares that
    left the count), then started. The filers stay a list so a name with a comma never splits into two bullets
    (owner, 12 Nov 2026: "bullet ile goster")."""
    lines = []
    for kind, verb in (("stopped", "stopped reporting"), ("started", "started reporting")):
        filers = e[kind]
        if not filers:
            continue
        total = sum(f["shares"] or 0 for f in filers)
        summary = f"{len(filers)} filer{'s' if len(filers) != 1 else ''} {verb}, {_fmt_shares(total)} shares"
        named = [f"{f['filer']} ({_fmt_shares(f['shares'])})" for f in filers[:BREAK_NAMES]]
        if len(filers) > BREAK_NAMES:
            named.append(f"and {len(filers) - BREAK_NAMES} more")
        lines.append([summary, named])
    return lines


#: A total is marked once this share of it stands on lines the build corrected (#3167; avo, 29 Dec 2026).
CORRECTED_MARK = 0.05


def _corrected(raw: list, quarters: list, periods: dict) -> dict[str, dict]:
    """``{quarter: {"shares", "value", "lines"}}`` for the quarters shown in which ``CORRECTED_MARK`` or more of the
    ticker's shares or value stands on corrected lines (#3167): that part of each total (None where it is below the
    mark), and the ``sec13f_corrected`` rows behind a marked one, the largest first."""
    by_q: dict[str, list] = {}
    for r in raw or []:
        by_q.setdefault(r["period"], []).append(r)
    out = {}
    for q in quarters:
        cell, rows = periods.get(q) or {}, by_q.get(q) or []
        part = {}
        for k in ("shares", "value"):
            on = sum(r[k] for r in rows if r[k] != r[f"filed_{k}"])
            part[k] = min(on / cell[k], 1.0) if cell.get(k) and on >= CORRECTED_MARK * cell[k] else None
        if any(part.values()):
            behind = [r for r in rows if any(part[k] and r[k] != r[f"filed_{k}"] for k in part)]
            out[q] = {**part, "lines": sorted(behind, key=lambda r: (-(r["value"] or 0), r["cik"]))}
    return out


def quarter_status(totals: dict, quarters: list) -> list[tuple[str, str]]:
    """``[(css class, text)]`` for the header: the newest settled quarter's state and any quarter still arriving.

    A quarter is ``closed`` when the SEC data set covering its filing deadline is published (#732, owner: "tam
    sayılsın ve üzerinde daha değişiklik almayacak şekilde kapansın"); settled but not closed, it waits for that set.
    A store that cannot say (no cell carries ``closed``) shows nothing for it."""
    late = arriving(totals, quarters)
    settled = [q for q in quarters if q not in late]
    out = []
    if settled:
        q = settled[-1]
        flags = {cell.get("closed") for periods in totals.values() if (cell := periods.get(q)) is not None}
        if True in flags:
            out.append(("closed", f"{_qlabel(q)} closed"))
        elif False in flags:
            out.append(("waiting", f"{_qlabel(q)} settled, waits for the SEC data set"))
    for q in sorted(late):
        out.append(("waiting", f"{_qlabel(q)} still arriving"))
    return out


def _fmt_money(v):
    if v is None:
        return "—"
    v = float(v)
    if abs(v) >= 1e12:
        return f"${v / 1e12:.2f}T"      # NVDA read $3355.32B (plan 16 Nov 2026, step 6)
    if abs(v) >= 1e9:
        return f"${v / 1e9:.2f}B"
    if abs(v) >= 1e6:
        return f"${v / 1e6:.2f}M"
    if abs(v) >= 1e3:
        return f"${v / 1e3:.1f}K"
    return f"${v:,.0f}"


def chart_series(ticker: str, periods: dict, enrichment: dict = None) -> dict:
    """What a ticker's chart draws, one value per stored quarter: ``shares`` and ``price`` on today's share basis,
    ``value`` ($) and ``holders``. ``labels`` carry the mark of a quarter still arriving; ``arriving`` is their set."""
    qs = sorted(periods.keys())
    still_arriving = arriving({ticker: periods}, qs)
    factors = (enrichment or {}).get("split_factor") or {}
    px = (enrichment or {}).get("price") or {}
    return {"quarters": qs, "arriving": still_arriving,
            "labels": [_qlabel(q) + (ARRIVING_MARK if q in still_arriving else "") for q in qs],
            "shares": [_on_todays_basis(periods[q].get("shares") or 0, factors.get(q)) for q in qs],
            "price": [px.get(q) for q in qs],
            "value": [periods[q].get("value") for q in qs],     # None is a gap: unknown is not no dollars (#3149)
            "holders": [periods[q].get("holders") or 0 for q in qs]}


def build_chart_fig(ticker: str, periods: dict, enrichment: dict = None) -> dict:
    """Four stacked panels over the quarters, one y-axis each (#732 E, M7: the two dual-axis panels mixed scales a
    reader could not tell apart): shares (today's share basis), close, $ value, holders.

    A quarter still arriving (#514) is drawn as what it is, a part of itself (#521): its bars are hatched, its
    label carries the board's mark, the holders line goes dashed into it, and a note names it."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    series = chart_series(ticker, periods, enrichment)
    qs, still_arriving, labels = series["quarters"], series["arriving"], series["labels"]
    shares, value, holders, price = (series[k] for k in ("shares", "value", "holders", "price"))
    pattern = dict(shape=["/" if q in still_arriving else "" for q in qs], fgopacity=0.6)
    has_price = any(p is not None for p in price)
    titles = [f"{ticker} — 13F shares (today's share basis)"] + (["Close (same basis)"] if has_price else []) \
        + ["Market value held ($)", "Holders"]
    rows = len(titles)
    fig = make_subplots(rows=rows, cols=1, shared_xaxes=True, vertical_spacing=0.07, subplot_titles=titles)
    fig.add_trace(go.Bar(x=labels, y=shares, name="Shares", marker=dict(color=THEME_SCALE["c1"], pattern=pattern),
                         hovertemplate="%{y:,.0f}"), 1, 1)
    row = 2
    if has_price:
        fig.add_trace(go.Scatter(x=labels, y=price, name="Price", line=dict(color=THEME_SCALE["c2"], width=2)), row, 1)
        row += 1
    fig.add_trace(go.Bar(x=labels, y=value, name="Value ($)", marker=dict(color=THEME_SCALE["c3"], pattern=pattern),
                         hovertemplate="%{y:,.0f}"), row, 1)
    row += 1
    n = len(qs) - len(still_arriving)           # the settled quarters come first: the arriving set is a suffix
    fig.add_trace(go.Scatter(x=labels[:n], y=holders[:n], name="Holders",
                             line=dict(color=THEME_SCALE["c4"], width=2)), row, 1)
    if still_arriving:
        start = max(n - 1, 0)
        fig.add_trace(go.Scatter(x=labels[start:], y=holders[start:], name="Holders (filed so far)",
                                 line=dict(color=THEME_SCALE["c4"], width=2, dash="dash"), showlegend=False), row, 1)
        names = ", ".join(_qlabel(q) for q in sorted(still_arriving))
        fig.add_annotation(text=f"{ARRIVING_MARK} {names} still arriving: filed so far, not a drop",
                           xref="paper", yref="paper", x=0, y=-0.06, xanchor="left", yanchor="top",
                           showarrow=False, font=dict(size=12, color=THEME_TOKENS["dark"]["muted"]))
    # Each panel is titled, so no legend: on a phone it wrapped over the first title.
    fig.update_layout(template="plotly_dark", height=200 * rows + 80, hovermode="x unified", showlegend=False,
                      margin=dict(l=60, r=20, t=40, b=60 if still_arriving else 40))
    fig.update_xaxes(type="category")
    return fig.to_dict()


TYPE_SERIES = 6          # the categorical ramp has six hues (``--c1``..``--c6``); a seventh name is "Other"
OTHER_LABEL = "Other"


def build_type_fig(label: str, rows: list[dict], still_arriving=frozenset()) -> tuple[dict | None, str]:
    """``(figure, note)`` for one investor type (#760): a stacked area of each quarter's share (%) of the type's 13F
    portfolio, for the ``TYPE_SERIES`` tickers with the largest share in the newest quarter (then in any quarter,
    when the newest names fewer), and every other name as "Other", so each quarter adds up to 100. A ticker outside
    the type's stored top (``TYPE_TOP``) in a quarter is part of that quarter's rest, so it draws 0 there. The
    colour follows the ticker (the ramp in the order the names are ranked), never its place in one quarter. A
    quarter ``still_arriving`` carries the board's mark and the note names it. None when the type has no rows."""
    import plotly.graph_objects as go
    qs = sorted({r["period"] for r in rows})
    if not qs:
        return None, f"No 13F filer of type {label} in the store yet."
    share: dict[str, dict[str, float]] = {}
    for r in rows:
        if r.get("ticker"):
            share.setdefault(r["ticker"], {})[r["period"]] = float(r.get("share") or 0)
    newest = qs[-1]
    names = sorted(share, key=lambda t: (-share[t].get(newest, 0.0), -max(share[t].values()), t))[:TYPE_SERIES]
    labels = [_qlabel(q) + (ARRIVING_MARK if q in still_arriving else "") for q in qs]
    fig = go.Figure()
    for i, t in enumerate(names):
        fig.add_trace(go.Scatter(x=labels, y=[share[t].get(q, 0.0) for q in qs], name=t, mode="lines",
                                 stackgroup="one", line=dict(width=1.5, color=THEME_SCALE[f"c{i + 1}"]),
                                 hovertemplate=f"{t}: %{{y:.1f}}%<extra></extra>"))
    rest = [max(100.0 - sum(share[t].get(q, 0.0) for t in names), 0.0) for q in qs]
    fig.add_trace(go.Scatter(x=labels, y=rest, name=OTHER_LABEL, mode="lines", stackgroup="one",
                             line=dict(width=1, color="rgba(128,128,128,0.55)"), fillcolor="rgba(128,128,128,0.22)",
                             hovertemplate=f"{OTHER_LABEL}: %{{y:.1f}}%<extra></extra>"))
    # The legend sits under the plot: seven names wrap on a phone, and above it they would cover the plot.
    fig.update_layout(height=400, hovermode="x unified", showlegend=True,
                      legend=dict(orientation="h", y=-0.22, yanchor="top", x=0),
                      margin=dict(l=48, r=16, t=16, b=40))
    fig.update_xaxes(type="category", tickangle=-40, automargin=True)
    fig.update_yaxes(range=[0, 100], ticksuffix="%", nticks=6)
    last = next((r for r in rows if r["period"] == newest), {})
    filers, value, snap = last.get("type_filers"), last.get("type_value"), last.get("snapshot_date")
    note = (f"{label}: {filers or 0:,} filers, {_fmt_money(value)} in mapped stocks in {_qlabel(newest)}. "
            "Share of the type's 13F portfolio per quarter; names outside its top ten that quarter are in Other."
            + (f" Types are Unusual Whales' institution tags as of {snap}, applied to every quarter." if snap else "")
            + (f" {ARRIVING_MARK} {', '.join(_qlabel(q) for q in sorted(still_arriving))}: still arriving, filed "
               "so far." if still_arriving else ""))
    return fig.to_dict(), note


FILER_WINDOW = 20         # quarters the Investors view draws by default (five years, the approved mock of 18 Nov 2026)


def build_filer_fig(name: str, rows: list[dict], still_arriving=frozenset(),
                    quarters: int | None = FILER_WINDOW) -> tuple[dict | None, str]:
    """``(figure, note)`` for one filer's top holdings over time (#928): a stacked area of each quarter's weight (%)
    in the filer's own 13F book over its last ``quarters`` quarters (None: every stored one). The ``TYPE_SERIES``
    names with the highest weight anywhere in that window keep their colour (#788's rule: a name it sold out of
    still shows where it was large); every other name is "Other", so each quarter adds up to 100. ``rows`` are
    ``sec13f_filer_holdings`` rows. None when the filer has none."""
    import plotly.graph_objects as go
    qs = sorted({r["period"] for r in rows})
    if quarters:
        qs = qs[-quarters:]
    if not qs:
        return None, f"No 13F holdings of {name} in the store yet."
    keep = set(qs)
    weight: dict[str, dict[str, float]] = {}
    for r in rows:
        if r.get("ticker") and r["period"] in keep:
            weight.setdefault(r["ticker"], {})[r["period"]] = float(r.get("weight") or 0)
    names = sorted(weight, key=lambda t: (-max(weight[t].values()), t))[:TYPE_SERIES]
    labels = [_qlabel(q) + (ARRIVING_MARK if q in still_arriving else "") for q in qs]
    fig = go.Figure()
    for i, t in enumerate(names):
        fig.add_trace(go.Scatter(x=labels, y=[weight[t].get(q, 0.0) for q in qs], name=t, mode="lines",
                                 stackgroup="one", line=dict(width=1.5, color=THEME_SCALE[f"c{i + 1}"]),
                                 hovertemplate=f"{t}: %{{y:.1f}}%<extra></extra>"))
    rest = [max(100.0 - sum(weight[t].get(q, 0.0) for t in names), 0.0) for q in qs]
    fig.add_trace(go.Scatter(x=labels, y=rest, name=OTHER_LABEL, mode="lines", stackgroup="one",
                             line=dict(width=1, color="rgba(128,128,128,0.55)"), fillcolor="rgba(128,128,128,0.22)",
                             hovertemplate=f"{OTHER_LABEL}: %{{y:.1f}}%<extra></extra>"))
    fig.update_layout(height=400, hovermode="x unified", showlegend=True,
                      legend=dict(orientation="h", y=-0.22, yanchor="top", x=0),
                      margin=dict(l=48, r=16, t=16, b=40))
    fig.update_xaxes(type="category", tickangle=-40, automargin=True)
    fig.update_yaxes(range=[0, 100], ticksuffix="%", nticks=6)
    note = (f"Weight of each name in {name}'s own 13F book per quarter, {_qlabel(qs[0])} to {_qlabel(qs[-1])}. "
            f"The {len(names)} names with the highest weight anywhere in the window keep their colour; the rest is "
            f"{OTHER_LABEL}."
            + (f" {ARRIVING_MARK} {', '.join(_qlabel(q) for q in sorted(still_arriving & keep))}: still arriving, "
               "filed so far." if still_arriving & keep else ""))
    return fig.to_dict(), note


def filer_holdings_view(rows: list[dict], still_arriving=frozenset(),
                        splits_between=lambda tickers, was, now: {}, corrected=()) -> tuple[str | None, list[dict]]:
    """``(period, holdings)``: the filer's named holdings of its newest settled quarter, largest first, each with
    ``ticker``, ``weight`` (%), ``value``, ``shares`` and ``change`` (%, shares against the quarter before; None
    where the name was not among that quarter's stored largest, so a new position and one that only climbed into
    the top read alike). ``splits_between`` (``core.ownership``'s) puts the quarter before on this one's
    share basis. ``corrected`` are the filer's ``sec13f_corrected`` rows (#3167): a holding whose shares or value differ
    from the filing's carries ``filed_shares`` or ``filed_value`` too. ``(None, [])`` when no quarter is settled."""
    settled = sorted({r["period"] for r in rows} - set(still_arriving))
    if not settled:
        return None, []
    now = settled[-1]
    before = settled[-2] if len(settled) > 1 else None
    prev = {r["ticker"]: r for r in rows if before and r["period"] == before and r.get("ticker")}
    held = {r["ticker"] for r in rows if r["period"] == now and r.get("ticker")} & set(prev)
    splits = splits_between(held, before, now) if held else {}
    fixed = {r["ticker"]: r for r in corrected if r["period"] == now}
    out = []
    for r in sorted((r for r in rows if r["period"] == now and r.get("ticker")), key=lambda r: r.get("rank") or 0):
        p, sh = _before_on_this_basis(prev.get(r["ticker"], {}), r, splits.get(r["ticker"])), r.get("shares")
        out.append({"ticker": r["ticker"], "weight": r.get("weight"), "value": r.get("value"), "shares": sh,
                    "change": (sh / p - 1) * 100 if p and sh is not None else None,
                    # the holding less its corrected lines, plus those lines as filed
                    **{f"filed_{k}": r[k] - c[k] + c[f"filed_{k}"] for k in ("shares", "value")
                       if (c := fixed.get(r["ticker"])) and c[k] != c[f"filed_{k}"] and r.get(k) is not None}})
    return now, out


def _holding_key(r: dict) -> str:
    """One security across an ETF's quarters: its CUSIP, else its ISIN, else its name (as the history table keys it)."""
    return r.get("cusip") or r.get("isin") or str(r.get("name") or "").strip().upper()


def etf_holdings_view(rows: list[dict], prev_rows: list[dict] | None, exited_top: int = 10,
                      splits_between=lambda tickers, was, now: {}) -> dict:
    """The ETFs view's quarter (#1441): ``holdings`` largest first, each with ``ticker`` (None for a foreign or
    private holding, shown by ``name``, ``isin`` and ``country``), ``weight`` (% of net assets), ``value``,
    ``shares`` and ``change`` (shares against the quarter before: ``"new"`` for a holding that quarter lacked,
    ``"changed"`` for one under a new CUSIP (``_renamed``), None when there is no quarter before);
    ``exited``, the largest holdings of the quarter before that are gone; and the counts ``positions``, ``value``,
    ``no_ticker``, ``new`` and ``exits`` (None without a quarter before).

    A new CUSIP of the same security is the same holding, not a sale and a buy (live VTI, 2026q2 to 2026q3:
    Honeywell and DuPont took new CUSIPs and read as sold out). Its share change is not given: a reverse split or a
    spin-off moves the count without a trade (DuPont 12.97M to 4.34M shares).

    ``splits_between`` (``core.ownership``'s) puts the count of the quarter before on this quarter's share basis,
    between the fund's own report dates, which are often not quarter ends."""
    prev = None if prev_rows is None else {_holding_key(r): r for r in prev_rows}
    keys = {_holding_key(r) for r in rows}
    renamed = {} if prev is None else _renamed(rows, prev_rows)
    # One date a side: a fund files one report a quarter.
    now, before = (next((r["report_date"] for r in side or [] if r.get("report_date")), None)
                   for side in (rows, prev_rows))
    names = {r["ticker"] for r in rows if r.get("ticker")}
    splits = splits_between(names, before, now) if now and before and names else {}
    holdings = []
    for r in sorted(rows, key=lambda r: -(r.get("value") or 0)):
        p = None if prev is None else prev.get(_holding_key(r))
        if p is None and _same_isin(r, was := (prev or {}).get(renamed.get(_holding_key(r)))):
            p = was
        sh = r.get("shares")
        if prev is None:
            change = None
        elif p is None:
            change = "changed" if _holding_key(r) in renamed else "new"
        else:
            was = _before_on_this_basis(p, r, splits.get(r.get("ticker")))
            change = (sh or 0) - (was or 0) if sh is not None else None
        holdings.append({"ticker": r.get("ticker"), "name": r.get("name"), "isin": r.get("isin"),
                         "country": r.get("country"), "weight": r.get("weight"), "value": r.get("value"),
                         "shares": sh, "change": change})
    paired = set(renamed.values())
    gone = [] if prev is None else sorted((r for k, r in prev.items() if k not in keys and k not in paired),
                                          key=lambda r: -(r.get("value") or 0))
    return {"holdings": holdings,
            "exited": [{"ticker": r.get("ticker"), "name": r.get("name"), "isin": r.get("isin"),
                        "country": r.get("country"), "value": r.get("value")} for r in gone[:exited_top]],
            "positions": len(rows), "value": sum(r.get("value") or 0 for r in rows),
            "no_ticker": sum(1 for r in rows if not r.get("ticker")),
            "new": None if prev is None else sum(1 for h in holdings if h["change"] == "new"),
            "exits": None if prev is None else len(gone)}


def _name_key(r: dict) -> str:
    return " ".join(str(r.get("name") or "").upper().split())


def _same_isin(r: dict, was: dict | None) -> bool:
    """One ISIN, and a CUSIP that one quarter lacks: the share counts compare. Two CUSIPs under one ISIN do not (a
    filer that kept the old ISIN after a reverse split)."""
    return bool(was and r.get("isin") and r["isin"] == was.get("isin") and not (r.get("cusip") and was.get("cusip")))


def _renamed(rows: list[dict], prev_rows: list[dict]) -> dict[str, str]:
    """``{new key: old key}`` of the holdings that are one security under two keys (#1749): the same ISIN (a filer gave
    the CUSIP in one quarter only), else the same issuer name, else the same ticker (a new CUSIP and a new name:
    Carnival's move in VOO, 2026q3). Not by GLEIF's LEI: after these it pairs 0 to 4 holdings a quarter, half of them
    another share class (measured 22 Dec 2026)."""
    keys, prev = {_holding_key(r) for r in rows}, {_holding_key(r) for r in prev_rows}
    new = [r for r in rows if _holding_key(r) not in prev]
    gone = [r for r in prev_rows if _holding_key(r) not in keys]
    out: dict[str, str] = {}

    def pair(field: str) -> None:
        """One holding with one holding: a value that two holdings of either quarter share pairs nothing."""
        was_n, now_n = (Counter(r.get(field) for r in side) for side in (prev_rows, rows))
        was = {r[field]: _holding_key(r) for r in gone if r.get(field) and was_n[r[field]] == 1}
        for r in new:
            was_key = was.get(r.get(field))
            if was_key and now_n[r[field]] == 1 and _holding_key(r) not in out and was_key not in out.values():
                out[_holding_key(r)] = was_key

    pair("isin")
    by_name = {_name_key(r): _holding_key(r) for r in gone if _name_key(r) and _holding_key(r) not in out.values()}
    for r in sorted(new, key=lambda r: -(r.get("value") or 0)):
        if _holding_key(r) not in out and (was_key := by_name.pop(_name_key(r), None)) is not None:
            out[_holding_key(r)] = was_key
    pair("ticker")
    return out


def options_view(rows: list[dict], top: int = 15) -> dict:
    """A ticker's option lines in its newest 13F quarter, for the row's detail (#1447): ``period``, ``filers``,
    ``call_value`` and ``put_value`` (the underlying's dollars), ``mm_share`` (% of those dollars market makers and
    banks hold, None without any), and the ``funds`` and ``market_makers`` lists, largest call plus put first, at
    most ``top`` each. Exposure only: never a ratio, a volume or a leverage, and never part of the long book."""
    def side(r, k):
        return r.get(k) or 0
    total = sum(side(r, "call_value") + side(r, "put_value") for r in rows)
    mm = sum(side(r, "call_value") + side(r, "put_value") for r in rows if r.get("market_maker"))
    order = sorted(rows, key=lambda r: -(side(r, "call_value") + side(r, "put_value")))
    keep = ("cik", "filer_name", "call_shares", "call_value", "put_shares", "put_value", "contracts_read")
    return {"period": rows[0].get("period") if rows else None, "filers": len({r.get("cik") for r in rows}),
            "call_value": sum(side(r, "call_value") for r in rows), "put_value": sum(side(r, "put_value") for r in rows),
            "mm_share": round(100 * mm / total, 1) if total else None,
            "funds": [{k: r.get(k) for k in keep} for r in order if not r.get("market_maker")][:top],
            "market_makers": [{k: r.get(k) for k in keep} for r in order if r.get("market_maker")][:top]}


def prn_view(rows: list[dict], top: int = 12) -> dict:
    """An issuer's convertible notes in 13F books in its newest quarter, for the row's detail (#1450): ``period``,
    ``par`` (principal, never shares), ``value``, ``filers``, ``notes`` (distinct CUSIPs) and ``rows``, largest par
    first, at most ``top``."""
    order = sorted(rows, key=lambda r: -(r.get("par") or 0))
    return {"period": rows[0].get("period") if rows else None, "par": sum(r.get("par") or 0 for r in rows),
            "value": sum(r.get("value") or 0 for r in rows), "filers": len({r.get("cik") for r in rows}),
            "notes": len({r.get("cusip") for r in rows}),
            "rows": [{k: r.get(k) for k in ("filer_name", "cusip", "name_of_issuer", "title_of_class", "par", "value")}
                     for r in order[:top]]}


# A half-month whose peak fail reaches this % of shares outstanding is a spike: Reg SHO's own threshold level. A
# rule on the name's own median flagged nearly every large cap (measured 3 Dec 2026), so it is not used.
FTD_SPIKE_PCT = 0.5


def short_pressure_view(data: dict) -> dict:
    """A ticker's short pressure for the row's detail (avo 2 Dec 2026, #1423, research of 2 Dec): the Reg SHO
    threshold list (``on`` the newest list, ``days`` in a row up to it, ``as_of``) and the fails to deliver per SEC
    half-month (``halves``: the peak day's shares, that as % of shares outstanding, ``spike``), newest first.
    A spike is a peak of ``FTD_SPIKE_PCT`` % of the shares or more. The fails lag by about half a month, so this
    supports the list flag rather than standing alone."""
    on_days, every = set(data.get("list_days") or []), list(data.get("every_list_day") or [])
    newest = every[-1] if every else None
    run = 0
    for d in reversed(every):
        if d not in on_days:
            break
        run += 1
    shares = data.get("shares")
    peaks: dict[str, float] = {}
    for r in data.get("ftd") or []:
        day = str(r.get("settlement_date") or "")
        if not day or r.get("quantity") is None:
            continue
        half = day[:7] + ("a" if int(day[8:10]) <= 15 else "b")
        peaks[half] = max(peaks.get(half, 0.0), float(r["quantity"]))
    halves = []
    for half in sorted(peaks, reverse=True):
        q = peaks[half]
        pct = 100.0 * q / shares if shares else None
        halves.append({"half": half, "shares": q, "pct": pct, "spike": pct is not None and pct >= FTD_SPIKE_PCT})
    return {"regsho": {"on": bool(newest and newest in on_days), "days": run, "as_of": newest,
                       "seen": len(on_days)},
            "halves": halves}


# A fund whose swap notional on one stock reaches this share of its net assets is "levered" to it (avo 4 Dec 2026,
# on the mock of #1448: "OK." to the cut at 50 %): the single-stock 2x funds sit near 100 %, an index fund's
# replication swap beside the stock is a fraction of a percent.
LEVERED_SHARE = 0.5


def swaps_view(rows: list[dict], top: int = 8) -> dict:
    """A ticker's registered-fund swap exposure for the row's detail (#1448, avo 4 Dec 2026: a card per stock, levered
    funds apart from the others): total-return swaps only (a credit or rate swap is not exposure to the stock),
    one line per fund (its swaps with every counterparty summed: avo 6 Dec 2026 "fon toplamına göre", after a 2x fund
    showed as four swaps of 44 %, 43 %, 29 % and 7 %, none of them levered), ``levered`` the funds whose net swap
    notional is ``LEVERED_SHARE`` of their net assets or more and ``other`` the rest, each with its long and short
    notional and its fund count, and the ``top`` funds by absolute net notional with the fund's name, net assets and
    share. ``report_date`` is the newest report among them; N-PORT is public about 60 days after it."""
    lines = [r for r in rows if r.get("swap_kind") == "total_return" and r.get("notional_usd") is not None]
    funds: dict = {}
    for r in lines:
        key = r.get("series_id") or r.get("series_name")
        f = funds.setdefault(key, {"series_id": r.get("series_id"), "fund": r.get("series_name") or r.get("series_id"),
                                   "net_assets": r.get("net_assets"), "notional": 0.0, "share": 0.0,
                                   "report_date": None})
        f["notional"] += r["notional_usd"]
        f["share"] += (r.get("share_of_net_assets") or 0) * (1 if r["notional_usd"] >= 0 else -1)
        f["net_assets"] = f["net_assets"] or r.get("net_assets")
        day = str(r["report_date"]) if r.get("report_date") else None
        f["report_date"] = max(filter(None, (f["report_date"], day)), default=None)
    for f in funds.values():
        f["share"] = abs(f["notional"]) / f["net_assets"] if f["net_assets"] else abs(f["share"])
        f["levered"] = f["share"] >= LEVERED_SHARE

    def group(sel: list[dict]) -> dict:
        return {"long": sum(f["notional"] for f in sel if f["notional"] > 0),
                "short": -sum(f["notional"] for f in sel if f["notional"] < 0),
                "funds": len(sel)}

    every = list(funds.values())
    order = sorted(every, key=lambda f: (-abs(f["notional"]), f["series_id"] or ""))
    dates = [f["report_date"] for f in every if f["report_date"]]
    return {"levered": group([f for f in every if f["levered"]]),
            "other": group([f for f in every if not f["levered"]]), "lines": len(lines),
            "report_date": max(dates) if dates else None, "quarter": next((r.get("quarter") for r in lines), None),
            "rows": [{k: f[k] for k in ("fund", "net_assets", "notional", "share", "levered", "report_date")}
                     for f in order[:top]]}


def owners_view(rows: list[dict], top: int = 10) -> dict:
    """A ticker's holders of 5 % or more from Schedule 13D and 13G (avo 2 Dec 2026, #1423), for the row's detail:
    each filer's newest filing, its largest reporting person (a group files one line per member, the largest is
    the group's own total), largest percent first, at most ``top``. A filer whose newest filing is under 5 % has
    left and is not listed. ``kind`` is ``D`` (may seek to influence) or ``G`` (passive); ``switched`` marks a
    filer whose earlier filing was a 13G and whose newest is a 13D, which is the signal the panel is for."""
    by_acc: dict[str, dict] = {}
    for r in rows:
        if r.get("percent") is None and r.get("amount") is None:
            continue
        best = by_acc.get(r.get("accession"))
        if best is None or (r.get("percent") or 0) > (best.get("percent") or 0):
            by_acc[r.get("accession")] = r
    filings: dict[str, list[dict]] = {}
    for r in by_acc.values():
        filings.setdefault(r.get("filer_cik") or r.get("filer_name"), []).append(r)
    out = []
    for runs in filings.values():
        runs.sort(key=lambda r: (r.get("filed") or "", r.get("accession") or ""))
        last = runs[-1]
        if (last.get("percent") or 0) < 5:
            continue
        kind = "D" if "13D" in (last.get("form") or "").upper() else "G"
        was_g = any("13D" not in (r.get("form") or "").upper() for r in runs[:-1])
        out.append({"filer_name": last.get("filer_name") or last.get("person_name"), "percent": last.get("percent"),
                    "amount": last.get("amount"), "filed": last.get("filed"), "kind": kind,
                    "switched": kind == "D" and was_g})
    out.sort(key=lambda e: -(e["percent"] or 0))
    return {"rows": out[:top], "total": len(out)}


LOBBYING_QUARTERS = 8
LOBBYING_SILENT = 2          # quarters without a report after which an own registrant is taken as gone (#2784: IFF)
LOBBYING_ARRIVES = 27        # days after a quarter's end: reports are due on day 20, plus a week to post and fetch them


def lobbying_view(rows: list[dict], today: date | None = None, top: int = 10,
                  whole: Collection[str] | None = None) -> dict:
    """A company's lobbying spend for the row's detail (#1864) from ``ownership.lobbying``: the last eight quarters
    that ended, each with one ``amount``. In-house ``expenses`` already hold what was paid to outside firms, so they
    stand alone when there are any (``in_house``); else the outside firms' ``income`` is summed; never both.
    ``partial`` marks a quarter whose reports are still arriving, whose filing list was not read to its end (not in
    ``whole``; None: not asked), or where an own registrant of the company that reported spend before, and filed no
    termination since, has no report; from its ``LOBBYING_SILENT``-th silent quarter on it no longer counts as one.
    ``filers`` are the newest whole quarter's with
    an amount, largest first, ``counted`` false for a firm the in-house amount already holds."""
    today = today or date.today()
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r["quarter"], []).append(r)
    quarters, year, q = [], today.year, (today.month + 2) // 3
    for _ in range(LOBBYING_QUARTERS):
        end = date(year, 3 * q - 2, 1) - timedelta(days=1)
        year, q = (year, q - 1) if q > 1 else (year - 1, 4)
        reports = by.get(f"{year}q{q}", [])
        own = [r["expenses"] for r in reports if r.get("expenses")]
        paid = own or [r["income"] for r in reports if r.get("income") is not None]
        quarters.insert(0, {"quarter": f"{year}q{q}", "amount": sum(paid) if paid else None, "in_house": bool(own),
                            "partial": (today - end).days < LOBBYING_ARRIVES
                            or (whole is not None and f"{year}q{q}" not in whole)})
    spending: set = set()                                # the company's own registrants, until they terminate
    silent: dict = {}                                    # the quarters in a row each of them filed nothing
    for x in quarters:
        own = [r for r in by.get(x["quarter"], [])
               if r.get("self_filed") or r.get("expenses") or r["registrant_id"] in spending]
        ended = {r["registrant_id"] for r in own if r["filing_type"][1] in "T@"}
        spending = (spending | {r["registrant_id"] for r in own if r.get("expenses")}) - ended
        if x["partial"]:                                 # its reports can still come: no silence
            continue
        silent = {i: silent.get(i, 0) + 1 for i in spending - {r["registrant_id"] for r in own}}
        spending -= {i for i, n in silent.items() if n >= LOBBYING_SILENT}
        x["partial"] = any(i in spending for i in silent)                      # one filed nothing: a false fall
    newest = next((x for x in reversed(quarters) if x["amount"] is not None and not x["partial"]), None)
    filers = []
    for r in by.get(newest["quarter"], []) if newest else []:
        own = bool(r.get("expenses"))
        if own or r.get("income") is not None:
            filers.append({"filer": r.get("registrant_name"), "client": r.get("client_name"), "in_house": own,
                           "amount": r["expenses"] if own else r["income"], "counted": own or not newest["in_house"]})
    filers.sort(key=lambda f: (not f["counted"], -f["amount"], f["filer"] or ""))
    fetched = max((r["fetched_at"] for r in rows if r.get("fetched_at")), default=None)
    return {"quarters": quarters if any(x["amount"] is not None for x in quarters) else [], "newest": newest,
            "filers": filers[:top], "total": len(filers),
            "retrieved": datetime.fromtimestamp(fetched).date().isoformat() if fetched else None}


def reported_by_view(rows: list[dict], top: int = 25) -> dict:
    """The Investors view's "reported by another manager" card (#1449): one entry per filer, ``partial`` for a
    combination report, ``managers`` the cover page's list in its order; combination reports first, then the
    longest lists. ``total`` counts the filers before the cut to ``top``."""
    by: dict[str, dict] = {}
    for r in rows:
        e = by.setdefault(r.get("cik"), {"cik": r.get("cik"), "filer_name": r.get("filer_name"),
                                         "period": r.get("period"), "partial": bool(r.get("partial")),
                                         "managers": []})
        if r.get("manager_name"):
            e["managers"].append(r["manager_name"])
    out = sorted(by.values(), key=lambda e: (not e["partial"], -len(e["managers"]), e["filer_name"] or ""))
    return {"filers": out[:top], "total": len(out)}


# The Congress tab (#1864). A link is kept only for the two offices' own hosts; the tag names what is not a plain stock.
CONGRESS_HOSTS = ("https://disclosures-clerk.house.gov/", "https://efdsearch.senate.gov/")
CONGRESS_STOCK = ("", "ST", "STOCK")
CONGRESS_ASSETS = {"OP": "option", "STOCK OPTION": "option", "CS": "bond", "CORPORATE BOND": "bond", "EF": "ETF",
                   "RS": "restricted stock"}


def _band(lo: float | None, hi: float | None, raw: str | None) -> str:
    """A report's amount band in short form: ``$15K–50K``, ``over $50M``, an exact figure as itself."""
    def short(v: float) -> str:
        if v >= 1e6:
            return f"{v / 1e6:.1f}".rstrip("0").rstrip(".") + "M"
        return f"{v / 1e3:.0f}K" if v >= 1e3 else f"{v:,.0f}"
    if lo is None:
        return raw or "—"
    if hi is None:                          # an open band; a band cut off in the PDF stays as it was read
        return f"over ${short(lo)}" if raw and (raw.startswith("Over") or raw.endswith("+")) else raw or "—"
    return f"${lo:,.0f}" if lo == hi else f"${short(lo)}–{short(hi)}"


def congress_view(rows: list[dict]) -> dict:
    """The Congress tab's trades (#1864) from ``ownership.congress_reports``: every trade with a ticker, newest
    filing first. A trade two reports carry is shown once, from the report filed first (two equal lines of one report
    are two trades). A trade date after its filing date cannot be right: it is left out and marked ``date_bad``.
    ``no_ticker`` and ``repeats`` count what is not listed; ``paper`` lists the scanned reports nobody parsed."""
    def link(r: dict) -> str | None:
        url = r.get("url") or ""
        return url if url.startswith(CONGRESS_HOSTS) else None

    def office(r: dict) -> str:
        seat = r.get("office") or ""
        return f"House · {seat[:2]}-{seat[2:]}" if r["chamber"] == "House" and len(seat) > 2 else r["chamber"]

    first: dict[tuple, str] = {}
    out, no_ticker, repeats = [], 0, 0
    trades = [r for r in rows if r["report_status"] == "ok"]
    for r in sorted(trades, key=lambda r: (r["filing_date"], str(r["report_id"]), r["line"] or 0)):
        if not r.get("ticker"):
            no_ticker += 1
            continue
        key = tuple(r.get(k) for k in ("chamber", "filer_name", "owner", "account", "ticker", "asset_name", "txn_type",
                                       "transaction_date", "amount_range"))
        if first.setdefault(key, r["report_id"]) != r["report_id"]:
            repeats += 1
            continue
        traded, filed = r.get("transaction_date"), r["filing_date"]
        bad = traded is not None and traded > filed
        kind = (r.get("asset_type") or "").strip()
        out.append({
            "ticker": r["ticker"], "asset": r.get("asset_name"),
            "tag": None if kind.upper() in CONGRESS_STOCK else CONGRESS_ASSETS.get(kind.upper(), kind),
            "member": r.get("filer_name"), "office": office(r),
            "owner": None if r.get("owner") == "self" else r.get("owner"),
            "type": r.get("txn_type"), "type_raw": r.get("txn_type_raw"),
            "amount": _band(r.get("amount_min"), r.get("amount_max"), r.get("amount_range")),
            "traded": None if bad else traded, "date_bad": bad, "filed": filed,
            "lag": None if bad or traded is None
            else (datetime.fromisoformat(filed) - datetime.fromisoformat(traded)).days,
            "url": link(r)})
    out.sort(key=lambda t: (t["member"] or "", t["ticker"]))
    out.sort(key=lambda t: (t["filed"], t["traded"] or ""), reverse=True)
    paper = sorted(({"member": r.get("filer_name"), "office": office(r), "filed": r["filing_date"], "url": link(r)}
                    for r in rows if r["report_status"] == "paper"), key=lambda p: p["filed"], reverse=True)
    return {"rows": out, "no_ticker": no_ticker, "repeats": repeats, "paper": paper}


SECTOR_COLS = 3          # small multiples per row; 11 GICS sectors and Unclassified fill four rows


def build_sector_fig(label: str, rows: list[dict], still_arriving=frozenset()) -> dict | None:
    """Sector exposure over time for one investor type (#788 A1, plan step 12): small multiples, one panel per
    sector on one shared y scale (the share of the type's 13F portfolio, %), rather than a ten-colour stack where
    the small sectors are slivers. ``rows`` are ``sec13f_type_sector`` rows. None when there are none."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    qs = sorted({r["period"] for r in rows})
    if not qs:
        return None
    share: dict[str, dict] = {}
    for r in rows:
        share.setdefault(r.get("sector") or UNCLASSIFIED, {})[r["period"]] = float(r.get("share") or 0)
    newest = qs[-1]
    sectors = sorted(share, key=lambda s: (-share[s].get(newest, 0.0), s))
    nrows = -(-len(sectors) // SECTOR_COLS)
    labels = [_qlabel(q) + (ARRIVING_MARK if q in still_arriving else "") for q in qs]
    top = max(v for per in share.values() for v in per.values()) or 1.0
    fig = make_subplots(rows=nrows, cols=SECTOR_COLS, shared_xaxes=True, shared_yaxes=True,
                        subplot_titles=[f"{s} {share[s].get(newest, 0.0):.1f}%" for s in sectors],
                        vertical_spacing=0.08, horizontal_spacing=0.04)
    for i, sector in enumerate(sectors):
        fig.add_trace(go.Scatter(x=labels, y=[share[sector].get(q, 0.0) for q in qs], name=sector, mode="lines",
                                 fill="tozeroy", line=dict(width=1.5, color=THEME_SCALE["c1"]),
                                 hovertemplate=f"{sector} %{{x}}: %{{y:.1f}}%<extra></extra>"),
                      i // SECTOR_COLS + 1, i % SECTOR_COLS + 1)
    fig.update_yaxes(range=[0, top * 1.08], ticksuffix="%", nticks=3)
    fig.update_xaxes(type="category", nticks=4, tickangle=0)
    fig.update_layout(template="plotly_dark", height=150 * nrows + 60, showlegend=False,
                      margin=dict(l=44, r=10, t=36, b=30),
                      title=dict(text=f"{label}: share of the 13F portfolio by sector", x=0, font=dict(size=13)))
    for a in fig.layout.annotations:
        a.font = dict(size=11)
    return fig.to_dict()


def build_flow_fig(label: str, rows: list[dict], still_arriving=frozenset()) -> dict | None:
    """Dollars bought and sold per quarter by one investor type's continuing filers (#788 A4, plan step 12): two
    stacked panels on one quarter axis (gross bought and sold as bars, the net as its own bars below), never a dual
    axis. ``rows`` are ``sec13f_type_flow`` rows. None when there are none."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    rows = sorted(rows, key=lambda r: r["period"])
    if not rows:
        return None
    labels = [_qlabel(r["period"]) + (ARRIVING_MARK if r["period"] in still_arriving else "") for r in rows]
    bought = [float(r.get("bought") or 0) for r in rows]
    sold = [-float(r.get("sold") or 0) for r in rows]
    net = [float(r.get("net") or 0) for r in rows]
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.12, row_heights=[0.6, 0.4],
                        subplot_titles=(f"{label}: bought and sold ($)", "Net ($)"))
    fig.add_trace(go.Bar(x=labels, y=bought, name="Bought", marker_color=THEME_SCALE["c1"],
                         hovertemplate="%{x} bought: $%{y:,.0f}<extra></extra>"), 1, 1)
    fig.add_trace(go.Bar(x=labels, y=sold, name="Sold", marker_color=THEME_SCALE["c3"], customdata=[-v for v in sold],
                         hovertemplate="%{x} sold: $%{customdata:,.0f}<extra></extra>"), 1, 1)
    fig.add_trace(go.Bar(x=labels, y=net, name="Net",
                         marker_color=[THEME_SCALE["c2"] if v >= 0 else THEME_SCALE["c4"] for v in net],
                         hovertemplate="%{x} net: $%{y:,.0f}<extra></extra>"), 2, 1)
    fig.update_layout(template="plotly_dark", height=460, barmode="relative", showlegend=False,
                      margin=dict(l=60, r=10, t=40, b=40))
    fig.update_xaxes(type="category")
    fig.update_yaxes(tickprefix="$")
    return fig.to_dict()


#: The snapshot columns the table keeps (avo 12 Nov 2026: the board must fit his 1187 px laptop with no sideways
#: scroll). The other snapshot values ride the payload as before and are shown in the row's detail panel.
_TABLE_SNAP = ("value", "pct_out", "netflow", "streak")

_SNAP_COLS = [
    ("value", "Value ($)"),
    ("pct_out", "% Out"),
    ("holders", "Holders"),
    ("new_exit", "New/Exit"),
    ("breadth", "Breadth"),
    ("top10", "Top10%"),
    ("hhi", "HHI"),
    ("netflow", "Net flow"),
    ("streak", "Streak"),
    ("accel", "Accel"),
    ("price_delta", "Price Δ"),
    ("short", "Short%"),
    ("insider_buys", "Insider buys 90d"),
]


def board_entries(totals: dict, meta: dict, enrichment: dict = None) -> tuple[list, list]:
    """``(quarters, entries)``: the board's quarter columns and one entry per ticker, in board order (most shares in
    the latest quarter first). The board renders these."""
    quarters = _quarters(totals)
    still_arriving = arriving(totals, quarters)
    enrichment = enrichment or {}
    entries = []
    for t, periods in totals.items():
        factors = (enrichment.get(t) or {}).get("split_factor") or {}
        moved = _moved(t, (enrichment.get(t) or {}).get("breaks"), quarters, factors)
        reportable = _reportable((enrichment.get(t) or {}).get("breaks"))
        flows = []          # per quarter: the change in shares of the filers that reported in both quarters
        filed = []
        shares = []
        chgs = []
        prev = None
        last = None
        last_period = None
        for i, q in enumerate(quarters):
            cell = periods.get(q)
            s_filed = cell["shares"] if cell else None
            filed.append(s_filed)
            s = _on_todays_basis(s_filed, factors.get(q))
            shares.append(s)
            # No change against a quarter still arriving, in either direction: it holds a part of itself, so the
            # comparison is a measurement of how much of it has been filed (#514).
            # No change against a quarter still arriving, in either direction: it holds a part of itself. The
            # "out of" half is a tautology while the set is a suffix; it is kept as cheap defence.
            # Over the filers that reported in both quarters (#732 decision B): this quarter less the filers that
            # started reporting, against the quarter before less the filers that stopped, both on today's basis.
            cont = None
            if not (i == 0 or q in still_arriving or quarters[i - 1] in still_arriving) and s is not None \
                    and prev is not None and q not in reportable:
                started, stopped = moved.get(q, (0.0, 0.0))
                cont = (s - started, prev - stopped)
            chgs.append(_pct(*cont) if cont else None)
            flows.append(cont[0] - cont[1] if cont else None)
            prev = s
            if cell and q not in still_arriving:
                # The snapshot block (holders, breadth, value, the flows) is the last *settled* quarter's, for the
                # same reason. Its share counts go on today's basis like the columns (#732).
                f = factors.get(q)
                last = {**cell, **{k: _on_todays_basis(cell.get(k), f) for k in ("shares", "buy_flow", "sell_flow")}}
                if q in reportable:         # a closed quarter's stored cell can still hold the counts (#2664)
                    last.update(dict.fromkeys(("new_holders", "exited_holders", "buy_flow", "sell_flow",
                                               "breadth_chg")))
                last_period = q
        info = meta.get(t, {})
        enr = enrichment.get(t, {})

        # Over the settled quarters only: a quarter still arriving is below the one before it by construction, so
        # it would end every streak and poison the acceleration (#514).
        kept = [i for i, q in enumerate(quarters) if q not in still_arriving]
        s_chgs = [chgs[i] for i in kept]
        streak = 0              # quarters in a row whose continuing filers added shares (#732 decision B)
        for c in reversed(s_chgs[1:]):
            if c is not None and c > 0:
                streak += 1
            else:
                break
        accel = None
        if len(s_chgs) >= 3 and s_chgs[-1] is not None and s_chgs[-2] is not None:
            accel = s_chgs[-1] - s_chgs[-2]

        pct_out, pct_note = _pct_out(last, enr)
        if "etf_13f" in enr:
            pct_note = ETF_PCT_NOTE
        so = enr.get("shares_outstanding")
        netflow = flows[quarters.index(last_period)] if last_period else None

        price_delta = None
        px = enr.get("price") or {}
        # The closes come on today's share basis (``prices.quarter_end_closes``); the factor is for the shares only (#2988).
        prices = {q: px[q] for q in quarters if px.get(q) is not None}
        price = prices[max(prices)] if prices else None     # the newest quarter-end price the board has
        if len(prices) >= 2:
            pq = sorted(prices)
            fp, lp = prices[pq[0]], prices[pq[-1]]
            if fp and fp > 0:
                price_delta = (lp / fp - 1) * 100.0

        settled_qs = {q for q in quarters if q not in still_arriving}
        entries.append({
            "ticker": t, "name": info.get("name", ""), "sector": _row_sector(info.get("sector")),
            "breaks": _breaks(enr.get("breaks"), quarters, settled_qs, factors, dict(zip(quarters, shares))),
            "break_mark": _break_mark(enr.get("breaks"), last_period, factors, dict(zip(quarters, shares))),
            "reportable": sorted(reportable),
            "corrected": _corrected(enr.get("corrected"), quarters, periods),
            "netflow": netflow, "netflow_pct": netflow / so * 100.0 if netflow is not None and so else None,
            "shares": shares, "chgs": chgs, "last": last, "last_period": last_period,
            "streak": streak, "accel": accel, "pct_out": pct_out, "pct_note": pct_note,
            "pct_estimate": enr.get("shares_source") == "estimate",
            "price_delta": price_delta, "price": price,
            "short_pct": enr.get("short_pct"), "short_pct_as_of": enr.get("short_pct_as_of"),
            "insider_buys": enr.get("insider_buys"), "etf_13f": enr.get("etf_13f"),
            "shares_filed": filed, "split_factor": {q: factors[q] for q in quarters if q in factors},
            "shares_outstanding": so,
        })

    order = max((i for i, q in enumerate(quarters) if q not in still_arriving), default=len(quarters) - 1)
    entries.sort(key=lambda e: (e["shares"][order] is None, -(e["shares"][order] or 0)))
    return quarters, entries


#: Why an ETF row has no % Out (avo S5, 2 Dec 2026; #1436): it shows its holders and $ held with their change.
ETF_PCT_NOTE = "ETF: no % of units outstanding (they change every day); institutions holding it, change on the quarter"

#: 13F can count one block twice (a lent share by lender and borrower, a fund and its manager), so up to this a
#: share over 100% is shown with a mark; above it the shares count or the CUSIP map is wrong (decision K).
PCT_OUT_DOUBLE_MAX = 150.0


def _pct_out(last: dict | None, enr: dict) -> tuple[float | None, str | None]:
    """``(% Out, note)``: the newest settled quarter's 13F shares over the shared reader's shares outstanding
    (#646). None with a note where there is no count, or where the share is over ``PCT_OUT_DOUBLE_MAX``."""
    so = enr.get("shares_outstanding")
    if not (last and last.get("shares")):
        return None, None
    if not so:
        return None, enr.get("shares_note")
    pct = last["shares"] / so * 100.0
    if pct > PCT_OUT_DOUBLE_MAX:
        return None, f"13F shares are {pct:,.0f}% of {so:,.0f} shares outstanding: shares count or CUSIP map wrong, check"
    return pct, None


def _short_cell(e: dict):
    """The Short% cell (#576, decision A): FINRA's newest settlement short interest over the shares outstanding
    ``% Out`` divides by, with the settlement date; ``≈`` where those shares are an estimate."""
    pct = e.get("short_pct")
    if pct is None:
        return _cell("—", None, "zero")
    est = e.get("pct_estimate")
    note = (f"FINRA short interest, settlement {e.get('short_pct_as_of')}; of shares outstanding"
            + (" (estimate: market cap ÷ price)" if est else ""))
    return _cell(("≈" if est else "") + _f(pct, 1, "%", False), pct, "zero", note)


def _insider_cell(e: dict):
    """The insider-buys cell: the $ of open-market buys by officers, directors and 10 % owners in the last 90 days
    and how many insiders bought, ``✱`` when two or more bought within 30 days of each other (a cluster)."""
    b = e.get("insider_buys")
    if not b:
        return _cell("—", None, "zero", "no open-market insider buy (Form 4 code P) in the last 90 days")
    if not b["buys"]:
        return _cell("—", None, "zero", f"no open-market insider buy counted in the last 90 days: {b['dropped']} line(s) "
                                        "left out, price far from the stock's close (a filing typo or an agreed price)")
    text = f"{_fmt_money(b['usd'])} · {b['buyers']}" + (" ✱" if b.get("cluster") else "")
    note = (f"{b['buys']} open-market buy(s) by {b['buyers']} insider(s) in the last 90 days, newest {b['newest']}"
            + ("; cluster: two or more insiders within 30 days" if b.get("cluster") else "")
            + (f"; {b['dropped']} line(s) left out: price far from the stock's close (a filing typo or an agreed price)"
               if b.get("dropped") else ""))
    return _cell(text, b["usd"], "pos", note)


def _pct_cell(e: dict, of: str | None):
    """The ``% Out`` cell: ``≈`` before an estimate (market cap ÷ price), ``†`` after a share over 100% (13F double
    counting), a dash with the reason where there is no number (decisions I and K)."""
    pct = e["pct_out"]
    if pct is None:
        return _cell("—", None, "zero", e.get("pct_note") or of)
    text = ("≈" if e.get("pct_estimate") else "") + _f(pct, 1, "%", False)
    notes = [of] if of else []
    if e.get("pct_estimate"):
        notes.append("estimate: market cap ÷ price, no SEC shares count")
    if pct > 100:
        text += "†"
        notes.append("over 100%: 13F can count one block twice (lent shares, a fund and its manager)")
    return _cell(text, pct, "zero", "; ".join(notes) or None)


def _val(v):
    """The ``data-val`` as a JSON value: the number itself, or ``None`` (JSON null) where the old markup wrote ``""``.

    A NaN or infinite float is ``None`` too: ``JSON.parse`` refuses them, so one would make the whole payload
    unreadable; such a cell sorts with the missing numbers.
    """
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return None
    return v


def _cell(text, val, cls, title=None):
    """One payload cell: ``[text, val, cls]`` (plus ``title`` when given). ``val`` is JSON-ready; ``text`` is raw
    (the page writes it with ``textContent``, so it is never markup)."""
    return [text, _val(val), cls, title] if title is not None else [text, _val(val), cls]


def _payload(quarters: list, entries: list, fields: dict | None = None) -> dict:
    """``{"cols", "rows", "fields"}`` for the payload route (#429, KF #375): the cells as data plus filter rows.

    The filter rows ride the payload, not the HTML, so a 14k-row board stays small.
    """
    by_field = {r["ticker"]: r for r in (fields or [])}
    cols = ([f"sh_{q}" for q in quarters] + [f"ch_{q}" for q in quarters[1:]]
            + [c for c, _ in _SNAP_COLS])
    rows = []
    for e in entries:
        last = e["last"] or {}
        netflow, netflow_pct = e.get("netflow"), e.get("netflow_pct")
        new_exit = None
        if last.get("new_holders") is not None:
            new_exit = f'+{last["new_holders"]}/−{last["exited_holders"]}'
        new_exit_val = ((last.get("new_holders") or 0) - (last.get("exited_holders") or 0)
                        if last.get("new_holders") is not None else None)
        cells = []
        for q, s, s_filed in zip(quarters, e["shares"], e.get("shares_filed") or e["shares"]):
            if s is None:
                cells.append(_cell("—", None, "zero"))
            elif s_filed is not None and s_filed != s:
                cells.append(_cell(_fmt_shares(s), s, "zero",
                                   f"{s:,.0f} shares on today's basis; {s_filed:,.0f} as filed, split factor "
                                   f"{e['split_factor'].get(q)}"))
            else:
                cells.append(_cell(_fmt_shares(s), s, "zero", f"{s:,.0f} shares"))
        reportable = e.get("reportable") or ()
        for q, c in zip(quarters[1:], e["chgs"][1:]):
            if c is None:
                why = REPORTABLE_NOTE.format(_qlabel(q)) if q in reportable else None
                cells.append(_cell("—", None, "zero", why))
            else:
                cells.append(_cell(_f(c), c, _sign_class(c)))
        # The snapshot is the last settled quarter's, which differs per row; each cell says which (#521).
        of = f"as of {_qlabel(e['last_period'])}" if e.get("last_period") else None
        flow_of = REPORTABLE_NOTE.format(_qlabel(e["last_period"])) if e.get("last_period") in reportable else of
        etf = e.get("etf_13f")
        if etf:     # an ETF row: $ held and holders with their change on the quarter, no % Out (#1436)
            from revenuechaser.core.ownership import etf_13f_text
            holders_txt, value_txt = etf_13f_text(etf)
            etf_of = f"{ETF_PCT_NOTE}; {_qlabel(etf['period'])} against the settled quarter before"
            cells.append(_cell(value_txt, last.get("value"), "zero", etf_of))
            cells.append(_cell(holders_txt, None, "zero", etf_of))
        else:
            cells.append(_cell(_fmt_money(last.get("value")), last.get("value"), "zero", of))
            cells.append(_pct_cell(e, of))
        cells.append(_cell(str(_num(last.get("holders"))), last.get("holders"), "zero", of))
        cells.append(_cell(new_exit or "—", new_exit_val, "zero", flow_of))
        breadth = last.get("breadth")
        breadth_chg = last.get("breadth_chg")
        breadth_text = "—"
        if breadth is not None:
            breadth_text = f"{breadth:.2f}%"
            if breadth_chg is not None:
                breadth_text += f" ({breadth_chg:+.2f})"
        cells.append(_cell(breadth_text, breadth, "zero", of))
        cells.append(_cell(_f(last.get("top10_pct"), 1, "%", False), last.get("top10_pct"), "zero", of))
        cells.append(_cell(str(_num(last.get("hhi"))), last.get("hhi"), "zero", of))
        if netflow_pct is not None:     # as % of shares outstanding (decision B); shares where there is no count
            cells.append(_cell(_f(netflow_pct, 2), netflow_pct, _sign_class(netflow_pct),
                               f"{of}; {netflow:+,.0f} shares" if of else f"{netflow:+,.0f} shares"))
        elif netflow is not None:       # a share count shows, but sorts and filters as missing: the column's sort
            why = f"{netflow:+,.0f} shares; no shares-outstanding count, so it sorts as missing"    # is % only (#1794)
            cells.append(_cell(_fmt_shares(netflow), None, _sign_class(netflow), f"{of}; {why}" if of else why))
        else:
            cells.append(_cell("—", None, "zero", flow_of))
        cells.append(_cell(str(e["streak"]) if e["streak"] is not None else "—", e["streak"], "zero"))
        cells.append(_cell(_f(e["accel"], 1, "pp"), e["accel"], _sign_class(e["accel"])))
        cells.append(_cell(_f(e["price_delta"]), e["price_delta"], _sign_class(e["price_delta"])))
        cells.append(_short_cell(e))
        cells.append(_insider_cell(e))
        breaks = [[_qlabel(b["period"]), _break_lines(b)] for b in e.get("breaks") or []]
        rows.append([e["ticker"], e["name"], _sector(e, by_field), cells, breaks, bool(e.get("break_mark"))])
    return {"cols": cols, "rows": rows, "fields": by_field}


def _sector(entry: dict, by_field: dict) -> str:
    """The row's sector: the equity spine's (``universe.filter_fields``, the same sector the Sector filter matches),
    else the board's own name/sector meta (crypto, indices and names off the spine). The meta table alone left
    every name ``Unclassified`` once it stopped being filled (owner's screenshot, 12 Nov 2026)."""
    spine = _row_sector((by_field.get(entry["ticker"]) or {}).get("sector"))
    return spine if spine != UNCLASSIFIED else entry["sector"]


def board_payload(totals: dict, meta: dict, enrichment: dict = None, fields: list | None = None) -> dict:
    """The board's rows outside its HTML (#429, K10 #383 C6a): ``{"cols", "rows", "fields"}``.

    Built from ``board_entries`` (the same one pass the page renders), so a row is the ticker, name, sector and one
    ``[text, val, cls]`` cell per column; ``val`` is the ``data-val`` the page sorts and filters on. The page loads
    it from ``GET /view/module_sec_13f/payload.json`` with ``rcPayload``. Filter rows ride the same payload (KF).
    """
    quarters, entries = board_entries(totals, meta, enrichment)
    if fields is None:
        fields, _ = _kit_rows(entries)
    return _payload(quarters, entries, fields)


def render_sec13f_dashboard(totals: dict, meta: dict, enrichment: dict = None,
                            provider_health: dict | None = None, notice: str | None = None) -> str:
    quarters, entries = board_entries(totals, meta, enrichment)
    fields, kit_notice = _kit_rows(entries)
    return _render_page(quarters, entries, fields, kit_notice, provider_health, notice,
                        arriving(totals, quarters), quarter_status(totals, quarters))


# avo, 16 Nov 2026 (Q1 of the 13F plan): the column stays off, and the board says why.
INSIDER_OFF = ("Insider % is off: Form 4 data does not give it reliably (a two-year cut drops large long-time "
               "owners; without the cut some names exceed 100%).")
DEFAULT_FILER = "1067983"           # Berkshire Hathaway, the issue's own example (#928) and the approved mock's

# The Investors tab (#928, #779; mock approved by avo 18 Nov 2026 23:19): one filer's holdings over time, its newest
# holdings and its style profile, beside the investor-type view (#760) as "Group". Loaded on first open only.
INVESTORS_CSS = """<style>
.tabs{display:flex;gap:var(--sp-1);border-bottom:1px solid var(--border);margin:0 0 var(--sp-4)}
.tabs button{min-height:var(--touch);padding:0 var(--sp-4);border:0;border-bottom:2px solid transparent;background:none;
  color:var(--muted);font:600 var(--fs-base) var(--font-sans);cursor:pointer}
.tabs button[aria-selected="true"]{color:var(--bright);border-bottom-color:var(--accent)}
.tabs button:focus-visible,.inv-seg button:focus-visible{outline:2px solid var(--focus);outline-offset:-2px}
.inv-pick{display:flex;flex-wrap:wrap;gap:var(--sp-2);align-items:center;margin-bottom:var(--sp-4)}
.inv-seg{display:inline-flex;border:1px solid var(--input-border);border-radius:var(--r-sm);overflow:hidden}
.inv-seg button{min-height:var(--touch);min-width:72px;border:0;background:var(--input-bg);color:var(--muted);
  font:600 var(--fs-sm) var(--font-sans);cursor:pointer}
.inv-seg button[aria-pressed="true"]{background:var(--accent-soft);color:var(--bright)}
.inv-find{position:relative;flex:1 1 280px;min-width:0}
.inv-find input,.inv-pick select{width:100%;height:var(--touch);padding:0 var(--sp-3);border:1px solid var(--input-border);
  border-radius:var(--r-sm);background:var(--input-bg);color:var(--fg);font:inherit}
.inv-pick select{width:auto}
#inv-hits{position:absolute;z-index:20;left:0;right:0;top:calc(100% + 4px);margin:0;padding:4px 0;list-style:none;
  background:var(--card);border:1px solid var(--border);border-radius:var(--r-md);box-shadow:var(--elev-2);
  max-height:60vh;overflow-y:auto}
#inv-hits[hidden]{display:none}
#inv-hits button{display:flex;justify-content:space-between;gap:var(--sp-3);width:100%;min-height:var(--touch);
  padding:0 var(--sp-3);border:0;background:none;color:var(--fg);font:inherit;text-align:left;cursor:pointer}
#inv-hits button:hover,#inv-hits button:focus-visible{background:var(--hover);outline:none}
#inv-hits small{color:var(--muted);white-space:nowrap}
.inv-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--sp-3);margin-bottom:var(--sp-4)}
.inv-kpi{background:var(--card);border:1px solid var(--border);border-radius:var(--r-md);padding:var(--sp-3) var(--sp-4)}
.inv-kpi span{display:block;color:var(--muted);font-size:var(--fs-xs)}
.inv-kpi b{color:var(--bright);font-size:var(--fs-lg);font-variant-numeric:tabular-nums}
.inv-grid{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);grid-template-areas:"chart prof" "hold prof";
  gap:var(--sp-4);align-items:start}
.inv-card{background:var(--card);border:1px solid var(--border);border-radius:var(--r-md);padding:var(--sp-4);min-width:0}
.inv-card h2{color:var(--bright);font-size:var(--fs-md);margin:0 0 2px}
.inv-cap{color:var(--muted);font-size:var(--fs-sm);margin:0 0 var(--sp-3)}
#inv-chart{width:100%;min-height:360px}
.inv-prof .m{display:grid;grid-template-columns:1fr auto;gap:2px var(--sp-3);padding:var(--sp-2) 0;border-top:1px solid var(--border)}
.inv-prof dt{font-weight:600}.inv-prof dd{margin:0;text-align:right;color:var(--bright);font-weight:600;font-variant-numeric:tabular-nums}
.inv-prof .m small{grid-column:1/-1;color:var(--muted);font-size:var(--fs-xs)}
.inv-tags{margin-top:var(--sp-3);padding:var(--sp-3);border-radius:var(--r-sm);background:var(--accent-soft);font-size:var(--fs-sm)}
.inv-chip{display:inline-block;padding:2px 8px;margin:2px 4px 0 0;border-radius:var(--r-pill);background:var(--card);
  color:var(--accent);font-size:var(--fs-xs);font-weight:600}
#inv-holdings{width:100%;border-collapse:collapse;font-size:var(--fs-sm)}
#inv-holdings th{text-align:left;color:var(--muted);font-weight:600;font-size:var(--fs-xs);padding:6px 8px;border-bottom:1px solid var(--border)}
#inv-holdings td{padding:4px 8px;border-bottom:1px solid var(--border)}
#inv-holdings .num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
#inv-holdings .tk{display:flex;align-items:center;white-space:nowrap}
#inv-holdings .tk b{color:var(--bright);font-size:var(--fs-md)}
#inv-holdings .nm{color:var(--muted)}
.inv-bar{display:inline-block;width:60px;height:6px;margin-right:8px;vertical-align:middle;border-radius:3px;
  background:var(--grid);overflow:hidden}.inv-bar i{display:block;height:100%;border-radius:3px;background:var(--data-1)}
#inv-holdings tr.more{display:none}#inv-holdings.all tr.more{display:table-row}
#inv-more{width:100%;min-height:var(--touch);margin-top:var(--sp-3);border:1px solid var(--input-border);
  border-radius:var(--r-sm);background:var(--input-bg);color:var(--fg);font:600 var(--fs-sm) var(--font-sans);cursor:pointer}
@media (max-width: 900px){
  .inv-grid{grid-template-columns:1fr;grid-template-areas:"chart" "prof" "hold"}
  .inv-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}
  #inv-holdings thead{display:none}
  #inv-holdings,#inv-holdings tbody,#inv-holdings tr,#inv-holdings td{display:block}
  #inv-holdings tr{border:1px solid var(--border);border-radius:var(--r-md);padding:var(--sp-2) var(--sp-3);margin-bottom:var(--sp-2)}
  #inv-holdings.all tr.more{display:block}
  #inv-holdings td{border:0;padding:2px 0}
  #inv-holdings td.num{display:flex;justify-content:space-between;text-align:left}
  #inv-holdings td.num::before{content:attr(data-l);color:var(--muted)}
}
</style>"""


def investors_html(types_html: str) -> str:
    """The Investors tab's body (#928): Filer / Group switch, the filer picker and window, and the hosts the script
    fills; Group is the investor-type section (#760)."""
    return ('<div id="pane-investors" hidden>'
            '<div class="inv-pick"><div class="inv-seg" role="group" aria-label="Show">'
            '<button type="button" data-mode="filer" aria-pressed="true">Filer</button>'
            '<button type="button" data-mode="group" aria-pressed="false">Group</button></div>'
            '<div class="inv-find" id="inv-find"><input type="search" id="inv-q" placeholder="Find a 13F filer by name '
            'or CIK" autocomplete="off" spellcheck="false" aria-label="13F filer" aria-controls="inv-hits">'
            '<ul id="inv-hits" hidden></ul></div>'
            '<select id="inv-window" aria-label="Window"><option value="12">3 years</option>'
            '<option value="20" selected>5 years</option><option value="all">All quarters</option></select></div>'
            '<div id="inv-filer"><div id="inv-status" class="inv-cap" aria-live="polite"></div>'
            '<div class="inv-kpis" id="inv-kpis"></div>'
            '<div class="inv-grid">'
            '<section class="inv-card" style="grid-area:chart"><h2>Top holdings over time</h2>'
            '<p class="inv-cap" id="inv-note"></p><div id="inv-chart"></div></section>'
            '<section class="inv-card inv-prof" style="grid-area:prof"><h2>Style profile</h2>'
            '<p class="inv-cap">Measured from our own 13F history, not a label we import.</p><div id="inv-style"></div></section>'
            '<section class="inv-card" style="grid-area:hold"><h2 id="inv-hold-title">Holdings</h2>'
            '<p class="inv-cap">Its largest named holdings in the newest settled quarter; shares against the '
            'quarter before (— where the name was not among that quarter\'s stored largest).</p>'
            '<table id="inv-holdings"><thead><tr><th>Ticker</th><th>Name</th><th class="num">Weight</th>'
            '<th class="num">Value</th><th class="num">Shares vs prior</th></tr></thead><tbody></tbody></table>'
            '<button type="button" id="inv-more" hidden></button></section>'
            '</div></div>'
            f'<div id="inv-group" hidden>{types_html}</div>{EXTRAS_INV_HTML}</div>')


INVESTORS_JS = r"""<script>
(function(){
  var KEY = 'rc.sec13f.filer', SEQ = 0, CIK = null, LOADED = false;
  function $(id){ return document.getElementById(id); }
  function money(v){ if(v === null || v === undefined){ return '—'; } var a = Math.abs(v);
    return a >= 1e12 ? '$' + (v / 1e12).toFixed(2) + 'T' : a >= 1e9 ? '$' + (v / 1e9).toFixed(1) + 'B' : '$' + (v / 1e6).toFixed(0) + 'M'; }
  function pct(v, d){ return (v === null || v === undefined) ? '—' : v.toFixed(d === undefined ? 1 : d) + '%'; }
  function q(iso){ if(!iso){ return ''; } var m = +iso.slice(5, 7); return iso.slice(0, 4) + ' Q' + Math.ceil(m / 3); }
  function node(tag, cls, text){ var x = document.createElement(tag); if(cls){ x.className = cls; } if(text !== undefined){ x.textContent = text; } return x; }
  function tab(name){
    document.querySelectorAll('.tabs button').forEach(function(b){ b.setAttribute('aria-selected', String(b.dataset.tab === name)); });
    $('pane-tickers').hidden = name !== 'tickers'; $('pane-investors').hidden = name !== 'investors';
    $('pane-etfs').hidden = name !== 'etfs'; $('pane-congress').hidden = name !== 'congress';
    if(name === 'congress' && typeof window.rcCongressOpen === 'function'){ window.rcCongressOpen(); }
    if(name === 'etfs' && typeof window.rcEtfsOpen === 'function'){ window.rcEtfsOpen(); }
    if(name === 'investors' && typeof window.rcInvExtrasOpen === 'function'){ window.rcInvExtrasOpen(); }
    if(name === 'investors' && !LOADED){ LOADED = true; var c = DEFAULT_FILER; try { c = localStorage.getItem(KEY) || c; } catch(e) {} load(c); }
  }
  function mode(m){
    document.querySelectorAll('.inv-seg button').forEach(function(b){ b.setAttribute('aria-pressed', String(b.dataset.mode === m)); });
    $('inv-filer').hidden = m !== 'filer'; $('inv-find').hidden = m !== 'filer'; $('inv-window').hidden = m !== 'filer';
    $('inv-group').hidden = m !== 'group';
    var t = $('types'); if(m === 'group' && t && !t.open){ t.open = true; }
  }
  function kpi(label, value){ var d = node('div', 'inv-kpi'); d.appendChild(node('span', '', label)); d.appendChild(node('b', '', value)); return d; }
  function metric(dt, dd, small){ var m = node('div', 'm'); m.appendChild(node('dt', '', dt)); m.appendChild(node('dd', '', dd)); m.appendChild(node('small', '', small)); return m; }
  function render(d){
    var s = d.style || {}, kp = $('inv-kpis'); kp.innerHTML = '';
    $('inv-q').value = d.name;
    kp.appendChild(kpi('13F book' + (s.period ? ', ' + q(s.period) : ''), money(s.value)));
    kp.appendChild(kpi('Names held', s.names == null ? '—' : String(s.names)));
    kp.appendChild(kpi('Top-10 weight', s.top10_share == null ? '—' : pct(s.top10_share * 100)));
    kp.appendChild(kpi('Turnover', s.turnover == null ? '—' : pct(s.turnover * 100) + ' / q'));
    $('inv-note').textContent = d.note || '';
    var host = $('inv-chart');
    if(window.Plotly){ Plotly.purge(host); }
    host.innerHTML = '';
    if(d.fig){ withPlotly(function(){ Plotly.newPlot(host, themedFig(d.fig).data, d.fig.layout, {displayModeBar: false, responsive: true}); }); }
    var st = $('inv-style'); st.innerHTML = '';
    if(d.style){
      var dl = node('dl');
      dl.appendChild(metric('Turnover', pct(s.turnover * 100) + ' / q', 'Half the summed change of the names\' weights, median over the last ' + s.quarters + ' quarters'));
      dl.appendChild(metric('Holding period', pct(s.held_share * 100), 'of the book in names held in every one of those ' + s.quarters + ' quarters'));
      dl.appendChild(metric('Concentration', pct(s.top10_share * 100), 'the ten largest names\' share of the book'));
      dl.appendChild(metric('Breadth', s.names + ' names', 'in ' + q(s.period)));
      st.appendChild(dl);
    } else { st.appendChild(node('p', 'inv-cap', 'No style row: the filer is not in the newest settled quarter, or holds too few names.')); }
    var tg = node('div', 'inv-tags');
    tg.appendChild(document.createTextNode('Unusual Whales tags: '));
    if(d.tags && d.tags.length){ d.tags.forEach(function(t){ tg.appendChild(node('span', 'inv-chip', t)); }); }
    else { tg.appendChild(document.createTextNode('none')); }
    st.appendChild(tg);
    $('inv-hold-title').textContent = 'Holdings' + (d.period ? ', ' + q(d.period) : '');
    var tb = $('inv-holdings').querySelector('tbody'); tb.innerHTML = ''; $('inv-holdings').classList.remove('all');
    var top = (d.holdings[0] && d.holdings[0].weight) || 1;
    d.holdings.forEach(function(h, i){
      var tr = node('tr', i >= 10 ? 'more' : '');
      var tk = node('td', 'tk'); tk.insertAdjacentHTML('beforeend', rcWatchButtons(h.ticker)); tk.appendChild(node('b', '', h.ticker)); tr.appendChild(tk);
      tr.appendChild(node('td', 'nm', (FIELDS[h.ticker] && FIELDS[h.ticker].name) || ''));
      var w = node('td', 'num'); w.setAttribute('data-l', 'Weight');
      var bar = node('span', 'inv-bar'), fill = node('i'); fill.style.width = Math.round(100 * (h.weight || 0) / top) + '%'; bar.appendChild(fill);
      w.appendChild(bar); w.appendChild(document.createTextNode(pct(h.weight))); tr.appendChild(w);
      var v = node('td', 'num', money(h.value)); v.setAttribute('data-l', 'Value'); tr.appendChild(v);
      var c = h.change, ch = node('td', 'num ' + (c > 0 ? 'pos' : c < 0 ? 'neg' : 'zero'),
        c === null || c === undefined ? '—' : (Math.abs(c) < 0.05 ? 'unchanged' : (c > 0 ? '+' : '') + c.toFixed(1) + '%'));
      ch.setAttribute('data-l', 'Shares vs prior'); tr.appendChild(ch);
      tb.appendChild(tr);
    });
    if(typeof rcWatchSync === 'function'){ rcWatchSync(tb); }
    var more = $('inv-more'); more.hidden = d.holdings.length <= 10;
    more.textContent = 'Show all ' + d.holdings.length;
  }
  function load(cik){
    var seq = ++SEQ; CIK = cik;
    try { localStorage.setItem(KEY, cik); } catch(e) {}
    $('inv-status').textContent = 'Loading…';
    fetch('/api/sec_13f/filers/' + encodeURIComponent(cik) + '?quarters=' + encodeURIComponent($('inv-window').value))
      .then(function(r){ return r.json(); })
      .then(function(d){ if(seq !== SEQ){ return; } $('inv-status').textContent = d.ok ? '' : 'No 13F holdings stored for this filer.'; if(d.ok){ render(d); } })
      .catch(function(){ if(seq === SEQ){ $('inv-status').textContent = 'The filer could not be loaded.'; } });
  }
  function find(text){
    var hits = $('inv-hits');
    if(text.trim().length < 2){ hits.hidden = true; return; }
    fetch('/api/sec_13f/filers?q=' + encodeURIComponent(text.trim())).then(function(r){ return r.json(); }).then(function(d){
      hits.innerHTML = '';
      (d.filers || []).forEach(function(f){
        var li = node('li'), b = node('button'); b.type = 'button';
        b.appendChild(node('span', '', f.name || ('CIK ' + f.cik))); b.appendChild(node('small', '', money(f.value)));
        b.addEventListener('click', function(){ hits.hidden = true; load(f.cik); });
        li.appendChild(b); hits.appendChild(li);
      });
      if(!hits.children.length){ hits.appendChild(node('li', 'inv-cap', 'No filer found.')); }
      hits.hidden = false;
    }).catch(function(){ hits.hidden = true; });
  }
  document.addEventListener('DOMContentLoaded', function(){
    document.querySelectorAll('.tabs button').forEach(function(b){ b.addEventListener('click', function(){ tab(b.dataset.tab); }); });
    document.querySelectorAll('.inv-seg button').forEach(function(b){ b.addEventListener('click', function(){ mode(b.dataset.mode); }); });
    var wait = null;
    $('inv-q').addEventListener('input', function(e){ clearTimeout(wait); wait = setTimeout(function(){ find(e.target.value); }, 250); });
    $('inv-window').addEventListener('change', function(){ if(CIK){ load(CIK); } });
    $('inv-more').addEventListener('click', function(){
      var t = $('inv-holdings'); t.classList.toggle('all');
      this.textContent = t.classList.contains('all') ? 'Show top 10' : 'Show all ' + t.querySelectorAll('tbody tr').length;
    });
    document.addEventListener('click', function(e){ if(!e.target.closest('#inv-find')){ $('inv-hits').hidden = true; } });
    if(location.hash === '#investors'){ tab('investors'); }
    if(location.hash === '#etfs'){ tab('etfs'); }
    if(location.hash === '#congress'){ tab('congress'); }
  });
})();
</script>"""


# The ETFs tab (#1441; mock approved by avo 22 Nov 2026 21:34 Amsterdam): one ETF's stock holdings from its Form N-PORT
# report of a chosen quarter (2019q4 on), the change in shares against the quarter before, and what it sold out of.
DEFAULT_ETF = "VTI"
ETFS_CSS = """<style>
.etf-table{width:100%;border-collapse:collapse;font-size:var(--fs-sm)}
.etf-table th{text-align:left;color:var(--muted);font-weight:600;font-size:var(--fs-xs);padding:6px 8px;border-bottom:1px solid var(--border)}
.etf-table td{padding:6px 8px;border-bottom:1px solid var(--border);vertical-align:top}
.etf-table .num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.etf-table .tk{display:flex;align-items:center;gap:4px;flex-wrap:wrap}
.etf-table .tk b{color:var(--bright);font-size:var(--fs-md)}
.etf-table .nm{display:block;color:var(--muted);font-size:var(--fs-xs)}
.etf-tag{display:inline-block;padding:1px 6px;border-radius:var(--r-pill);background:var(--amber-soft);color:var(--amber);
  font-size:10px;font-weight:600}
.etf-table tr.more{display:none}.etf-table.all tr.more{display:table-row}
#etf-more{width:100%;min-height:var(--touch);margin-top:var(--sp-3);border:1px solid var(--input-border);
  border-radius:var(--r-sm);background:var(--input-bg);color:var(--fg);font:600 var(--fs-sm) var(--font-sans);cursor:pointer}
#etf-hits{position:absolute;z-index:20;left:0;right:0;top:calc(100% + 4px);margin:0;padding:4px 0;list-style:none;
  background:var(--card);border:1px solid var(--border);border-radius:var(--r-md);box-shadow:var(--elev-2);max-height:60vh;overflow-y:auto}
#etf-hits[hidden]{display:none}
#etf-hits button{display:flex;justify-content:space-between;gap:var(--sp-3);width:100%;min-height:var(--touch);
  padding:0 var(--sp-3);border:0;background:none;color:var(--fg);font:inherit;text-align:left;cursor:pointer}
#etf-hits button:hover,#etf-hits button:focus-visible{background:var(--hover);outline:none}
#etf-hits small{color:var(--muted);white-space:nowrap}
#pane-etfs .inv-card{margin-bottom:var(--sp-4)}
@media (max-width: 900px){
  .etf-table thead{display:none}
  .etf-table,.etf-table tbody,.etf-table tr,.etf-table td{display:block}
  .etf-table tr{border:1px solid var(--border);border-radius:var(--r-md);padding:var(--sp-2) var(--sp-3);margin-bottom:var(--sp-2)}
  .etf-table.all tr.more{display:block}
  .etf-table td{border:0;padding:2px 0}
  .etf-table td.num{display:flex;justify-content:space-between;text-align:left}
  .etf-table td.num::before{content:attr(data-l);color:var(--muted)}
}
</style>"""
ETFS_HTML = ('<div id="pane-etfs" hidden>'
             '<div class="inv-pick"><div class="inv-find" id="etf-find"><input type="search" id="etf-q" '
             'placeholder="Find an ETF by ticker or name" autocomplete="off" spellcheck="false" aria-label="ETF" '
             'aria-controls="etf-hits"><ul id="etf-hits" hidden></ul></div>'
             '<select id="etf-quarter" aria-label="Quarter"></select></div>'
             '<div id="etf-status" class="inv-cap" aria-live="polite"></div>'
             '<div class="inv-kpis" id="etf-kpis"></div>'
             '<section class="inv-card"><h2 id="etf-title">Holdings</h2><p class="inv-cap" id="etf-cap"></p>'
             '<table class="etf-table" id="etf-holdings"><thead><tr><th>Holding</th><th class="num">Weight</th>'
             '<th class="num">Value</th><th class="num">Shares</th><th class="num">Change in shares</th></tr></thead>'
             '<tbody></tbody></table><button type="button" id="etf-more" hidden></button>'
             '<p class="inv-cap" style="margin-top:var(--sp-3)">From the fund\'s quarterly SEC Form N-PORT report: long '
             'stock positions only, the lines of one security added up. The ticker is the one 13F uses for the CUSIP '
             'in that quarter; a holding with no US ticker (a foreign or private share) shows its name, ISIN and '
             'country. Value is the whole fund series (every share class); weight is the share of its net assets. '
             'SPY, QQQ, DIA and MDY are unit trusts and file no N-PORT.</p></section>'
             '<section class="inv-card"><h2>Sold out this quarter</h2>'
             '<p class="inv-cap">The largest holdings of the quarter before that are gone.</p>'
             '<table class="etf-table" id="etf-exited"><tbody></tbody></table></section></div>')
ETFS_JS = r"""<script>
(function(){
  var KEY = 'rc.sec13f.etf', SEQ = 0, ETF = null, LOADED = false, SHOWN = 40;
  function $(id){ return document.getElementById(id); }
  function node(tag, cls, text){ var x = document.createElement(tag); if(cls){ x.className = cls; } if(text !== undefined){ x.textContent = text; } return x; }
  function money(v){ if(v === null || v === undefined){ return '—'; } var a = Math.abs(v);
    return a >= 1e12 ? '$' + (v / 1e12).toFixed(2) + 'T' : a >= 1e9 ? '$' + (v / 1e9).toFixed(1) + 'B' : a >= 1e6 ? '$' + (v / 1e6).toFixed(0) + 'M' : '$' + Math.round(v / 1e3) + 'K'; }
  function count(v){ return (v === null || v === undefined) ? '—' : Math.round(v).toLocaleString('en-US'); }
  function kpi(label, value){ var d = node('div', 'inv-kpi'); d.appendChild(node('span', '', label)); d.appendChild(node('b', '', value)); return d; }
  function cellHolding(h){
    var td = node('td', 'tk');
    if(h.ticker){ td.insertAdjacentHTML('beforeend', rcWatchButtons(h.ticker)); td.appendChild(node('b', '', h.ticker)); }
    else { td.appendChild(node('b', '', h.name || h.isin || '—')); td.appendChild(node('span', 'etf-tag', 'no ticker')); }
    td.appendChild(node('span', 'nm', h.ticker ? (h.name || '') : [h.isin, h.country].filter(Boolean).join(' · ')));
    return td;
  }
  function num(label, text, cls){ var td = node('td', 'num' + (cls ? ' ' + cls : ''), text); td.setAttribute('data-l', label); return td; }
  function render(d){
    var v = d.view, kp = $('etf-kpis'); kp.innerHTML = '';
    $('etf-q').value = d.etf + (d.name ? ' — ' + d.name : '');
    var sel = $('etf-quarter'); sel.innerHTML = '';
    d.quarters.forEach(function(q){ var o = node('option', '', q.quarter + ' (' + q.report_date + ')'); o.value = q.quarter; o.selected = q.quarter === d.quarter; sel.appendChild(o); });
    var rd = (d.quarters.filter(function(q){ return q.quarter === d.quarter; })[0] || {}).report_date || '—';
    kp.appendChild(kpi('Report date', rd));
    kp.appendChild(kpi('Stock positions', count(v.positions)));
    kp.appendChild(kpi('Stock value', money(v.value)));
    kp.appendChild(kpi('New / sold out vs ' + (d.prev_quarter || 'quarter before'), v.new === null ? '—' : '+' + v.new + ' / −' + v.exits));
    $('etf-title').textContent = 'Holdings, ' + d.quarter;
    $('etf-cap').textContent = count(v.positions) + ' stock positions; ' + count(v.no_ticker) + ' with no US ticker.';
    var t = $('etf-holdings'), tb = t.querySelector('tbody'); tb.innerHTML = ''; t.classList.remove('all');
    var top = (v.holdings[0] && v.holdings[0].weight) || 1;
    v.holdings.forEach(function(h, i){
      var tr = node('tr', i >= SHOWN ? 'more' : ''); tr.appendChild(cellHolding(h));
      var w = num('Weight', ''), bar = node('span', 'inv-bar'), fill = node('i');
      fill.style.width = Math.max(2, Math.round(100 * (h.weight || 0) / top)) + '%'; bar.appendChild(fill);
      w.appendChild(bar); w.appendChild(document.createTextNode(h.weight === null || h.weight === undefined ? '—' : h.weight.toFixed(2) + '%'));
      tr.appendChild(w); tr.appendChild(num('Value', money(h.value))); tr.appendChild(num('Shares', count(h.shares)));
      var c = h.change;
      tr.appendChild(c === 'new' ? num('Change in shares', 'new', 'pos') : c === 'changed' ? num('Change in shares', 'new CUSIP', 'zero') : c === null || c === undefined ? num('Change in shares', '—', 'zero')
        : num('Change in shares', (c > 0 ? '+' : c < 0 ? '−' : '') + count(Math.abs(c)), c > 0 ? 'pos' : c < 0 ? 'neg' : 'zero'));
      tb.appendChild(tr);
    });
    if(typeof rcWatchSync === 'function'){ rcWatchSync(tb); }
    var more = $('etf-more'); more.hidden = v.holdings.length <= SHOWN; more.textContent = 'Show all ' + v.holdings.length;
    var ex = $('etf-exited').querySelector('tbody'); ex.innerHTML = '';
    if(!v.exited.length){ var tr = node('tr'), td = node('td', 'nm', v.new === null ? 'The first quarter held: nothing to compare.' : 'None.'); tr.appendChild(td); ex.appendChild(tr); }
    v.exited.forEach(function(h){ var tr = node('tr'); tr.appendChild(cellHolding(h)); tr.appendChild(num('Value before', money(h.value))); ex.appendChild(tr); });
  }
  function load(etf, quarter){
    var seq = ++SEQ; ETF = etf;
    try { localStorage.setItem(KEY, etf); } catch(e) {}
    $('etf-status').textContent = 'Loading…';
    fetch('/api/sec_13f/etfs/' + encodeURIComponent(etf) + (quarter ? '?quarter=' + encodeURIComponent(quarter) : ''))
      .then(function(r){ return r.json(); })
      .then(function(d){ if(seq !== SEQ){ return; } $('etf-status').textContent = d.ok ? '' : 'No N-PORT holdings stored for ' + etf + '.'; if(d.ok){ render(d); } })
      .catch(function(){ if(seq === SEQ){ $('etf-status').textContent = 'The ETF could not be loaded.'; } });
  }
  function find(text){
    var hits = $('etf-hits');
    if(!text.trim()){ hits.hidden = true; return; }
    fetch('/api/sec_13f/etfs?q=' + encodeURIComponent(text.trim())).then(function(r){ return r.json(); }).then(function(d){
      hits.innerHTML = '';
      (d.etfs || []).forEach(function(f){
        var li = node('li'), b = node('button'); b.type = 'button';
        b.appendChild(node('span', '', f.ticker + (f.name ? ' — ' + f.name : ''))); b.appendChild(node('small', '', money(f.aum)));
        b.addEventListener('click', function(){ hits.hidden = true; load(f.ticker); });
        li.appendChild(b); hits.appendChild(li);
      });
      if(!hits.children.length){ hits.appendChild(node('li', 'inv-cap', 'No ETF found.')); }
      hits.hidden = false;
    }).catch(function(){ hits.hidden = true; });
  }
  window.rcEtfsOpen = function(){ if(LOADED){ return; } LOADED = true; var e = DEFAULT_ETF; try { e = localStorage.getItem(KEY) || e; } catch(x) {} load(e); };
  document.addEventListener('DOMContentLoaded', function(){
    var wait = null;
    $('etf-q').addEventListener('input', function(e){ var text = e.target.value; clearTimeout(wait); wait = setTimeout(function(){ find(text); }, 250); });
    $('etf-q').addEventListener('keydown', function(e){
      if(e.key !== 'Enter'){ return; }
      var first = $('etf-hits').querySelector('button');
      if(first && !$('etf-hits').hidden){ e.preventDefault(); first.click(); }
    });
    $('etf-q').addEventListener('focus', function(e){ e.target.select(); });
    $('etf-quarter').addEventListener('change', function(){ if(ETF){ load(ETF, this.value); } });
    $('etf-more').addEventListener('click', function(){
      var t = $('etf-holdings'); t.classList.toggle('all');
      this.textContent = t.classList.contains('all') ? 'Show top ' + SHOWN : 'Show all ' + t.querySelectorAll('tbody tr').length;
    });
    document.addEventListener('click', function(e){ if(!e.target.closest('#etf-find')){ $('etf-hits').hidden = true; } });
  });
})();
</script>"""


# The Congress tab (#1864; avo, 22 Dec 2026 21:41 Amsterdam, option C): the trades members of Congress reported in the
# last year, from the House Clerk and the Senate eFD. The ETFs tab's table; a middle column is centred and the last one
# right-aligned (ui-design "Cell grid").
CONGRESS_CSS = """<style>
#cg-table td:first-child{text-align:left}#cg-table .tk{flex-wrap:nowrap}#cg-table .tk .etf-tag{margin-left:4px}
#cg-table th:not(:first-child),#cg-table td:not(:first-child){text-align:center}
#cg-table th:last-child,#cg-table td:last-child{text-align:right}
#cg-table td:last-child{font-variant-numeric:tabular-nums;white-space:nowrap}
#cg-table a,#cg-paper a{color:var(--accent)}
#cg-q{width:100%;height:var(--touch);padding:0 var(--sp-3);margin-bottom:var(--sp-3);border:1px solid var(--input-border);
  border-radius:var(--r-sm);background:var(--input-bg);color:var(--fg);font:inherit}
#cg-more{width:100%;min-height:var(--touch);margin-top:var(--sp-3);border:1px solid var(--input-border);
  border-radius:var(--r-sm);background:var(--input-bg);color:var(--fg);font:600 var(--fs-sm) var(--font-sans);cursor:pointer}
#cg-paper{margin-top:var(--sp-3);font-size:var(--fs-sm)}#cg-paper summary{cursor:pointer;color:var(--muted)}
@media (max-width: 900px){
  #cg-table td:not(:first-child),#cg-table td:last-child{display:flex;justify-content:space-between;text-align:left;white-space:normal}
  #cg-table td:not(:first-child)::before{content:attr(data-l);color:var(--muted)}
}
</style>"""
CONGRESS_HTML = ('<div id="pane-congress" hidden><section class="inv-card"><h2>Trades by members of Congress</h2>'
                 '<p class="inv-cap" id="cg-cap" aria-live="polite"></p>'
                 '<input type="search" id="cg-q" placeholder="Search a ticker, company or member" autocomplete="off" '
                 'spellcheck="false" aria-label="Search a ticker, company or member">'
                 '<table class="etf-table" id="cg-table"><thead><tr><th>Ticker</th><th>Member</th><th>Trade</th>'
                 '<th>Amount</th><th>Traded</th></tr></thead><tbody></tbody></table>'
                 '<button type="button" id="cg-more" hidden></button>'
                 '<details id="cg-paper" hidden><summary></summary><ul></ul></details>'
                 '<p class="inv-cap" style="margin-top:var(--sp-3)">From the Periodic Transaction Reports of the House '
                 'Clerk and the Senate eFD. A report is due within 45 days of the trade, and many are late. Amounts are '
                 'the bands on the report, not exact figures. Sometimes the owner is a spouse or a child, or an adviser '
                 'made the trade. A trade that a later report changes is listed under both. The Senate site may refuse a link '
                 'opened outside the US. The law forbids commercial use of these reports (5 U.S.C. § 13107(c)).</p></section></div>')
CONGRESS_JS = r"""<script>
(function(){
  var LOADED = false, ALL = [], HITS = [], SHOWN = 0, STEP = 50, CAP = '';
  var TYPES = {buy: ['Buy', 'pos'], sell: ['Sell', 'neg'], sell_partial: ['Sell (partial)', 'neg'], exchange: ['Exchange', 'zero']};
  function $(id){ return document.getElementById(id); }
  function node(tag, cls, text){ var x = document.createElement(tag); if(cls){ x.className = cls; } if(text !== undefined && text !== null){ x.textContent = text; } return x; }
  function day(iso){ if(!iso){ return '—'; } var d = new Date(iso + 'T00:00:00Z'), o = {day: 'numeric', month: 'short', timeZone: 'UTC'};
    if(d.getUTCFullYear() !== new Date().getUTCFullYear()){ o.year = 'numeric'; } return d.toLocaleDateString('en-US', o); }
  function link(url, text){ if(!url){ return node('span', '', text); } var a = node('a', '', text); a.href = url; a.target = '_blank'; a.rel = 'noopener'; return a; }
  function cell(label, main, sub, cls){ var td = node('td'); td.setAttribute('data-l', label); var s = node('span');
    s.appendChild(node('span', cls || '', main)); if(sub){ s.appendChild(node('span', 'nm', sub)); } td.appendChild(s); return td; }
  function row(t){
    var tr = node('tr'), td = node('td'), tk = node('div', 'tk'), name = node('div'), type = TYPES[t.type] || [t.type_raw || '—', 'zero'];
    if(t.tag === 'option'){ type = [type[0], 'zero']; }          // a bought put is no bet on a rise
    tk.insertAdjacentHTML('beforeend', rcWatchButtons(t.ticker)); name.appendChild(node('b', '', t.ticker));
    if(t.tag){ name.appendChild(node('span', 'etf-tag', t.tag)); }
    name.appendChild(node('span', 'nm', t.asset || '')); tk.appendChild(name); td.appendChild(tk); tr.appendChild(td);
    tr.appendChild(cell('Member', t.member || '—', t.office + (t.owner ? ' · ' + t.owner : '')));
    tr.appendChild(cell('Trade', type[0], null, type[1]));
    tr.appendChild(cell('Amount', t.amount));
    var when = cell('Traded', day(t.traded)), sub = node('span', 'nm', t.date_bad ? 'date unreadable · ' : '');
    sub.appendChild(link(t.url, 'filed ' + day(t.filed)));
    if(t.lag !== null){ sub.appendChild(document.createTextNode(' · ' + t.lag + ' d')); }
    when.firstChild.appendChild(sub); tr.appendChild(when);
    return tr;
  }
  function more(){
    var tb = $('cg-table').querySelector('tbody');
    HITS.slice(SHOWN, SHOWN + STEP).forEach(function(t){ tb.appendChild(row(t)); });
    SHOWN = Math.min(SHOWN + STEP, HITS.length);
    if(typeof rcWatchSync === 'function'){ rcWatchSync(tb); }
    $('cg-more').hidden = SHOWN >= HITS.length;
    $('cg-more').textContent = 'Show ' + Math.min(STEP, HITS.length - SHOWN) + ' more of ' + HITS.length.toLocaleString('en-US');
  }
  function find(text){
    var q = text.trim().toLowerCase();
    HITS = !q ? ALL : ALL.filter(function(t){ return [t.ticker, t.asset, t.member].some(function(s){ return (s || '').toLowerCase().indexOf(q) >= 0; }); });
    $('cg-table').querySelector('tbody').innerHTML = ''; SHOWN = 0; more();
    $('cg-cap').textContent = !ALL.length ? 'No trade to list.' : !HITS.length ? 'No trade matches.' : (q ? HITS.length.toLocaleString('en-US') + ' of ' : '') + CAP;
  }
  function load(){
    $('cg-cap').textContent = 'Loading…';
    fetch('/api/sec_13f/congress').then(function(r){ return r.json(); }).then(function(d){
      if(!d.ok){ throw new Error(d.error); }
      function n(v){ return v.toLocaleString('en-US'); }
      ALL = d.rows;
      CAP = n(ALL.length) + ' trades reported in the last ' + d.days + ' days, newest report first' + (ALL.length ? ' (' + day(ALL[0].filed) + ')' : '') + '.'
        + (d.no_ticker ? ' Not listed: ' + n(d.no_ticker) + ' whose asset we could not match to a US ticker (such as municipal and Treasury bonds).' : '')
        + (d.repeats ? ' ' + n(d.repeats) + ' repeated on a later report, shown once.' : '');
      var box = $('cg-paper'), ul = box.querySelector('ul'); ul.innerHTML = '';
      box.hidden = !d.paper.length;
      box.querySelector('summary').textContent = 'Paper or scanned reports, not read (' + d.paper.length + ')';
      d.paper.forEach(function(p){ var li = node('li', '', (p.member || 'Unnamed') + ' (' + p.office + '), '); li.appendChild(link(p.url, 'filed ' + day(p.filed))); ul.appendChild(li); });
      find($('cg-q').value);
    }).catch(function(){ LOADED = false; $('cg-cap').textContent = 'The Congress trades could not be read. Open the tab again to retry.'; });
  }
  window.rcCongressOpen = function(){ if(LOADED){ return; } LOADED = true; load(); };
  document.addEventListener('DOMContentLoaded', function(){
    var wait = null;
    $('cg-q').addEventListener('input', function(e){ clearTimeout(wait); wait = setTimeout(function(){ if(ALL.length){ find(e.target.value); } }, 150); });
    $('cg-more').addEventListener('click', more);
  });
})();
</script>"""


DEFAULT_TYPE = "value_investor"     # the owner's example (12 Nov 2026: UW's "Value / Energy Investors" chart)


# The 13F lines beside the long book (#1447, #1449, #1450; mock approved by avo 22 Nov 2026 23:09): a ticker's option
# holders and its issuer's convertible notes in the row's detail, and on the Investors tab the filers another
# manager reports for and the late confidential reveals. Each is fetched when its place opens.
EXTRAS_CSS = """<style>
.dx{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:var(--sp-3);padding:0 var(--sp-4) var(--sp-4)}
.dx section{background:var(--card);border:1px solid var(--border);border-radius:var(--r-md);padding:var(--sp-3);min-width:0}
.dx h3,.inv-x h2{margin:0 0 4px;font-size:var(--fs-sm);font-weight:600;color:var(--fg)}
.dx-cap{color:var(--muted);font-size:var(--fs-xs);margin:0 0 var(--sp-2)}
.dx-kpis{display:flex;flex-wrap:wrap;gap:var(--sp-2) var(--sp-4);font-size:var(--fs-sm);margin-bottom:var(--sp-2)}
.dx-kpis b{font-variant-numeric:tabular-nums}
.dx-call{color:var(--pos)}.dx-put{color:var(--neg)}
.dx-bar{display:flex;height:8px;border-radius:4px;overflow:hidden;background:var(--border);margin:2px 0}
.dx-bar i{display:block;height:100%}
.dx-seg{display:inline-flex;border:1px solid var(--border);border-radius:var(--r-pill);overflow:hidden;margin:var(--sp-2) 0}
.dx-seg button{min-height:var(--touch);padding:0 14px;border:0;background:none;color:var(--muted);font:600 var(--fs-xs) var(--font-sans);cursor:pointer}
.dx-seg button[aria-pressed=true]{background:var(--accent-soft);color:var(--bright)}
.dx-row{display:grid;grid-template-columns:minmax(0,1.4fr) minmax(0,1fr) minmax(0,1fr);gap:var(--sp-2);padding:6px 0;
  border-top:1px solid var(--border);font-size:var(--fs-sm);align-items:baseline}
.dx-row.prn{grid-template-columns:minmax(0,1.2fr) minmax(0,1.2fr) minmax(0,.8fr)}
.dx-row.head{color:var(--muted);font-size:var(--fs-xs);border-top:0}
.dx-row span{min-width:0;overflow-wrap:anywhere}
.dx-row .n{text-align:right;font-variant-numeric:tabular-nums}
.dx-sub{display:block;color:var(--muted);font-size:var(--fs-xs)}
.dx-tag{display:inline-block;padding:1px 6px;border-radius:var(--r-pill);background:var(--amber-soft);color:var(--amber);
  font-size:10px;font-weight:600;margin-left:4px;white-space:nowrap}
.dx-qs{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:var(--sp-2);margin:var(--sp-2) 0}
.dx-qs>span{display:flex;flex-direction:column;justify-content:flex-end;min-width:0;text-align:center;
  font-size:var(--fs-xs);font-variant-numeric:tabular-nums}
.dx-qs i{display:block;margin:2px 0;border:1px solid var(--data-1);border-radius:2px;background:var(--data-1)}
.dx-qs .part i{background:none;border-style:dashed}
.dx-note{color:var(--muted);font-size:var(--fs-xs);margin:var(--sp-2) 0 0}
.inv-x{margin-top:var(--sp-4);display:grid;gap:var(--sp-4)}
.inv-x input[type=search]{width:100%;min-height:var(--touch);margin-bottom:var(--sp-2)}
@media (max-width:720px){.dx{grid-template-columns:minmax(0,1fr)}.dx-row,.dx-row.prn{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
  .dx-row>span:first-child{grid-column:1/-1}.dx-row .n{text-align:left}.dx-row.head{display:none}
  .dx-row.prn .n{text-align:right}}
</style>"""

EXTRAS_INV_HTML = ('<div class="inv-x">'
                   '<section class="inv-card"><h2>Reported by another manager</h2><p class="inv-cap" id="rb-cap"></p>'
                   '<input type="search" id="rb-q" placeholder="Search a filer or manager" autocomplete="off" '
                   'spellcheck="false" aria-label="Search a filer or manager"><div id="rb-list"></div>'
                   '<p class="dx-note">A <b>combination report</b> holds only part of the filer\'s book: other managers '
                   'report the rest. The other names come from its cover page. On a plain holdings report, that list '
                   'only names who else files, not how much. Filers that send a 13F notice instead of a report are not '
                   'here yet; they follow with the 13F-NT fetch.</p></section>'
                   '<section class="inv-card"><h2>Late reveals (confidential treatment ended)</h2>'
                   '<p class="inv-cap">A filer that left holdings out in confidence later filed a new-holdings '
                   'amendment after the deadline. The amendment\'s own lines are what it revealed.</p>'
                   '<div id="rv-list"></div></section></div>')

EXTRAS_JS = r"""<script>
(function(){
  function node(tag, cls, text){ var x = document.createElement(tag); if(cls){ x.className = cls; } if(text !== undefined && text !== null){ x.textContent = text; } return x; }
  function money(v){ if(v === null || v === undefined){ return '—'; } var a = Math.abs(v);
    return a >= 1e12 ? '$' + (v / 1e12).toFixed(2) + 'T' : a >= 1e9 ? '$' + (v / 1e9).toFixed(1) + 'B' : a >= 1e6 ? '$' + (v / 1e6).toFixed(0) + 'M' : '$' + (v / 1e3).toFixed(0) + 'K'; }
  function sh(v){ if(!v){ return ''; } var a = Math.abs(v); return (a >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : a >= 1e3 ? (v / 1e3).toFixed(0) + 'K' : String(Math.round(v))) + ' sh'; }
  function q(iso){ if(!iso){ return ''; } var m = +iso.slice(5, 7); return iso.slice(0, 4) + ' Q' + Math.ceil(m / 3); }
  function row(cls, cells){ var r = node('div', 'dx-row' + (cls ? ' ' + cls : '')); cells.forEach(function(c){ r.appendChild(c); }); return r; }
  function cell(main, sub, cls){ var s = node('span', cls || ''); s.appendChild(document.createTextNode(main)); if(sub){ s.appendChild(node('small', 'dx-sub', sub)); } return s; }
  function side(v, shares, cls, label){ var s = node('span', 'n'); if(!v){ s.appendChild(node('span', 'dx-sub', '—')); return s; }
    s.appendChild(node('b', cls, money(v))); s.appendChild(node('small', 'dx-sub', label + ' · ' + sh(shares))); return s; }
  function options(host, o){
    var sec = node('section'); sec.appendChild(node('h3', '', 'Options held (put and call exposure)'));
    sec.appendChild(node('p', 'dx-cap', 'Long puts and calls filers reported for ' + q(o.period) + ', in underlying shares and the stock’s dollars. Never added to holders, value or % Out.'));
    var k = node('div', 'dx-kpis');
    [['Filers', String(o.filers), ''], ['Calls', money(o.call_value), 'dx-call'], ['Puts', money(o.put_value), 'dx-put']].forEach(function(x){
      var s = node('span', '', x[0] + ' '); s.appendChild(node('b', x[2], x[1])); k.appendChild(s); });
    sec.appendChild(k);
    if(o.mm_share !== null && o.mm_share !== undefined){
      var bar = node('div', 'dx-bar'), a = node('i'), b = node('i');
      a.style.width = o.mm_share + '%'; a.style.background = 'var(--muted)'; b.style.width = (100 - o.mm_share) + '%'; b.style.background = 'var(--accent)';
      bar.appendChild(a); bar.appendChild(b); sec.appendChild(bar);
      sec.appendChild(node('p', 'dx-cap', Math.round(o.mm_share) + '% of these dollars are market makers and banks (grey), ' + Math.round(100 - o.mm_share) + '% funds (blue).'));
    }
    var seg = node('div', 'dx-seg'); seg.setAttribute('role', 'group'); seg.setAttribute('aria-label', 'Who');
    var list = node('div');
    function show(which){
      seg.querySelectorAll('button').forEach(function(x){ x.setAttribute('aria-pressed', String(x.dataset.w === which)); });
      list.innerHTML = '';
      var rows = which === 'mm' ? o.market_makers : o.funds;
      if(!rows.length){ list.appendChild(node('p', 'dx-cap', 'None in this quarter.')); return; }
      list.appendChild(row('head', [node('span', '', 'Filer'), node('span', 'n', 'Calls'), node('span', 'n', 'Puts')]));
      rows.forEach(function(r){
        var name = cell(r.filer_name || r.cik);
        if(r.contracts_read){ name.appendChild(node('span', 'dx-tag', 'read in contracts')); }
        list.appendChild(row('', [name, side(r.call_value, r.call_shares, 'dx-call', 'Calls'), side(r.put_value, r.put_shares, 'dx-put', 'Puts')]));
      });
    }
    [['fund', 'Funds'], ['mm', 'Market makers and banks']].forEach(function(x){
      var bt = node('button', '', x[1]); bt.type = 'button'; bt.dataset.w = x[0]; bt.addEventListener('click', function(){ show(x[0]); }); seg.appendChild(bt); });
    sec.appendChild(seg); sec.appendChild(list); show(o.funds.length ? 'fund' : 'mm');
    sec.appendChild(node('p', 'dx-note', '13F shows long options only: no written options, no premium, no strike or expiry, no trades. So this is exposure, not a put/call ratio, not volume and not leverage. A line written in contracts, not shares, is read times 100.'));
    host.appendChild(sec);
  }
  function prn(host, p){
    var sec = node('section'); sec.appendChild(node('h3', '', 'Convertible notes held'));
    sec.appendChild(node('p', 'dx-cap', money(p.par) + ' principal across ' + p.notes + (p.notes === 1 ? ' note, ' : ' notes, ') + p.filers + (p.filers === 1 ? ' filer, ' : ' filers, ') + q(p.period) + '.'));
    sec.appendChild(row('prn head', [node('span', '', 'Filer'), node('span', '', 'Note'), node('span', 'n', 'Principal')]));
    p.rows.forEach(function(r){
      sec.appendChild(row('prn', [cell(r.filer_name || ''), cell(r.title_of_class || r.name_of_issuer || '', r.cusip), cell(money(r.par), money(r.value) + ' value', 'n')]));
    });
    sec.appendChild(node('p', 'dx-note', 'Principal (PRN), not shares. Convert holders often short the stock to hedge, so part of the short interest (Short% above) is not a bet on a fall. Shown beside it, never subtracted from it. The issuer is matched by the first six CUSIP characters; when share classes or preferreds share them, the notes go to the class managers hold most.'));
    host.appendChild(sec);
  }
  function pressure(host, s){
    var sec = node('section'); sec.appendChild(node('h3', '', 'Short pressure (Reg SHO, fails to deliver)'));
    var g = s.regsho;
    var cap = g.on ? ('On the Reg SHO threshold list, ' + g.days + (g.days === 1 ? ' list day' : ' list days') + ' in a row up to ' + g.as_of + '.')
                   : (g.seen ? ('Not on the newest Reg SHO list (' + g.as_of + '); on it ' + g.seen + (g.seen === 1 ? ' day' : ' days') + ' in six months.') : 'Not on the Reg SHO threshold list in six months.');
    var p = node('p', 'dx-cap', cap); if(g.on){ p.appendChild(node('span', 'dx-tag', 'Reg SHO')); } sec.appendChild(p);
    if(s.halves.length){
      sec.appendChild(row('prn head', [node('span', '', 'Half-month'), node('span', '', 'Peak fails to deliver'), node('span', 'n', 'Of shares')]));
      s.halves.slice(0, 12).forEach(function(h){
        var c = cell(h.half); if(h.spike){ c.appendChild(node('span', 'dx-tag', 'spike')); }
        sec.appendChild(row('prn', [c, cell(Math.round(h.shares).toLocaleString('en-US') + ' shares'), cell(h.pct === null || h.pct === undefined ? '—' : h.pct.toFixed(2) + '%', null, 'n')]));
      });
    }
    sec.appendChild(node('p', 'dx-note', 'Reg SHO threshold list: a security with persistent fails to deliver (5 settlement days in a row, 10,000+ shares and 0.5% of shares). Fails to deliver: the SEC publishes them twice a month, about two weeks late, so they support the list flag rather than stand alone. A spike is a half-month peak of 0.5% of the shares or more, the list’s own level; quarter-end and index days can cause one across large caps.'));
    host.appendChild(sec);
  }
  function swaps(host, w){
    var sec = node('section'); sec.appendChild(node('h3', '', 'Fund swaps (N-PORT)'));
    function line(label, g){ var parts = []; if(g.long){ parts.push(money(g.long) + ' long'); } if(g.short){ parts.push(money(g.short) + ' short'); }
      return label + ': ' + (parts.length ? parts.join(', ') : 'none') + (g.funds ? ' (' + g.funds + (g.funds === 1 ? ' fund' : ' funds') + ')' : '') + '.'; }
    var cap = node('p', 'dx-cap', line('Levered funds, swap at 50% of net assets or more', w.levered) + ' ' + line('Other funds', w.other));
    if(w.levered.funds){ cap.appendChild(node('span', 'dx-tag', 'levered')); }
    sec.appendChild(cap);
    sec.appendChild(row('prn head', [node('span', '', 'Fund'), node('span', '', 'Swap notional'), node('span', 'n', 'Of net assets')]));
    w.rows.forEach(function(r){
      var f = cell(r.fund || '', r.net_assets ? 'net assets ' + money(r.net_assets) : null);
      if(r.levered){ f.appendChild(node('span', 'dx-tag', 'levered')); }
      sec.appendChild(row('prn', [f, cell(money(Math.abs(r.notional)) + (r.notional < 0 ? ' short' : ' long'), r.report_date || null),
                                  cell((r.share === null || r.share === undefined) ? '—' : (100 * r.share).toFixed(1) + '%', null, 'n')]));
    });
    sec.appendChild(node('p', 'dx-note', 'Total-return swaps of registered funds (mutual funds and ETFs, not hedge funds) on this one stock, from each fund’s newest N-PORT report in the quarter' + (w.report_date ? ' (newest ' + w.report_date + ')' : '') + '. Public about 60 days after the report date, so this is size and trend, not today’s position. Index swaps (SOXL, TQQQ) are not counted, because they name no single stock. A levered fund rebalances daily in the direction of the move.'));
    host.appendChild(sec);
  }
  function owners(host, o){
    var sec = node('section'); sec.appendChild(node('h3', '', '5% owners (13D / 13G)'));
    sec.appendChild(node('p', 'dx-cap', o.total + (o.total === 1 ? ' holder' : ' holders') + ' of 5% or more by their newest filing in three years' + (o.total > o.rows.length ? ', largest ' + o.rows.length + ' shown.' : '.')));
    sec.appendChild(row('prn head', [node('span', '', 'Holder'), node('span', '', 'Filed'), node('span', 'n', 'Share')]));
    o.rows.forEach(function(r){
      var name = cell(r.filer_name || '');
      if(r.switched){ name.appendChild(node('span', 'dx-tag', '13G → 13D')); }
      sec.appendChild(row('prn', [name, cell(r.filed || '', r.kind === 'D' ? '13D: may seek influence' : '13G: passive'),
                                  cell((r.percent === null || r.percent === undefined) ? '—' : r.percent.toFixed(1) + '%', r.amount ? Math.round(r.amount).toLocaleString('en-US') + ' shares' : null, 'n')]));
    });
    sec.appendChild(node('p', 'dx-note', 'A holder files within 10 days of crossing 5% (13D) or by the deadline of its type (13G), so this is earlier than 13F. A group files one line per member; the largest line, the group total, is shown. 13G → 13D: a passive holder now says it may seek to influence the company.'));
    host.appendChild(sec);
  }
  function lobbying(host, l){
    function qn(s){ return s.slice(0, 4) + ' Q' + s.slice(5); }
    function usd(v){ return v >= 1e6 ? '$' + (v / 1e6).toFixed(2) + 'M' : money(v); }
    var sec = node('section'); sec.appendChild(node('h3', '', 'Lobbying spend (LDA)'));
    if(l.newest){ sec.appendChild(node('p', 'dx-cap', usd(l.newest.amount) + ' in ' + qn(l.newest.quarter) + (l.newest.in_house ? ', from the company’s own report.' : ', the income its outside firms report.'))); }
    var top = Math.max.apply(null, l.quarters.map(function(x){ return x.amount || 0; })), bars = node('div', 'dx-qs');
    l.quarters.forEach(function(x){
      var s = node('span', x.partial ? 'part' : ''); s.appendChild(node('span', '', (x.amount === null ? '—' : usd(x.amount)) + (x.partial ? '*' : '')));
      if(x.amount){ var b = node('i'); b.style.height = Math.max(2, Math.round(64 * x.amount / top)) + 'px'; s.appendChild(b); }
      s.appendChild(node('span', 'dx-sub', 'Q' + x.quarter.slice(5) + ' ’' + x.quarter.slice(2, 4))); bars.appendChild(s);
    });
    sec.appendChild(bars);
    if(l.quarters.some(function(x){ return x.partial; })){ sec.appendChild(node('p', 'dx-cap', '* Not complete: not every report is filed or fetched yet, or the company’s own report is missing.')); }
    if(l.filers.length){
      sec.appendChild(row('prn head', [node('span', '', 'Filer'), node('span', '', 'For'), node('span', 'n', 'Amount')]));
      l.filers.forEach(function(f){
        var name = cell(f.filer || ''); if(f.in_house){ name.appendChild(node('span', 'dx-tag', 'in-house')); }
        sec.appendChild(row('prn', [name, cell(f.client || ''), cell(usd(f.amount), f.counted ? null : 'not added', 'n')]));
      });
      if(l.total > l.filers.length){ sec.appendChild(node('p', 'dx-cap', 'First ' + l.filers.length + ' of ' + l.total + ' filers shown.')); }
    }
    sec.appendChild(node('p', 'dx-note', 'A company’s own report already includes what it paid to outside firms, so the two are not added. Companies are matched by name: a subsidiary that files under another name can be missing. Source: LDA.gov, retrieved ' + (l.retrieved || '—') + '. Senate Office of Public Records cannot vouch for the data or analyses derived from these data after the data have been retrieved from LDA.gov.'));
    host.appendChild(sec);
  }
  window.rcDetailExtras = function(td, ticker){
    fetch('/api/sec_13f/' + encodeURIComponent(ticker) + '/extras').then(function(r){ return r.json(); }).then(function(d){
      if(!d || !d.ok || !td.isConnected){ return; }
      var has = d.options.filers > 0, hasP = d.prn.rows.length > 0, hasO = !!(d.owners && d.owners.rows.length);
      var hasS = !!(d.pressure && (d.pressure.regsho.seen || d.pressure.halves.length));
      var hasW = !!(d.swaps && d.swaps.lines);
      var hasL = !!(d.lobbying && d.lobbying.quarters.length);
      if(!has && !hasP && !hasO && !hasS && !hasW && !hasL){ return; }
      var box = node('div', 'dx');
      if(hasO){ owners(box, d.owners); }
      if(hasS){ pressure(box, d.pressure); }
      if(hasW){ swaps(box, d.swaps); }
      if(has){ options(box, d.options); }
      if(hasP){ prn(box, d.prn); }
      if(hasL){ lobbying(box, d.lobbying); }
      td.appendChild(box);
    }).catch(function(){});
  };
  var OPENED = false, SEQ = 0;
  function rb(text){
    var me = ++SEQ;
    fetch('/api/sec_13f/reported_by?q=' + encodeURIComponent(text || '')).then(function(r){ return r.json(); }).then(function(d){
      if(me !== SEQ){ return; }
      var host = document.getElementById('rb-list'); host.innerHTML = '';
      var f = d.filers || [];
      document.getElementById('rb-cap').textContent = f.length ? (d.total + (d.total === 1 ? ' filer' : ' filers') + ' in ' + q(f[0].period) + (text ? ' match.' : ' file a combination report or name other managers.')) : (text ? 'No filer or manager matches.' : 'Nothing stored yet.');
      if(f.length){ host.appendChild(row('prn head', [node('span', '', 'Filer'), node('span', '', 'Also reported by'), node('span', 'n', '')])); }
      f.forEach(function(e){
        var name = cell(e.filer_name || e.cik); if(e.partial){ name.appendChild(node('span', 'dx-tag', 'partial')); }
        var m = e.managers, txt = m.length ? m.slice(0, 3).join(', ') + (m.length > 3 ? ' +' + (m.length - 3) + ' more' : '') : 'not named';
        host.appendChild(row('prn', [name, cell(txt, null, m.length ? '' : 'dx-sub'), node('span', 'n', '')]));
      });
    }).catch(function(){});
  }
  function reveals(){
    fetch('/api/sec_13f/reveals').then(function(r){ return r.json(); }).then(function(d){
      var host = document.getElementById('rv-list'); host.innerHTML = '';
      var rv = d.reveals || [];
      if(!rv.length){ host.appendChild(node('p', 'dx-cap', 'None stored yet.')); return; }
      host.appendChild(row('head', [node('span', '', 'Filer'), node('span', 'n', 'Held / revealed'), node('span', 'n', 'Value')]));
      rv.forEach(function(r){
        host.appendChild(row('', [cell(r.filer_name || r.cik, r.top_issuer ? 'Biggest: ' + r.top_issuer : null),
                                  cell(q(r.period), r.filed + ' · ' + r.days_late + ' days late', 'n'),
                                  cell(money(r.value), r.names + (r.names === 1 ? ' name' : ' names'), 'n')]));
      });
    }).catch(function(){});
  }
  window.rcInvExtrasOpen = function(){
    if(OPENED){ return; } OPENED = true;
    var t = null; document.getElementById('rb-q').addEventListener('input', function(e){ var v = e.target.value; clearTimeout(t); t = setTimeout(function(){ rb(v.trim()); }, 250); });
    rb(''); reveals();
  };
})();
</script>"""


def types_section_html(filers: dict[str, int] | None = None) -> str:
    """The collapsed "Top holdings by investor type" section (#760): a type picker and the chart host. The chart is
    fetched from ``/api/sec_13f/types/<tag>`` when the section is opened, so a closed section costs nothing. Each
    option carries its type's filers in the newest quarter (``filers``; owner's pick of 13 Nov 2026), and a type with
    none is shown disabled; with no counts at all (a store that cannot say) the options are bare."""
    from revenuechaser.core.ownership import SEC13F_TYPES

    def option(tag: str, label: str) -> str:
        n = (filers or {}).get(tag, 0) if filers else None
        text = label if n is None else f"{label} ({n:,})"
        state = " disabled" if n == 0 else (" selected" if tag == DEFAULT_TYPE else "")
        return f'<option value="{esc(tag)}"{state}>{esc(text)}</option>'
    options = "".join(option(tag, label) for tag, label in SEC13F_TYPES)
    return ('<details class="types" id="types"><summary>Top holdings by investor type</summary>'
            '<div class="types-body"><div class="types-pick"><label for="type-pick">Investor type</label>'
            f'<select id="type-pick">{options}</select></div>'
            '<div id="type-chart"></div><div id="type-note" aria-live="polite"></div>'
            '<div id="type-sector" class="type-more"></div><div id="type-flow" class="type-more"></div>'
            '</div></details>')


#: ``%s`` names the button: v1 has two that do the same, v2 one.
HELP = (
    "Every fund manager with more than $100M files a <b>Form 13F</b> each quarter listing its stock "
    "holdings. This board adds them up per company: how many shares all 13F filers hold, the change "
    "against the prior quarter, new and exited holders, concentration and the streak of quarters with "
    "net buying. The legend under the table defines each column; click a row for its chart. "
    "The SEC 13F data sets are fetched and built by the hourly builder; %s the board from that build, the identity spine's names and sectors, the SEC cover share counts "
    "and FINRA's short interest, with no network call.")


def sub_line(n: int) -> str:
    return f"{n} tickers · all 13F filers (incl. BlackRock/Vanguard/State Street) · quarterly"


def kit_meta() -> dict:
    """The shared filter kit's meta (KF, #375 Card E): Index, Market cap, Sector, Theme. No Earnings facet."""
    return filters_meta(
        "sec_13f",
        facets=["index", "mc", "gics", "theme"],
        themes=_kit_themes(),
        explain={"mc": "Latest market value from the prices store's daily market cap (a company's whole-issuer value, a fund's own). Pick one or more size buckets, "
                       "or type a custom range in $ millions (min ≤ cap &lt; max). Names not on the equity "
                       "spine show as <b>Unclassified</b> with no market cap, so any cap filter hides them."})


def legend_html(still_arriving: set[str] | frozenset[str] = frozenset()) -> str:
    """The definitions under the table; every term starts a line with its name in bold."""
    arriving_legend = ""
    if still_arriving:
        names = [_qlabel(q) for q in sorted(still_arriving)]
        arriving_legend = (
            f"<b>{ARRIVING_MARK}</b> {', '.join(names)} {'is' if len(names) == 1 else 'are'} <b>still arriving</b>: "
            "the filing deadline has not passed, so the shares are what has been filed so far. No change, streak "
            "or acceleration is computed against it, and the snapshot columns are the last settled quarter's, named "
            "on each cell (#514).")

    return f"""<b>Total ownership</b> = shares held by every 13F filer, on <b>today's share basis</b>: a quarter's count is divided
by the split factor of its quarter end, so a split is not read as buying (hover a cell for the count as filed).
The board shows the last {WINDOW_QUARTERS} settled quarters; the chart shows every quarter from 2019.
<b>Δ% vs prior</b> = QoQ change in the shares of the filers that reported in both quarters, shown small under each
quarter's count (click Δ% in the header to sort by it); the counts above it are every filer's.
<b>Value</b> = $ market value held. <b>% Out</b> = shares ÷ shares outstanding (newest SEC cover count; ≈ = market cap ÷ price for one-class common; † = over 100%, 13F can count a block twice; — over 150% or no usable count).
<b>New/Exit</b> = holders entered / exited vs prior quarter.
<b>Breadth</b> = share of that quarter's 13F filers holding the name (holders ÷ filers), with the change in
percentage points vs the name's own previous stored quarter, which is not necessarily the calendar quarter
before it; as of quarter-end, filed up to 45 days later.
<b>Top10%/HHI</b> = concentration among the 13F filers' own holdings (the top 10 filers' share of the 13F
total, and its Herfindahl index), not of all shares outstanding.
<b>Net flow</b> = the change in shares of the filers that reported in both quarters, as % of shares outstanding
(in shares where there is no count; those sort as missing). <b>Streak</b> = consecutive quarters with a positive Δ%.
<b>Accel</b> = Δ%(latest) − Δ%(prior). <b>Short%</b> = FINRA short interest (twice a month, newest settlement)
÷ the same shares outstanding as % Out; the cell names its settlement day.
<b>Insider buys 90d</b> = open-market purchases (Form 4 code P) by officers, directors and 10% owners in the last
90 days, in $, and how many insiders bought; <b>✱</b> = two or more of them within 30 days (a cluster). It is the
whole company's: two share classes of one company (HEI, HEI-A) show the same purchases.
{arriving_legend}
<b>Price Δ</b> = close change from the first to the last quarter end shown, on the same share basis.
<b>Flows</b> (Δ%, Net flow, New/Exit) count only the filers that reported in both quarters; a filer that started or
stopped reporting, or kept its holdings confidential, is left out. The <b class="warn-mark">⚠</b> beside a
ticker says those filers held at least 5% of its 13F shares in its newest settled quarter; the row's detail
lists every quarter's breaks.
A quarter is <b>closed</b> once the SEC publishes the data set that covers its filing deadline; a closed quarter
does not change."""


def _render_page(quarters: list, entries: list, fields: list, kit_notice: str | None = None,
                 provider_health: dict | None = None, notice: str | None = None,
                 still_arriving: set[str] | frozenset[str] = frozenset(),
                 status: list[tuple[str, str]] = ()) -> str:
    q_labels = {q: _qlabel(q) + (ARRIVING_MARK if q in still_arriving else "") for q in quarters}
    settled = [q for q in quarters if q not in still_arriving]

    default_sort = f"sh_{settled[-1]}" if settled else (f"sh_{quarters[-1]}" if quarters else "ticker")
    n = len(quarters)
    table_snap = [(c, label) for c, label in _SNAP_COLS if c in _TABLE_SNAP]
    ns = len(table_snap)
    ncols = 2 + n + ns          # Ticker, Sector, one cell per quarter (shares over Δ%, avo 12 Nov 2026), the snapshot

    header = (
        '<tr>'
        '<th class="left" rowspan="2" data-col="ticker" onclick="sortTable(this.dataset.col,this)">Ticker</th>'
        '<th class="left" rowspan="2" data-col="sector" onclick="sortTable(this.dataset.col,this)">Sector</th>'
        f'<th class="group" colspan="{n}">Total ownership (shares) per quarter · Δ% vs prior below</th>'
        f'<th class="group" colspan="{ns}">Latest settled snapshot · more on click</th>'
        '</tr><tr>'
        # One header per quarter: the label sorts by shares, the small Δ% under it by the change (avo 12 Nov 2026:
        # shares and Δ% stacked in one cell, "daha az yer kaplar ve okumasi kolay olur").
        + ''.join(f'<th data-col="sh_{esc(q)}" onclick="sortTable(this.dataset.col,this)"'
                  f' class="{("sort-desc " if settled and q == settled[-1] else "")}">{esc(q_labels[q])}'
                  + (f'<button type="button" class="chg-sort" data-col="ch_{esc(q)}"'
                     f' onclick="event.stopPropagation();sortTable(this.dataset.col,this)">Δ%</button>' if i else '')
                  + '</th>'
                  for i, q in enumerate(quarters))
        + ''.join(f'<th data-col="{c}" onclick="sortTable(this.dataset.col,this)">{label}</th>' for c, label in table_snap)
        + '</tr>'
    )

    # The rows are no longer inline markup (#429): the page loads them from the payload route and builds them
    # with ``createElement``/``textContent``, so the HTML stays chrome-and-scripts whatever the row count.
    if entries:
        rows_html = f'<tr><td colspan="{ncols}" class="empty">Loading rows…</td></tr>'
    else:
        rows_html = (f'<tr><td colspan="{ncols}" class="empty">No SEC 13F data stored yet. Press Fetch to '
                     'download and ingest the newest SEC Form 13F data set.</td></tr>')

    col_labels = {**{f"sh_{q}": q_labels[q] for q in quarters}, **{c: label for c, label in _SNAP_COLS}}
    js = fill(JS, {"__DEFAULT_SORT__": script_json(default_sort),
                   "__ROW_COUNT__": script_json(len(entries)), "__NCOLS__": script_json(ncols),
                   "__COL_LABELS__": script_json(col_labels),
                   "__TABLE_SNAP__": script_json(list(_TABLE_SNAP))})
    payload_js = f"<script>{PAYLOAD_JS}</script>"

    meta_js = f"<script>var META = {script_json(kit_meta())};</script>"

    from revenuechaser.core.ownership import sec13f_type_filers
    types_html = types_section_html(sec13f_type_filers())
    status_html = ("<div class=\"status\">" + "".join(f'<span class="{esc(c)}">{esc(t)}</span>' for c, t in status)
                   + "</div>") if status else ""

    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>RevenueChaser — SEC 13F Ownership</title>
<script>{THEME_JS}</script><style>{THEME_CSS}</style>
<script>var PLOTLY_URL = {script_json(PLOTLY_CDN_URL)};</script>
{CSS}{FILTERS_CSS}{INVESTORS_CSS}{ETFS_CSS}{CONGRESS_CSS}{EXTRAS_CSS}</head><body>
<div class="header"><h1>SEC 13F — Total Institutional Ownership</h1>
<div class="meta">{sub_line(len(entries))} · click a row for the chart</div>
{status_html}</div>
{provider_health_html(provider_health)}{notice_html(notice)}{notice_html(kit_notice)}{notice_html(INSIDER_OFF)}
{help_html(HELP % "<b>Fetch</b> and <b>Refresh</b> both redraw")}

<div class="tabs" role="tablist"><button type="button" role="tab" data-tab="tickers" aria-selected="true">Tickers</button><button type="button" role="tab" data-tab="investors" aria-selected="false">Investors</button><button type="button" role="tab" data-tab="etfs" aria-selected="false">ETFs</button><button type="button" role="tab" data-tab="congress" aria-selected="false">Congress</button></div>
<div id="pane-tickers">
{filters_bar_html("rc-filters")}
<div class="kit-count" id="kit-count" aria-live="polite"></div>
<div class="board-search"><input type="search" id="board-q" placeholder="Search ticker or name" autocomplete="off" spellcheck="false"></div>
<table><thead>{header}</thead><tbody id="rows">{rows_html}</tbody></table>
<div class="more-bar"><button type="button" id="more" hidden></button><button type="button" id="empties" class="link" hidden></button></div>
<div class="legend-note">
{legend_html(still_arriving)}
</div>
</div>
{investors_html(types_html)}
{ETFS_HTML}
{CONGRESS_HTML}
<div id="breaks" role="dialog" aria-modal="true" aria-labelledby="breaks-title"><div id="breaks-card">
<div id="breaks-head"><span id="breaks-title"></span><button type="button" id="breaks-close" aria-label="Close">×</button></div>
<div id="breaks-note">These filers are left out of the flow. Newest first; shares on today's basis.</div>
<ol id="breaks-list"></ol>
</div></div>
<div id="modal"><div id="modal-card">
<div id="modal-head"><span id="modal-title"></span><button id="modal-close">×</button></div>
<div id="chart"></div>
</div></div>
<footer>RevenueChaser — SEC 13F · SEC EDGAR bulk data · {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</footer>
{payload_js}{meta_js}<script>{FILTERS_JS}</script>{watchlist_html("sec_13f")}{js}<script>var DEFAULT_FILER = {script_json(DEFAULT_FILER)}; var DEFAULT_ETF = {script_json(DEFAULT_ETF)};</script>{INVESTORS_JS}{ETFS_JS}{CONGRESS_JS}{EXTRAS_JS}</body></html>"""


def _pct(cur, prev):
    if cur is None or prev is None or prev == 0:
        return None
    return (cur - prev) / prev * 100.0


def export_sec13f_dashboard(totals: dict, meta: dict, enrichment: dict = None, filename: str = None,
                            provider_health: dict | None = None, notice: str | None = None,
                            stamp: str | None = None) -> Path:
    """Write the board: v1's page and payload file, and v2's files. ``stamp`` names the ownership build and the day the
    totals are of (``store.source_stamp``); None when they are not known to be of one."""
    # One ``board_entries`` pass feeds both the page and the payload (#429); filter rows ride the payload (KF).
    quarters, entries = board_entries(totals, meta, enrichment)
    fields, kit_notice = _kit_rows(entries)
    path = OUTPUT_DIR / (filename or f"sec_13f/sec_13f_latest.html")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = _payload(quarters, entries, fields) if entries else None
    late, status = arriving(totals, quarters), quarter_status(totals, quarters)
    view, parts, failed = None, None, False
    if payload:
        # v2 (#1238): the envelope holds what stands around the rows and the first of them; the rest are parts. The
        # payload file (the v1 page) keeps every row as before.
        from revenuechaser.module_sec_13f import v2_split    # it reads this module
        try:
            head = v2_split.head(quarters, entries, late, status,
                                 [n for n in (notice, kit_notice, INSIDER_OFF) if n], provider_health, stamp)
            view, parts = v2_split.split(payload, entries, quarters, head)
            parts.update(v2_split.detail_parts(payload, totals, enrichment or {}, entries))
            parts.update(v2_split.type_parts(head["types"]))
            parts.update(v2_widget_parts.sec_13f(payload))   # #1788: the Dashboard widget's twelve rows
        except Exception:  # noqa: BLE001 - v1's page took over 5 minutes to draw: it is not lost to v2's files
            logger.exception("SEC 13F: v2's files were not built")
            failed = True
            notice = "; ".join(n for n in (notice, "v2 keeps its older 13F rows: the new ones could not be built") if n)
    return write_board(path, _render_page(quarters, entries, fields, kit_notice, provider_health, notice, late, status),
                       payload,
                       # The v2 envelope's as-of (#1241): the newest quarter on the board. The payload itself is
                       # ``{cols, rows, fields}`` and carries no date.
                       asof=(quarters[-1] if quarters else None),
                       envelope_data=view, extras=parts, keep_v2=failed)
