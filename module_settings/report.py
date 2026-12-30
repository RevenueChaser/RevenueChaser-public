"""Settings / Data health board — self-contained dark-theme HTML renderer.

An ops inventory, not an equity board: its own filters over the table (a find box and store file /
source / state chips, #124 G4 — not the equity filter kit), no Theme cascade; one ticker
combobox (the filter kit's, #383 C1b) opens the stored-data drill below the table (G7, #124),
which carries the identifiers, the per-dataset presence and which boards can score the name.
One row per dataset with its source, coverage, freshness, newest data date, row count and hole
count, then a detail row (store table(s), writer, per-dataset Fetch, notes) opened from the
dataset's name. Below the Board inputs, one server-rendered diagram draws every dataset's
provider → job → store file (#124 G6b). Refresh re-reads the store with zero network; Fetch
enqueues that dataset's async job. See ``docs/data_health.md`` §2.
"""
from __future__ import annotations

import html as _html
import json
import os
from datetime import datetime
from functools import lru_cache as _lru_cache
from urllib.parse import urlsplit

from revenuechaser.core import automations, datasets, rawstore
from revenuechaser.module_settings import control as control_model, control_render, needs_tab, v2_parts
from revenuechaser.core.html_safe import esc, script_json
from revenuechaser.core.reporting_common import (
    FILTERS_CSS,
    FILTERS_JS,
    JOB_JS,
    THEME_CSS,
    THEME_JS,
    WATCH_TICKER_PATTERN,
    combobox_html,
    help_html,
    provider_health_html,
)

# The empty cell of the inventory table (the inventory's own ``inventory.DASH``).
DASH = "—"

CSS = """
/* The page's old names, as aliases of the shared theme tokens (THEME_CSS, theme D): no palette of its own. */
:root{--panel:var(--card);--panel2:var(--card-2);--text:var(--fg);--input:var(--input-bg);--input-b:var(--input-border);--green:var(--pos);--neon:var(--pos);--red:var(--neg)}
/* The ticker combobox sits outside a filter bar here, so it gets the kit's names from the theme itself. */
.rcf-combo{--rcf-input:var(--input-bg);--rcf-input-b:var(--input-border);--rcf-text:var(--fg);--rcf-muted:var(--muted);--rcf-panel:var(--card);--rcf-panel2:var(--card-2);--rcf-border:var(--border);--rcf-accent:var(--accent);--rcf-focus:var(--focus)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:var(--font-sans);font-variant-numeric:tabular-nums;font-size:14px;line-height:1.5}
.wrap{max-width:100%;margin:0 auto;padding:20px 24px 60px}
.topbar{display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:10px;border-bottom:1px solid var(--border);padding-bottom:12px;margin-bottom:14px}
.topbar h1{margin:0;font-size:22px;letter-spacing:-.4px}
.topbar .sub{color:var(--muted);margin-top:2px;font-size:13px}
.sync{color:var(--muted);font-size:12.5px;white-space:nowrap}
.panel{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:4px 6px;overflow-x:auto}
table.inv{border-collapse:collapse;width:100%;font-size:12.5px}
table.inv th,table.inv td{padding:7px 10px;border-bottom:1px solid var(--border);text-align:left;vertical-align:top;white-space:nowrap}
table.inv th{color:var(--muted);font-weight:600;font-size:11.5px;text-transform:uppercase;letter-spacing:.03em}
table.inv td.num{text-align:right;font-variant-numeric:tabular-nums}
table.inv tr:last-child td{border-bottom:none}
table.inv .note{color:var(--muted);white-space:normal;max-width:320px}
.tbl{color:var(--muted);font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:11.5px}
table.inv .ok{color:var(--neon)}
table.inv .warnv{color:var(--amber)}
/* G2 (#124): the Coverage bar — 64px wide inside the cell, so the table gains no width; its colour is the
   band, and the counts stay as text beside it. */
.covbar{display:inline-block;width:64px;height:6px;border-radius:3px;background:var(--panel2);
  vertical-align:middle;margin-right:7px;overflow:hidden}
.covbar>span{display:block;height:100%;background:currentColor}
.muted{color:var(--muted)}
/* G2: the store-file pill — the Data Flow artifact's DB hues, with history and prices given their own.
   The pill's text always names the file, so colour is never the only signal. */
.db{display:inline-block;background:transparent;border:1px solid currentColor;border-radius:99px;
  padding:0 6px;font:600 10.5px/1.4 inherit;letter-spacing:0;text-transform:none;vertical-align:middle}
.db-board{color:#9b7be0}
/* The Data Flow picture the control board draws (``control_render``, ``static/control.js``). */
.flowsvg{display:block;max-width:100%;height:auto;min-width:760px}
.flowsvg text{fill:var(--text);font:11.5px/1.2 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
.flowsvg .fh{fill:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.04em}
.flowsvg .flow-node rect{fill:var(--panel2);stroke:var(--border)}
.flowsvg .flow-node[data-job],.flowsvg .flow-node[data-provider]{cursor:pointer}
.flowsvg .flow-node:hover rect{stroke:var(--accent)}
.flowsvg .flow-node:focus-visible rect{stroke:var(--accent);stroke-width:2}
/* A picked node dims the rest of the picture; the box under the keys stays at full ink, so Tab
   never lands on a near-invisible control. */
.flowsvg .flow-node:focus-visible{opacity:1}
.flowsvg .flow-edge{fill:none;stroke-width:2;opacity:.75}
.flowsvg .flow-edge.flow-on{opacity:1;stroke-width:3.5}
.flowsvg .flow-dim{opacity:.15}
.flowlegend{color:var(--muted);font-size:12px;display:flex;flex-wrap:wrap;align-items:center;gap:14px;margin-top:10px}
.flowlegend i{display:inline-block;width:18px;height:3px;border-radius:2px;vertical-align:middle;margin-right:5px}
.hlabel{color:var(--muted);font-size:11px;margin-left:6px}
.fetch-btn{background:var(--accent-soft);border:1px solid var(--accent);color:var(--accent);border-radius:6px;padding:4px 10px;font:600 12px/1.2 inherit;cursor:pointer}
.fetch-btn:hover{background:var(--hover)}
.fetch-btn:disabled{opacity:.55;cursor:default}
.fetchmsg{color:var(--muted);font-size:11.5px;margin-left:8px}
.empty{background:var(--panel);border:1px solid var(--border);border-radius:12px;color:var(--muted);font-size:13px;padding:24px;text-align:center}
.frow{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:14px}
.flbl{color:var(--muted);font-size:12px;font-weight:600}
select,input[type=text],input[type=number]{background:var(--input-bg);border:1px solid var(--input-border);color:var(--text);border-radius:6px;height:34px;padding:0 10px;font:500 13px/1 inherit}
.drillpick .rcf-combo{width:300px}
.drill{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:14px 16px;margin-bottom:14px}
.drill-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:0 26px}
/* G7 (#124): which boards can score the name — one row per board, across the whole grid. */
.dgroup{grid-column:1/-1;margin-top:6px;border-top:1px solid var(--border);padding-top:4px}
.dhead{font-size:11.5px;font-weight:600;letter-spacing:.02em;margin-bottom:1px;color:var(--muted)}
.dnote{color:var(--muted);font-size:11px;padding:6px 0 0;grid-column:1/-1}
.drow{display:flex;justify-content:space-between;gap:12px;border-bottom:1px solid var(--border);padding:2px 0;font-size:12px}
.dlbl{color:var(--muted)}
.dval{text-align:right;font-variant-numeric:tabular-nums}
.dempty{color:var(--muted);font-size:13px;padding:8px 0}
/* #715: the answer is dense — ids on one wrapped line, the files side by side where there is room. */
.dident{grid-column:1/-1;display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:2px 0 6px;font-size:12.5px}
.dchip{display:inline-flex;align-items:center;gap:4px;border:1px solid var(--border);border-radius:999px;
  padding:1px 9px;line-height:1.7;white-space:nowrap}
.dfiles{grid-column:1/-1;display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:0 22px;
  align-items:start}
.dfiles .dgroup{grid-column:auto;min-width:0}
.board-err,.errlist{color:var(--red);font-size:12px;white-space:normal}
.errlist{background:var(--panel);border:1px solid var(--red);border-radius:12px;padding:10px 16px;margin-top:14px}
.errlist ul{margin:4px 0 0;padding-left:18px}
h2.sec{font-size:15px;margin:22px 0 10px;letter-spacing:-.2px}
.bcard{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:14px 16px;margin-bottom:14px}
.bcard h3{margin:0 0 2px;font-size:15px}
/* A card's panel follows the shared theme, and its text is the theme's ink in every scheme (#727: under the light
   theme the heading once inherited a scope's dark ink on a dark panel). */
:root[data-theme="light"] .bcard{color:var(--text)}
@media (prefers-color-scheme: light){:root:not([data-theme="dark"]) .bcard{color:var(--text)}}
.bcard>details>summary{cursor:pointer}
.bcard>details>summary h3{display:inline}
.bcard .asof{color:var(--muted);font-size:12.5px;margin-bottom:8px}
.bcard .kv{color:var(--muted);font-size:12.5px;margin:2px 0;overflow-wrap:anywhere}
.bcard .kv b{color:var(--text);font-weight:600}
.btiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:8px 0 10px}
.btile{border:1px solid var(--border);border-radius:10px;padding:8px 12px;min-width:0}
.btile .bt-h{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.05em}
.btile .bt-v{font-size:14px;font-weight:600;margin:2px 0;overflow-wrap:anywhere}
.btile .bt-n{color:var(--muted);font-size:12px;overflow-wrap:anywhere}
.bkv{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:4px 12px;margin:0 0 8px;font-size:12.5px}
.bkv dt{color:var(--muted)}
.bkv dd{margin:0;overflow-wrap:anywhere}
.bcard .bfoot{font-size:11.5px;margin:6px 0 0}
@media(max-width:900px){.btiles{grid-template-columns:1fr}.bkv{grid-template-columns:1fr}}
/* G8 (#124): a folder path shown in full, in monospace; it wraps rather than being shortened. */
.bpath{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px;color:var(--text);
  background:var(--panel2);border:1px solid var(--border);border-radius:4px;padding:1px 6px;
  white-space:pre-wrap;word-break:break-all}
.bcard ul.params{margin:4px 0 8px;padding-left:18px;color:var(--text);font-size:12.5px}
.bnote{color:var(--muted);font-size:13px;padding:6px 0}
.frow2{display:flex;justify-content:space-between;align-items:center;gap:10px;border-bottom:1px dashed var(--border);padding:4px 0;font-size:12.5px}
.frow2 .num{font-variant-numeric:tabular-nums}
.frow2.drop .num{color:var(--amber)}
.frow2.design{color:var(--muted)}
.frow2.design .num{color:var(--muted)}
.frow2.total{border-bottom:none;font-weight:700}
.frow2.note{color:var(--amber)}
.frow2.note .num{color:var(--amber)}
.frow2.note a{color:var(--accent)}
.frow2 .tag{color:var(--muted);font-size:11.5px;margin-left:6px}
.bset{border-top:1px solid var(--border);margin-top:12px;padding-top:10px}
.bset h4{margin:0 0 8px;font-size:13px;display:flex;align-items:center;gap:8px}
.sfield{display:grid;grid-template-columns:minmax(200px,260px) 110px 1fr;gap:4px 12px;align-items:center;padding:4px 0;font-size:12.5px}
.sfield label{color:var(--text)}
.sfield input,.sfield select{width:100%;height:30px}
.sfield .rng{color:var(--muted);font-size:11.5px}
.sfield .ovr{color:var(--amber);font-size:11.5px;margin-left:6px}
.sfields{border:0;margin:0;padding:0;min-width:0}
/* #715: the forms sit in a fold under Database; on a phone a field is its label and input, the range under them */
@media(max-width:900px){.sfield{grid-template-columns:minmax(0,1fr) 110px}.sfield .rng{grid-column:1/-1;overflow-wrap:anywhere}
.sfield input,.sfield select{height:44px}}
.sderived{color:var(--muted);font-size:12px;padding:4px 0}
.sderived b{color:var(--text)}
details.fine{margin:8px 0}
details.fine>summary{cursor:pointer;color:var(--accent);font-size:12.5px;font-weight:600}
.bcard h4{margin:14px 0 6px;font-size:13px}
.bcard table.mini{width:auto;min-width:300px;margin:0 0 6px}
.bcard .tag{color:var(--muted);font-size:11.5px;margin-left:6px}
.bcard ul.srcs{margin:4px 0 8px;padding-left:18px;color:var(--muted);font-size:12.5px}
/* G6a (#124): the board inputs in the Data Flow artifact's language — provider → dataset → store
   file, one line per store table the board reads, with the dataset's coverage beside it. */
.bflow{margin:4px 0 10px;padding:0;list-style:none}
.bflow-row{display:flex;flex-wrap:wrap;align-items:center;gap:2px 10px;font-size:12.5px;
  padding:4px 0;border-bottom:1px dashed var(--border)}
.bflow-row:last-child{border-bottom:none}
.bflow-row .arrow{color:var(--muted)}
.bflow-row .prov{color:var(--muted)}
.bflow-row .ds{color:var(--text);font-weight:600}
.bflow-row .notclaimed{color:var(--muted)}
/* The store file and the coverage sit at the right edge, so the bars of one card line up. */
.bflow-row .tail{margin-left:auto;display:inline-flex;align-items:center;gap:12px}
.bflow-row .nowrap{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.bflow-row .covbar{flex:0 0 64px}
.bcard h4.bflow-cap{margin:10px 0 4px;font-size:11.5px;color:var(--muted);font-weight:600}
.st-ok{color:var(--neon)}
.st-warn{color:var(--amber)}
.st-bad{color:var(--red)}
.auto-btn{background:var(--panel2);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:3px 9px;margin:1px 4px 1px 0;cursor:pointer;font-size:12px}
.auto-btn:hover{border-color:var(--accent)}
.auto-btn:disabled{opacity:.5;cursor:default}
/* G10 (#124): one line per automation. The description, command, run conditions, store tables,
   log and buttons sit behind the row's own ▸, so ten tasks read as ten lines. */
.auto-list{font-size:12.5px}
.auto-item{border-bottom:1px solid var(--border)}
.auto-item:last-child{border-bottom:none}
.auto-item>summary{display:grid;grid-template-columns:minmax(220px,1.5fr) minmax(160px,1.1fr) minmax(120px,max-content) minmax(150px,1fr) minmax(170px,1.1fr);gap:12px;align-items:baseline;padding:8px 10px;cursor:pointer;list-style:none}
.auto-item>summary:hover{background:var(--hover-faint)}
.auto-item>summary:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
.auto-item[open]>summary{background:var(--accent-soft);box-shadow:inset 2px 0 0 var(--accent)}
.auto-item>summary::-webkit-details-marker{display:none}
.auto-caret::before{content:"▸ "}
.auto-item[open] .auto-caret::before{content:"▾ "}
.auto-when,.auto-next{color:var(--muted);font-variant-numeric:tabular-nums}
.auto-detail{border-top:1px dashed var(--border);padding:6px 10px 12px 26px}
.auto-detail .aline{margin:3px 0;white-space:normal}
.auto-detail .aline b{color:var(--text);font-weight:600;margin-right:6px}
.auto-detail .auto-desc{max-width:none;margin:3px 0}
.auto-detail .auto-log{max-width:none;margin:3px 0;overflow-wrap:anywhere}
.auto-actions{margin:2px 0 10px}
.auto-desc{color:var(--muted);font-size:12px;white-space:normal;max-width:340px}
.auto-log{color:var(--muted);font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:11px;white-space:pre-wrap;max-width:380px}
#auto-msg{color:var(--amber);margin:6px 0;min-height:1em}
/* A phone: the summary's five columns stack instead of scrolling sideways, and the row and its buttons
   are 44 px touch targets (the owner's phone rule, CLAUDE.md). */
@media (max-width: 640px){
  .auto-item>summary{grid-template-columns:minmax(0,1fr);gap:2px;min-height:44px;align-items:start}
  .auto-detail{padding-left:10px}
}
@media (max-width: 640px), (pointer: coarse){
  .auto-btn{min-height:44px;padding:0 14px;font-size:14px;margin:2px 6px 2px 0}
}
"""

