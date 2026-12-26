/** Chart Setups' side of the screener kit without React (`kit.ts`; RC-public #68): what the worker adds to a row, and the page's
 * texts and figures as pure functions. The parts are `ChartSetupsParts.tsx`.
 *
 * The board is v2's own: the rules are `module_chart_setups/setups.py`, and what the page says about each one stands in the
 * `chart-setups-head` part (`module_chart_setups/build.py`). Each setup is a list and a tab of its own.
 */
import type { ColumnSpec, PriceCell, Value } from '../board/envelope';
import { dayText } from '../format/format';
import type { DataKit, Payload } from './kit';
import { DISCLAIMER, fmtInt, obj, whenText, type ScanTile } from './scan';
import { fmtPct, num, pts, screenerText, SECTOR_COLUMN, strings, usd } from './select';

/** The day of the company's newest merger filing within a year, or null (`core/merger_filings.py`). */
function mergerDay(c: Payload, nowMs: number): string | null {
  const ms = Date.parse(String(c.merger_filed ?? ''));
  return Number.isFinite(ms) ? dayText(ms, nowMs) : null;
}

export const CHART_SETUPS_DATA: DataKit = {
  moves: ['r1', 'r5'],
  detail: {},
  marks: [],
  railKeys: ['merger_filed', 'gap', 'volx', 'traded', 'in_range', 'r60_before', 'sqz', 'stack', 'over21', 'le200', 'over200', 'atr14', 'high252', 'sector', 'industry', 'themes', 'index'],
  pools: {},
  // Beside the name, so nobody reads a flat price under an offer as a squeeze.
  rowCells: (c, cells, _from, nowMs) => {
    const day = mergerDay(c, nowMs);
    return { name: day === null ? cells.name : `Merger filing ${day} · ${String(c.name)}` };
  },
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
    rules: {},
  }),
};

export const WIDE_COLUMNS = [SECTOR_COLUMN];

const signed = (v: unknown) => (num(v) === null ? '—' : `${pts(num(v)! * 100)}%`);
const times = (v: unknown) => (num(v) === null ? '—' : `${num(v)!.toFixed(1)}×`);
const whole = (v: unknown) => (num(v) === null ? '—' : `${Math.round(num(v)! * 100)}%`);
const FIGURES: Readonly<Record<string, (v: unknown) => string>> = {
  gap: signed, r60_before: signed, over21: signed, le200: signed, over200: signed, high252: signed, volx: times, in_range: whole,
};

export function chartSetupsText(column: ColumnSpec, v: Value | PriceCell): string {
  return FIGURES[column.key]?.(v) ?? screenerText(column, v);
}

// ── The box over the open tab's list ──
export const NOT_MEASURED = 'Not measured';
const UNKNOWN = 'Nobody knows yet whether these do better than the rest.';
export type SetupHead = { rule: string; state: string; example: { text: string; link: string | null } | null };
/** What the box says of the open tab; the state stands there also while the head part is not in, or did not load. */
export function setupHead(from: string | undefined, head: Payload | null, nowMs: number): SetupHead {
  const s = obj(obj(head?.setups)[from ?? '']);
  const e = obj(s.example);
  const day = Date.parse(String(e.day ?? ''));
  return {
    rule: String(s.rule ?? ''),
    state: typeof s.counted !== 'string' ? UNKNOWN : `Counted over a year: ${s.counted}. ${UNKNOWN}`,
    example: Number.isFinite(day)
      ? { text: `${String(e.ticker)}, ${dayText(day, nowMs)}, ${String(e.from)}`, link: typeof e.link === 'string' ? e.link : null }
      : null,
  };
}

// ── The detail rail ──
export const RAIL_SECTIONS = ['Day', 'Averages', 'Range', 'Sector', 'Themes and indexes'] as const;

