"""Relatedness board — one focal combobox + top peers from LLM business profiles.

Chrome follows docs/dashboard_ui.md §6: search + count, the shared filter bar
(``rc_filters``; no Theme facet and no cluster chips until the SEC service owns
the profiles, #894 — avo, 16 Nov 2026, decision E option 2), then **one** ticker
combobox. One "Most related to" panel — no Company A / Company B selects. Each
peer row carries the cosine score + percentile and the 1/3/5/10-day move and
residual-vs-SPY correlation.
"""
from __future__ import annotations

import html as _html
from datetime import datetime, timezone

from revenuechaser.core.calendar import AMS
from revenuechaser.core.html_safe import fill, script_json
from revenuechaser.module_comovement import config as comov_config
from revenuechaser.module_sec_13f.v2_split import fnv1a32

from . import config
from .similarity import STRUCT_FIELDS
from revenuechaser.core.reporting_common import (
    FILTERS_CSS,
    FILTERS_JS,
    PAYLOAD_JS,
    combobox_html,
    filters_bar_html,
    filters_meta,
    help_html,
    provider_health_html,
    watchlist_html,
)

CSS = """
:root{--bg:#05111F;--panel:#12161e;--panel2:#1a1f2b;--border:#232a38;
--text:#d7dce5;--muted:#8a93a6;--accent:#0EA5E9;--green:#2ecc71;--amber:#f1c40f;--neon:#00e6a8;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;font-size:14px;line-height:1.5}
.wrap{max-width:100%;margin:0 auto;padding:20px 24px 60px}
.topbar{display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:10px;border-bottom:1px solid var(--border);padding-bottom:12px;margin-bottom:14px}
.topbar h1{margin:0;font-size:22px;letter-spacing:-.4px}
.topbar .sub{color:var(--muted);margin-top:2px;font-size:13px}
.sync{color:var(--muted);font-size:12.5px;white-space:nowrap}
.banner{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin-bottom:16px}
.stat{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:12px 14px}
.stat .v{font-size:22px;font-weight:800}
.stat .l{color:var(--text);font-size:12px;font-weight:600;margin-top:2px}
.stat .d{color:var(--muted);font-size:11px}
.controls{display:flex;flex-direction:column;gap:8px;margin-bottom:16px}
.frow{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.flbl{color:var(--muted);font-size:12px;font-weight:600}
select,input[type=text],input[type=number]{background:#10151f;border:1px solid #2a3345;color:var(--text);border-radius:6px;height:34px;padding:0 10px;font:500 13px/1 inherit}
input[type=text]{flex:1;min-width:200px}
.count{color:var(--muted);font-size:12px;margin-left:auto;white-space:nowrap}
.pick .rcf-combo{width:300px}
.panel{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:14px}
.panel h2{margin:0 0 4px;font-size:14px;color:var(--muted);text-transform:uppercase;letter-spacing:.4px}
.panel h2 .nm{text-transform:none;color:var(--text);font-size:15px;letter-spacing:0}
.peer{border-top:1px solid var(--panel2);padding:9px 0}
.peer:first-child{border-top:none}
.peer-head{font-size:14.5px}
.tk{font-weight:750;min-width:64px;letter-spacing:-.2px}
.peer-name{color:var(--text)}
.pct{color:var(--muted);font-size:12.5px;font-variant-numeric:tabular-nums}
.prow-move{color:var(--muted);font-size:12px;font-variant-numeric:tabular-nums;margin-top:3px}
.prow-move .v{color:var(--text);font-weight:600}
.tags{display:flex;flex-wrap:wrap;gap:5px;margin-top:6px}
.tag{background:var(--panel2);border:1px solid var(--border);border-radius:6px;padding:1px 7px;font-size:11.5px;color:var(--muted)}
.more{display:block;width:100%;min-height:44px;margin-top:10px;background:var(--panel2);border:1px solid var(--border);border-radius:8px;color:var(--text);font:600 13px/1.4 inherit;cursor:pointer}
.more:hover{border-color:var(--accent)}
.empty{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:24px;color:var(--muted);text-align:center}
.badge-stale{display:inline-block;margin-left:6px;padding:0 6px;border:1px solid var(--amber);border-radius:6px;color:var(--amber);font-size:11px;font-weight:600}
.badge-writer{display:inline-block;margin-left:6px;padding:0 6px;border:1px solid var(--border);border-radius:6px;color:var(--muted);font-size:11px}
.note{color:var(--muted);font-size:12px;margin-top:12px}
"""