JS = JOB_JS + r"""
function settingsFetch(btn){
  var route = btn.getAttribute('data-fetch');
  var out = document.getElementById('msg-' + btn.getAttribute('data-row'));
  btn.disabled = true;
  btn.textContent = 'Running…';
  if(out) out.textContent = 'Running…';
  fetch(route, {method:'POST', headers:{'X-RC-Panel':'settings'}}).then(function(r){ return r.json(); }).then(function(d){
    if(!d.ok || !d.job_id){
      btn.disabled = false; btn.textContent = 'Retry';
      if(out) out.textContent = d.error || 'failed to start';
      return;
    }
    try{ parent.postMessage({type:'rc-job-submitted', job_id: d.job_id}, location.origin); }catch(e){}
    settingsPoll(btn, out, d.job_id);
  }).catch(function(e){
    btn.disabled = false; btn.textContent = 'Retry'; if(out) out.textContent = String(e);
  });
}
document.querySelectorAll('.fetch-btn').forEach(function(b){
  b.addEventListener('click', function(){ settingsFetch(b); });
});
"""

# Automations panel (#130). One row renderer feeds both the embedded rows (static registry
# fields, no live state yet) and the /api/automations poll. Every field goes through rcEsc
# (html_safe.ESC_JS); class names come from the fixed maps below, never from row data.
AUTOMATIONS_JS = r"""
var AUTO_STATE = {not_installed:['Not installed',''], disabled:['Disabled','st-warn'],
  enabled:['Enabled','st-ok'], running:['Running','st-warn'],
  unavailable:['Scheduler unavailable','st-warn'], error:['Scheduler error','st-bad']};
var AUTO_RESULT = {ok:'st-ok', neutral:'', running:'st-warn', red:'st-bad', none:'', warn:'st-warn'};
var AUTO_BUTTONS = {not_installed:[['install','Install']],
  enabled:[['disable','Disable'],['run','Run now'],['remove','Remove']],
  disabled:[['enable','Enable'],['remove','Remove']]};
var AUTO_CONFIRM = {install:'Install', remove:'Remove', run:'Run now'};
// G10 (#124): the closed line carries the name, the schedule time, the state word, the last
// result and the next run. Everything else — description, command, run conditions, store
// tables, off-machine copy, sizes, log and buttons — is inside the row's own <details>.
function autoWhen(r){
  // The clock part of the schedule: the day list and ", after <task>" are conditions, and read in the detail.
  var text = String(r.schedule == null ? '' : r.schedule).replace(/\s*,\s*after .*$/, '');
  return text.replace(/^weekly\s+.*?\s(\d{1,2}:\d{2}\s+\(local\))$/, 'weekly $1');
}
function autoNext(r){
  // The scheduler answers with an ISO stamp ("2026-10-24T04:00:00.0000000+02:00"); show date and time.
  var text = String(r.next_run == null ? '' : r.next_run);
  return text.indexOf('T') > 0 ? text.replace('T', ' ').slice(0, 16) : text;
}
function autoSummaryHtml(r, live, st, stText, rcls){
  var result = live && r.result_text && r.result_text !== '—' ? 'last result: ' + rcEsc(r.result_text) : '';
  var next = live && r.next_run ? 'next run: ' + rcEsc(autoNext(r)) : '';
  return '<summary>' +
    '<span class="auto-name"><span class="auto-caret" aria-hidden="true"></span><b>' + rcEsc(r.label) + '</b> ' +
      '<span class="tbl">' + rcEsc(r.name) + '</span></span>' +
    '<span class="auto-when">' + rcEsc(autoWhen(r)) + '</span>' +
    '<span class="auto-state ' + st[1] + '">' + rcEsc(stText) + '</span>' +
    '<span class="auto-res ' + rcls + '">' + result + '</span>' +
    '<span class="auto-next">' + next + '</span>' +
    '</summary>';
}
function autoDetailHtml(r, live, btns, tables, tail){
  var lines = '<div class="aline"><b>What it does</b>' + rcEsc(r.description) + '</div>' +
    '<div class="aline"><b>Command</b><span class="tbl">' + rcEsc(r.command) + '</span></div>' +
    '<div class="aline"><b>Schedule</b>' + rcEsc(r.schedule) + '</div>' +
    '<div class="aline"><b>Run conditions</b>' + rcEsc(r.settings) + '</div>';
  if(r.managed && r.unit) lines += '<div class="aline"><b>Run by</b>the server timer <span class="tbl">' + rcEsc(r.unit) +
    '.timer</span>; switch it on the Grafana Jobs board</div>';
  if(r.offpeak_gated) lines += '<div class="aline"><b>Off-peak only</b>it defers itself outside the peak hours</div>';
  if(tables) lines += '<div class="aline"><b>Store tables it writes</b><span class="tbl">' + tables + '</span></div>';
  if(live){
    lines += '<div class="aline"><b>Last run</b>' + rcEsc(r.last_run || 'not recorded') +
      ' · next run ' + rcEsc(autoNext(r) || 'not known') +
      ' · missed runs ' + rcEsc(r.missed_runs) +
      ' · last success ' + rcEsc(r.last_success_age) + '</div>';
  }
  lines += '<div class="aline"><b>Log file</b><div class="auto-log">' + rcEsc(r.log_path) +
    (tail ? '\n' + tail : '') + '</div></div>';
  return '<div class="auto-detail">' + (btns ? '<div class="auto-actions">' + btns + '</div>' : '') +
    lines + '</div>';
}
function autoRowHtml(r){
  var live = r.state != null;
  var st = AUTO_STATE.hasOwnProperty(r.state) ? AUTO_STATE[r.state] : [r.state, ''];
  var stText = live ? st[0] : 'checking…';
  var rcls = AUTO_RESULT.hasOwnProperty(r.result_kind) ? AUTO_RESULT[r.result_kind] : '';
  var btns = '';
  // A row the server's own systemd timer runs is read-only here: its switch is on the Grafana Jobs board.
  if(live && !r.managed && AUTO_BUTTONS.hasOwnProperty(r.state)){
    AUTO_BUTTONS[r.state].forEach(function(b){
      btns += '<button type="button" class="auto-btn" data-act="' + b[0] + '" data-name="' +
              rcEsc(r.name) + '">' + b[1] + '</button>';
    });
  }
  var tail = (r.log_tail || []).map(rcEsc).join('\n');
  var tables = (r.tables_written || []).map(rcEsc).join(', ');
  return '<details class="auto-item" id="auto-' + rcEsc(r.name) + '">' +
    autoSummaryHtml(r, live, st, stText, rcls) +
    autoDetailHtml(r, live, btns, tables, tail) +
    '</details>';
}
function autoTableHtml(rows, available){
  var note = available === false
    ? '<div class="auto-desc">No scheduler is connected on this host, so this panel cannot install or read the tasks.</div>' : '';
  var list = rows.length
    ? '<div class="auto-list">' + rows.map(autoRowHtml).join('') + '</div>'
    : '<div class="auto-desc">No scheduled tasks are registered.</div>';
  return note + '<div class="panel">' + list + '</div>';
}
var autoTimer = null;
function autoRender(rows, available){
  var body = document.getElementById('auto-body');
  if(!body) return;
  // The panel re-renders on every poll while a task runs: the row the reader opened stays open,
  // and focus stays in that row instead of falling back to the page.
  var open = [];
  var was = body.querySelectorAll ? body.querySelectorAll('details[open]') : [];
  Array.prototype.forEach.call(was, function(d){ if(d.id) open.push(d.id); });
  var here = document.activeElement && document.activeElement.closest
    ? document.activeElement.closest('details') : null;
  var focusId = here && here.id ? here.id : '';
  body.innerHTML = autoTableHtml(rows, available);
  open.forEach(function(id){
    var d = document.getElementById(id);
    if(d) d.open = true;
  });
  if(focusId){
    var row = document.getElementById(focusId);
    var head = row && row.querySelector ? row.querySelector('summary') : null;
    if(head && head.focus) head.focus();
  }
}
function autoMsg(text){
  var m = document.getElementById('auto-msg');
  if(m) m.textContent = text || '';
}
function autoLoad(){
  clearTimeout(autoTimer);
  fetch('/api/automations').then(function(r){ return r.json(); }).then(function(d){
    if(!d.ok){ autoMsg(d.error || 'could not read the scheduler'); return; }
    autoMsg('');
    autoRender(d.rows || [], d.available);
    var busy = (d.rows || []).some(function(r){ return r.state === 'running'; });
    if(busy) autoTimer = setTimeout(autoLoad, 5000);
  }).catch(function(){ autoMsg('could not read the scheduler'); });
}
function autoAct(btn){
  var name = btn.getAttribute('data-name');
  var act = btn.getAttribute('data-act');
  if(AUTO_CONFIRM[act] && !confirm(AUTO_CONFIRM[act] + ' the scheduled task ' + name + ' on this PC?')) return;
  btn.disabled = true;
  fetch('/api/automations/' + encodeURIComponent(name) + '/' + encodeURIComponent(act),
        {method: 'POST', headers: {'X-RC-Panel': 'automations'}}).then(function(r){ return r.json(); }).then(function(d){
    autoMsg(d.ok ? '' : (d.error || 'failed'));
    autoLoad();
  }).catch(function(){ autoMsg('request failed'); autoLoad(); });
}
function autoInit(){
  var body = document.getElementById('auto-body');
  if(!body) return;
  autoRender(AUTOMATIONS, true);
  body.addEventListener('click', function(ev){
    var b = ev.target.closest ? ev.target.closest('.auto-btn') : null;
    if(b) autoAct(b);
  });
  autoLoad();
}
"""
AUTOMATIONS_BOOT = "autoInit();"

