/** Fundamentals' page texts outside the table (plan step 5: rows W2-W4, W14, W15, W18, W19), as pure functions.
 *
 * Every sentence is v1's (`module_fundamentals/report.py`, `core/reporting_common.py`, `core/scan_quality.py`),
 * ported from the HTML builders with the markup taken out. The inputs are the `fund-head` part (the run payload
 * without its row lists), one payload row, or its `fund-countries` entry. Nothing is recomputed.
 */
import { dayText } from '../format/format';
import { usd } from './select';

type Obj = Record<string, unknown>;

function obj(v: unknown): Obj {
  return typeof v === 'object' && v !== null && !Array.isArray(v) ? (v as Obj) : {};
}
function int(v: unknown): number {
  return typeof v === 'number' && Number.isFinite(v) ? Math.trunc(v) : 0;
}
/** v1 `_fmt_int`: `0` for none, grouped thousands otherwise. */
function fmtInt(v: unknown): string {
  return v === null || v === undefined ? '0' : Math.trunc(Number(v)).toLocaleString('en-US');
}

// ── States (W18): v1's sentences ──
export const LOADING_TEXT = 'Loading the scan…';
export const NO_MATCH_TEXT = 'No names matched the rules.';
export const NO_FILTER_MATCH_TEXT = 'No names match the current filters.';
/** Over the list when a slider moved and `fund-matrix` is missing or refused (#2176 L19). */
export const NO_LIVE_FUNNEL_TEXT = 'Live funnel did not load: the list stays as scanned';
export const NO_TURN_TEXT = 'No turnaround list yet: run a Fetch.';
export const PRE_V6_TEXT = 'Scored before v6 (data-health gates and the rule toggles). Run a Fetch to rescore.';
/** v1's did-not-load line without its "Press Refresh." (W18: v2 has no Refresh press). */
export function didNotLoadText(detail: string): string {
  return `The scan did not load (${detail}).`;
}
// `fund-head.scorer_version` is the version the scorer runs now; a head from before that key falls back to this
// mirror of `module_fundamentals/config.py` SELECTION_VERSION.
export const SELECTION_VERSION = '17';
export function preV6(head: Obj | null): boolean {
  return head !== null && head.selection_version !== (head.scorer_version ?? SELECTION_VERSION);
}
/** v1 `no_data_hint`: what to do next; empty when the message already says it. */
function noDataHint(reason: string): string {
  if (['no_universe_stored', 'universe_loading', 'no_scan_stored'].includes(reason)) return '';
  return 'Run Fetch again once the price source is reachable; the demo fixture is not shown for real runs.';
}
/** v1's no-data text (message, then the hint), or null when the run has data. */
export function noDataText(head: Obj | null): string | null {
  if (!head?.no_data) return null;
  const hint = noDataHint(String(head.no_data_reason ?? ''));
  return `${String(head.no_data_message || 'No data.')}${hint ? ` ${hint}` : ''}`;
}

export const TURN_NOTE =
  'Fiscal year FY0 against FY-1, market cap $300M-$5B. Selected: at least 2 of the 3 signals, no one-off flag, ' +
  'FY0 EBIT margin at or above -30%. Pool: enough signals, but flagged or under the floor. Momentum is not read.';
export function poolButton(shown: boolean, n: number): string {
  return `${shown ? 'Hide' : 'Show'} the pool (${n})`;  // v1 report.py:746-747
}

// ── SCAN panel (W2) ──
/** v1 `regime_parts`: the label and the momentum phrase; `None` is unknown, never RISK-ON. */
export function regime(r: unknown): { label: string; momentum: string; tone: 'pos' | 'neg' | 'neutral' } {
  if (r === 'RISK-ON') return { label: 'RISK-ON', momentum: 'momentum in its favor', tone: 'pos' };
  if (r === 'RISK-OFF') return { label: 'RISK-OFF', momentum: 'momentum against it', tone: 'neg' };
  return { label: '—', momentum: 'momentum unknown (no SPY trend)', tone: 'neutral' };
}
/** v1's two banner tiles, in v1's order; a missing value is "—" and keeps its place. */
export function scanTiles(head: Obj | null): Array<{ label: string; value: string; comparison: string }> {
  const n = (v: unknown) => (typeof v === 'number' ? String(v) : '—');
  return [
    { label: 'Universe', value: n(head?.universe_total), comparison: 'US-listed · all caps' },
    { label: 'DISTORTED', value: n(head?.distorted_count), comparison: 'manual review' },
  ];
}