def _friendly(as_of: str) -> str:
    try:
        dt = datetime.fromisoformat(str(as_of).replace("Z", "+00:00"))
        # A run's time, not a market close (#391 R4), on the clock and in the words of v2's other times (#3452).
        # The engine writes UTC, so a time without its zone is one too.
        dt = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(AMS)
        return f"{dt.day} {dt:%b %Y %H:%M} Amsterdam"
    except (ValueError, TypeError):
        return str(as_of or "")


def summary_tiles(payload: dict) -> list[dict]:
    """The four head tiles, each ``{key, value, label, lines}`` in plain text: the one source of v1's tile HTML and of
    v2's ``rel-head`` part (``v2_split``)."""
    # The pairs the board stores and shows (each company's top peers), not every pair compared (#391 R4).
    shown = sum(len(v) for v in (payload.get("peers") or {}).values())
    compared = payload.get("n_pairs") or len(payload.get("scores") or [])
    # Which scorer the peers came from (#669): the board looked the same either way, so it says so (WP0, 11 Nov 2026).
    method = ("description embeddings + customers/suppliers" if payload.get("similarity") == "embedding"
              else "shared tags (fallback)")

    def counted(n: int, words: str) -> list[str]:
        return [f"{n:,} {words}"] if n else []

    return [
        {"key": "profiled", "value": f"{payload.get('n') or 0:,}", "label": "Profiled", "lines": [
            "business profiles",
            *counted(len(payload.get("no_parties") or []), "name no customer, supplier or competitor")]},
        # The names without filing text are not pending (#388 D4): they wait for a 10-K text, not for the next run.
        # Nor are the ones whose Item 1 came out under the splitter's own floor (#313): too short to profile from.
        # A shell company is neither profiled nor pending (#400); the banner names it apart (#2264 BD-P8-F4).
        {"key": "pending", "value": f"{payload.get('pending') or 0:,}", "label": "Pending", "lines": [
            "no SEC service read yet",
            *counted(payload.get("no_text") or 0, "without filing text"),
            *counted(payload.get("short_text") or 0, "with too short a filing text"),
            *counted(payload.get("shell") or 0, "shell companies"),
            *counted(payload.get("no_cik") or 0, "without a company record")]},
        {"key": "universe", "value": f"{payload.get('universe_total') or 0:,}", "label": "Universe",
         "lines": ["operating companies, no market-cap floor"]},
        {"key": "pairs", "value": f"{shown:,}", "label": "Peer pairs",
         "lines": [f"top {config.TOP_PEERS} per company of {compared:,} compared · {method}"]},
    ]


def _summary_html(payload: dict) -> str:
    return "".join(
        f'<div class="stat"><div class="v">{t["value"]}</div><div class="l">{t["label"]}</div>'
        + "".join(f'<div class="d">{line}</div>' for line in t["lines"]) + "</div>"
        for t in summary_tiles(payload))


# The default view (#1760, plan A4: ≤ 300 kB gzip and ≤ 1.5 MB of JSON text; measured on the Dell 6 Dec 2026 the
# old form was 362 kB / 3.8 MB for 5,036 companies). A company carries only the keys the page and its filter bar
# read, written sparse: ``index`` is an id into ``index_sets`` (about 1,000 distinct lists for 5,000 names),
# ``gics_codes`` is the GICS path without the sector and industry the row already names, and a key at its common
# value (no earnings date, no market cap, not stale, no other share class, the run's main writer) is left out.
# ``expandCompanies`` in the page script restores the full rows. The rest of a company (its filing and its themes)
# rides its ``peers-<nnn>`` detail part. The term weights and the raw profile never reach the board (REL-4, #388).
_PROFILE_KEYS = ("source", "theme_ids", "theme_coarse", "theme_medium", "theme_fine")


def _main_writer(companies: list[dict]) -> str | None:
    """The writer most companies carry, so only the others name theirs."""
    counts: dict[str, int] = {}
    for c in companies:
        if c.get("writer"):
            counts[c["writer"]] = counts.get(c["writer"], 0) + 1
    return max(sorted(counts), key=counts.__getitem__) if counts else None