# Drill picker: reads `DATA` (filled from /api/settings/tickers on first focus) and fetches the
# per-ticker detail from the store-only API. The combobox behaviour itself is the
# filter kit's RCCombobox (#383 C1b) — this only wires it to the detail panel.
DRILL_JS = r"""
// The Database tab's Ticker lookup (avo, 11 Nov 2026). It draws only what
// /api/settings/lookup returns: one group a served DuckDB file, one row a table, with how many
// rows the name has in it and the first and last day they cover. No board scoring, no old store.
function drillRow(label, value){
  return '<div class="drow"><span class="dlbl">' + rcEsc(label) + '</span>' +
         '<span class="dval">' + rcEsc(value) + '</span></div>';
}
// "since when": both ends, or the row count alone for a table that keeps no date.
function lookupSince(t){
  if(t.error) return 'could not read — ' + t.error;
  var n = t.rows || 0;
  var text = n + (n === 1 ? ' row' : ' rows');
  if(t.first || t.last) text += ' · ' + (t.first || '?') + ' → ' + (t.last || '?');
  else text += ' · no date kept';
  if(t.note) text += ' · ' + t.note;   // the delisted file: whose rows these are (#3052)
  return text;
}
function lookupFile(f){
  var head = (f.title || f.name || '');
  var tables = f.tables || [], rows = '';
  for(var i = 0; i < tables.length; i++) rows += drillRow(tables[i].table, lookupSince(tables[i]));
  return '<div class="dgroup"><div class="dhead">' + rcEsc(head) + '</div>' + rows + '</div>';
}
// #715: the names and ids on one wrapped line, and only the ones that have a value, so the
// answer starts with the data and not with ten empty rows (avo, 11 Nov 2026: "daha compact").
function lookupIdentity(d){
  var fields = [['', d.ticker], ['', d.name], ['CIK', d.cik], ['id', d.security_id], ['FIGI', d.figi],
                ['CUSIP', d.cusip], ['ISIN', d.isin], ['', d.sector], ['', d.industry],
                ['SEC industry code', d.sic]];
  var out = '';
  for(var i = 0; i < fields.length; i++){
    if(!fields[i][1]) continue;
    out += '<span class="dchip">' + (fields[i][0] ? '<span class="dlbl">' + rcEsc(fields[i][0]) + '</span> ' : '')
        + rcEsc(fields[i][1]) + '</span>';
  }
  return '<div class="dident">' + out + '</div>';
}
// One line for every file that holds nothing, instead of a group each.
function lookupEmpty(list){
  if(!list.length) return '';
  var rows = '';
  for(var i = 0; i < list.length; i++){
    var f = list[i];
    rows += drillRow(f.title || f.name,
      f.error ? ('could not read — ' + f.error) : ('nothing stored · ' + (f.looked_at || 0) + ' tables asked'));
  }
  return '<div class="dgroup" id="drill-empty"><div class="dhead">Nothing for this name</div>' + rows + '</div>';
}
function lookupErrors(list){
  if(!list || !list.length) return '';
  var rows = '';
  for(var i = 0; i < list.length; i++) rows += '<div class="dnote">' + rcEsc(list[i]) + '</div>';
  return '<div class="dgroup" id="drill-errors"><div class="dhead">Could not read</div>' + rows + '</div>';
}
function drillFill(d){
  var files = d.files || [], held = '', empty = [];
  for(var i = 0; i < files.length; i++){
    if((files[i].tables || []).length && !files[i].error) held += lookupFile(files[i]);
    else empty.push(files[i]);
  }
  return lookupIdentity(d) + '<div class="dfiles">' + held + '</div>' + lookupEmpty(empty)
    + lookupErrors(d.errors)
    + '<div class="dnote">Read from the served DuckDB files, read-only: rows for this name, first and last day.'
    + ' A table with no date shows its count alone; one with no ticker, security id or CIK is not asked.</div>';
}
function onDrillPick(ticker){
  var panel = document.getElementById('drill');
  var body = document.getElementById('drill-body');
  if(!panel || !body) return;
  if(!ticker){ panel.hidden = true; return; }
  panel.hidden = false;
  body.innerHTML = drillRow('Ticker', ticker) + '<div class="dempty">Loading…</div>';
  fetch('/api/settings/lookup/' + encodeURIComponent(ticker)).then(function(r){
    if(r.status === 404 || r.status === 400) throw new Error('unknown ticker');
    if(!r.ok) throw new Error('read failed');
    return r.json();
  }).then(function(d){
    body.innerHTML = drillFill(d);
  }).catch(function(e){
    body.innerHTML = (e && e.message === 'unknown ticker')
      ? '<div class="dempty">No served file holds a row for ' + rcEsc(ticker) + '.</div>'
      : '<div class="dempty">Could not read the served files for ' + rcEsc(ticker) + '. See the Logs tab.</div>';
  });
}
// The picker's options (a test reads them back); onPick/onClear look up onDrillPick at call time.
// The names are not in the page (335 KB, 17 Nov 2026): the box's first focus reads /api/settings/tickers.
var DRILL_COMBO_OPTS = {input: '#ticker-combo', list: '#ticker-combo-list', rows: function(){ return DATA; },
  clear: true, onPick: function(r){ onDrillPick(r.ticker); }, onClear: function(){ onDrillPick(null); }};
(function(){
  var input = document.getElementById('ticker-combo');
  if(!input || typeof RCCombobox === 'undefined') return;
  var box = RCCombobox.mount(DRILL_COMBO_OPTS), asked = false;
  input.addEventListener('focus', function(){
    if(asked || DATA.length) return;
    asked = true;
    fetch('/api/settings/tickers').then(function(r){ return r.json(); }).then(function(d){
      DATA = (d && d.tickers) || [];
      if(document.activeElement === input) box.render();
    }, function(){ asked = false; });
  });
})();
"""


def _friendly(ts) -> str:
    """'Thursday, September 25, 2026 EOD' from an ISO timestamp."""
    if not ts:
        return "—"
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return d.strftime("%A, %B %d, %Y") + " EOD"
    except ValueError:
        return str(ts)


def _fmt_rows(value) -> str:
    if value is None:
        return "—"
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "—"


def _button(spec: dict, row_id: str) -> str:
    """A Fetch button wired to the shared ``settingsFetch`` poller (JS above)."""
    route = _html.escape(str(spec.get("route") or ""))
    label = _html.escape(str(spec.get("label") or "Fetch"))
    row_id = _html.escape(row_id)
    return (f'<button class="fetch-btn" data-fetch="{route}" data-row="{row_id}">'
            f'{label}</button><span class="fetchmsg" id="msg-{row_id}"></span>')


def _errors_list(errors: list[dict]) -> str:
    if not errors:
        return ""
    items = "".join(
        f'<li>{_html.escape(str(e.get("table") or "?"))} · '
        f'{_html.escape(str(e.get("where") or ""))}: {_html.escape(str(e.get("error") or ""))}</li>'
        for e in errors)
    return ('<div class="errlist" id="errors"><b>Some queries failed</b> — '
            f"a dash above may be an error, not missing data.<ul>{items}</ul></div>")


def _funnel_rows(card: dict) -> str:
    key = str(card.get("key") or "")
    out = []
    for st in card.get("funnel_steps") or []:
        label = _html.escape(str(st.get("label") or st.get("key") or ""))
        n = _fmt_rows(st.get("count"))
        kind = st.get("kind")
        if kind == "note":
            # Shown, never counted: a positive number and a pointer to the cause; no
            # button. A link into this board is an in-page anchor (the Identity card).
            link = st.get("link") or {}
            tab, anchor = str(link.get("tab") or ""), str(link.get("anchor") or "")
            text = _html.escape(str(link.get("label") or tab))
            if tab == "module_settings":
                a = (f' <a href="#{_html.escape(anchor, quote=True)}">{text}</a>'
                     if anchor else "")
            elif tab:
                a = f' <a href="/#{_html.escape(tab, quote=True)}" target="_top">{text}</a>'
            else:
                a = ""
            out.append(f'<div class="frow2 note"><span>⚠ {label}{a}</span>'
                       f'<span class="num">{n}</span></div>')
        elif kind == "drop":
            if st.get("by_design"):
                out.append(f'<div class="frow2 design"><span>{label}'
                           f'<span class="tag">(by design)</span></span>'
                           f'<span class="num">−{n}</span></div>')
            else:
                fix = st.get("fix")
                action = _button(fix, f"{key}-{st.get('key')}") if fix else ""
                out.append(f'<div class="frow2 drop"><span>{label}</span>'
                           f'<span><span class="num">−{n}</span> {action}</span></div>')
        else:
            cls = "total" if kind == "result" else "start"
            out.append(f'<div class="frow2 {cls}"><span>{label}</span>'
                       f'<span class="num">{n}</span></div>')
    return "".join(out)


