/** Swing Potential's side of the screener kit without React (`kit.ts`; Swing plan steps 3 to 5): what the worker adds
 * to a row, and the page's texts and figures as pure functions. The parts are `SwingParts.tsx`.
 *
 * Every rule and sentence is v1's (`module_swing_potential/report.py`: `cardHtml`, `setRR`, `fmtVal`, `openGate`,
 * `_summary_html`), ported with the markup taken out. The inputs are a payload row, its rules from the row's own
 * `swing-gates-<nnn>` part, and the `swing-head` part. Nothing the scan computed is computed again.
 */
import type { ColumnSpec, PriceCell, Row, Value } from '../board/envelope';
import { providerHealth } from '../board/health';
import type { RuleChips, RuleState } from './filters';
import type { DataKit, Payload, WideColumn } from './kit';
import { didNotLoadText, DISCLAIMER, fmtInt, int, obj, regime, ruleMark, whenText, type ScanTile } from './scan';
import { num, pts, screenerText, SECTOR_COLUMN, strings, value } from './select';

// ── The rows ──
export const METHODS = ['minervini', 'weinstein', 'qullamaggie'] as const;
export type Method = (typeof METHODS)[number];
const METHOD_NAMES: Record<Method, string> = { minervini: 'Minervini', weinstein: 'Weinstein', qullamaggie: 'Qullamaggie' };

type Gate = { passed?: boolean; score?: unknown };
type Rule = { id?: unknown; label?: unknown; threshold?: unknown; unit?: unknown; actual?: unknown; passed?: boolean | null };

function gateOf(c: Payload, k: string): Gate | undefined {
  return obj(c.gates)[k] as Gate | undefined;
}

/** The Methods filter, Minervini ticked at open as v1 (`METHODS`). */
export const SWING_RULES: RuleChips = {
  label: 'Methods',
  chips: METHODS.map((key) => ({ key, label: METHOD_NAMES[key], ticked: key === 'minervini' })),
  about: 'Show only the names that pass every method you tick: Minervini, Weinstein, Qullamaggie. None ticked shows every name.',
};

/** v1 `passMethods`: a ticked method must be in the row's `methods`; a row without that key is never hidden. */
function methodState(c: Payload, k: Method): RuleState {
  return !Array.isArray(c.methods) || c.methods.includes(k) ? 'pass' : 'fail';
}