/** The day against the bars before it. Every company shows every setup's figures, whichever list it stands in. */
export function dayLines(c: Payload, nowMs: number): string[] {
  const merger = mergerDay(c, nowMs);
  return [
    ...(merger === null ? [] : [`Filed merger papers with the SEC on ${merger}: the price may follow the offer and not the chart`]),
    `Opened ${signed(c.gap)} from the last close · closed at ${whole(c.in_range)} of the day's range`,
    `${times(c.volx)} the average dollar volume of the 20 days before · ${num(c.traded) === null ? '—' : usd(num(c.traded)!)} a day over 10 days`,
    `${signed(c.r60_before)} over the 60 days before`,
  ];
}

export function averageLines(c: Payload): string[] {
  const order = c.stack === 1 ? 'in order, the shortest on top' : c.stack === 0 ? 'not in order' : 'unknown, too few daily prices';
  return [`8, 21, 50 and 200-day averages: ${order}`, `${signed(c.over21)} from the 21-day · ${signed(c.over200)} from the 200-day, the day's low ${signed(c.le200)}`];
}

export function rangeLines(c: Payload): string[] {
  const days = num(c.sqz);
  return [
    `Squeeze: ${days === null ? 'unknown' : days === 0 ? 'none' : `day ${days}`}`,
    `Average true range of 14 days: ${num(c.atr14) === null ? '—' : fmtPct(num(c.atr14)!)} of the price`,
    `${signed(c.high252)} from the 52-week high`,
  ];
}

// ── The SCAN strip, the fold and the footer ──
/** The matches of each setup stand on its tab. */
export function scanTiles(head: Payload | null, nowMs: number): ScanTile[] {
  const ms = Date.parse(String(head?.data_as_of ?? ''));
  return [
    { label: 'Session', value: Number.isFinite(ms) ? dayText(ms, nowMs) : '—', comparison: 'the day the lists are of' },
    { label: 'Scanned', value: num(head?.checked) === null ? '—' : fmtInt(head?.checked), comparison: 'every stored US-listed operating company, ADRs included' },
  ];
}

export function problems(head: Payload | null, nowMs: number): string[] {
  if (head === null || head.no_data) return [];
  const [of, newest] = [head.data_as_of, head.newest].map((v) => Date.parse(String(v ?? '')));
  return [
    ...(newest > of ? [`Prices are from ${dayText(of, nowMs)}; the newest session is ${dayText(newest, nowMs)}. These are that day's lists.`] : []),
    ...(head.prices_outage ? [`${fmtInt(head.missing)} of ${fmtInt(head.checked)} companies have no price on this session, so the lists are short. Press Refresh after the next prices build.`] : []),
  ];
}

/** Each setup's own choices, then what holds for all of them. */
export function aboutLines(head: Payload | null): string[] {
  const setups = Object.values(obj(head?.setups)).map(obj);
  return [
    ...setups.map((s) => `${String(s.title)}: ${String(s.about)}`),
    'The averages and returns count dividends, as the Backtest board does, so a company that pays one stands a little higher over its average than on a chart. After a trading halt the last close is the one before it, however old. A shared example was chosen after the fact, so it proves nothing.',
    'A company that filed a merger proxy or an answer to a tender offer in the last year says so under its ticker, as buyer or as target. The first weeks after a deal is signed have no such filing yet.',
    'The lists are by ticker, because no figure is known to say which company is the better one. Refresh reads the stored daily prices again; no provider is asked.',
  ];
}

export const NO_MATCH_TEXT = 'No company met this rule on this session.';
export const NO_FILTER_MATCH_TEXT = 'No company matches the current filters.';
export const NO_RUN_TEXT = 'No Chart Setups data yet. Click Refresh to generate it.';
export function noDataText(head: Payload | null): string | null {
  return head?.no_data ? String(head.no_data_message || 'No data.') : null;
}

export function chartSetupsFooter(a: { shown: number; total: number; asof: string | null; nowMs: number; runId: string }): string {
  return `${fmtInt(a.shown)} of ${fmtInt(a.total)} companies · daily bars and market caps (prices store) · ADRs are in this list and not in the past test · ` +
    `${whenText(a.asof, a.nowMs)} · build ${a.runId.slice(0, 8)} · ${DISCLAIMER}`;
}