// ── Problems first (W3) and the summary prose for the fold (W4), split from v1 `_summary_html` ──
const HEALTH_DROPS: Array<[string, string]> = [
  ['sector_excluded', 'Financial Services / Real Estate'],
  ['edgar_fetch_failed', 'EDGAR read failed'],
  ['stale_annual', 'stale annual report'],
  ['annual_not_in_sec_data', 'annual report filed, figures not in SEC data'],
  ['ro40_barrier', 'Rule of 40 above 150'],
];
const PROVIDER_NAMES: Record<string, string> = { unusual_whales: 'Unusual Whales', yfinance: 'Yahoo Finance', ibkr: 'Interactive Brokers' };
// shortcut: mirrors config.CORPORATE_EVENT_CHECK_MAX_AGE_DAYS and pipeline.NON_USD_DROP.
const EVENT_CHECK_DAYS = 7;
const NON_USD_DROP = 'non_usd_currency';

/** v1 `provider_health_html` as text; null on a clean run. */
function providerHealth(health: unknown): string | null {
  const h = obj(health);
  const failed = int(h.failed);
  const auth = h.auth_error ? obj(h.auth_error) : null;
  if (failed <= 0 && !auth) return null;
  const provider = String(h.provider || 'unusual_whales');
  const name = PROVIDER_NAMES[provider] ?? provider;
  const parts: string[] = [];
  if (auth && provider === 'unusual_whales')
    parts.push(`Unusual Whales rejected the API key (HTTP ${String(auth.status ?? '?')}) — check UNUSUAL_WHALES_API_KEY in .env.`);
  else if (auth) parts.push(`${name} rejected the request (HTTP ${String(auth.status ?? '?')}).`);
  if (failed > 0) {
    let line = `${failed} of ${int(h.calls) || failed} ${name} calls failed`;
    const first = Array.isArray(h.failures) ? obj(h.failures[0]) : {};
    if (Object.keys(first).length) line += ` (e.g. ${String(first.endpoint ?? '')}: ${String(first.status || first.error || 'error')})`;
    parts.push(`${line}.`);
  }
  return `Data incomplete. ${parts.join(' ')} This board may be missing rows — run Fetch again later.`;
}

/** The amber lines, in v1's order: provider health, prices behind, SPY behind, IFRS, SPY missing, event blind
 * spots, non-USD. An empty list means the "all good" line. */
export function problems(head: Obj | null): string[] {
  if (head === null) return [];
  const s = obj(head.summary);
  const dq = obj(head.data_quality);
  const out: string[] = [];
  const health = providerHealth(head.provider_health);
  if (health) out.push(health);
  const stale = int(s.stale_ohlc);
  if (stale || s.spy_stale) {
    const bits = [...(stale ? [`${fmtInt(stale)} tickers`] : []), ...(s.spy_stale ? ['SPY'] : [])];
    out.push(`Prices store behind (no bar of the latest session; last stored bars used): ${bits.join(' + ')}.`);
  }
  if (s.spy_behind)
    out.push(`Prices behind: the 6-month RS is scored as of SPY's ${String(s.spy_behind)} session (the store has no bar of the latest one).`);
  if (s.ifrs_quality_unjudged)
    out.push(`Quality not judged for ${fmtInt(s.ifrs_quality_unjudged)} IFRS filers (a Quality input, usually debt, is not read).`);
  if (s.spy_missing)
    out.push('SPY has no bar of the latest session: the 6-month RS rule is unknown, so no name passes Momentum on this Fetch.');
  const [filings, cik, staleSub] = [int(dq.no_submissions), int(dq.no_cik), int(dq.stale_submissions)];
  if (filings || cik || staleSub) {
    const shown = s.top_n ? ` of the ${fmtInt(s.top_n)} shown` : '';
    const parts = [
      ...(filings ? [`${fmtInt(filings)} with no filings on record`] : []),
      ...(cik ? [`${fmtInt(cik)} with no CIK`] : []),
      ...(staleSub ? [`${fmtInt(staleSub)} with an 8-K list not checked in the last ${EVENT_CHECK_DAYS} days`] : []),
    ];
    out.push(`No corporate-event check${shown}: ${parts.join(' · ')} (a card without an amber event line is not proven event-free for these).`);
  }
  const nonUsd = int(obj(dq.dropped)[NON_USD_DROP]);
  const units = Array.isArray(dq.non_usd_units) ? dq.non_usd_units.map(String).join(', ') : '';
  if (nonUsd)
    out.push(`${fmtInt(nonUsd)} ${nonUsd === 1 ? 'name reports' : 'names report'} in a currency other than USD and could not be scored${units ? ` (${units})` : ''}.`);
  else if (!int(dq.non_usd_measured))
    out.push('Reporting currency not measured yet: no re-extraction has run since the measure landed, so no filer\'s currency has been read (#52).');
  return out;
}
export const ALL_GOOD_TEXT = 'No data problem on this scan.';

