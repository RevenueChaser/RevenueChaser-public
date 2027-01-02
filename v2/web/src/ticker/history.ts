/** The two parts of the ticker page that look back: the analysts' price targets of 12 months (#3542) and the return of each
 * calendar month (#3547), as `app/company_charts.py` cuts them. Pure; the phone's twin is held to the same words by
 * `ticker.drawn.json`. */
import type { ChartBody } from '../board/envelope';
import { plural } from '../comovement/data';
import { asofText, MISSING, num, price as money } from '../format/format';
import { RANGES, type Price, type State } from './data';

/** One analyst action, newest first. `old`: its target is from before the last share split, so it is of other shares. */
export type TargetAction = {
  /** The day in New York it was published on. */
  day: string; firm: string; grade: string | null; before: string | null; move: 'up' | 'down' | 'new' | null;
  target: number | null; prior: number | null; old: boolean;
};
export type Targets = {
  state: State; words: string | null; as_of: string; split: string | null; rows: TargetAction[]; source: string;
  /** Of each firm's newest target; `firms` is how many have one. */
  firms: number; average: number | null; high: number | null; low: number | null;
};
export type Months = {
  state: State; words: string | null; as_of: string; source: string;
  /** The month that still runs, 1 to 12; it is in no average. */
  running: number | null;
  years: Array<{ year: number; months: Array<number | null>; total: number | null }>;
  by_month: Array<{ n: number; up: number; average: number | null; median: number | null }>;
};

/* ── price targets ─────────────────────────────────────────────────────── */
export type TargetRow = { day: string; firm: string; grade: string; change: string; tone?: 'pos' | 'neg'; target: string; prior: string };
export type TargetsDrawn = { tiles: Array<[label: string, value: string, note: string]>; rows: TargetRow[]; notes: string[] };

/** The figures over the chart and the list beside it. `last` is the last close, null without a price. */
export function targetsOf(d: Targets, last: number | null, nowMs: number): TargetsDrawn {
  const away = (v: number | null) => {
    if (v === null || last === null || last === 0) return '';
    const by = (v / last - 1) * 100;
    return `${num(Math.abs(by), 1)}% ${by < 0 ? 'below' : 'above'} the last close`;
  };
  const old = d.rows.filter((r) => r.old).length;
  return {
    tiles: [
      ['Average target', money(d.average, '$'), away(d.average)],
      ['Highest', money(d.high, '$'), away(d.high)],
      ['Lowest', money(d.low, '$'), away(d.low)],
      ['Firms with a target', num(d.firms), 'the newest of each, 12 months'],
    ],
    rows: d.rows.map((r) => ({
      day: asofText(r.day, nowMs),
      firm: r.firm,
      grade: r.grade ?? MISSING,
      change: r.move === 'new' ? 'new coverage' : r.move === null || r.before === null ? '' : `${r.move} from ${r.before}`,
      ...(r.move === 'up' ? { tone: 'pos' as const } : r.move === 'down' ? { tone: 'neg' as const } : {}),
      target: money(r.target, '$'),
      prior: r.old ? 'before the split' : r.prior === null || r.prior === r.target ? '' : `from ${money(r.prior, '$')}`,
    })),
    notes: [
      "A target is the firm's own opinion of the price a year on. It is not tested here as a signal.",
      ...(d.split === null || old === 0 ? [] : [`The shares were split on ${asofText(d.split, nowMs)}: ${plural(old, 'target')} from before it ${old === 1 ? 'is' : 'are'} in the list and in no figure.`]),
    ],
  };
}

/** A year of closes, and each target as a dot on the day it was published, with the last close then beside it. The targets of one
 * day stand a second apart, after its close, because an axis has one place a second. */
export function targetPoints(d: Targets, p: Price): Array<{ at: number; close: number; target: number | null }> {
  const from = Math.max(0, p.closes.values.length - RANGES['1Y'] - 1);
  const closes = p.closes.values.slice(from).map((close, i) => ({ at: Date.parse(p.closes.days[from + i]) / 1000, close, target: null as number | null }));
  const shown = d.rows.filter((r) => r.target !== null && !r.old && r.day >= p.closes.days[from]).reverse().map((r) => {
    const at = Date.parse(r.day) / 1000;
    return { at, close: closes.filter((c) => c.at <= at).at(-1)!.close, target: r.target };
  });
  const all = [...closes, ...shown].sort((x, y) => x.at - y.at);
  for (let i = 1; i < all.length; i += 1) if (all[i].at <= all[i - 1].at) all[i] = { ...all[i], at: all[i - 1].at + 1 };
  return all;
}
export function targetChart(d: Targets, p: Price): ChartBody {
  const points = targetPoints(d, p);
  return {
    kind: 'chart',
    xKind: 'time',
    yLabel: '',
    t: points.map((x) => x.at),
    series: [{ name: 'Close', c: points.map((x) => x.close) }, { name: 'Price target', mark: 'points', c: points.map((x) => x.target) }],
    legend: 'names',
    method: 'The stored daily closes of a year, and each price target on the day it was published.',
  };
}

/* ── returns by month ──────────────────────────────────────────────────── */
export const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] as const;
export type MonthCell = { text: string; /** The tint: 1 to 4 up, -1 to -4 down, 0 without one. */ step: number };
export type MonthsDrawn = { summary: Array<{ label: string; cells: string[] }>; years: Array<{ year: string; cells: MonthCell[]; total: string }>; rule: string; notes: string[] };
const signed = (v: number | null) => (v === null ? MISSING : `${v > 0 ? '+' : ''}${num(v, 1)}`);
const stepOf = (v: number | null) => (v === null || v === 0 ? 0 : Math.sign(v) * (1 + [5, 10, 20].filter((limit) => Math.abs(v) >= limit).length));

export function monthsOf(d: Months): MonthsDrawn {
  const held = Math.max(...d.by_month.map((m) => m.n));
  const first = d.years[d.years.length - 1].year;
  const star = (text: string, on: boolean) => (on ? `${text}*` : text);
  return {
    summary: [
      { label: 'Average', cells: d.by_month.map((m) => signed(m.average)) },
      { label: 'Median', cells: d.by_month.map((m) => signed(m.median)) },
      { label: 'Years up', cells: d.by_month.map((m) => (m.n === 0 ? MISSING : `${m.up} of ${m.n}`)) },
    ],
    years: d.years.map((y, i) => ({
      year: String(y.year),
      cells: y.months.map((v, m) => ({ text: star(signed(v), i === 0 && m + 1 === d.running), step: stepOf(v) })),
      total: star(signed(y.total), i === 0 && d.running !== null),
    })),
    rule: 'Percent, prices only, without dividends. Green: the month rose. Red: it fell. The colour grows at 5%, 10% and 20%.',
    notes: [
      ...(d.running === null ? [] : [`* ${MONTHS[d.running - 1]} ${d.years[0].year} still runs and counts in no average.`]),
      `At most ${plural(held, 'value')} a month, since ${first}: too few to expect the same again. Not tested as a signal.`,
    ],
  };
}
