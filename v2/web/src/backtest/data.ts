/** The Backtest board as the dashboard answers it (`module_backtest/v2.py`): every text comes from there. Here is only the
 * rule being picked: its fields, and whether the same rule was tried before. Pure. */
import type { ChartBody, Tone } from '../board/envelope';
import { plainDays } from '../format/format';

export type Choice = string | number;
/** One kind of condition: its words with a `{field}` where each picker stands. */
export type Kind = { kind: string; name: string; words: string; fields: Array<{ name: string; choices: Choice[] }> };
export type Condition = { kind: string } & Record<string, Choice>;
export type Rule = { buy: Condition[]; hold: number };
export type Row = {
  key: string;
  /** Null when the catalogue no longer holds the rule: its result stands, it cannot be picked. */
  rule: Rule | null;
  sentence: string;
  word: string;
  why: string;
  was: string | null;
  tone: Tone;
  ran: string;
  at: number;
  gap: string | null;
  t: string | null;
  gap_n: number | null;
  t_n: number | null;
  /** Run on the price file and by the calculation of today: running it again would change nothing. */
  current: boolean;
};
export type Answer = {
  title: string;
  sub: string;
  help: string[];
  foot: string;
  ready: boolean;
  why: string | null;
  kinds: Kind[];
  holds: number[];
  most: number;
  next: string;
  check: string | null;
  tries: Row[];
};
type Line = [label: string, value: string, note: string];
export type Result = Row & {
  summary: string | null;
  numbers: Line[];
  counts: Line[];
  chart: { months: string[]; rule: number[]; list: number[]; names: [string, string]; method: string } | null;
  foot: string;
};

/** A condition of `kind` with the first choice of each field. */
export const fresh = (kind: Kind): Condition => ({ kind: kind.kind, ...Object.fromEntries(kind.fields.map((f) => [f.name, f.choices[0]])) });

/** The rule the board opens with: above the 200-day average, held for the second of the holds. */
export const first = ({ kinds, holds }: Pick<Answer, 'kinds' | 'holds'>): Rule => ({ buy: [{ ...fresh(kinds[0]), days: 200 }], hold: holds[1] });

/** The words of a kind cut at its pickers: text and field names in turn. */
export const pieces = (kind: Kind): Array<{ text: string } | { field: string }> =>
  kind.words
    .split(/(\{\w+\})/)
    .filter((part) => part !== '')
    .map((part) => (part.startsWith('{') ? { field: part.slice(1, -1) } : { text: part }));

const sameText = (rule: Rule) =>
  `${rule.hold}|${rule.buy.map((c) => JSON.stringify(Object.entries(c).sort(([a], [b]) => (a < b ? -1 : 1)))).sort().join('|')}`;

/** The run of this very rule, in whatever order its conditions stand. */
export const tried = (rule: Rule, rows: readonly Row[]): Row | undefined => rows.find((row) => row.rule !== null && sameText(row.rule) === sameText(rule));

/** A condition that stands twice says nothing new, and the board refuses it. */
export const doubled = (rule: Rule) => new Set(rule.buy.map((c) => sameText({ buy: [c], hold: 0 }))).size < rule.buy.length;

export type Sort = { key: 'at' | 'gap_n' | 't_n'; direction: 'asc' | 'desc' };
export const NEWEST: Sort = { key: 'at', direction: 'desc' };

/** The tries by `sort`; one without a number stands last whichever way the column points (contract §11). */
export function sorted(rows: readonly Row[], { key, direction }: Sort): Row[] {
  const way = direction === 'asc' ? 1 : -1;
  return [...rows].sort((a, b) => {
    const [x, y] = [a[key], b[key]];
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;
    return (x - y) * way;
  });
}

/** The two lines, on an axis whose steps double. */
export const chartOf = (chart: NonNullable<Result['chart']>): ChartBody => ({
  kind: 'chart',
  xKind: 'value',
  yLabel: 'What 1 grows to',
  doubling: true,
  legend: 'names',
  categories: chart.months.map((m) => plainDays(`${m}-01`).slice(2)),
  t: chart.months.map((_, i) => i),
  series: [
    { name: chart.names[0], c: chart.rule },
    { name: chart.names[1], c: chart.list },
  ],
  method: chart.method,
});