/** The summary's remaining prose (regime, universe, layers, eliminated, DISTORTED), for the fold. */
export function summaryProse(head: Obj | null): string {
  const h: Obj = head ?? {};
  const s: Obj = Object.keys(obj(h.summary)).length
    ? obj(h.summary)
    : { regime: h.regime, filtered_universe: h.universe_total, passing: h.passing, distorted_count: h.distorted_count };
  const r = regime(s.regime);
  const price = typeof s.spy_price === 'number' ? s.spy_price : null;
  const sma = typeof s.spy_sma200 === 'number' ? s.spy_sma200 : null;
  const f0 = (v: number) => v.toLocaleString('en-US', { maximumFractionDigits: 0 });
  const spy = price !== null && sma !== null ? ` (SPY ${f0(price)} ${price > sma ? '>' : '<'} 200DMA ${f0(sma)})` : '';
  const m3 = typeof s.spy_3m_return === 'number' ? ` SPY 3mo ${s.spy_3m_return >= 0 ? '+' : ''}${(s.spy_3m_return * 100).toFixed(1)}%.` : '';
  const elim: string[] = [];
  if (s.out_of_universe !== null && s.out_of_universe !== undefined) elim.push(`out-of-universe ${fmtInt(s.out_of_universe)}`);
  if (s.data_short !== null && s.data_short !== undefined) elim.push(`no or stale bars ${fmtInt(s.data_short)}`); // #2176 L4
  if (s.no_edgar) elim.push(`no EDGAR ${fmtInt(s.no_edgar)}`);
  const drops = obj(s.health_drops);
  // The sector line names the run's own cut (live-funnel PR 5); an older payload has none and keeps both names.
  const cut = Array.isArray(s.excluded_sectors) ? s.excluded_sectors.map(String).join(' / ') : null;
  for (const [k, text] of HEALTH_DROPS) if (drops[k]) elim.push(`${k === 'sector_excluded' && cut ? cut : text} ${fmtInt(drops[k])}`);
  if (s.momentum_only) elim.push(`Momentum only (no Rule of 40 or Quality pass) ${fmtInt(s.momentum_only)}`);
  if (s.hygiene !== null && s.hygiene !== undefined) elim.push(`liquidity filter (price, dollar volume) ${fmtInt(s.hygiene)}`);
  const passing = obj(s.passing);
  return (
    `Regime ${r.label}${spy} — ${r.momentum}. ${fmtInt(s.filtered_universe)} stocks in the filtered universe; ` +
    `${fmtInt(passing.rule_of_40)} pass the Rule of 40. Layer 1: three quality-growth methods (Rule of 40 / Quality / ` +
    `Momentum) filter. Layer 2: survivors ranked by rules passed, then Rule of 40; DISTORTED last at an equal count. ` +
    `Strongest ${fmtInt(s.top_n)} names.${m3}${elim.length ? ` Eliminated: ${elim.join(' · ')}.` : ''}` +
    (s.distorted_count ? ` [DISTORTED] ${fmtInt(s.distorted_count)}.` : '')
  );
}