/** v1's figures on the card's bar: `$` and two decimals, `N/A` for none. */
const dollars = (v: number | null) => (v === null ? 'N/A' : `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
/** v1's signed change: a fraction as `+19.0%`. */
const signed = (v: number) => `${pts(v * 100)}%`;

export type Levels = { stop: number | null; entry: number | null; target: number | null };
export function levelsOf(c: Payload): Levels {
  return { stop: num(c.stop), entry: num(c.entry), target: num(c.target) };
}

/** v1 `setRR`: the target at a reward of `r` times the risk; the scan's own while the slider has not moved. */
export function levelsAt(c: Payload, r: number | null): Levels {
  const at = levelsOf(c);
  if (r === null || at.entry === null || at.stop === null) return at;
  return { ...at, target: at.entry + r * (at.entry - at.stop) };
}

/** Whether v1 draws the slider: only with an R:R, a price and a stop. */
export function hasSlider(c: Payload): boolean {
  return num(c.rr) !== null && num(c.price) !== null && num(c.stop) !== null;
}

const atrPct = (c: Payload) => (num(c.atr) !== null && num(c.price) ? num(c.atr)! / num(c.price)! : null);
function stopDistance(c: Payload): number | null {
  const { stop, entry } = levelsOf(c);
  return stop !== null && entry ? (entry - stop) / entry : null;
}
const share = (v: number | null) => (v === null ? 'N/A' : `${(v * 100).toFixed(1)}%`);
const rsText = (v: unknown) => (num(v) === null ? '—' : `+${Math.round(num(v)!)}`);

/** v1's line under the bar: `(R:R 2.0 · RS +99 · ATR 4.0% · Stop 8.1%)`; `r` is a moved slider's reward. */
export function caption(c: Payload, r: number | null = null): string {
  const rr = r ?? num(c.rr);
  return `(R:R ${rr === null ? 'n/a' : rr.toFixed(1)} · RS ${rsText(c.rs_rating)} · ATR ${share(atrPct(c))} · Stop ${share(stopDistance(c))})`;
}

/** The bar's two end labels and the mark between them; null where the row has no stop or no target. */
export function barOf(at: Levels): { low: number; high: number; value: number | null; lowLabel: string; highLabel: string } | null {
  if (at.stop === null || at.target === null) return null;
  return { low: at.stop, high: at.target, value: at.entry, lowLabel: dollars(at.stop), highLabel: dollars(at.target) };
}
export function levelsLine(at: Levels): string {
  return `Stop ${dollars(at.stop)} · Entry ${dollars(at.entry)} · Target ${dollars(at.target)}`;
}

/** The number a gate column sorts by: the one before the score's slash (`7/8`). */
const passes = (score: unknown) => {
  const n = Number.parseInt(String(score ?? ''), 10);
  return Number.isFinite(n) ? n : null;
};

function rowCells(c: Payload): Row['cells'] {
  const at = levelsOf(c);
  const cells: Row['cells'] = {
    // The table's bar reads the three figures; the cell's own text is what a reader without the drawing gets.
    levels: at.stop === null && at.target === null ? null : [at.stop, at.entry, at.target].map(dollars).join(' · '),
    'title.levels': levelsLine(at),
    stop: at.stop,
    entry: at.entry,
    target: at.target,
    atr_pct: atrPct(c),
    stop_dist: stopDistance(c),
  };
  for (const k of METHODS) {
    const gate = gateOf(c, k);
    cells[k] = passes(gate?.score);
    cells[`score.${k}`] = value(gate?.score);
    cells[`gate.${k}`] = gate === undefined ? null : gate.passed ? 'pass' : 'fail';
  }
  return cells;
}

export const SWING_DATA: DataKit = {
  names: METHOD_NAMES,
  moves: ['change_pct', 'change_1w'],
  detail: {},
  marks: [['ohlc_stale', 'price'], ['price_flag', 'price']],
  railKeys: ['ticker', 'sector', 'industry', 'price', 'entry', 'stop', 'target', 'rr', 'atr', 'rs_rating', 'methods', 'direction_ok',
    'gates', 'gates_part', 'themes', 'index', 'own13f', 'ohlc_stale', 'price_flag'],
  pools: {},
  rowCells,
  factOf: (c) => {
    const ed = c.earnings_date;
    return {
      ticker: typeof c.ticker === 'string' ? c.ticker : '',
      name: typeof c.name === 'string' ? c.name : '',
      index: strings(c.index),
      market_cap: num(c.market_cap),
      gics: Array.isArray(c.gics) ? strings(c.gics) : undefined,
      sector: typeof c.sector === 'string' ? c.sector : undefined,
      industry: typeof c.industry === 'string' ? c.industry : undefined,
      theme_ids: strings(c.theme_ids),
      earnings_date: typeof ed === 'number' || typeof ed === 'string' ? ed : null,
      rules: Object.fromEntries(METHODS.map((k) => [k, methodState(c, k)])),
    };
  },
};

/** The columns 1884 px adds: the sector after the name, the two risk figures after the R:R (W8). */
export const WIDE_COLUMNS: readonly WideColumn[] = [
  SECTOR_COLUMN,
  { key: 'atr_pct', label: 'ATR', kind: 'percent', after: 'rr' },
  { key: 'stop_dist', label: 'Stop dist.', kind: 'percent', after: 'rr' },
];

/** The cell text: v1's signed 1M change and RS; the rest is the shared form. */
export function swingText(column: ColumnSpec, v: Value | PriceCell): string {
  if (column.key === 'change_1m' && typeof v === 'number') return signed(v);
  if (column.key === 'rs_rating' && typeof v === 'number') return rsText(v);
  if (column.key === 'sma50' && typeof v === 'number') return dollars(v);
  if (column.key === 'above_sma50' && typeof v === 'number') return signed(v);
  return screenerText(column, v);
}

// ── The detail rail ──
export const RAIL_SECTIONS = ['Sector', 'Levels', 'Methods', 'Direction', 'Themes and indexes', 'Flags'] as const;

/** v1 `fmtVal`: a rule's actual value by its unit. */
export function fmtVal(unit: unknown, v: unknown): string {
  if (v === null || v === undefined) return 'N/A';
  const n = Number(v);
  if (unit === 'price') return `${n < 0 ? '-' : ''}$${Math.abs(n).toFixed(2)}`;
  if (unit === 'pct') return `${(n * 100).toFixed(1)}%`;
  if (unit === 'pct_high') return `${(n * 100).toFixed(1)}% of high`;
  if (unit === 'ratio') return `${n.toFixed(2)}×`;
  if (unit === 'rating') return n.toFixed(1);
  if (unit === 'diff_price') return `${n >= 0 ? '+' : '-'}$${Math.abs(n).toFixed(2)}`;
  if (unit === 'diff_pct') return signed(n);
  return String(v);
}

/** v1's gate window, one entry per method: title, score with its verdict, and the rule lines with their label,
 * threshold and unit from the head's `gate_spec`. `rules` is null until the row's part is in: then no line shows. */
export function gateBlocks(c: Payload, rules: Payload | null, head: Payload | null): Array<{ key: Method; name: string; passed: boolean; score: string; rules: string[] }> {
  const spec = obj(head?.gate_spec);
  return METHODS.flatMap((key) => {
    const gate = gateOf(c, key);
    if (gate === undefined) return [];
    const list = Array.isArray(rules?.[key]) ? (rules[key] as Rule[]) : [];
    return [{
      key,
      name: String(obj(spec.gates)[key] ?? METHOD_NAMES[key]),
      passed: gate.passed === true,
      score: String(gate.score ?? ''),
      rules: list.map((r) => {
        const meta = obj(obj(spec.rules)[String(r.id)]) as Rule;
        return `${ruleMark(r.passed)} ${String(meta.label || r.label || r.id || '')} · ${String(meta.threshold || r.threshold || '')} · ${fmtVal(meta.unit || r.unit, r.actual)}`;
      }),
    }];
  });
}

/** v1's Direction chip; a row from before `direction_ok` reads its gate. */
export function direction(c: Payload): { text: string; tone: 'pos' | 'neg' | 'amber' } {
  const ok = c.direction_ok ?? gateOf(c, 'direction')?.passed;
  return ok === true ? { text: 'Direction ✓', tone: 'pos' } : ok === false ? { text: 'Direction ✗', tone: 'neg' } : { text: 'Direction ?', tone: 'amber' };
}

const OLD_PRICE_TITLE = 'No bar of the latest session: price and levels are from an older day';
/** v1's two price chips and an ETF's 13F line, each with its tooltip. */
export function flags(c: Payload, head: Payload | null): { chips: Array<{ text: string; title: string }>; holders: { text: string; title: string } | null } {
  const own = obj(c.own13f);
  return {
    chips: [
      ...(c.ohlc_stale ? [{ text: 'Old price', title: OLD_PRICE_TITLE }] : []),
      ...(c.price_flag ? [{ text: 'Check price', title: String(obj(head?.price_flags)[String(c.price_flag)] ?? c.price_flag) }] : []),
    ],
    holders: c.own13f
      ? { text: `13F · ${String(own.holders)} holders · ${String(own.value)}`, title: `13F, quarter ending ${String(own.period)}; no % for an ETF, its units change daily` }
      : null,
  };
}

// ── The SCAN strip, the problems and the fold ──
/** v1 prints the stored figure as it is: `81.51`, and `82.0` for a whole one. */
const avgText = (v: unknown) => (num(v) === null ? '—' : Number.isInteger(v) ? `${v}.0` : String(v));

/** v1's five tiles, in v1's order; a missing count is "—" and keeps its place. */
export function scanTiles(head: Payload | null): ScanTile[] {
  const n = (v: unknown) => (num(v) === null ? '—' : num(v)!.toLocaleString('en-US'));
  const passing = obj(head?.passing);
  const scanned = num(obj(head?.summary).filtered_universe);
  const total = num(head?.universe_total);
  return [
    // An old or no-data payload has no scanned count: the stored universe stands in, as v1.
    scanned !== null && total
      ? { label: 'Scanned universe', value: n(scanned), comparison: `of ${n(total)} stored · US-listed` }
      : { label: 'Scanned universe', value: n(total), comparison: 'US-listed · all caps' },
    { label: 'Minervini', value: n(passing.minervini), comparison: '7 price rules · RS ranks' },
    { label: 'Weinstein', value: n(passing.weinstein), comparison: '5/5 stage 2' },
    { label: 'Qullamaggie', value: n(passing.qullamaggie), comparison: '6/7 breakout' },
    { label: 'Average quality', value: avgText(head?.avg_quality), comparison: '40/30/30 quality' },
  ];
}

/** The amber lines in v1's order: provider health, the stale price cache, SPY without a bar. */
export function problems(head: Payload | null): string[] {
  if (head === null) return [];
  const s = obj(head.summary);
  const health = providerHealth(head.provider_health);
  const stale = int(s.stale_ohlc);
  return [
    ...(health === null ? [] : [health]),
    ...(stale ? [`Stale price cache (refetch failed, last cached bars used): ${fmtInt(stale)} tickers.`] : []),
    ...(s.spy_missing
      ? ["SPY has no bar of the latest session: the RS rating and Weinstein's relative-strength rule are unknown, so no name passes Weinstein on this Fetch."]
      : []),
  ];
}

export const regimeOf = (head: Payload | null) => regime(obj(head?.summary).regime ?? head?.regime);

/** v1 `_summary_html` without its warnings (they are `problems`). */
export function summaryProse(head: Payload | null): string {
  const own = obj(head?.summary);
  const s = Object.keys(own).length ? own : { regime: head?.regime, filtered_universe: head?.universe_total, passing: head?.passing };
  const r = regimeOf(head);
  const [price, average, months] = [num(s.spy_price), num(s.spy_sma200), num(s.spy_3m_return)];
  const f0 = (v: number) => v.toLocaleString('en-US', { maximumFractionDigits: 0 });
  const spy = price !== null && average !== null ? ` (SPY ${f0(price)} ${price > average ? '>' : '<'} 200DMA ${f0(average)})` : '';
  return (
    `Regime ${r.label}${spy} — ${r.momentum}. ${fmtInt(s.filtered_universe)} stocks in the filtered universe; ` +
    `${fmtInt(obj(s.passing).minervini)} pass the Minervini gate. Layer 1: three momentum traders (Minervini Trend / ` +
    `Weinstein Stage 2 / Qullamaggie breakout) filter. Layer 2: survivors ranked by the 40/30/30 quality.` +
    `${s.top_n === undefined ? '' : ` Strongest ${fmtInt(s.top_n)} LONG.`}${months === null ? '' : ` SPY 3mo ${signed(months)}.`}`
  );
}

export function methodology(head: Payload | null): Array<{ screener: string; criteria: string; scoring: string }> {
  const rows = Array.isArray(head?.methodology) ? head.methodology.map(obj) : [];
  return rows.map((r) => ({ screener: String(r.screener ?? ''), criteria: String(r.criteria ?? ''), scoring: String(r.scoring ?? '') }));
}

export const SUB_LINE = 'Minervini · Weinstein · Qullamaggie — swing momentum setups (LONG). A 1–3 month horizon; momentum is not a probability.';
/** v1's help text, less its clause on options flow, which the board never read. */
export const HELP_TEXT =
  'A long-side momentum scan of US-listed stocks through three swing-trading setups: Minervini (the 8-point trend ' +
  'template), Weinstein (stage 2 advance) and Qullamaggie (breakout). The tiles count the names passing each one. ' +
  'Names come from the identity spine and prices from the prices store. Fetch runs the scan and stores the scores. ' +
  "Refresh shows the last Fetch's stored result with no network call and no re-scoring.";
const SOURCES = 'identity spine (names) · daily bars and market caps (prices store)';
const HORIZONS = '1D: previous close to last close · 1W: five trading days · 1M: 21 trading days';

/** Why the Methods filter is not drawn, or null (v1 `current_version`: the 40/30/30 scoring came with version 4). */
export function outdated(head: Payload | null): string | null {
  if (head === null || (/^\d+$/.test(String(head.selection_version ?? '')) && Number(head.selection_version) >= 4)) return null;
  return 'Scored before v4 (40/30/30 quality and the direction rule). Run a Fetch to rescore.';
}

export const NO_MATCH_TEXT =
  "No name met the screeners' thresholds in this scan. That means no setup passed the rules, not that the market had no activity.";
export const NO_FILTER_MATCH_TEXT = 'No setups match the current filters.';

// ── The Reclaim tab (RC-public #1834 N2; the rule is `module_swing_potential/reclaim.py`) ──
export const RECLAIMS = 'reclaims'; // the payload's list, and the layout's `rowsFrom`
export const RECLAIM_NOTE =
  'Closed back above the 50-day average on the last session, after at least 10 sessions in a row below it. A name is listed ' +
  'on that day only. It need not pass a method or the direction rule: the chips show where it stands. Filters do not apply here.';
export const NO_RECLAIM_TEXT = 'No stock closed back above its 50-day average on the last session after 10 or more sessions below it.';

export const swingNotLoaded = (detail: string) => `${didNotLoadText(detail)} Press Refresh.`;
/** v1 `templates/empty_view.html.j2`. */
export const NO_RUN_TEXT = 'No Swing Potential data yet. Click Refresh to generate it.';

export function swingFooter(a: { from?: string; shown: number; total: number; asof: string | null; nowMs: number; runId: string }): string {
  return `${a.shown} of ${a.total} ${a.from === RECLAIMS ? 'names' : 'setups'} · ${SOURCES} · ${HORIZONS} · ${whenText(a.asof, a.nowMs)} · build ${a.runId.slice(0, 8)} · ${DISCLAIMER}`;
}
