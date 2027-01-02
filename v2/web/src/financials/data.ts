/** What the Financials screen reads: v1's result for one company, in v1's words (`module_financials/v2_split.py`). The
 * server writes every figure; nothing is formatted or computed here. */
import type { ChartBody, ColumnSpec, Row } from '../board/envelope';
import { MISSING, num, plainDays, wordsOf } from '../format/format';
import type { FilterMeta, FilterRow } from '../screener/filters';

export type Fact = { label: string; value: string; note: string };
export type Grade = 'healthy' | 'moderate' | 'stressed' | 'unknown';
export type PairRow = { label: string; value: string; strong?: boolean; note?: string; grade?: Grade };
export type Peer = { ticker: string; marks: Array<{ text: string; title: string }>; cells: string[]; values: Array<number | null> };
/** `step` is the tint: 1 to 4 at or above the base value, -1 to -4 below it, 0 without a value. */
export type GridCell = { text: string; step: number };
export type Block =
  | { kind: 'pairs'; title: string; rows: PairRow[]; foot?: string }
  | { kind: 'table'; title: string; head: string[]; rows: string[][] }
  | { kind: 'check'; ok: boolean; word: string; items: string[] }
  | { kind: 'text'; text: string }
  | { kind: 'peers'; title: string; head: string[]; rows: Peer[] }
  | { kind: 'grid'; title: string; wacc: string[]; growth: string[]; cells: GridCell[][]; base: [row: number, column: number]; rule: string };
export type Section = { key: string; title: string; note: string | null; blocks: Block[] };
export type Signal = { name: string; score: string; lines: Array<{ passed: boolean | null; label: string; value: string; threshold: string }> };
export type Remarks = {
  name: string; score: string; max: string; share: number; facts: string[]; scored: boolean;
  tags: Array<{ text: string; tone: 'pos' | 'neg' | '' }>; signals: Signal[];
};
/** A figure of each period, null where none is stored. `unit`: dollars, or percent of revenue. */
export type StatementChart = { key: string; title: string; unit: 'usd' | 'pct'; mark: 'bars' | 'line'; series: Array<{ name: string; values: Array<number | null> }>; method: string };
/** A step from revenue to net income; `from` and `to` are places between 0 and 1. `whole`: a line of the statement, not what lies between two. */
export type BridgeRow = { label: string; text: string; share: string; from: number; to: number; whole: boolean };
export type Statements = { labels: string[]; lead: string | null; charts: StatementChart[]; bridge: { title: string; zero: number; rows: BridgeRow[] } | null; notes: string[] };
/** The stored statements as charts (#3543, `module_financials/statement_history.py`); null where none is stored. */
export type History = { annual: Statements | null; quarterly: Statements | null };
export type Answer = {
  ok: boolean; ticker: string; company: string; sub: string; facts: Fact[]; source: string; priced: boolean;
  as_of: string | null; filed: string | null; warnings: string[]; remarks: Remarks; sections: Section[]; help: string; disclaimer: string;
  /** Missing in an answer kept from an older server. */
  history?: History;
};
/** The server's words as a reader writes them: `2026-09-28` is `28 Sep 2026`, a whole count of shares has no cents, a list has no
 * brackets, and the store is named by its board. */
const said = (text: string): string =>
  plainDays(text).replace(/\['([^\]]*)'\]/g, (_, names: string) => names.split("', '").join(', ')).replace(/^(\d{1,3}(?:,\d{3})+)\.00$/, '$1').replace('ticker_scores', "Asymmetric Growth's stored scores").replace('$-', '-$$');
export const plain = <T,>(answer: T): T => wordsOf(answer, ['ticker', 'as_of', 'key', 'kind', 'tone', 'grade'], said);
/** A theme of a name is its place in `themes`; whole ids would make the list more than twice as long. */
export type Names = { ok: boolean; rows: Array<Omit<FilterRow, 'theme_ids' | 'rules'> & { themes: number[] }>; themes: string[]; meta: FilterMeta };
export const filterRows = (n: Names): FilterRow[] => n.rows.map(({ themes, ...row }) => ({ ...row, theme_ids: themes.map((i) => n.themes[i]), rules: {} }));

type Peers = Extract<Block, { kind: 'peers' }>;
export const peerColumns = (b: Peers): ColumnSpec[] => b.head.map((label, i) => (i === 0 ? { key: 'ticker', label, kind: 'text' } : { key: `${i - 1}`, label, kind: 'number' }));
/** The numbers a head sorts by; the table draws the server's words (`cellOf`). */
export const peerRows = (b: Peers): Row[] => b.rows.map((p) => ({ id: p.ticker, symbol: p.ticker, cells: { ticker: p.ticker, ...Object.fromEntries(p.values.map((v, i) => [`${i}`, v])) } }));

/** A margin is read against zero, so its axis holds it; a little room keeps the ends off the edge. */
function fromZero(values: Array<number | null>): [number, number] {
  const held = values.filter((v) => v !== null);
  const [low, high] = [Math.min(0, ...held), Math.max(0, ...held)];
  const room = (high - low || 1) * 0.05;
  return [low < 0 ? low - room : 0, high > 0 ? high + room : 0];
}
export const statementChart = (d: Statements, c: StatementChart): ChartBody => ({
  kind: 'chart',
  xKind: 'value',
  yLabel: '',
  t: d.labels.map((_, i) => i),
  categories: d.labels.map((l) => l.replace(/ 20(\d\d)$/, " '$1")),
  series: c.series.map((s) => ({ name: s.name, c: s.values })),
  ...(c.mark === 'bars' ? { mark: 'bars' as const, compactTicks: true } : { fixedRange: fromZero(c.series.flatMap((s) => s.values)) }),
  legend: 'names',
  method: c.method,
});
/** Every figure of the charts as a table, the newest period first, dollars in millions; a place in the axis without a stored
 * period is no row. */
export function statementTable(d: Statements): { head: string[]; rows: string[][] } {
  const dollars = d.charts.flatMap((c) => (c.unit === 'usd' ? c.series.flatMap((s) => s.values) : [])).filter((v) => v !== null);
  const decimals = Math.max(...dollars.map(Math.abs), 0) < 1e8 ? 1 : 0;
  const columns = d.charts.flatMap((c) => c.series.map((s) => ({ ...s, said: (v: number | null) => (v === null ? MISSING : c.unit === 'usd' ? num(v / 1e6, decimals) : `${num(v, 1)}%`) })));
  return {
    head: columns.map((c) => c.name),
    rows: d.labels.map((label, i) => [label, ...columns.map((c) => c.said(c.values[i]))]).filter(([label]) => label !== MISSING).reverse(),
  };
}