/** v1 `_geo_summary_html` as text; null when no card has a country block. */
export function countrySummary(head: Obj | null): string | null {
  const g = obj(head?.country_summary);
  if (!g.companies) return null;
  const nc = (
    [
      ['no_compustat', 'with no Compustat row'],
      ['region', 'regions'],
      ['state', 'US states'],
      ['no_peer', "filer's own labels"],
    ] as const
  )
    .filter(([k]) => g[k])
    .map(([k, label]) => `${fmtInt(g[k])} ${label}`);
  return (
    `Revenue by country: ${fmtInt(g.companies)} companies, ${fmtInt(g.areas)} areas; ${fmtInt(g.agree)} of ` +
    `${fmtInt(g.compared)} countries within 2% of Compustat` +
    (g.regions_compared ? `; ${fmtInt(g.regions_agree)} of ${fmtInt(g.regions_compared)} regions` : '') +
    (nc.length ? `; not compared: ${nc.join(', ')}` : '') +
    '.'
  );
}

/** v1 `funnel_panel_html`'s rows as text: label, signed count, "by design" / "needs a look", the names. */
export function funnelRows(steps: unknown): Array<{ label: string; count: string; note: string; names: string }> {
  if (!Array.isArray(steps)) return [];
  return steps.map(obj).map((st) => {
    const drop = st.kind === 'drop';
    const tickers = Array.isArray(st.tickers) ? st.tickers.map(String) : [];
    const more = int(st.count) - tickers.length;
    return {
      label: String(st.label ?? ''),
      count: `${drop ? '−' : ''}${String(st.count ?? '')}`,
      note: drop ? (st.by_design ? 'by design' : 'needs a look') : '',
      names: tickers.length ? `${tickers.join(', ')}${more > 0 ? ` and ${more} more` : ''}` : '',
    };
  });
}

/** The header provenance line from the payload's own keys (v1 `universe_provenance_html`, old-store form). */
export function provenance(head: Obj | null): string | null {
  const by = head?.universe_refreshed_by;
  const partial = head?.universe_partial ? ' · partial fetch' : '';
  if (!by) return partial ? `Universe${partial}` : null;
  const ms = Date.parse(String(head?.universe_generated_at ?? ''));
  const ts = Number.isFinite(ms)
    ? `${new Date(ms).toLocaleString('en-US', { month: 'short', day: '2-digit', year: 'numeric', timeZone: 'UTC' })} ` +
      `${new Date(ms).toISOString().slice(11, 16)} UTC`
    : String(head?.universe_generated_at ?? '');
  return `Universe refreshed by ${String(by)}${ts ? ` · ${ts}` : ''}${partial}`;
}

export const SUB_LINE = 'Rule of 40 · Quality · Momentum — quality-growth scan';
export const PRICE_LINE = 'Price: the prices layer (daily bars) · No SA confirmation';
export const DISCLAIMER = 'For information only, not financial advice.';

/** v1's help text, whole (FU2; avo 22 Dec 2026: "eksiksiz taşıma"). */
export function helpText(head: Obj | null): string {
  const from = head?.statements_source === 'layer'
    ? 'SEC company facts in the fundamentals layer, re-read on each filing day'
    : 'SEC EDGAR';
  return (
    'A quality-growth scan of US-listed stocks through three methods: the Rule of 40 (revenue growth plus margin), ' +
    'Quality and Momentum. Tick the rules a card must pass; DISTORTED rows have figures that need a manual look. ' +
    `Statements come from ${from}, prices from the prices layer (daily bars). ` +
    "Fetch runs the scan and stores the scores. Refresh shows the last Fetch's stored result with no network call and " +
    'no re-scoring. ' +
    "Countries on a card: the newest annual report's revenue by country, beside Compustat's figure for the same " +
    'country and fiscal year (✓ within 2%); a region beside Compustat\'s one region code for it (Americas marked ' +
    'weaker evidence; Asia Pacific and EMEA not compared).'
  );
}

// ── Footer (W19, avo D6 = A) ──
/** v1 `statements_foot`. */
export function statementsFoot(head: Obj | null): string {
  return head?.statements_source === 'layer' ? 'SEC company facts (10-K + 10-Q), the fundamentals layer' : 'SEC EDGAR (10-K + 10-Q)';
}
const DAY = 864e5;
/** `N of C names · Fundamentals: <statements_foot> · as of <date> · <age> · build <run_id, 8> · <disclaimer>` (v1's
 * footer keeps the disclaimer in view). The date is the
 * data's day (`data_asof`), never the envelope's `built_at` (`core/v2_envelope.py`). */