def _embed_companies(companies: list[dict]) -> dict:
    """``{"companies": [...], "index_sets": [[...]], "writer": main, "peers_shards": n}``: the default view's sparse
    company rows, and the shard count the screen needs to find a ticker's peers part (``peers_part_key``).

    The caller's companies are not touched. ``market_cap`` is not rounded: a rounded value moves a name across a
    market-cap bucket edge of the filter bar.
    """
    writer = _main_writer(companies)
    sets: dict[tuple, int] = {}
    rows = []
    for c in companies:
        sector, industry = c.get("sector"), c.get("industry")
        row = {"ticker": c.get("ticker"), "name": c.get("name"), "sector": sector, "industry": industry}
        if c.get("market_cap") is not None:
            row["market_cap"] = c["market_cap"]
        if c.get("earnings_date") is not None:
            row["earnings_date"] = c["earnings_date"]
        row["index_set"] = sets.setdefault(tuple(c.get("index") or ()), len(sets))
        # No ``gics`` at all stays absent: the filter kit then falls back to the sector and industry itself.
        gics = c.get("gics")
        if gics is not None:
            gics = list(gics)
            if len(gics) >= 2 and gics[:2] == [sector, industry]:
                row["gics_codes"] = gics[2:]
            else:
                row["gics"] = gics
        if c.get("stale"):
            row["stale"] = True
        if c.get("also"):
            row["also"] = c["also"]
        if c.get("writer") != writer:
            row["writer"] = c.get("writer")
        rows.append(row)
    return {"companies": rows, "index_sets": [list(k) for k in sets], "writer": writer,
            "peers_shards": PEERS_SHARDS}


# Detail parts (#1760): what the default view leaves out, each prebuilt by the same job and fetched one at a time on
# a user action. ``peers-<nnn>`` holds, for the focal tickers whose shard is ``nnn``, each one's peer list with its
# preset graph positions (``graph_layout``, so the screen never runs a force layout on open) and its profile fields
# (filing source, themes); ``themes`` is the run's theme catalog. Sharded, not one part per ticker: ``write_board``
# syncs every part file to disk, and 5,037 parts took the job's write step from 3.3 s to 26.7 s on the Dell (6 Dec
# 2026, a copy of the live payload). 512 shards keep every part under the 50 kB gzip warning line of #1758
# (``v2_envelope.WARN_PART_GZIP_BYTES``): about 10 tickers and 28 kB at most a part for 5,036 names.
THEMES_PART = "themes"
PEERS_PART_PREFIX = "peers-"
PEERS_SHARDS = 512


def peers_shard(ticker: str) -> int:
    """The shard of a focal ticker: 32-bit FNV-1a of its UTF-8 bytes, modulo ``PEERS_SHARDS``.

    The v2 screen computes the same number to know which part to fetch; FNV-1a is a few lines in any language.
    """
    return fnv1a32(ticker) % PEERS_SHARDS


def peers_part_key(ticker: str) -> str:
    """The part key that holds ``ticker``'s detail: ``peers-`` and its shard as three hex digits (``peers-13f``)."""
    return f"{PEERS_PART_PREFIX}{peers_shard(ticker):03x}"


def detail_parts(payload: dict) -> dict[str, dict]:
    """``{key: part}`` for the run's detail envelopes; empty when no company was profiled.

    A peers part is ``{"tickers": {TICKER: {"peers": [...], "graph": {...}, "profile": {...}}}}`` for every company
    and every focal ticker of the run (a company with no peer list has ``peers: []``); a shard no ticker falls into
    has no part.
    """
    from .graph_layout import ego_layout
    payload = payload or {}
    companies = payload.get("companies") or []
    if not companies:
        return {}
    peers = payload.get("peers") or {}
    profiles = {c["ticker"]: {k: c.get(k) for k in _PROFILE_KEYS} for c in companies if c.get("ticker")}
    parts: dict[str, dict] = {THEMES_PART: {"theme_catalog": payload.get("theme_catalog")}}
    for ticker in sorted(set(profiles) | set(peers)):
        rows = peers.get(ticker) or []
        shard = parts.setdefault(peers_part_key(ticker), {"tickers": {}})
        shard["tickers"][ticker] = {"peers": rows, "graph": ego_layout(ticker, rows), "profile": profiles.get(ticker)}
    return parts


# What stands around the rows on v1's page: the page and v2's ``rel-head`` part (``v2_split``) read the same text.
SUB = "Business similarity from 10-K Item 1 / 20-F Item 4 — not price, not supply chain"


def sync_text(payload: dict) -> str:
    # #392: no run that scored a name means no data date, never "now".
    return _friendly(payload.get("as_of")) if payload.get("as_of") and payload.get("n") else "no run yet"


