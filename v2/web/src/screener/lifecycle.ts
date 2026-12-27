/** Lifecycle's side of the screener kit without React (`kit.ts`; RC-public #65): what the worker adds to a row, and the page's texts
 * and figures as pure functions. The parts are `LifecycleParts.tsx`.
 *
 * The board is v2's own: the rule is `module_lifecycle/engine.py`, and what the page says about it stands in the `lifecycle-head`
 * part (`module_lifecycle/build.py`). Nothing the scan computed is computed again.
 */
import type { ColumnSpec, PriceCell, Tone, Value } from '../board/envelope';
import { dayText, isMissing } from '../format/format';
import type { RuleChips } from './filters';
import type { DataKit, Payload } from './kit';
import { DISCLAIMER, fmtInt, int, obj, whenText, type ScanTile } from './scan';
import { fmtPct, num, pts, screenerText, SECTOR_COLUMN, strings, usd } from './select';

type Mark = { label: string; tone: Tone; rank: number };
/** The row's group. The rank is what the State column sorts by, so its first press puts the furthest turned on top. */
export const STATES: Readonly<Record<string, Mark>> = {
  aligned: { label: 'Aligned', tone: 'pos', rank: 3 },
  turning: { label: 'Turning', tone: 'amber', rank: 2 },
  desert: { label: 'Desert', tone: 'neutral', rank: 1 },
};
export const STAGES: Readonly<Record<string, Mark>> = {
  confirmed: { label: 'Confirmed', tone: 'pos', rank: 4 },
  young: { label: 'Young', tone: 'pos', rank: 3 },
  not_ignited: { label: 'Loss', tone: 'neg', rank: 2 },
  no_data: { label: 'No data', tone: 'neutral', rank: 1 },
};
const MARKS: Readonly<Record<string, Readonly<Record<string, Mark>>>> = { column: STATES, stage: STAGES };

/** The chip of a State or Business cell, from the cell's rank; null for any other column. */
export function markOf(column: ColumnSpec, v: Value | PriceCell | undefined): Mark | null {
  return Object.values(MARKS[column.key] ?? {}).find((m) => m.rank === v) ?? null;
}

/** Two yes or no questions about the business; the groups are the tabs. */
export const LIFECYCLE_RULES: RuleChips = {
  label: 'Business',
  chips: [
    { key: 'profit', label: 'In profit' },
    { key: 'fewer', label: 'Fewer shares' },
  ],
  about: 'Show only the companies that pass every one you tick. In profit: the last fiscal year ended with a net income above zero. Fewer shares: the share count fell over that year.',
};

function rulesOf(c: Payload): Record<string, 'pass' | 'fail' | 'unknown'> {
  const change = num(c.share_change);
  return {
    profit: c.stage === 'no_data' ? 'unknown' : c.stage === 'not_ignited' ? 'fail' : 'pass',
    fewer: change === null ? 'unknown' : change < 0 ? 'pass' : 'fail',
  };
}

export const LIFECYCLE_DATA: DataKit = {
  // The three group tabs read their names out of the one list the envelope holds (`v2_layout.py`).
  unpack: (data) => {
    const rows = Array.isArray(obj(data).rows) ? (obj(data).rows as Payload[]) : [];
    return { rows, ...Object.fromEntries(Object.keys(STATES).map((key) => [key, rows.filter((c) => c.column === key)])) };
  },
  moves: ['change_1d', 'change_1w'],
  detail: {},
  marks: [],
  railKeys: ['column', 'chart', 'stage', 'price', 'peak', 'peak_day', 'trough', 'trough_day', 'fall_now', 'fall_trough', 'fall_with_dividends',
    'x_trough', 'base_months', 'from_high', 'sma150', 'sma200', 'sma200_before', 'net_income', 'fy_end', 'filed', 'share_change', 'share_note',
    'ttm_net_income', 'ttm_end', 'buybacks', 'sector', 'industry', 'themes', 'index', 'spin_off', 'relisted', 'odd_prints'],
  pools: {},
  rowCells: (c) => ({ column: STATES[String(c.column)]?.rank ?? null, stage: STAGES[String(c.stage)]?.rank ?? null }),
  factOf: (c) => ({
    ticker: typeof c.ticker === 'string' ? c.ticker : '',
    name: typeof c.name === 'string' ? c.name : '',
    index: strings(c.index),
    market_cap: num(c.market_cap),
    gics: Array.isArray(c.gics) ? strings(c.gics) : undefined,
    sector: typeof c.sector === 'string' ? c.sector : undefined,
    industry: typeof c.industry === 'string' ? c.industry : undefined,
    theme_ids: strings(c.theme_ids),
    earnings_date: num(c.earnings_date),
    rules: rulesOf(c),
  }),
};