export function fundFooter(a: { shown: number; total: number; head: Obj | null; asof: string | null; nowMs: number; runId: string }): string {
  const ms = a.asof ? Date.parse(a.asof) : NaN;
  let when = 'as of unknown';
  if (Number.isFinite(ms)) {
    const days = Math.max(0, Math.floor((a.nowMs - ms) / DAY));
    when = `as of ${dayText(ms, a.nowMs)} · ${days === 0 ? 'today' : days === 1 ? '1 day ago' : `${days} days ago`}`;
  }
  return `${a.shown} of ${a.total} names · Fundamentals: ${statementsFoot(a.head)} · ${when} · build ${a.runId.slice(0, 8)} · ${DISCLAIMER}`;
}

// ── Detail rail (W14, W15) ──
/** v1's note on what the Relatedness profiles send (#867), the help's last paragraph. */
export const FILING_NOTES_TEXT =
  'Filing notes sent to the LLM (Relatedness profiles): the segment note (SegmentReportingDisclosureTextBlock) and the ' +
  'concentration note (ConcentrationRiskDisclosureTextBlock) of the newest annual report, read from filing_note, parts ' +
  'joined in document order, go whole, no cap; the largest measured segment note is 64,294 characters (15 Nov 2026).';

export const RAIL_SECTIONS = ['Gates', 'Period and statements', 'Countries', 'Events and audit', 'Badges'] as const;
export const RULE_LINES = 3; // avo D5 = B: three rule lines, then "Show all rules"

/** v1 `qualityAsOf(c, true)`: "trailing year to …" / "fiscal year to …"; "" when none is known. */
export function qualityAsOf(c: Obj): string {
  const ttm = c.quality_basis === 'TTM' && c.quality_period_end;
  const end = ttm ? c.quality_period_end : c.quality_period_end || c.anchor_period_end;
  if (!end) return '';
  return `${ttm ? 'trailing year to ' : 'fiscal year to '}${String(end)}`;
}
/** v1 `fmtVal`: a rule's actual value by its unit. */
export function fmtVal(unit: unknown, v: unknown): string {
  if (v === null || v === undefined) return 'N/A';
  const n = Number(v);
  if (unit === 'pct') return `${(n * 100).toFixed(1)}%`;
  if (unit === 'pct_high') return `${(n * 100).toFixed(1)}% of high`;
  if (unit === 'ratio') return `${n.toFixed(2)}×`;
  if (unit === 'pp') return `${n >= 0 ? '+' : ''}${(n * 100).toFixed(1)} pp`;
  if (unit === 'pts') return n.toFixed(1);
  if (unit === 'bool') return v ? 'Yes' : 'No';
  return String(v);
}
export function ruleMark(passed: unknown): '✓' | '✗' | '?' {
  return passed === true ? '✓' : passed === false ? '✗' : '?';
}

/** v1's card lines: the 8-K items (only when there are items) and the SEC statements (only on the layer). */
export function eventLine(c: Obj): string | null {
  const ev = obj(c.corporate_event);
  const items = Array.isArray(ev.items) ? ev.items.map(String) : [];
  if (!items.length) return null;
  return `8-K items ${items.join(' · ')}${ev.last_filing_date ? ` ${String(ev.last_filing_date)}` : ''}`;
}
export function statementsLine(c: Obj): string | null {
  const st = obj(c.statements);
  if (st.source !== 'layer' || !(st.filed || st.read)) return null;
  return `SEC statements${st.filed ? ` filed ${String(st.filed)}` : ''}${st.filed && st.read ? ',' : ''}${st.read ? ` read ${String(st.read)}` : ''}`;
}
const AUDIT_LABEL: Record<string, string> = { restatement: 'Restatement', late_filing: 'Late filing', officer_change: 'CEO/CFO change' };
export const EVENT_TITLE = 'Corporate event: an 8-K item that breaks the comparability of the fundamentals';
export const AUDIT_TITLE = 'Audit Analytics; the feed runs about two months behind';
/** v1's audit badges (one per kind, its newest month) and at most six event lines. */
export function auditLines(c: Obj): { badges: string[]; events: string[] } {
  const au = Array.isArray(c.audit) ? c.audit.map(obj) : [];
  const kinds: string[] = [];
  for (const e of au) if (!kinds.includes(String(e.kind))) kinds.push(String(e.kind));
  return {
    badges: kinds.map((k) => `${AUDIT_LABEL[k] ?? k} · ${String(au.find((e) => String(e.kind) === k)?.date).slice(0, 7)}`),
    events: au.slice(0, 6).map((e) => {
      const flags = Array.isArray(e.flags) ? e.flags.map(String) : [];
      return `${String(e.date ?? '')} ${String(e.form ?? '')}${e.action ? ` ${String(e.action)}` : ''}${flags.length ? ` (${flags.join(', ')})` : ''}`;
    }),
  };
}