def _num(v) -> str:
    """A number as a plain input value (5.0 -> 5, 126 -> 126)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ""
    return str(int(f)) if f == int(f) else repr(f)


def _setting_field(f: dict) -> str:
    key = str(f.get("key") or "")
    k = _html.escape(key, quote=True)
    label = _html.escape(str(f.get("label") or key))
    text = f.get("kind") == "text"           # a text setting (#360): the value is the string itself
    val = (lambda v: "" if v is None else str(v)) if text else _num
    orig = val(f.get("value"))
    if f.get("choices"):
        # A choice is ``[value, label]`` or ``[value, label, why it is unavailable]`` (greyed, #360).
        opts = "".join(
            f'<option value="{_html.escape(val(c[0]), quote=True)}"'
            f'{" selected" if val(c[0]) == orig else ""}{" disabled" if len(c) > 2 and c[2] else ""}>'
            f'{_html.escape(str(c[1]) + (f" ({c[2]})" if len(c) > 2 and c[2] else ""))}</option>'
            for c in f["choices"])
        kind = ' data-kind="text"' if text else ""
        control = (f'<select id="in-{k}" data-setting="{k}"{kind} data-orig="{_html.escape(orig, quote=True)}">'
                   f"{opts}</select>")
    else:
        attrs = ""
        if f.get("lo") is not None:
            attrs += f' min="{_html.escape(_num(f["lo"]), quote=True)}"'
        if f.get("hi") is not None:
            attrs += f' max="{_html.escape(_num(f["hi"]), quote=True)}"'
        step = "any" if f.get("kind") == "float" else "1"
        control = (f'<input id="in-{k}" type="number" data-setting="{k}" step="{step}"{attrs} '
                   f'value="{_html.escape(orig, quote=True)}" '
                   f'data-orig="{_html.escape(orig, quote=True)}">')
    mark = ""
    if f.get("overridden"):
        mark = (f'<span class="ovr">custom (default {_html.escape(val(f.get("default")))})</span>')
    rng = f'<span class="rng">{_html.escape(str(f.get("range") or ""))}</span>'
    return (f'<div class="sfield"><label for="in-{k}">{label}{mark}</label>{control}{rng}'
            '</div>')


def _settings_form(card: dict) -> str:
    """A board's inputs at their config defaults, read-only: the store that held the overrides, and the Save and
    Reset that wrote them, went with the old store (#860). Every data-derived string is escaped."""
    s = card.get("settings")
    if not s:
        return ""
    board = _html.escape(str(s.get("board") or card.get("key") or ""), quote=True)
    inputs = "".join(_setting_field(f) for f in s.get("inputs") or [])
    fine = "".join(_setting_field(f) for f in s.get("fine") or [])
    d = s.get("derived") or {}
    derived = (f'<div class="sderived">{_html.escape(str(d.get("label") or ""))}: '
               f'<b>{_html.escape(_num(d.get("value")))}</b> (read-only)</div>' if d else "")
    # One disabled fieldset turns off every input inside it. A saved override (Fundamentals, #2133) is named as such.
    saved = any(f.get("overridden") for f in (s.get("inputs") or []) + (s.get("fine") or []))
    caption = ("Fields marked custom hold a saved override; the rest are the board's config defaults. None can be "
               "changed here." if saved else
               "These are the board's config defaults. They cannot be changed here: the saved overrides went with "
               "the old store (#860).")
    return (
        f'<div class="bset" id="settings-{board}"><h4>Inputs</h4>'
        f'<fieldset disabled class="sfields">{inputs}{derived}'
        f'<details class="fine"><summary>Fine tuning</summary>{fine}</details></fieldset>'
        f'<p class="muted">{_html.escape(caption)}</p></div>')


# The LLM writers card (#404; mock approved by avo, 20 Nov 2026). One row per LLM job: its provider and model as
# selects, the fee marked, a writer whose credential is absent greyed by the variable's NAME. A box is a grid of
# cells (DESIGN.md §4): one grid on the parent, subgrid rows, so every cell of a column has one width. At phone
# width the rows stack into cards and nothing scrolls sideways.
LLM_CSS = """
#llm-writers .llmtbl{display:grid;grid-template-columns:minmax(200px,1.1fr) minmax(210px,1fr) minmax(235px,1fr)
  minmax(115px,.55fr);border:1px solid var(--border);border-radius:var(--r-md);overflow:hidden}
#llm-writers .llmhead,#llm-writers .llmrow{display:grid;grid-column:1/-1;grid-template-columns:subgrid}
#llm-writers .llmhead>span{font-size:var(--fs-xs);text-transform:uppercase;letter-spacing:.06em;
  color:var(--muted);background:var(--card-2);padding:var(--sp-2) var(--sp-3);font-weight:600}
#llm-writers .llmhead>span:last-child{text-align:right}
#llm-writers .llmrow{border-top:1px solid var(--border);align-items:center}
#llm-writers .llmrow>div{padding:var(--sp-3);min-height:var(--touch);display:flex;flex-direction:column;
  justify-content:center;gap:2px}
#llm-writers .llmrow>div:last-child{align-items:flex-end;text-align:right}
#llm-writers .llmjob{color:var(--bright);font-weight:550}
#llm-writers .llmwhere{color:var(--muted);font-size:var(--fs-xs);font-family:ui-monospace,SFMono-Regular,Menlo,
  monospace}
#llm-writers select{width:100%;min-height:var(--touch);background:var(--input-bg);color:var(--fg);
  border:1px solid var(--input-border);border-radius:var(--r-sm);padding:0 var(--sp-2);font:inherit}
#llm-writers select option:disabled{color:var(--muted)}
#llm-writers .llmpill{display:inline-block;border-radius:var(--r-pill);padding:2px var(--sp-2);
  font-size:var(--fs-xs);font-weight:600;border:1px solid var(--border);white-space:nowrap}
#llm-writers .llmpill.free{background:var(--pos-soft);color:var(--pos)}
#llm-writers .llmpill.paid{background:var(--amber-soft);color:var(--amber)}
#llm-writers .llmwhy{color:var(--muted);font-size:var(--fs-xs);line-height:1.4}
#llm-writers .llmstrip{border:1px solid var(--border);border-radius:var(--r-md);padding:var(--sp-3) var(--sp-4);
  margin:0 0 var(--sp-3);font-size:var(--fs-sm);background:var(--pos-soft)}
#llm-writers .llmstrip.warn{background:var(--amber-soft)}
#llm-writers .llmstrip b{color:var(--bright)}
#llm-writers .llmlegend{display:flex;gap:var(--sp-3);flex-wrap:wrap;margin:0 0 var(--sp-3);font-size:var(--fs-xs);
  color:var(--muted)}
@media (max-width:640px){
  #llm-writers .llmtbl{display:block;border:0}
  #llm-writers .llmhead{display:none}
  #llm-writers .llmlegend{display:none}
  #llm-writers .llmrow{display:block;border:1px solid var(--border);border-radius:var(--r-md);
    background:var(--card);margin-bottom:var(--sp-3);padding:var(--sp-3)}
  #llm-writers .llmrow>div{padding:var(--sp-1) 0;min-height:0;align-items:stretch;text-align:left}
  #llm-writers .llmrow>div:last-child{flex-direction:row;align-items:baseline;justify-content:flex-start;
    gap:var(--sp-2);flex-wrap:wrap;padding-top:var(--sp-2)}
  #llm-writers .llmrow label{display:block;font-size:var(--fs-xs);text-transform:uppercase;letter-spacing:.06em;
    color:var(--muted);margin-bottom:var(--sp-1);font-weight:600}
  #llm-writers .llmrow>div:last-child label{display:none}
}
@media (min-width:641px){#llm-writers .llmrow label{display:none}}
"""


def _llm_select(key: str, chosen: str, choices: list[tuple[str, str, str]]) -> str:
    """One select. ``choices`` is ``(value, label, why it cannot be chosen)``; a why greys the option and is a
    variable NAME, never a value."""
    opts = "".join(
        f'<option value="{_html.escape(v, quote=True)}"{" selected" if v == chosen else ""}'
        f'{" disabled" if why else ""}>{_html.escape(label + (f" ({why})" if why else ""))}</option>'
        for v, label, why in choices)
    k = _html.escape(key, quote=True)
    return f'<select id="in-{k}" data-setting="{k}" data-kind="text">{opts}</select>'


def _llm_row(job: dict) -> str:
    writers = job.get("writers") or []
    provider = str(job.get("provider") or "")
    model = str(job.get("model") or "")
    pchoices = [(str(w["provider"]), str(w["label"]),
                 f'{w["missing"]} is not set on this box' if w.get("missing") else "") for w in writers]
    mchoices = [(m, f"{w['provider']} · {m}", "") for w in writers for m in (w.get("models") or [])]
    fee = ('<span class="llmpill paid">paid · off-peak</span>' if job.get("paid")
           else '<span class="llmpill free">no fee</span>')
    return (
        '<div class="llmrow">'
        f'<div><span class="llmjob">{_html.escape(str(job.get("label") or ""))}</span>'
        f'<span class="llmwhere">{_html.escape(str(job.get("where") or ""))}</span></div>'
        f'<div><label for="in-{_html.escape(str(job.get("writer_key") or ""), quote=True)}">Provider</label>'
        f'{_llm_select(str(job.get("writer_key") or ""), provider, pchoices)}</div>'
        f'<div><label for="in-{_html.escape(str(job.get("model_key") or ""), quote=True)}">Model</label>'
        f'{_llm_select(str(job.get("model_key") or ""), model, mchoices)}</div>'
        f'<div><label>Fee</label>{fee}</div>'
        '</div>')


def _llm_writers_card(card: dict | None) -> str:
    """The card itself, read-only here: the pairs are chosen and saved on v2 Settings (#1318, 12 Dec 2026), which
    asks avo to confirm a paid writer; one fieldset stays disabled over the lot so this page cannot post one."""
    jobs = (card or {}).get("jobs") or []
    if not jobs:
        return ""
    paid = [str(x) for x in ((card or {}).get("paid") or [])]
    if paid:
        strip = ('<div class="llmstrip warn"><b>'
                 f'{len(paid)} job{"s" if len(paid) > 1 else ""} on a paid writer.</b> '
                 f'{_html.escape(", ".join(paid))} — off-peak and capped. The rest are on EVREN, free.</div>')
    else:
        strip = ('<div class="llmstrip"><b>Every LLM job is on EVREN.</b> No fee, no paid call this way.</div>')
    backups = [str(x) for x in ((card or {}).get("paid_backups") or [])]
    if backups:                                # the choice itself is on the v2 page; here only that a paid call can happen
        strip = strip.replace(" No fee, no paid call this way.", " No fee.").replace(
            "</div>", f' A paid backup is set for {_html.escape(", ".join(backups))}: asked while EVREN is busy or fails.</div>')
    rows = "".join(_llm_row(j) for j in jobs)
    return (
        '<div class="bset" id="llm-writers"><h4>LLM writers</h4>'
        '<p class="muted">One writer per job (avo, 4 Nov 2026). The next run of a job uses its pair; a running '
        'job is not affected. EVREN is free; DeepSeek API is paid, off-peak and capped. A provider with no '
        'credential on this box is greyed, by variable name only.</p>'
        f'{strip}'
        '<div class="llmlegend"><span><span class="llmpill free">no fee</span> EVREN</span>'
        '<span><span class="llmpill paid">paid · off-peak</span> DeepSeek API</span></div>'
        '<fieldset disabled class="llmtbl">'
        '<div class="llmhead"><span>Job</span><span>Provider</span><span>Model</span><span>Fee</span></div>'
        f'{rows}</fieldset>'
        '<p class="muted">The pair each job runs on. It is chosen and saved on the v2 Settings page (Database '
        'tab, LLM writers); this page only shows it.</p></div>')


def _provider_name(source) -> str:
    """The provider in words, from the page's one list of provider names (``SOURCE_WORDS``).

    The dataset table, these board rows and the flow diagram all read that list, so one provider
    cannot be called three things on one page. A source the list does not know is named as unnamed,
    never as a wrong name.
    """
    key = str(getattr(source, "value", source) or "").strip()
    if not key:
        return "Provider not recorded"
    words = source_words(key.lower())
    if words == key.lower():
        return f"Provider not named in the dataset registry ({key})"
    return words


def _board_flows(card: dict, rows_by_key: dict) -> list[dict]:
    """One line per store table the board reads: its dataset, provider, store file, coverage row.

    The provider, the dataset label and the store file come from the registry index the dataset
    table already read; the coverage record is the one ``collect()`` attached to that dataset's
    own row. A render therefore reads the payload it was given and asks the store nothing (the
    Refresh budget, #124). A table no dataset claims is kept, to be said in words.
    """
    flows = []
    claimed_tables = datasets.tables_claimed()  # the index, read once, never the store
    for table in card.get("tables") or []:
        name = str(table)
        try:
            spec = datasets.dataset_of_table(name)
        except KeyError:
            # ``dataset_of_table`` refuses a table two datasets claim as well as an unknown one, and
            # those are different facts: say which, so a line never makes a claim that is not true.
            flows.append({"table": name, "claimed": False,
                          "shared": name in claimed_tables})
            continue
        flows.append({"table": name, "claimed": True, "provider": _provider_name(spec.source),
                      "dataset": spec.label, "db": spec.db, "row": rows_by_key.get(spec.key)})
    return flows


def _flow_row(flow: dict) -> str:
    """One source → dataset → store line. Every string here is data, so every string is escaped."""
    table = _html.escape(flow["table"])
    if not flow.get("claimed"):
        words = ("claimed by more than one dataset" if flow.get("shared")
                 else "not claimed by any dataset")
        return (f'<li class="bflow-row"><span class="muted">store table</span>'
                f'<span class="tbl">{table}</span>'
                f'<span class="arrow" aria-hidden="true">→</span>'
                f'<span class="notclaimed">{words}</span></li>')
    pill = _db_pill(flow.get("db"))
    store = (f'<span class="muted">store file</span> {pill}' if pill
             else '<span class="muted">no store file named</span>')
    # The bar and its percentage are the coverage cell of the dataset's own table row, so the two
    # pages cannot disagree; a dataset with no collected row claims no coverage here.
    cell = _coverage_cell(flow["row"]) if flow.get("row") else ""
    cov = (f'<span class="nowrap"><span class="muted">coverage</span> {cell}</span>'
           if cell else "")
    return (f'<li class="bflow-row"><span class="prov">{_html.escape(flow["provider"])}</span>'
            f'<span class="arrow" aria-hidden="true">→</span>'
            f'<span class="ds">{_html.escape(flow["dataset"])}</span>'
            f'<span class="tbl">({table})</span>'
            f'<span class="tail"><span class="nowrap">{store}</span>{cov}</span></li>')


@_lru_cache(maxsize=1)
def _served_file_of_table() -> dict[str, str]:
    """``{served table: its builder file}``, read once per process from the build scaffold (as the flow diagram's
    ``control._table_kind`` does), so a need line never names a file by hand."""
    from revenuechaser.rcdata import scaffold
    return {t: kind for kind, tables in scaffold.SCHEMA_OF_KIND.items() for t in tables}


# A need a board reads, in words: the serving file it is answered from, and the providers behind it. Built from the
# catalog, never typed here, so a renamed table or a moved file cannot leave a wrong line (#642 N1).
def _need_flow_row(need: str, declared: bool) -> str:
    """One ``provider → need (table) · served file`` line for a need the board reads.

    A need the catalog does not know is said in words rather than drawn with a table it cannot have. ``declared``
    False marks the line as planned, the same claim the flow diagram makes for a board that has not migrated yet.
    """
    from revenuechaser.rcdata.needs import catalog as needs_catalog
    name = _html.escape(str(need))
    plan = '' if declared else '<span class="muted">(planned)</span>'
    spec = needs_catalog.NEEDS.get(str(need))
    if spec is None:
        return (f'<li class="bflow-row"><span class="muted">need</span><span class="ds">{name}</span>'
                f'<span class="arrow" aria-hidden="true">→</span>'
                f'<span class="notclaimed">not in the need catalog</span>{plan}</li>')
    kind = _served_file_of_table().get(spec.table)
    file_txt = (f'<span class="muted">served file</span> <span class="pill">{_html.escape(kind)}.duckdb</span>'
                if kind else '<span class="muted">no served file named</span>')
    prov = ", ".join(_provider_name(p) for p in (spec.providers or ())) or "Provider not recorded"
    return (f'<li class="bflow-row"><span class="prov">{_html.escape(prov)}</span>'
            f'<span class="arrow" aria-hidden="true">→</span>'
            f'<span class="ds">{name}</span><span class="tbl">({_html.escape(spec.table)})</span>'
            f'<span class="tail"><span class="nowrap">{file_txt}</span>{plan}</span></li>')


# The ops.sqlite tables a board reads (PR 4): not store tables, so no dataset claims them.
OPS_TABLE_LABELS = {"watchlist_stock": "Stock watch list", "watchlist_option": "Option watch list"}


def _ops_flow_row(table: str) -> str:
    t = _html.escape(str(table))
    return (f'<li class="bflow-row"><span class="prov">You (Opt / Stk)</span>'
            f'<span class="arrow" aria-hidden="true">→</span>'
            f'<span class="ds">{_html.escape(OPS_TABLE_LABELS.get(str(table), str(table)))}</span>'
            f'<span class="tbl">({t})</span>'
            f'<span class="tail"><span class="muted">ops.sqlite</span></span></li>')


def _board_card(card: dict, rows_by_key: dict | None = None) -> str:
    label = _html.escape(str(card.get("label") or card.get("key") or ""))
    state = card.get("state")
    flows = _board_flows(card, rows_by_key or {})
    ops_rows = "".join(_ops_flow_row(t) for t in card.get("ops_tables") or [])
    # #642 N1: the served needs first (what the builder answers), then the board's own file tables, then ops.
    need_rows = "".join(_need_flow_row(n, bool(card.get("needs_declared")))
                        for n in card.get("needs") or [])
    reads = ('<h4 class="bflow-cap">What this board reads</h4><ul class="bflow">'
             + need_rows + "".join(_flow_row(f) for f in flows) + ops_rows + "</ul>") \
        if need_rows or flows or ops_rows else ""
    params = "".join(f"<li>{_html.escape(str(p))}</li>" for p in (card.get("params") or []))
    win = card.get("window") or {}
    win_txt = " · ".join(f"{_html.escape(k.replace('_', ' '))} {_html.escape(str(v))}"
                         for k, v in win.items() if v)
    asof = (f'<div class="asof">as of {_html.escape(_friendly(card.get("as_of")))}</div>'
            if card.get("as_of") else "")
    if state == "not_rendered":
        note = (f'<div class="bnote">{label} has not been rendered yet. '
                "Open or Refresh that tab first.</div>")
    elif state == "no_funnel":
        note = (f'<div class="bnote">Rendered before funnel reporting; '
                f"Refresh the {label} tab.</div>")
    elif state in ("invalid", "error"):
        err = _html.escape(str(card.get("error") or state))
        note = f'<div class="board-err">{label}: {err}</div>'
    else:
        note = ""
    funnel = ""
    if card.get("funnel_steps") and state in ("ok", "invalid"):
        funnel = f'<div class="funnel2">{_funnel_rows(card)}</div>'
    basis = _html.escape(str(card.get("price_basis") or "—"))
    # Closed <details>: the card stays collapsed until the reader opens it (S9).
    # The outer div keeps the id the Co-movement e2e parser keys on.
    body = (
        f"{asof}"
        f"{reads}"
        f'<div class="kv"><b>Price basis</b> {basis}</div>'
        + (f'<div class="kv"><b>Window</b> {win_txt}</div>' if win_txt else "")
        + (f'<ul class="params">{params}</ul>' if params else "")
        + note + funnel + _settings_form(card))
    return (
        f'<div class="bcard" id="board-{_html.escape(str(card.get("key") or ""))}">'
        f'<details><summary><h3>{label}</h3></summary>'
        f'<div class="bbody">{body}</div></details></div>')


def _boards_section(cards: list[dict], rows: list[dict] | None = None) -> str:
    """The Board inputs cards. ``rows`` is the inventory's own list, keyed here once so each card
    can show its datasets' coverage without a second read (G6a, #124)."""
    if not cards:
        return ""
    by_key = {str(r.get("key") or ""): r for r in (rows or []) if isinstance(r, dict)}
    return ('<h2 class="sec">Board inputs</h2>'
            + "".join(_board_card(c, by_key) for c in cards))


def _automations_section(rows: list[dict]) -> str:
    """The Automations panel shell; ``AUTOMATIONS_JS`` fills it from the embedded rows."""
    if not rows:
        return ""
    return (
        '<h2 class="sec">Automations</h2>'
        '<div class="sub">Scheduled tasks RevenueChaser owns. Nothing is installed '
        "until you press <b>Install</b>; the state below is read live from the scheduler "
        "(this page itself stays store-only). Each task is one line; press a line to see "
        "what it does, its command, its run conditions, its log and its buttons.</div>"
        '<div id="auto-msg"></div><div id="auto-body"></div>')


def _cov_bar(fraction) -> tuple[str, str]:
    """The bar's band class and drawn percentage, or ``("", "")`` when the record has no fraction.

    The drawn width is clamped to 100%, but the label beside it keeps the real counts: a coverage
    above 100% draws a full bar and still says so. Bands are the page's own state classes.
    """
    if fraction is None:
        return "", ""
    try:
        pct = max(0, min(100, int(round(float(fraction) * 100))))
    except (TypeError, ValueError):
        return "", ""
    band = "st-ok" if pct >= 95 else "st-warn" if pct >= 70 else "st-bad"
    return band, str(pct)


def _coverage_cell(row: dict) -> str:
    """The Coverage cell: the fill bar and its percentage, then the counts (S5, G2).

    A record with no fraction (``n/a``, ``unknown``) draws no bar and reads muted, never 0%, so an
    unmeasurable dataset cannot look empty. ``error`` keeps its red label: a failed query is not a
    quiet hole.
    """
    coverage = row.get("coverage") or {}
    label = str(coverage.get("label") or DASH)
    band, pct = _cov_bar(coverage.get("fraction"))
    bar = (f'<span class="covbar {band}" role="img" aria-label="coverage {pct} percent">'
           f'<span style="width:{pct}%"></span></span>') if band else ""
    text = _html.escape(label)
    if label == "error":
        out = f'<span class="warnv">{text}</span>'
    elif band:
        out = text
    else:
        out = f'<span class="muted">{text}</span>'
    problems = [str(p) for p in coverage.get("problems") or [] if str(p).strip()]
    if problems:
        out += f'<span class="hlabel">{_html.escape("; ".join(problems))}</span>'
    return bar + out


def _db_pill(db) -> str:
    """The store-file pill for ``db`` (a board's own file, boards/<board>.duckdb, DECISIONS S9), or ``""`` for no
    file and for any other name. The name is matched against the list, never interpolated into the class."""
    name = str(db or "").strip().lower()
    if name not in rawstore.BOARD_DBS:
        return ""
    title = _html.escape(f"stored in boards/{name}.duckdb under .store/", quote=True)
    return f'<span class="db db-board" title="{title}">{_html.escape(name)}</span>'


# Provider names spelled out for the reader (avo's copy rule, 23 Oct 2026). The registry value stays the
# machine key (``data-source``, the filter chips' ``data-value``); only the visible text is words.
SOURCE_WORDS = {
    "uw": "Unusual Whales",
    "yfinance": "Yahoo Finance",
    "sec": "SEC EDGAR filings",
    "finra/cftc": "FINRA and the Commodity Futures Trading Commission",
    "cboe": "Cboe (Chicago Board Options Exchange)",
    "fred": "FRED (Federal Reserve Economic Data)",
    "openfigi": "OpenFIGI",
    "ibkr": "Interactive Brokers (IB Gateway)",
    "derived": "worked out by us from other datasets",
    "manual": "entered by hand",
    "store": "the store's own bookkeeping",
    "unknown": "more than one provider, or not known",
    # The need catalog's own provider keys (#642 N1): a need line is drawn with the same list, so a provider
    # cannot be called one thing on the dataset table and another on a board card.
    "alpaca": "Alpaca (market data)",
    "cftc": "Commodity Futures Trading Commission",
    "deepseek": "DeepSeek (paid writer)",
    "dol": "US Department of Labor (H-1B applications)",
    "evren": "EVREN (paid writer)",
    "finra": "FINRA",
    "invesco": "Invesco (fund files)",
    "proshares": "ProShares (fund files)",
    "ishares": "iShares (fund files)",
    "nasdaq": "Nasdaq",
    "nasdaqtrader": "Nasdaq Trader (symbol files)",
    "nyse": "NYSE",
    "ssga": "State Street (SPDR fund files)",
    "vanguard": "Vanguard (fund files)",
    "wrds": "WRDS / Compustat",
}


def source_words(value) -> str:
    """The plain-words name of a registry source value; an unlisted value is shown as it is."""
    return SOURCE_WORDS.get(str(value), str(value))


# G4 of the GUI brief (#124): the filters above the table. Every axis is a fact the row already
# carries — its store file, its source, its state — so no filter changes what a number means.


# The S7 "Identity coverage" card (#124) left the page in PR 5 (D9): the identity funnel of the spine, on the
# "New data system" section (``_nd_identity``), replaces it.


def _day(ts) -> str:
    """``2026-09-30`` from an ISO timestamp; ``—`` when empty. Plain text: the caller escapes it."""
    text = str(ts or "").strip()
    return text[:10] if text else "—"


def _when(ts) -> str:
    """``2026-09-30 00:06 UTC`` from an ISO timestamp (unparseable text is shown as is). Plain text."""
    if not ts:
        return "—"
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return str(ts)


# The S7 identity card's own renderers left with it (#642 N1): the card had no caller since PR 5 replaced
# it with ``_nd_identity``, and its help text still told the reader that a Fetch writes into
# the universe table #860 removed. ``_mini_table`` stays: four other cards draw with it.


def _mini_table(heads: list[str], body: list[str]) -> str:
    ths = "".join(f"<th>{_html.escape(h)}</th>" for h in heads)
    return f'<table class="inv mini"><thead><tr>{ths}</tr></thead><tbody>{"".join(body)}</tbody></table>'


# ── #162: the IBKR Gateway login STATE card ─────────────────────────────────────────────────────
# The pair of the "IBKR gateway" shortcut: that one is a one-line link near the top that logs you in,
# this one sits with the other availability cards and says whether that login is still good. The
# shortcut keeps its documented place above the help block; this card is several lines, so it belongs
# down here beside Backups. The one availability fact whose history matters, because the
# gateway's session expires and is logged in again by hand, so the card answers "still logged in?"
# and "if not, since when?". Every value comes from ``core.ibkr_login.collect``, which reads the
# login check's record and opens no socket, so this card costs the Refresh nothing. Every field goes
# through ``esc``: ``checked_detail`` carries the probe's own words, and those carry the host out of
# the environment.
# Its ids are the ``ibkr-state-*`` namespace, deliberately clear of the shortcut's ``ibkr-login-*``:
# the two cards share a page, and one id in two places is invalid HTML and an assertion that passes
# on the wrong card.
_IBKR_STATES = {"up": "st-ok", "down": "st-bad", "silent": "st-warn",
                "unknown": "st-warn", "not set": "st-warn"}
_IBKR_CHANGE_WORDS = {"up": "Logged in", "down": "Login needed",
                      "silent": "Port open, the API is not answering"}


def _ibkr_kv(key: str, label: str, value: str) -> str:
    return f'<div class="kv" id="ibkr-state-{key}">{label}: {_html.escape(value)}</div>'


def _ibkr_changes(changes: list[dict]) -> str:
    """The recorded state changes, oldest first, so a weekly login cycle reads as a cycle."""
    body = []
    for c in changes:
        word = _IBKR_CHANGE_WORDS.get(str(c.get("to")), str(c.get("to") or ""))
        cls = _IBKR_STATES.get(str(c.get("to")), "st-warn")
        body.append(f"<tr><td>{_html.escape(_friendly(c.get('at')))}</td>"
                    f'<td class="{cls}">{_html.escape(word)}</td></tr>')
    if not body:
        return '<div class="kv" id="ibkr-state-changes">No change has been recorded yet.</div>'
    return _mini_table(["When", "Changed to"], body)


def _ibkr_state_card(ibkr: dict | None) -> str:
    """The IBKR Gateway login state: the state, since when, the last login, and the recent changes.

    Without the key (an older payload, or a read that failed and was recorded in the errors) there is
    no card. The card is drawn even when the check is switched off, so the switch stays discoverable.
    """
    if not ibkr:
        return ""
    esc = _html.escape
    state = str(ibkr.get("state") or "unknown")
    cls = _IBKR_STATES.get(state, "st-warn")
    lines = [f'<div class="kv" id="ibkr-state-text"><span class="{cls}">{esc(str(ibkr.get("text") or ""))}</span></div>']
    if ibkr.get("for_text"):
        lines.append(_ibkr_kv("for", "This state has held for", str(ibkr["for_text"])))
    if ibkr.get("since"):
        lines.append(_ibkr_kv("since", "Since", _friendly(ibkr.get("since"))))
    if state != "up" and ibkr.get("last_up"):
        lines.append(_ibkr_kv("last-up", "Last logged in", _friendly(ibkr.get("last_up"))))
    if state == "up" and ibkr.get("server_version") is not None:
        lines.append(_ibkr_kv("version", "API server version", str(ibkr["server_version"])))
    if ibkr.get("checked_text"):
        cls_checked = "st-warn" if ibkr.get("stale") else ""
        lines.append(f'<div class="kv" id="ibkr-state-checked"><span class="{cls_checked}">'
                     f'{esc(str(ibkr["checked_text"]))}</span></div>')
    if ibkr.get("checked_detail"):
        lines.append(f'<div class="kv note" id="ibkr-state-detail">{esc(str(ibkr["checked_detail"]))}</div>')
    changes = _ibkr_changes(ibkr.get("changes") or []) if state not in ("not set",) else ""
    return ('<section id="ibkr-state"><div class="bcard" id="ibkr-state-card">'
            "<h3>IBKR Gateway login state</h3>"
            '<div class="asof" id="ibkr-state-note">Read from the login check\'s own record, not from the gateway: '
            "this page opens no connection. The check itself opens the port, sends the API version "
            "handshake and startApi, and waits for nextValidId - no account, position, order or execution is ever asked for. "
            f'The gateway it watches is {esc(str(ibkr.get("target") or "")) or "not configured"}.</div>'
            + "".join(lines) + changes + "</div></section>")


_BACKUP_STATES = {"ok": "st-ok", "warn": "st-warn", "bad": "st-bad", "unknown": "st-warn", "not set": "st-bad"}


def _gb(nbytes) -> str:
    return f"{nbytes / 1e9:.2f} GB" if isinstance(nbytes, (int, float)) else "—"


def _size_text(nbytes) -> str:
    """A size for a sentence: bytes below a megabyte, else GB with two decimals (the unit the card already uses)."""
    if not isinstance(nbytes, (int, float)):
        return "unknown"
    if nbytes < 1_000_000:
        return f"{int(nbytes):,} bytes"
    return f"{nbytes / 1e9:.2f} GB"


def _ibkr_login_href(value) -> str | None:
    """The gateway login address to link to, or ``None`` when there is nothing to show.

    Only an absolute ``http``/``https`` address with a host counts. Anything else — a
    ``javascript:`` or ``data:`` value, a bare path, a scheme with no host — is treated as not
    configured, so a mistyped or hostile variable cannot become a live link on the page.
    """
    raw = str(value or "").strip()
    if not raw:
        return None
    parts = urlsplit(raw)
    return raw if parts.scheme in ("http", "https") and parts.netloc else None


def _ibkr_login_card(value) -> str:
    """The "IBKR gateway" shortcut (avo, 23 Oct 2026): one link to the gateway's own login screen.

    The address is never in the code: it is ``RC_IBKR_LOGIN_URL``, so an unset variable shows no
    card at all and this repository pins no host. The page only writes the link; it makes no
    request to it.
    """
    href = _ibkr_login_href(value)
    if href is None:
        return ""
    esc = _html.escape
    return ('<section id="ibkr-login"><div class="bcard" id="ibkr-login-card"><h3>IBKR gateway</h3>'
            f'<div class="kv"><a class="set-btn" id="ibkr-login-link" href="{esc(href, quote=True)}" '
            'target="_blank" rel="noopener noreferrer">Open the IBKR gateway login screen</a></div>'
            '<div class="asof" id="ibkr-login-note">The address comes from <code>RC_IBKR_LOGIN_URL</code>. '
            'This page makes no call to it and shows nothing when the variable is unset; only an absolute '
            'http or https address is accepted.</div></div></section>')


# ── The "New data system" section (PR 2; D9, F6, F7 A) ─────────────────────────────────────────────────────────
#
# Rendered above the old inventory, from ``newdata.collect`` (read when this page is rendered). It uses the shell's
# theme tokens (``THEME_CSS``), scoped to ``#newdata`` so the old page's own palette is left as it is until that page
# goes (PR 21): the token values are the shell's, only the selector differs. One column, full-width stacked cards,
# label-value rows instead of tables, 44 px targets. The controls are requests: Fetch, Backfill and Pause /
# Resume post to ``/api/build/*``, and a watch-list card's Remove posts ``/api/watchlist/<list>/remove/<ticker>``
# (PR 4); nothing on the page writes market data. Every handler reads ``data-*``; every string the
# JS puts into the page goes through ``rcEsc``.

ND_STATUS_WORDS = {"fresh": "fresh", "unchanged": "unchanged", "late": "late", "stale": "stale",
                   "never": "never built"}
#: A status is a word and a shape, never a colour alone (M6, A23): the palette stays as it was and each status
#: gains an icon, marked decorative so a screen reader hears the word and not the shape.
ND_STATUS_ICONS = {"fresh": "●", "unchanged": "○", "late": "▲", "stale": "■", "never": "–"}
#: The page never refreshes itself (A26). Past this many minutes since it was read, a ribbon says to refresh (M8).
ND_PAGE_STALE_MINUTES = 15
ND_PAUSE_STOPS = "A Pause cancels a queued request and stops a running one before its next provider call."
ND_BACKFILL_CONFIRM_OVER = 1000
ND_NEXT_PASS = "the storage build takes it at its next pass (hourly at :05, when its timer is on)"

ND_THEME_CSS = (THEME_CSS.replace(':root[data-theme="auto"]{', ':root[data-theme="auto"] #newdata{')
                .replace(':root[data-theme="light"]{', ':root[data-theme="light"] #newdata{')
                .replace(":root{", "#newdata{"))

ND_CSS = ND_THEME_CSS + """
#newdata{background:var(--bg);color:var(--fg);border:1px solid var(--border);border-radius:12px;
  padding:12px;margin:0 0 18px;display:flex;flex-direction:column;gap:12px;max-width:100%;overflow-wrap:anywhere}
#newdata h2{margin:0;font-size:17px;color:var(--bright)}
#newdata .nd-sub{color:var(--muted);font-size:12.5px}
#newdata .nd-card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:12px;
  width:100%;min-width:0;display:flex;flex-direction:column;gap:8px}
#newdata .nd-field{border-top:1px solid var(--border);padding:10px 0 0;display:flex;flex-direction:column;gap:8px;min-width:0}
#newdata .nd-field h3{margin:0;font-size:14px;color:var(--bright)}
#newdata .nd-card h3{margin:0;font-size:15px;color:var(--bright);display:flex;flex-wrap:wrap;gap:8px;align-items:center}
#newdata .nd-chip{display:inline-block;border:1px solid currentColor;border-radius:99px;padding:0 8px;
  font-size:11.5px;font-weight:600}
#newdata .nd-st-fresh{color:var(--pos)}
#newdata .nd-st-unchanged{color:var(--sky)}
#newdata .nd-st-late{color:var(--amber)}
#newdata .nd-st-stale{color:var(--neg)}
#newdata .nd-st-never{color:var(--muted)}
#newdata .nd-warn{color:var(--amber)}
#newdata .nd-ok{color:var(--pos)}
#newdata .nd-bad{color:var(--neg)}
#newdata .nd-rows{display:flex;flex-direction:column}
#newdata .nd-row{display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 12px;padding:5px 0;
  border-bottom:1px solid var(--border)}
#newdata .nd-row:last-child{border-bottom:none}
#newdata .nd-k{color:var(--muted)}
#newdata .nd-v{min-width:0;text-align:right;margin-left:auto}
/* S9: the empty part of the bar is visible (it has an edge) and the cap is a line at the right end, so a bar
   that is nearly full and one that is full do not look the same. */
#newdata .nd-bar{width:100%;height:8px;border-radius:4px;background:var(--hover);overflow:hidden;
  border:1px solid var(--border);position:relative}
#newdata .nd-bar::after{content:"";position:absolute;top:0;right:0;width:2px;height:100%;background:var(--fg)}
#newdata .nd-bar>span{display:block;height:100%;background:var(--sky);max-width:100%}
#newdata details>summary{min-height:44px;display:flex;align-items:center;cursor:pointer;color:var(--bright)}
#newdata .nd-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
#newdata .nd-btn,#newdata .nd-date,#newdata .nd-sel{min-height:44px;min-width:44px;border-radius:8px;font:inherit;padding:0 14px;
  border:1px solid var(--input-border);background:var(--input-bg);color:var(--bright);max-width:100%}
#newdata .nd-btn{cursor:pointer;font-weight:600}
#newdata .nd-btn.nd-primary{background:var(--primary-bg);color:var(--primary-fg);border-color:var(--primary-bg)}
/* M5: a faded control is a colour token, never opacity — opacity cannot be checked for contrast, and the
   3:1 the review asks for is a property of two colours. */
#newdata .nd-btn:disabled{cursor:default;background:var(--hover);color:var(--muted);border-color:var(--border)}
/* M4 (A24-B): every target is 44 px, with one exemption written down — inside a dense table, where 44 px a row
   would push the numbers off a phone, a control may be 32 px. Nothing uses it yet. */
#newdata .nd-dense .nd-btn,#newdata .nd-dense .nd-date,#newdata .nd-dense .nd-sel,#newdata .nd-dense summary{min-height:32px;min-width:32px;
  padding:0 8px}
#newdata .nd-why{color:var(--amber);font-size:12.5px}
#newdata .nd-cost{color:var(--muted);font-size:12.5px}
/* S10: why a control is off is the sentence a reader needs most, so it is page text, not muted text. */
#newdata .nd-off-why{color:var(--fg);font-size:12.5px}
#newdata .nd-type{color:var(--muted);font-size:11.5px}
#newdata .nd-cols{flex-direction:row;flex-wrap:wrap;gap:4px 12px}
#newdata .nd-cols li{border-bottom:none}
#newdata .nd-filter{text-decoration:none;min-height:44px;display:inline-flex;align-items:center;padding:0 12px}
#newdata .nd-filter[aria-current="true"]{background:var(--hover);color:var(--bright)}
#newdata .nd-filters{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
#newdata .nd-ribbon{border:1px solid currentColor;border-radius:8px;padding:6px 10px;font-size:12.5px}
#newdata .nd-msg{color:var(--muted);font-size:12.5px;min-height:1em}
#newdata .nd-list{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:6px}
#newdata .nd-list li{border-bottom:1px solid var(--border);padding:4px 0}
#newdata form.nd-actions input{flex:1 1 8em;min-width:0;max-width:16em;text-transform:uppercase}
"""


def _nd(value) -> str:
    """One shown value: a number with thousands separators, ``—`` for nothing, anything else escaped text."""
    if value is None or value == "":
        return DASH
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.4g}"
    return esc(value)