export const WIDE_COLUMNS = [SECTOR_COLUMN];

export function lifecycleText(column: ColumnSpec, v: Value | PriceCell): string {
  const mark = markOf(column, v);
  if (mark !== null) return mark.label;
  if (typeof v !== 'number') return screenerText(column, v);
  if (column.key === 'x_trough') return `${v.toFixed(2)}×`;
  if (column.key === 'share_change') return `${pts(v * 100)}%`;
  return screenerText(column, v);
}

// ── The detail rail ──
export const RAIL_SECTIONS = ['Why here', 'Peak and low', 'Chart', 'Business', 'Sector', 'Themes and indexes', 'Flags'] as const;

const dollars = (v: unknown) => (num(v) === null ? '—' : `$${num(v)!.toFixed(2)}`);
const share = (v: unknown) => (num(v) === null ? '—' : fmtPct(num(v)!));
const money = (v: unknown) => (num(v) === null ? '—' : usd(num(v)!));
/** `23 Dec 2021`, the year left out only for this year's days. */
export function day(v: unknown, nowMs: number): string {
  const ms = typeof v === 'string' ? Date.parse(v) : NaN;
  return Number.isFinite(ms) ? dayText(ms, nowMs) : '—';
}

const CHART_WORDS: Readonly<Record<string, string>> = {
  breakout: 'Chart: breakout. The price is within 15% of its 52-week high and the 200-day average is rising.',
  turning: 'Chart: turning. The price is at least 20% above its low and over its 150-day average, or the 200-day average has stopped falling.',
  desert: 'Chart: no turn yet.',
};
const STAGE_WORDS: Readonly<Record<string, string>> = {
  confirmed: 'Business: confirmed. The last fiscal year was in profit and the share count fell by more than 2%.',
  young: 'Business: young. The last fiscal year was in profit; the share count did not fall by more than 2%, or its change is unknown.',
  not_ignited: 'Business: the last fiscal year ended with a loss.',
  no_data: 'Business: no recent annual report with a net income in the store.',
};
/** Why the company stands in its group: its chart, its business, and what an almost Aligned one lacks. */
export function whyLines(c: Payload): string[] {
  const lacks = c.column === 'turning' && c.chart === 'breakout' ? ['Aligned also needs a year in profit.'] : [];
  return [CHART_WORDS[String(c.chart)], STAGE_WORDS[String(c.stage)], ...lacks].filter((line) => line !== undefined);
}

export function peakLines(c: Payload, nowMs: number): string[] {
  return [
    `Peak ${dollars(c.peak)} on ${day(c.peak_day, nowMs)} · now ${share(c.fall_now)}, with dividends ${share(c.fall_with_dividends)}`,
    `Low ${dollars(c.trough)} on ${day(c.trough_day, nowMs)} · ${share(c.fall_trough)} from the peak`,
    `${num(c.base_months) ?? '—'} months without a new low · now ${num(c.x_trough)?.toFixed(2) ?? '—'}× the low`,
  ];
}

export function chartLines(c: Payload): string[] {
  return [
    `${share(c.from_high)} from the 52-week high`,
    `150-day average ${dollars(c.sma150)}`,
    `200-day average ${dollars(c.sma200)} · 21 days before ${dollars(c.sma200_before)}`,
  ];
}