def run_writer(payload: dict) -> str | None:
    """``provider/model`` of the run; a company another writer profiled wears that writer's name."""
    return "/".join((payload.get("writer") or {}).get(k) or "" for k in ("provider", "model")) or None


def board_filters() -> dict:
    return filters_meta("relatedness", earnings_mode="filter", facets=["index", "mc", "gics", "earnings"])


def help_body(payload: dict) -> str:
    """The "What am I looking at?" paragraph, as HTML."""
    n, model = payload.get("n") or 0, _html.escape(str(payload.get("model") or ""))
    return ("Each company's profile is the SEC reading service's answer for its latest 10-K, 20-F or 40-F: what it "
            "sells, to whom, its customers and suppliers, its value-chain role. Relatedness measures "
            "<b>similar business</b>, not co-movement (see Co-movement) or trading links "
            f"(see Value Chain). {n:,} companies · model <b>{model}</b>. This board calls no model itself. Its "
            "<b>Fetch</b> has no button: it is the <b>weekly Sunday run</b>, which rescores every pair "
            "from the service's newest answers; <b>Refresh</b> rebuilds the board from "
            f"the stored profiles and scores with no network call. A pair's score is {config.W_DO:g} × how alike the "
            f"two business descriptions read (local embeddings, the wording common to all companies taken out first) "
            f"+ {config.W_CHAIN:g} × the customer and supplier types and names they share "
            f"+ {config.W_STRUCT:g} × matching structure "
            f"({', '.join(f.replace('_', ' ') for f in STRUCT_FIELDS)}). Each "
            f"company shows its top {config.TOP_PEERS} peers — the first {config.VISIBLE_PEERS} open with the board "
            "and the rest on the button under them; "
            + ("the percentile ranks a peer among every pair compared."
               if payload.get("similarity") == "embedding" else
               "on the shared-tag fallback the percentile ranks a peer among the pairs that share a tag."))


MODULE = "module_relatedness"
# The per-ticker peer list the board fetches (#383 K10 + the 35 MB page, coordinator PR #919 §8): the served page
# holds no peer row, so it stays small; app/dashboard.py serves the files ``runners`` writes.
PEERS_URL = "/api/relatedness/peers/"


def render_relatedness_dashboard(payload: dict) -> str:
    """The one-file page: every company and every peer list inlined, so it boots with no fetch (tests, guards)."""
    return _render(payload, inline=True)[0]


def render_relatedness_board(payload: dict) -> tuple[str, dict | None]:
    """The served page and its K10 payload (``_embed_companies``: the default view, #1760), or ``None`` when no
    company was profiled.

    The HTML holds no company and no peer: it fetches the companies from ``/view/module_relatedness/payload.json``
    and each focal ticker's peers from ``PEERS_URL`` on pick. With no company the empty message needs no fetch.
    """
    return _render(payload, inline=False)