def _nd_row(label: str, value_html: str) -> str:
    return f'<div class="nd-row"><span class="nd-k">{esc(label)}</span><span class="nd-v">{value_html}</span></div>'


def _nd_bar(done, total) -> str:
    if not isinstance(done, (int, float)) or not isinstance(total, (int, float)) or total <= 0:
        return ""
    pct = max(0.0, min(100.0, 100.0 * done / total))
    return f'<div class="nd-bar" role="img" aria-label="{pct:.0f}%"><span style="width:{pct:.1f}%"></span></div>'


ND_INDEX_LABELS = {"sp500": "S&P 500", "sp400": "S&P MidCap 400", "sp600": "S&P SmallCap 600", "ndx": "Nasdaq-100"}


def _nd_identity(f: dict | None) -> str:
    """The identity funnel (PR 5, D9): counted from the spine's ``security`` and ``index_membership`` and the open
    build issues of ``spine/security``; label-value rows, each step with its denominator."""
    f = f or {}
    rows = []
    for st in f.get("steps") or []:
        out_of = st.get("out_of")
        share = (f" ({st['count'] / out_of:.1%})" if isinstance(out_of, int) and out_of > 0
                 and isinstance(st.get("count"), int) else "")
        value = _nd(st.get("count")) + (f" of {_nd(out_of)}{share}" if out_of is not None else "")
        rows.append(_nd_row(str(st.get("label") or ""), value)
                    + (_nd_bar(st.get("count"), out_of) if out_of else ""))
    body = (f'<div class="nd-rows">{"".join(rows)}</div>' if rows
            else f'<div class="nd-k">{_nd(f.get("note") or "not measured")}</div>')
    drops = "".join(_nd_row(str(d.get("label") or ""), _nd(d.get("count"))) for d in f.get("drops") or [])
    idx = "".join(_nd_row(ND_INDEX_LABELS.get(k, k), _nd(n)) for k, n in (f.get("indexes") or {}).items())
    kinds = "".join(_nd_row(str(k.get("kind") or ""), _nd(k.get("count"))) for k in f.get("issue_kinds") or [])
    newest = "".join(f'<li>{_nd(i.get("kind"))} · {_nd(i.get("key"))}: {_nd(i.get("detail"))}'
                     f' <span class="nd-k">({_nd(i.get("found_on"))})</span></li>' for i in f.get("issues") or [])
    us = f.get("universe_source") or {}
    # The spine is the only source since #642 PR 6; a reason says why it gives the boards no names.
    source_row = _nd_row("Boards read", "the spine" if not us.get("reason")
                         else f'<span class="nd-warn">the spine, no names yet: {_nd(us.get("reason"))}</span>')
    return ('<div class="nd-card" id="nd-identity"><h3>Identity</h3>'
            f'<div class="nd-sub">From the SEC file to the names the boards screen, and how many of them carry each '
            f'identifier. Spine as of {_nd(f.get("as_of"))}.</div>'
            f'<div class="nd-rows">{source_row}</div>{body}'
            + (f'<details><summary>Where the others drop out</summary><div class="nd-rows">{drops}</div></details>'
               if drops else "")
            + (f'<details><summary>Members per index</summary><div class="nd-rows">{idx}</div></details>'
               if idx else "")
            + f'<details><summary>Open build issues ({_nd(f.get("issues_open") or 0)})</summary>'
            + (f'<div class="nd-rows">{kinds}</div><ul class="nd-list">{newest}</ul>' if kinds
               else '<div class="nd-k">None open.</div>')
            + "</details></div>")


