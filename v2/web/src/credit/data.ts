/** The Credit Report board as the dashboard answers it (`module_credit_report/v2.py`): v1's page as words. No number is
 * formatted here; the bars alone carry figures, for their heights. Pure. */
import type { ChartBody } from '../board/envelope';
import { plainDays, wordsOf } from '../format/format';

export type Cell = { value: string; title: string; bad: boolean };
export type TrendRow = { name: string; unit: string; cells: Array<Cell | null> };
export type Trend = { title: string; weeks: Array<{ date: string; label: string; shown: boolean }>; rows: TrendRow[] };
export type SectionRow = Cell & { item: string; col: string; unit: string; asof: string; page: string };
export type Section = { title: string; rows: SectionRow[]; empty: string };
export type Report = {
  title: string;
  sub: string;
  help: string[];
  age: string;
  late: boolean;
  read: boolean;
  shown: string | null;
  weeks: Array<{ date: string; label: string }>;
  trend: Trend;
  sections: Section[];
  /** The reports that show no values, each with its reason and its next try (#1834 N5). */
  skipped?: { head: string; lines: string[] };
  files: string[];
};

/** Label, value, and the line under it. */
export type Words = [label: string, value: string, note: string];
type Change = { held: string; change: string; tone: string };
export type Borrower = Change & { name: string; of: string; kind: string; straight: string; convertible: string; funds: string; rate: string };
export type Company = Change & {
  ticker: string;
  debt: string;
  debt_note: string;
  partial: boolean;
  why: string;
  share: string;
  share_note: string;
  convertible: string;
  via: string;
  funds: string;
};
export type Bar = { label: string; values: number[]; total: string };
/** A section that has no rows says why in `message`. */
type Told = { title: string; message: string };
export type AiDebt = Told & {
  line?: string;
  tiles?: Words[];
  legend?: string[];
  bars?: Bar[];
  kinds?: Words[];
  rows?: Borrower[];
  source?: [before: string, link: string, after: string];
};
export type OwnDebt = Told & { line?: string; tiles?: Words[]; rows?: Company[]; open?: number; more?: string; no_debts?: string; note?: string };
export type Debts = { ai: AiDebt; own: OwnDebt; whole: boolean };

/** The dashboard's words as a reader writes them: `2031-08-29` is `29 Aug 2031`, `2031q2` is `Q2 2031`, `$9000.00B` is `$9.00T`. */
const said = (text: string): string =>
  plainDays(text)
    .replace(/\b(?:20)?(\d{2})q([1-4])\b/g, 'Q$2 20$1')
    .replace(/\$(\d{4,}\.\d{2})B/g, (_, billions: string) => `$${(Number(billions) / 1000).toFixed(2)}T`);
export const plain = <T,>(answer: T): T => wordsOf(answer, ['date', 'shown', 'ticker'], said);

/** The bars of the AI debt, a kind on the other, in billions; the first and the last carry their total, as in v1. */
export function barsOf(bars: readonly Bar[], legend: readonly string[]): ChartBody {
  const billions = (value: number) => value / 1e9;
  return {
    kind: 'chart',
    xKind: 'value',
    yLabel: 'Held, $B',
    mark: 'bars',
    stacked: true,
    legend: 'names',
    categories: bars.map((b) => b.label),
    t: bars.map((_, i) => i),
    series: legend.map((name, k) => ({ name, c: bars.map((b) => billions(b.values[k])) })),
    tops: bars.map((b, i) => (i === 0 || i === bars.length - 1 ? b.total : '')),
    method: 'Market value held by US registered funds, one bar a data set, by kind of borrower.',
  };
}

/** The week in the address; none is the newest. */
export const weekFrom = (search: string): string | null => {
  const week = new URLSearchParams(search).get('week');
  return week !== null && /^\d{4}-\d{2}-\d{2}$/.test(week) ? week : null;
};