def _render(payload: dict, inline: bool) -> tuple[str, dict | None]:
    payload = payload or {}
    companies = payload.get("companies") or []
    peers = payload.get("peers") or {}
    body = f"""
  <div class="banner">{_summary_html(payload)}</div>
  <div class="controls">
    <div class="frow">
      <label class="flbl" for="q">Search</label>
      <input type="text" id="q" placeholder="Search ticker or name…" oninput="onQuery()" aria-label="Search ticker or name" spellcheck="false" autocomplete="off">
      <span class="count" id="count" aria-live="polite"></span>
    </div>
  </div>
  {filters_bar_html("rc-filters")}
  <div class="controls">
    <div class="frow pick">
      <span class="flbl" id="ticker-combo-label">Ticker</span>
      {combobox_html("ticker-combo", "ticker-combo-label", "Search ticker or name")}
    </div>
  </div>
  <div class="panel">
    <h2 id="panel-title">Most related to</h2>
    <div class="pct" id="meta"></div>
    <div id="peers" aria-live="polite"></div>
  </div>"""

    JS = PAYLOAD_JS + r"""
var MOD = __MOD__;
var BOOT = __BOOT__;
var PEERS_URL = __PEERS_URL__;
var DATA = [];
var PEERS = {};
var LOADING = {};
var INLINE = false;
var META = __META__;
var WRITER = __WRITER__;
var QUERY = "";
var FOCAL = null;
var VISIBLE = __VISIBLE__;
var EXPANDED = false;
var RCF = null;
var BY = {};
// The shared filter bar (rc_filters, #383 C1b) plus the board's own search box narrow the focal picker.
function pass(c){
  if(RCF && !RCF.pass(c)) return false;
  if(QUERY){
    var q = QUERY.toLowerCase();
    // the ticker, the name, and the company's other share classes (#3053: "BRK-B" finds the BRK-A row)
    var words = [c.ticker, c.name].concat(c.also || []);
    if(!words.some(function(s){ return (s||"").toLowerCase().indexOf(q) >= 0; })) return false;
  }
  return true;
}
function onQuery(){
  QUERY = (document.getElementById("q").value || "").trim();
  render();
}
function onFocal(ticker){
  // A new company opens short again (#1568).
  if(ticker && ticker !== FOCAL) EXPANDED = false;
  if(ticker) FOCAL = ticker;
  render();
}
function showAllPeers(){
  EXPANDED = true;
  render();
}
function rebuildOptions(){
  var vis = DATA.filter(pass);
  if(!vis.some(function(c){ return c.ticker === FOCAL; })){
    FOCAL = vis.length ? vis[0].ticker : null;
  }
  var input = document.getElementById("ticker-combo");
  if(input){
    var item = vis.filter(function(c){ return c.ticker === FOCAL; })[0] || null;
    input.value = item ? item.ticker + " — " + (item.name || item.ticker) : "";
  }
  document.getElementById("count").textContent = vis.length + " names";
}
function tags(list){ return (list||[]).map(function(t){ return '<span class="tag">'+rcEsc(t)+'</span>'; }).join(""); }
function fmtMove(p){
  if(!p.move) return "";
  var parts = [];
  [1,3,5,10].forEach(function(n){
    var v = p.move[String(n)];
    if(v == null) return;
    parts.push(n + 'd ' + Number(v).toFixed(2));
  });
  if(!parts.length) return "";
  var line = 'move  ' + parts.join('   ');
  if(p.beyond_spy != null){
    line += '     beyond SPY ' + Number(p.beyond_spy).toFixed(2) + ' (__BEYOND_H__d)';
  }
  return '<div class="prow-move">' + line + '</div>';
}
function staleBadge(t){
  return ((BY[t] && BY[t].stale) ? '<span class="badge-stale" title="Profiled under an older model/prompt; refreshes on the next run">stale</span>' : "") + writerBadge(t);
}
// Mixed writers (11 Nov 2026): a profile another writer made stays current; name that writer's model on it.
function writerBadge(t){
  var w = BY[t] && BY[t].writer;
  if(!w || w === WRITER) return "";
  return '<span class="badge-writer" title="Profile written by ' + rcEsc(w) + '">' + rcEsc(w.split("/").pop()) + '</span>';
}
function peerRow(p){
  var name = p.name || "";
  return '<div class="peer">' +
    '<div class="peer-head"><span class="tk">' + rcEsc(p.peer) + '</span>' +
    (name ? '<span class="peer-name"> — ' + rcEsc(name) + '</span>' : '') + staleBadge(p.peer) + '</div>' +
    rcWatchRow(p.peer) +
    '<div class="pct">' + Number(p.score||0).toFixed(2) + ' · p' + p.percentile +
      (p.n_shared != null ? ' · ' + p.n_shared + ' shared' : '') + '</div>' +
    fmtMove(p) +
    '<div class="tags">' + tags(p.shared) + '</div>' +
    '</div>';
}
function render(){
  rebuildOptions();
  var meta = document.getElementById("meta");
  var panel = document.getElementById("panel-title");
  var body = document.getElementById("peers");
  if(!FOCAL){
    meta.textContent = "";
    panel.textContent = "Most related to";
    body.innerHTML = '<div class="empty">' + (DATA.length
      ? "No companies match the current filters."
      : "No profiles yet. The weekly Sunday run (RC-Relatedness-OffPeak) copies them from the SEC service.") + '</div>';
    return;
  }
  var c = BY[FOCAL] || {};
  panel.innerHTML = "Most related to " + rcEsc(FOCAL) +
    (c.name ? ' <span class="nm">— ' + rcEsc(c.name) + '</span>' : "") + staleBadge(FOCAL) + rcWatchButtons(FOCAL);
  meta.textContent =
    (c.sector || "") + (c.industry ? " · " + c.industry : "") +
    ((c.also || []).length ? " · also " + c.also.join(", ") : "");
  var list = INLINE ? (PEERS[FOCAL] || []) : PEERS[FOCAL];
  if(list === undefined){ loadPeers(FOCAL); body.innerHTML = '<div class="empty">Loading…</div>'; return; }
  if(list === null){ body.innerHTML = '<div class="empty">The peers did not load. Press Refresh.</div>'; return; }
  if(!list.length){ body.innerHTML = '<div class="empty">No peers.</div>'; return; }
  // Display fold (#1568): the first VISIBLE rows, the rest behind one button.
  var shown = (EXPANDED || list.length <= VISIBLE) ? list : list.slice(0, VISIBLE);
  var html = shown.map(peerRow).join("");
  if(shown.length < list.length){
    html += '<button type="button" class="more" onclick="showAllPeers()">Show all ' + list.length +
      ' related companies (' + (list.length - shown.length) + ' more)</button>';
  }
  body.innerHTML = html;
}
// One small request per focal ticker; the answer is kept, so going back to a ticker costs nothing.
function loadPeers(t){
  if(LOADING[t]) return;
  LOADING[t] = true;
  fetch(PEERS_URL + encodeURIComponent(t), {cache: "no-cache", credentials: "same-origin"})
    .then(function(r){
      if(r.status === 404) return {peers: []};
      if(!r.ok) throw new Error("peers " + r.status);
      return r.json();
    })
    .then(function(d){ PEERS[t] = d.peers || []; }, function(){ PEERS[t] = null; })
    .then(function(){ LOADING[t] = false; if(FOCAL === t) render(); });
}
// The payload's sparse rows (#1760, report._embed_companies) back to the full rows the filter bar reads.
function expandCompanies(data){
  var sets = data.index_sets || [], w = data.writer || null;
  return (data.companies || []).map(function(c){
    return {ticker: c.ticker, name: c.name, sector: c.sector, industry: c.industry,
      market_cap: c.market_cap == null ? null : c.market_cap,
      earnings_date: c.earnings_date == null ? null : c.earnings_date,
      index: c.index_set == null ? [] : (sets[c.index_set] || []),
      gics: c.gics !== undefined ? c.gics : (c.gics_codes ? [c.sector, c.industry].concat(c.gics_codes) : undefined),
      stale: !!c.stale, also: c.also || [], writer: c.writer === undefined ? w : c.writer};
  });
}
function boot(data){
  DATA = expandCompanies(data);
  if(data.peers){ PEERS = data.peers; INLINE = true; }
  BY = {}; DATA.forEach(function(c){ BY[c.ticker] = c; });
  init();
}
function start(){
  if(BOOT){ boot(BOOT); return; }
  document.getElementById("count").textContent = "Loading…";
  rcPayload(MOD).then(boot, function(e){
    document.getElementById("count").textContent = "The board did not load (" + e.message + "). Press Refresh.";
  });
}
function init(){
  RCF = RCFilters.mount({root: "#rc-filters", rows: DATA, meta: META, onChange: function(){ render(); }});
  RCInfo.wire();
  var input = document.getElementById("ticker-combo");
  if(input) RCCombobox.mount({input: input, list: "#ticker-combo-list", rows: DATA, filter: pass, clear: true,
    onPick: function(r){ onFocal(r.ticker); }});
  FOCAL = (DATA[0] || {}).ticker || null;
  render();
}
"""

    embedded = _embed_companies(companies)
    # Inline: the whole board in the page. Served: no row in the page, unless there is none to fetch.
    boot = {**embedded, "peers": peers} if inline else (None if companies else embedded)
    JS = fill(JS, {"__BEYOND_H__": str(int(comov_config.DEFAULT_HORIZON)),
                   "__VISIBLE__": str(int(config.VISIBLE_PEERS)),
                   "__MOD__": script_json(MODULE),
                   "__BOOT__": script_json(boot),
                   "__PEERS_URL__": script_json(PEERS_URL),
                   "__WRITER__": script_json(run_writer(payload)),
                   "__META__": script_json(board_filters())})

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Relatedness</title>
<style>{CSS}</style>
{FILTERS_CSS}
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div>
      <h1>Relatedness</h1>
      <div class="sub">{SUB}</div>
    </div>
    <div class="sync">Last sync: {_html.escape(sync_text(payload))}</div>
  </div>
  {provider_health_html(payload.get("provider_health"))}
  {help_html(help_body(payload))}
  
  {body}
</div>
<script>{FILTERS_JS}</script>
{watchlist_html("relatedness")}
<script>{JS}
start();
</script>
</body>
</html>
"""
    return page, (None if inline or not companies else embedded)