#: The rules' labels on the "Our universe" card, in the order the card lists them.
ND_MY_UNIVERSE_RULES = {"stock": "Stocks, by the rules", "etf_aum": "ETFs, by AUM",
                        "etf_adv": "ETFs, by dollar volume",
                        "job_list": "ETFs, on a list the jobs read", "manual": "Added by hand"}


def _nd_my_universe(u: dict | None) -> str:
    """"Our universe": how many names we keep, what each rule let in, the rules the next build applies, avo's
    manual lines, and what entered or left on the newest build day (avo's decisions of 4 Nov 2026).

    One column of label-value rows, like every other card here, so it reads on a phone. Before the first build
    the card still states the rules and the manual lines, because those are what the next build will apply.
    """
    u = u or {}
    text = u.get("rule_text") or {}
    manual = u.get("manual") or {}
    lines = "".join(f'<li>{_nd(side)} {_nd(r.get("ticker"))}: {_nd(r.get("reason") or "no reason given")}</li>'
                    for side in ("add", "remove") for r in manual.get(side) or [])
    n_manual = len(manual.get("add") or []) + len(manual.get("remove") or [])
    by_hand = (f'<details><summary>Added or removed by hand ({_nd(n_manual)})</summary>'
               + (f'<ul class="nd-list">{lines}</ul>' if lines else '<div class="nd-k">None.</div>')
               + "</details>")
    rules = ('<div class="nd-rows">'
             f'{_nd_row("Stocks", _nd(text.get("stocks")))}{_nd_row("ETFs", _nd(text.get("etfs")))}'
             f'{_nd_row("Delisted", _nd(text.get("delisted")))}</div>')
    head = '<div class="nd-card" id="nd-my-universe"><h3>Our universe</h3>'
    if not u.get("built"):
        return (head + '<div class="nd-k">The spine has not built the list yet. The rules the next build will '
                       f'apply:</div>{rules}{by_hand}</div>')
    kinds, by_rule_counts = u.get("kinds") or {}, u.get("rules") or {}
    counts = (_nd_row("Stocks", _nd(kinds.get("stock") or 0)) + _nd_row("ETFs", _nd(kinds.get("etf") or 0))
              + _nd_row("Trusts", _nd(kinds.get("trust") or 0))
              + _nd_row("On the list", _nd(u.get("total") or 0)))
    by_rule = "".join(_nd_row(ND_MY_UNIVERSE_RULES.get(k, k), _nd(n)) for k, n in by_rule_counts.items())
    # The newest day that moved anything, which a quiet build leaves where it was: the row says which day, so the
    # card never passes last week's numbers off as today's build (review finding 5).
    changed = (_nd_row("Day", _nd(u.get("last_change"))) + _nd_row("Entered", _nd(u.get("entered") or 0))
               + _nd_row("Left", _nd(u.get("left") or 0)))
    return (head
            + '<div class="nd-sub">The names RevenueChaser keeps. Every store built from here on is built from this '
              f'list; the spine itself keeps every row it holds. Spine as of {_nd(u.get("as_of"))}.</div>'
            + f'<div class="nd-rows">{counts}</div>'
            + f'<details><summary>What let each name in</summary><div class="nd-rows">{by_rule}</div></details>'
            + f'<details><summary>The rules the next build applies</summary>{rules}</details>'
            + f'<details><summary>The last change to the list</summary><div class="nd-rows">{changed}</div></details>'
            + by_hand + "</div>")


ND_OPTIONS_LATER = "the options build comes later (build-plan step 11)"


def _nd_client(nd: dict | None) -> dict:
    """What the section's JS needs: per dataset the sessions still missing and the calls each costs."""
    out = {}
    for c in (nd or {}).get("datasets") or []:
        bf = c.get("backfill") or {}
        out[str(c.get("dataset"))] = {"missing": bf.get("missing"), "calls_per_partition": bf.get("calls_per_partition")}
    ob = (nd or {}).get("options_build") or {}
    return {"datasets": out, "confirm_over": ND_BACKFILL_CONFIRM_OVER, "next_pass": ND_NEXT_PASS,
            "ticker_pattern": WATCH_TICKER_PATTERN, "options_always": ob.get("always") or [],
            "options_later": ND_OPTIONS_LATER}