// Countries (W12, W14): v1's `money`, `geoMark`, the sub-line and the note.
const CUR: Record<string, string> = { USD: '$', EUR: '€', GBP: '£', JPY: '¥', TRY: '₺', CNY: 'CN¥', CAD: 'C$', AUD: 'A$', HKD: 'HK$', INR: '₹', KRW: '₩' };
/** v1 `money(unit, v)`: each row's own currency symbol, or the code and a space. */
export function money(unit: string, v: unknown): string {
  if (v === null || v === undefined) return '—';
  return usd(Number(v), CUR[unit] ?? `${unit} `);
}
const GEO_WHY: Record<string, string> = { no_compustat: 'no row', region: 'region', state: 'US state', no_peer: 'no peer' };
// v1 `GEO_TIP`: why a row was not compared, as the Difference cell's tooltip.
const GEO_TIP: Record<string, string> = {
  no_compustat: 'Compustat has no single-area row of this year (another code or a multi-area segment)',
  region: 'Not compared: Compustat has no one region code for this label (Asia Pacific, EMEA)',
  state: 'A US state: part of the United States',
  no_peer: "The filer's own label: no Compustat row can match it",
};
/** v1's tooltip on a region's Compustat cell: what the figure is made of; undefined where it is one row. */
export function compustatTip(r: Obj): string | undefined {
  const from = Array.isArray(r.compustat_countries) ? r.compustat_countries.map(String) : [];
  return from.length ? `Its region code plus its own rows for ${from.join(', ')}` : undefined;
}
/** v1's tooltip on a not-compared Difference cell; undefined on a compared one. */
export function geoTip(r: Obj): string | undefined {
  return r.kind === 'agree' || r.kind === 'differ' ? undefined : GEO_TIP[String(r.kind)];
}
/** v1 `geoMark` as text and its class: agree / near / far / not compared. */
export function geoMark(r: Obj): { text: string; kind: 'agree' | 'near' | 'far' | 'nc' } {
  const diff = typeof r.diff === 'number' ? r.diff : null;
  if (r.kind === 'agree') return { text: `✓${diff === null ? '' : ` ${(diff * 100).toFixed(1)}%`}`, kind: 'agree' };
  if (r.kind === 'differ')
    return {
      text: diff === null ? '—' : `${diff >= 0 ? '+' : ''}${(diff * 100).toFixed(1)}%`,
      kind: diff !== null && Math.abs(diff) <= 0.1 ? 'near' : 'far',
    };
  return { text: GEO_WHY[String(r.kind)] ?? '—', kind: 'nc' };
}
export const WEAK_TITLE =
  'Weaker evidence: 75% of the pairs for this label agreed within 2% when measured, against about 90% for the other regions';
export function countriesSub(g: Obj): string {
  const sm = obj(g.summary);
  const nc = (
    [
      ['no_compustat', 'no Compustat row'],
      ['region', 'regions'],
      ['state', 'US states'],
      ['no_peer', "filer's own"],
    ] as const
  )
    .filter(([k]) => sm[k])
    .map(([k, l]) => `${Number(sm[k])} ${l}`);
  return (
    `fiscal year to ${String(g.period_end)} · ${Number(sm.areas)} areas · ${Number(sm.agree)} of ${Number(sm.compared)} ` +
    'countries within 2% of Compustat' +
    (sm.regions_compared ? ` · ${Number(sm.regions_agree)} of ${Number(sm.regions_compared)} regions` : '') +
    (nc.length ? ` · not compared: ${nc.join(', ')}` : '')
  );
}
export const COUNTRIES_NOTE =
  'Annual report: the inline XBRL of the newest 10-K or 20-F. Compustat: its segment of that fiscal year that covers ' +
  'this one country, or for a region its one region code plus its own rows for countries inside that region we do ' +
  'not list (Americas: weaker evidence). ✓ within 2%. Asia Pacific and EMEA are not compared: Compustat has no one ' +
  'code for them.';