const SHARE_NOTES: Readonly<Record<string, string>> = {
  no_year_before: 'no year before it in the store',
  filing_unknown: 'a filing day is missing',
  split_between_filings: 'a split lies between the two filings',
  implausible: 'the two counts do not fit together',
  no_common_count: 'the two years give no common count',
};
export function businessLines(c: Payload, nowMs: number): string[] {
  if (isMissing(c.net_income as Value)) return [];
  const change = num(c.share_change);
  const why = SHARE_NOTES[String(c.share_note)];
  return [
    `Net income ${money(c.net_income)} · year to ${day(c.fy_end, nowMs)}, filed ${day(c.filed, nowMs)}`,
    `Last four quarters ${money(c.ttm_net_income)}${c.ttm_end ? ` · to ${day(c.ttm_end, nowMs)}` : ''}`,
    `Shares over the year ${change === null ? `unknown${why ? `: ${why}` : ''}` : `${pts(change * 100)}%`} · buybacks ${money(c.buybacks)}`,
  ];
}

/** What can bend the figures; the peak is corrected for splits and for nothing else. */
export function flags(c: Payload, nowMs: number): Array<{ text: string; title: string }> {
  const odd = int(c.odd_prints);
  return [
    ...(c.spin_off ? [{ text: `Spin-off ${day(c.spin_off, nowMs)}`, title: 'Part of the company was handed to its owners after the peak. The peak is not lowered for it, so the fall looks deeper than it was.' }] : []),
    ...(c.relisted ? [{ text: `Listed again ${day(c.relisted, nowMs)}`, title: 'There was no price for over 90 days before this day. The history counts from here.' }] : []),
    ...(odd > 0 ? [{ text: `${odd} odd ${odd === 1 ? 'price' : 'prices'}`, title: 'One-day prices far from the days around them. They are not used for the peak, the low or the averages.' }] : []),
  ];
}

// ── The SCAN strip, the warning and the fold ──
export function scanTiles(head: Payload | null): ScanTile[] {
  const n = (v: unknown) => (num(v) === null ? '—' : num(v)!.toLocaleString('en-US'));
  const groups = obj(head?.groups);
  return [
    { label: 'Scanned', value: n(head?.checked), comparison: num(head?.universe_total) === null ? '' : `of ${n(head?.universe_total)} stored US-listed names` },
    ...Object.entries(STATES).map(([key, s]) => ({ label: s.label, value: n(obj(head?.counts)[key]), comparison: String(groups[key] ?? '') })),
  ];
}

export function problems(head: Payload | null): string[] {
  return head?.prices_outage
    ? ['Many names have no price on this session, so the list is short. Press Refresh after the next prices build.']
    : [];
}

/** Stands in for the head part's own words (`build.py` NOTICE) while that part is not here, or did not load. */
export const NOTICE = 'A screen, not a tested buy signal.';
/** The line that always stands over the list: what the board is not, and the first thing nobody has measured. */
export function warning(head: Payload | null): string {
  return [head?.notice || NOTICE, strings(head?.unproven)[0]].filter(Boolean).join(' ');
}

export const HELP_TEXT =
  'Companies whose price is at least 60% below their highest close, also with dividends counted, and that made no new low for ' +
  '12 months. Market cap from $150M to $50B; no financial companies or real estate. The peak and the low are closes corrected for splits. ' +
  'Refresh scans the stored prices and annual reports again; no provider is asked.';
export const SUB_LINE = 'Aligned: the chart has broken out and the last year was in profit. Turning: the chart has begun to turn, or broke out without a profit. Desert: the chart has not turned.';
const SOURCES = 'identity spine (names) · daily bars and market caps (prices store) · SEC annual reports';

export const NO_MATCH_TEXT = 'No company is in this group on this session.';
export const NO_FILTER_MATCH_TEXT = 'No company matches the current filters.';
export const NO_RUN_TEXT = 'No Lifecycle data yet. Click Refresh to generate it.';
export function noDataText(head: Payload | null): string | null {
  return head?.no_data ? String(head.no_data_message || 'No data.') : null;
}

export function lifecycleFooter(a: { shown: number; total: number; asof: string | null; nowMs: number; runId: string }): string {
  return `${fmtInt(a.shown)} of ${fmtInt(a.total)} companies · ${SOURCES} · ${whenText(a.asof, a.nowMs)} · build ${a.runId.slice(0, 8)} · ${DISCLAIMER}`;
}