ND_JS = r"""
// M8 (A26): the page's own freshness, checked on a timer against the minute the page was rendered. It fetches
// nothing and reloads nothing: it shows a ribbon and leaves the refresh to the reader.
function ndPageStale(){
  var el = document.getElementById('nd-read-at'), ribbon = document.getElementById('nd-page-stale');
  if(!el || !ribbon) return;
  var read = Date.parse(el.getAttribute('data-nd-read-at'));
  if(!read) return;
  ribbon.hidden = (Date.now() - read) < ND_PAGE_STALE_MS;
}
// S14: the filter lives in the address bar, so a reader can send "the four late ones" as a link. It is read on
// load and written back with replaceState on a click; nothing is fetched and nothing reloads.
function ndStatusWanted(){
  var m = /[?&]nd_status=([a-z]*)/.exec(location.search || '');
  return m ? m[1] : '';
}
function ndFilter(){
  var want = ndStatusWanted();
  Array.prototype.forEach.call(document.querySelectorAll('#newdata .nd-dataset'), function(row){
    row.hidden = !!want && row.getAttribute('data-status') !== want;
  });
  Array.prototype.forEach.call(document.querySelectorAll('#newdata .nd-filter'), function(a){
    a.setAttribute('aria-current', a.getAttribute('data-nd-status') === want ? 'true' : 'false');
  });
}
document.addEventListener('click', function(ev){
  var a = ev.target && ev.target.closest ? ev.target.closest('#newdata .nd-filter') : null;
  if(!a) return;
  ev.preventDefault();
  var want = a.getAttribute('data-nd-status');
  history.replaceState(null, '', a.getAttribute('href'));
  ndFilter();
});
function ndPath(ds){ return String(ds).split('/').map(encodeURIComponent).join('/'); }
function ndCard(btn){ var el = btn; while(el && !(el.classList && el.classList.contains('nd-dataset'))) el = el.parentNode; return el; }
function ndSay(card, html){ var m = card && card.querySelector('[data-nd-msg]'); if(m) m.innerHTML = html; }
function ndQueueItem(r){
  return '<li>#' + rcEsc(r.id) + ' ' + rcEsc(r.dataset) + ' · <b>' + rcEsc(r.status) + '</b> · by ' +
    rcEsc(r.requested_by) + (r.note ? ' · ' + rcEsc(r.note) : '') + '</li>';
}
function ndQueue(){
  return fetch('/api/build/queue').then(function(r){ return r.json(); }).then(function(d){
    if(!d || !d.ok) return;
    var a = document.getElementById('nd-queue-active'), f = document.getElementById('nd-queue-finished');
    if(a) a.innerHTML = (d.active || []).map(ndQueueItem).join('') || '<li class="nd-k">Nothing queued or running.</li>';
    if(f) f.innerHTML = (d.finished || []).map(ndQueueItem).join('') || '<li class="nd-k">No finished request yet.</li>';
  }).catch(function(){});
}
function ndPost(btn, url, body, done){
  var card = ndCard(btn);
  btn.disabled = true;
  fetch(url, {method: 'POST', headers: body ? {'X-RC-Panel': 'settings', 'Content-Type': 'application/json'}
                                           : {'X-RC-Panel': 'settings'},
              body: body ? JSON.stringify(body) : undefined}).then(function(r){
    return r.json().then(function(d){ return {status: r.status, d: d || {}}; });
  }).then(function(res){
    btn.disabled = false;
    if(res.d.ok){ done(card, res.d); ndQueue(); }
    else ndSay(card, '<span class="nd-bad">' + rcEsc(res.d.error || ('HTTP ' + res.status)) + '</span>');
  }).catch(function(e){ btn.disabled = false; ndSay(card, '<span class="nd-bad">' + rcEsc(String(e)) + '</span>'); });
}
function ndQueued(card, d){
  ndSay(card, 'Queued as request #' + rcEsc(d.id) + '; ' + rcEsc(ND.next_pass) + '.');
}
function ndEstimate(ds, from){
  var info = (ND.datasets || {})[ds] || {};
  if(!info.missing || info.calls_per_partition == null) return null;
  return info.missing.filter(function(d){ return String(d) >= from; }).length * info.calls_per_partition;
}
function ndBackfill(btn, confirmed){
  var ds = btn.getAttribute('data-dataset'), card = ndCard(btn);
  var input = card && card.querySelector('[data-nd-from]');
  var from = input ? input.value : '';
  if(!/^\d{4}-\d{2}-\d{2}$/.test(from)){ ndSay(card, 'Pick the first day to backfill from.'); return; }
  var calls = ndEstimate(ds, from);
  if(!confirmed && (calls === null || calls > ND.confirm_over)){
    ndSay(card, (calls === null ? 'The calls of this backfill are not estimated for this dataset.'
                                : 'This backfill sends about ' + rcEsc(calls.toLocaleString()) + ' calls.') +
      ' <button type="button" class="nd-btn nd-primary" data-nd-act="backfill-confirm" data-dataset="' +
      rcEsc(ds) + '">Queue it</button>');
    return;
  }
  ndPost(btn, '/api/build/request/' + ndPath(ds), {backfill_from: from}, function(c, d){
    ndQueued(c, d);
    if(calls !== null) ndSay(c, 'Queued as request #' + rcEsc(d.id) + ' (about ' + rcEsc(calls.toLocaleString()) +
      ' calls); ' + rcEsc(ND.next_pass) + '.');
  });
}
function ndSchedule(btn, action){
  var ds = btn.getAttribute('data-dataset');
  ndPost(btn, '/api/build/schedule/' + ndPath(ds) + '/' + action, null, function(card, d){
    var s = d.schedule || {}, paused = action === 'pause';
    btn.setAttribute('data-nd-act', paused ? 'resume' : 'pause');
    btn.textContent = paused ? 'Resume' : 'Pause';
    var line = card && card.querySelector('[data-nd-sched]');
    if(line) line.innerHTML = paused ? 'paused by ' + rcEsc(s.paused_by) : 'running on its schedule';
    ndSay(card, paused ? 'Paused: a queued run is cancelled, a running one stops before its next call; the builder skips it until Resume.' : 'Resumed.');
  });
}
function ndCadence(btn){
  var ds = btn.getAttribute('data-dataset'), card = ndCard(btn);
  var sel = card && card.querySelector('[data-nd-cadence]'), hold = card && card.querySelector('[data-nd-hold]');
  if(!sel) return;
  ndPost(btn, '/api/build/schedule/' + ndPath(ds) + '/cadence',
         {cadence: sel.value, next_due: hold ? hold.value : ''}, function(c, d){
    var s = d.schedule || {}, line = c && c.querySelector('[data-nd-sched]');
    var text = rcEsc(s.cadence || sel.value) + (s.next_due ? ', held until ' + rcEsc(String(s.next_due).slice(0, 10)) : '');
    if(line && !s.paused_at) line.innerHTML = 'running on its schedule: ' + text;
    ndSay(c, 'Schedule saved: ' + text + '. ' + rcEsc(ND.next_pass) + '.');
  });
}
// A17-B: the cross-check press queues a run for the builder. The page sends one POST to its own dashboard and
// calls no provider: the builder owns every provider call, and the queue is where a run is asked for.
function ndCross(btn){
  var ds = btn.getAttribute('data-dataset');
  if(!ds) return;
  ndPost(btn, '/api/build/request/' + ndPath(ds), null, ndQueued);
}
document.addEventListener('click', function(ev){
  var btn = ev.target && ev.target.closest ? ev.target.closest('#newdata [data-nd-act]') : null;
  if(!btn) return;
  var act = btn.getAttribute('data-nd-act'), ds = btn.getAttribute('data-dataset');
  if(act === 'fetch') ndPost(btn, '/api/build/request/' + ndPath(ds), null, ndQueued);
  else if(act === 'backfill') ndBackfill(btn, false);
  else if(act === 'backfill-confirm'){
    var card = ndCard(btn), real = card && card.querySelector('[data-nd-act="backfill"]');
    if(real) ndBackfill(real, true);
  }
  else if(act === 'pause' || act === 'resume') ndSchedule(btn, act);
  else if(act === 'cadence') ndCadence(btn);
  else if(act === 'cross') ndCross(btn);
});
ndPageStale();
// Checked when the page is read and again whenever the reader comes back to the tab, which is exactly when a page
// read fifteen minutes ago matters. No repeating timer: the board-JS harness runs a page's inline scripts under
// node, where a setInterval keeps the process alive and the test hangs rather than failing.
document.addEventListener('visibilitychange', ndPageStale);
ndFilter();
"""


def _applied_universe() -> dict:
    """The universe as saved (``board_settings``), or nothing when it cannot be read: the board then shows the
    default universe, which is what the builder runs anyway."""
    from revenuechaser.core import board_settings
    try:
        return board_settings.values("module_settings")["values"]
    except Exception:  # noqa: BLE001 - an unreadable settings row must not take the board down
        return {}


def _control_view(nd: dict | None, payload: dict) -> dict:
    if not nd:
        return {"error": "the new data system was not read", "read_at": datetime.now().strftime("%H:%M")}
    try:
        view = control_model.build(nd, applied=_applied_universe(), ibkr=payload.get("ibkr_login_state"))
        # #527: the top bar's gateway carries the login link the old IBKR card held
        view.setdefault("gateway", {})["login"] = _ibkr_login_href(payload.get("ibkr_login_url"))
        # #527 step 11: the Grafana ops panel, where the builder timer's on / off button is (no host in the code)
        view["timer_url"] = _ibkr_login_href(os.environ.get("RC_BUILDER_TIMER_URL"))
        return view
    except Exception as exc:  # noqa: BLE001 - one broken field is a line on the page, never a blank board
        return {"error": f"{type(exc).__name__}: {exc}"[:300], "read_at": datetime.now().strftime("%H:%M")}


def flow_model() -> dict:
    """The Data flow's data as JSON for v2 Settings (#1318): ``{"flow", "board_cards"}``, exactly what this page draws,
    and ``extras``, the lower Database parts built in the same pass (#2190, ``settings_extras``).

    Reads only: ``newdata.collect`` and the control model, without ``_collect_newdata``'s housekeeping write
    (``ops.fail_dead_requests``), because the door forwards this as a Read. A model that could not be built raises
    with its own line, so the route can say so instead of answering an empty picture.
    """
    from revenuechaser.module_settings import newdata

    from revenuechaser.module_settings import inventory
    ibkr, errors = _ibkr_state()
    view = _control_view(newdata.collect(), {"ibkr_login_state": ibkr, "ibkr_login_url": inventory._ibkr_login_url()})
    if view.get("error"):
        raise RuntimeError(view["error"])
    return {"flow": view["flow"], "board_cards": view["board_cards"], "extras": settings_extras({**view, "read_errors": errors})}


def _ibkr_state() -> tuple[dict | None, list[dict]]:
    """The gateway's last recorded login state, and the failed read as v1's page lists it (``inventory.collect``)."""
    from revenuechaser.core import ibkr_login
    try:
        return ibkr_login.collect(), []
    except Exception as exc:  # noqa: BLE001 - said on the page, never a failed flow build
        return None, [{"table": "ibkr", "where": "ibkr_login.collect", "error": f"{type(exc).__name__}: {exc}"[:300]}]


def _extra(read) -> dict:
    """One lower-Database part, or its own error line: a part that cannot be read never takes the flow down."""
    try:
        return read()
    except Exception as exc:  # noqa: BLE001 - said in its own panel, never a failed flow build
        return {"error": f"{type(exc).__name__}: {exc}"[:300]}


def _needs_catalog() -> dict:
    """The need catalog and the routes (#2190), without the request log: the log is Grafana's (rc-logs), so the
    reader of ``need_reads`` is never called here."""
    model = needs_tab.build(read_log=lambda _first: [])
    return {k: model[k] for k in ("read_at", "catalog", "counts", "readers_error", "routes")}


def _board_reads(card: dict) -> list[dict]:
    """A board card's "What this board reads" lines as data (#2190), in v1's order and words: the needs first,
    then the store tables, then the ops tables (``_board_card``). ``to`` is the served or store file, ``note`` the
    words for a line that has none."""
    from revenuechaser.rcdata.needs import catalog as needs_catalog
    out = []
    declared = bool(card.get("needs_declared"))
    for need in card.get("needs") or []:
        spec = needs_catalog.NEEDS.get(str(need))
        if spec is None:
            out.append({"from": "need", "name": str(need), "table": None, "to": None, "planned": not declared,
                        "note": "not in the need catalog"})
            continue
        kind = _served_file_of_table().get(spec.table)
        out.append({"from": ", ".join(_provider_name(p) for p in (spec.providers or ())) or "Provider not recorded",
                    "name": str(need), "table": spec.table, "to": f"{kind}.duckdb" if kind else None,
                    "planned": not declared, "note": None if kind else "no served file named"})
    for flow in _board_flows(card, {}):
        if not flow.get("claimed"):
            out.append({"from": "store table", "name": None, "table": flow["table"], "to": None, "planned": False,
                        "note": ("claimed by more than one dataset" if flow.get("shared")
                                 else "not claimed by any dataset")})
            continue
        db = flow.get("db")
        out.append({"from": flow["provider"], "name": flow["dataset"], "table": flow["table"],
                    "to": f"{db}.duckdb" if db else None, "planned": False,
                    "note": None if db else "no store file named"})
    for table in card.get("ops_tables") or []:
        out.append({"from": "You (Opt / Stk)", "name": OPS_TABLE_LABELS.get(str(table), str(table)),
                    "table": str(table), "to": "ops.sqlite", "planned": False, "note": None})
    return out


def _board_inputs() -> dict:
    from revenuechaser.module_settings import boards
    return {"boards": [{**card, "reads": _board_reads(card)} for card in boards.board_cards()]}


def fetch_extras(view: dict) -> dict:
    """The part under the Fetch/Health frame as data, for v2 Settings (#2190; avo 13 Dec 2026 17:25 "hem dugme hemde
    bilgisini istiyorum"): what ``control_render.render_fetch`` draws and ``client(view)`` hands its script, less what
    Grafana's Jobs RC rows already carry (coverage, open problems, the last runs, the IBKR gateway). The universe with
    its tickers per part of B (a Fill of only part of B names them, as v1's ``scopeOf``), the funnel, the Identity and
    Our universe cards, the datasets that have a Fill or a Backfill, their calendars, and the Fill switch."""
    cl = control_render.client(view)
    u = view["universe"]
    spine = next((d for f in view["files"] for d in f["datasets"] if d["dataset"] == "spine/security"), None)
    files = [{"name": f["name"], "color": f.get("color"),
              "datasets": [{"dataset": d["dataset"], "providers": list(d.get("providers") or []), "fill": d["fill"],
                            "calendar": bool(d.get("calendar"))}
                           for d in f["datasets"] if control_render._has_fill(d)]}
             for f in view["files"]]
    return {"read_at": view.get("read_at_iso"), "today": cl["today"],
            "fill_enabled": bool(view.get("fill_enabled")), "fill_off_why": view.get("fill_off_why"),
            "universe": {k: u.get(k) for k in ("sets", "include", "size", "total", "as_of", "filled",
                                               "filled_session", "funnel", "tickers")},
            "spine": {"cadence": spine.get("cadence"), "checked_on": spine.get("checked_on")} if spine else None,
            "identity": view.get("identity"), "my_universe": view.get("my_universe"),
            "files": [f for f in files if f["datasets"]], "calendars": cl["calendars"]}


def settings_extras(view: dict | None = None) -> dict:
    """The v2 Database page's lower parts (#2190), built with the flow model and kept beside it in its cache:
    the need catalog with the routes, and the Board inputs cards (``boards.board_cards()``: inputs at their
    effective values, ``overridden`` where a saved value stands, plus the read lines as data). Reads only. Passed
    through JSON once (a date becomes its text), so the cache file and the route never meet a value they cannot
    write."""
    parts = {"needs": _extra(_needs_catalog), "boards": _extra(_board_inputs)}
    if view is not None:
        parts["fetch"] = _extra(lambda: fetch_extras(view))
        parts["files"] = _extra(lambda: v2_parts.files_part(view))
        parts["control"] = _extra(lambda: v2_parts.control_part(view))
    return json.loads(json.dumps(parts, default=str))


def _collect_newdata() -> dict:
    """The section's data, read now; an error is a line on the page, never a blank board."""
    from revenuechaser.module_settings import newdata
    from revenuechaser.rcdata import ops
    try:
        ops.fail_dead_requests()   # #602: a killed run's request must not show "running" with a Stop button
    except Exception:  # noqa: BLE001 - housekeeping before the read; the board still renders
        pass
    try:
        return newdata.collect()
    except Exception as exc:  # noqa: BLE001 - one unreadable ops file must not take the whole board down
        return {"error": f"{type(exc).__name__}: {exc}"[:300]}


#: The page's three tabs. #715 (avo, 12 Nov 2026): Database · Fetch/Health · Logs, and no tab holds another tab. The
#: two watch lists the jobs read had a tab of their own here, first in the strip, for one day; on 13 Nov 2026 they
#: moved to the Watch lists board ("Watchlist panosuna bunlari ekle ... ve buradan yine de kaldir",
#: ``module_watchlists.board.JOB_LISTS``). ``first`` is the tab a first visit opens, ``key`` the one a viewer's
#: choice is remembered under, ``tabs`` each tab's panel id. ``aliases`` maps a choice remembered from an older
#: page (Data, Fetch, Needs, Live, Watch lists) onto the tab that now holds it.
SETTINGS_TABS = {"key": "rc.settings.tab",
                 "first": "data",
                 "tabs": {"data": "panel-data", "health": "panel-health", "logs": "panel-logs"},
                 "aliases": {"fetch": "data", "needs": "data", "live": "health", "watch": "data"}}

TABS_JS = """
(function(){
  var CFG = window.RC_SETTINGS_TABS || {key: '', tabs: {}};
  var FIRST = CFG.first || 'data';
  var tabs = [].slice.call(document.querySelectorAll('#settings-tabs [role="tab"]'));
  if (!tabs.length) return;
  function show(name, save) {
    if (CFG.aliases && CFG.aliases[name]) name = CFG.aliases[name];
    if (!CFG.tabs[name]) name = FIRST;
    var panel = document.getElementById(CFG.tabs[name]), wasHidden = panel && panel.hidden;
    tabs.forEach(function (t) {
      var on = t.getAttribute('data-tab') === name;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute('aria-controls')).hidden = !on;
    });
    if (save) { try { localStorage.setItem(CFG.key, name); } catch (e) {} }
    // The flow chart and the filters lay themselves out from their width, which is 0 while their panel is hidden.
    if (wasHidden) { try { window.dispatchEvent(new Event('resize')); } catch (e) {} }
  }
  // a press inside one panel that points into another one (Cross-check, the universe) switches tabs first
  window.RC_SETTINGS_SHOW_PANEL = function (id) {
    Object.keys(CFG.tabs).forEach(function (k) { if (CFG.tabs[k] === id) show(k, true); });
  };
  function fromHash() {
    var h = location.hash.replace('#', '');
    return CFG.tabs[h] || (CFG.aliases && CFG.aliases[h]) ? h : null;
  }
  var start = fromHash();
  if (!start) { try { start = localStorage.getItem(CFG.key); } catch (e) { start = null; } }
  show(start || FIRST, false);
  tabs.forEach(function (t, i) {
    t.addEventListener('click', function () { show(t.getAttribute('data-tab'), true); });
    t.addEventListener('keydown', function (e) {
      var d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
      if (!d) return;
      e.preventDefault();
      var n = tabs[(i + d + tabs.length) % tabs.length];
      n.focus();
      show(n.getAttribute('data-tab'), true);
    });
  });
  window.addEventListener('hashchange', function () { var h = fromHash(); if (h) show(h, true); });
})();
"""


def _needs_model(payload: dict) -> dict:
    """The Needs model (#331); a failure anywhere in it is one line in the panel, never a blank Settings page."""
    try:
        return needs_tab.view(payload)
    except Exception as exc:  # noqa: BLE001 - the tab must never take the Settings page down
        return {"error": f"{type(exc).__name__}: {exc}"[:300], "read_at": datetime.now().strftime("%H:%M")}


#: The Identity and Our universe cards now sit in the spine's source box (#492 C1): the New data system section's
#: rules, scoped to that box instead of ``#newdata``, on the board's own palette (``.ctl``'s --bg, --card, --fg
#: inherit; the names the board spells differently are bridged), never the shell's theme block.
_UCARDS_CSS = (".ctl .ucards{--border:var(--line);--muted:var(--mut);--neg:var(--bad);--pos:var(--ok);"
               "--amber:var(--warn);--sky:var(--acc);--bright:var(--fg);--hover:var(--acc2)}\n"
               + ND_CSS[len(ND_THEME_CSS):].replace("#newdata", ".ctl .ucards"))

#: The page's one "What am I looking at?" box (#383), at the top of the Data tab; #527 folded the board's own box
#: (``control_render.WIAL``) into it, so the tab has one.
DATA_HELP = help_html(
    "<b>Database</b> shows what the data is and where it goes: the <b>Ticker lookup</b> (which served file holds "
    "what for one name, and since when), the Data flow from each source through the six SSD "
    "DuckDB files to the boards and the file each board writes, then for one served file the Build stage from HDD "
    "raw and Parquet to the SSD file, the boards that read it, and example rows. Nothing there starts a job. "
    "Under it sit, each folded, the need catalog by file, the routes, the board inputs and the automations. "
    "<b>Fetch/Health</b> is the Grafana board: the alerts, the switches, each dataset with its <b>Fetch</b>, "
    "<b>Pause</b>, mode, cadence and hold, the queue, RevenueChaser's timers, the IBKR gateway, the providers' "
    "limits, the cross-check, board freshness and the backups. A press there needs the Grafana login; a press puts "
    "one request in the builder's queue, and the builder calls the provider, never this page. Under the board sit "
    "the few presses it does not carry yet: the <b>Universe</b>, the <b>Fill</b> and <b>Backfill</b> of the datasets "
    "that have one, <b>Recount folders</b>, the IBKR login link, and for each file the coverage, the open problems row "
    "by row and the last three runs. <b>Logs</b> is the Grafana log board. "
    "<b>Refresh</b> re-reads the page with no provider call: it is instant and always safe."
    + control_render.WIAL
)


def _hfold(words: str, body: str, *, on_phone: bool = False) -> str:
    """One part closed behind its own one-line summary; nothing when the part is empty. ``on_phone`` keeps it
    drawn at phone width, where the other parts are hidden (needs.css)."""
    cls = "hfold onphone" if on_phone else "hfold"
    return f'<details class="{cls}"><summary>{words}</summary>{body}</details>' if body else ""


def _database_more(payload: dict) -> str:
    """Under the Database board (#715): the reads that failed, then the reference parts and the forms, each folded:
    the need catalog, the routes, the board inputs and the automations. They sat on the Fetch/Health tab until the
    Grafana board took that tab over; they say what the data is or are forms, so they belong here (decision 8).

    Not drawn any more, because the Grafana boards carry them: the Needs head, Board freshness (rc-health, "Limits,
    cross-check and board freshness"), the IBKR state card (rc-health, "IBKR") and the request log (rc-logs)."""
    model = _needs_model(payload)
    catalog, _log, routes = needs_tab.parts(model)
    errs = _errors_list(payload.get("errors") or [])
    # a Needs read that failed is one line and stays in sight; the catalog itself is long (one row a need)
    catalog = catalog if model.get("error") else _hfold(
        "The need catalog: what a board can ask the store for, and how fresh it is", catalog)
    return ('<div id="needs"><div class="wrap" id="database-more">'
            f'{errs}{catalog}'
            + _hfold("The routes: the read-only addresses a board asks", routes)
            + _llm_writers_card(payload.get("llm_writers"))
            + _hfold("Board inputs: what each board reads and its settings",
                     _boards_section(payload.get("boards") or [], payload.get("rows") or []))
            + _hfold("Automations: the scheduled tasks RevenueChaser owns",
                     _automations_section(payload.get("automations") or []), on_phone=True)
            + '</div></div>')


def _tab_strip() -> str:
    return ('<nav id="settings-tabs" aria-label="Settings tabs"><div class="tabs" role="tablist">'
            '<button type="button" role="tab" id="tab-data" data-tab="data" aria-controls="panel-data" '
            'aria-selected="true" tabindex="0">Database</button>'
            '<button type="button" role="tab" id="tab-health" data-tab="health" aria-controls="panel-health" '
            'aria-selected="false" tabindex="-1">Fetch/Health</button>'
            '<button type="button" role="tab" id="tab-logs" data-tab="logs" aria-controls="panel-logs" '
            'aria-selected="false" tabindex="-1">Logs</button>'
            '</div></nav>')


# #527 (avo, 8 Nov 2026: "bunlar revenue chaser app icine gomulu olmaliydi"): the live view is Grafana on homesrv
# (home-server grafana/make_dashboards.py), framed here rather than opened as a separate site. Grafana allows only
# this app's origin to frame it. A frame has no address until its tab opens, so a Database visit never loads Grafana.
# #715 (avo, 12 Nov 2026): three tabs, no tab holds another tab. Fetch/Health is one board (rc-health: the controls
# beside the DuckDB health, RevenueChaser's timers, IBKR, provider limits, backups); Logs is its own tab (rc-logs).
# The board picker that sat above the frame is gone with the boards it chose between.
# avo, 21 Nov 2026 ("RC Fetch/Health u jobs icine koy ... RC Logs da ayni sekilde, Logs diye bir sekme ac"; "iste direk
# jobs icindeki RC kismini alsin"): those boards are now the RC rows of Grafana's Jobs and Logs, framed with
# ?part=rc so only the RC rows show (home-server make_dashboards.RC_PART_JS).
LIVE_BOARDS = (("panel-health", "jobs", "live-frame", "Fetch controls and data health (Grafana)"),
               ("panel-logs", "logs", "logs-frame", "Job run logs (Grafana)"))
LIVE_CSS = """
/* avo, 12 Nov 2026: "Open in Grafana ... cok yer kapliyor". The link had a row above the frame, then one under it,
   and on 13 Nov it moved inside the board itself: each RC board carries it as a Grafana dashboard link, which
   Grafana draws in its controls row beside the time picker (home-server #316). So the page keeps no row for it,
   and nothing is printed over a frame that scrolls inside itself. */
.live-board iframe{display:block;width:100%;height:calc(100vh - 184px);min-height:560px;border:0;
  background:var(--bg,transparent)}
"""


def _live_board(panel: str) -> str:
    """The Grafana frame of one tab; it has no address until its tab opens (``LIVE_JS``)."""
    uid, frame, title = next((u, f, t) for p, u, f, t in LIVE_BOARDS if p == panel)
    return (f'<div class="live-board" data-board="{uid}">'
            f'<iframe id="{frame}" title="{title}" loading="lazy"></iframe></div>')


LIVE_JS = """
(function(){
  function theme() {
    var t = document.documentElement.getAttribute('data-theme');
    if (t === 'light' || t === 'dark') return t;
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  }
  [].slice.call(document.querySelectorAll('.live-board[data-board]')).forEach(function (box) {
    var panel = box.closest('[role="tabpanel"]'), frame = box.querySelector('iframe');
    var board = box.getAttribute('data-board');
    if (!panel || !frame) return;
    function address() {
      return location.protocol + '//' + location.hostname + ':3000/d/' + board + '/' + board + '?theme=' + theme()
        + '&part=rc&kiosk';
    }
    function load() {
      if (panel.hidden) return;
      var want = address();
      if (frame.getAttribute('src') !== want) frame.setAttribute('src', want);
    }
    if (window.MutationObserver) new MutationObserver(load).observe(panel, {attributes: true, attributeFilter: ['hidden']});
    var tab = document.getElementById(panel.getAttribute('aria-labelledby'));
    if (tab) tab.addEventListener('click', function () { setTimeout(load, 0); });
    load();
  });
})();
"""


def _ticker_drill(payload: dict) -> str:
    """G7 (#124): the drill, with its own search box (the filter kit's combobox) and its ``id="drill"`` anchor.

    #485: the names are the spine's (``inventory._universe_tickers``). An empty or failed read is one line in the
    box's place, never an empty box.
    """
    error = payload.get("tickers_error")
    if error:
        pick = f'<p class="warn drillpick">the spine could not be read: {_html.escape(str(error))}</p>'
    elif not payload.get("tickers"):
        pick = '<p class="empty drillpick">the spine holds no names</p>'
    else:
        pick = ('<div class="frow drillpick"><span class="flbl" id="ticker-combo-label">Ticker</span>'
                + combobox_html("ticker-combo", "ticker-combo-label", "Search ticker or name") + "</div>")
    return ('<div id="ticker-drill">'
            '<h2 class="sec">Ticker lookup</h2>'
            '<p class="dnote">Pick a name to see which served file holds what for it, and since when.</p>'
            f'{pick}'
            '<div class="drill" id="drill" hidden>'
            '<div class="drill-grid" id="drill-body">'
            '<div class="dempty">Pick a ticker to see what is stored for it.</div>'
            "</div></div></div>")


def render_settings_dashboard(payload: dict) -> str:
    """The Settings page (#715): three tabs. Database is the control board
    (``control_render.render_data``) above ``_database_more``; Fetch/Health is the framed RC part of Grafana's Jobs above
    the few presses Grafana does not carry (``control_render.render_fetch``); Logs is the framed RC part of Grafana's Logs.
    The Ticker lookup heads Database (#715); the old Settings sections fold is gone."""
    payload = payload or {}
    data_json = "[]"       # the Ticker lookup's names come from /api/settings/tickers on first focus
    # The payload's own ``newdata`` when the caller read it (tests, fixtures); else read here, per render.
    nd = payload["newdata"] if "newdata" in payload else _collect_newdata()
    view = _control_view(nd, payload)
    lookup_html = _ticker_drill(payload)
    control_html = control_render.render_data(view, lookup_html)
    fetch_html = control_render.render_fetch(view)
    control_js = control_render.scripts(view)
    more_html = _database_more(payload)
    automations = payload.get("automations") or []
    automations_js = (AUTOMATIONS_JS + AUTOMATIONS_BOOT) if automations else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Settings</title>
<style>{THEME_CSS}{CSS}</style>
<style>{ND_CSS}</style>
<style>{_UCARDS_CSS}</style>
<style>{control_render.CTL_CSS}</style>
<style>{needs_tab.NEEDS_CSS}</style>
<style>{LIVE_CSS}</style>
<style>{LLM_CSS}</style>
{FILTERS_CSS}
<script>{THEME_JS}</script>
</head>
<body>
{provider_health_html(payload.get("provider_health"))}
{_tab_strip()}
<div id="panel-data" role="tabpanel" aria-labelledby="tab-data">
<div class="ctl helpband"><div class="wrap helpwrap" style="max-width:var(--page-max,1280px);margin:0 auto;padding:12px 12px 0">{DATA_HELP}</div></div>
{control_html}
{more_html}
</div>
<div id="panel-health" role="tabpanel" aria-labelledby="tab-health" hidden>
{_live_board("panel-health")}
{fetch_html}
</div>
<div id="panel-logs" role="tabpanel" aria-labelledby="tab-logs" hidden>
{_live_board("panel-logs")}
</div>
<script>{FILTERS_JS}</script>
<script>
var DATA = {data_json};
var AUTOMATIONS = {script_json(automations)};
var ND = {script_json(_nd_client(nd))};
var ND_PAGE_STALE_MS = {ND_PAGE_STALE_MINUTES * 60 * 1000};
{JS}
{DRILL_JS}
{automations_js}
{ND_JS}
</script>
<script>
{control_js}
</script>
<script>
window.RC_SETTINGS_TABS = {script_json(SETTINGS_TABS)};
{TABS_JS}
{needs_tab.NEEDS_JS}
{LIVE_JS}
</script>
</body>
</html>
"""
