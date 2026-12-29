/** What the Financials screen reads: v1's result for one company, in v1's words (`module_financials/v2_split.py`). The
 * server writes every figure; nothing is formatted or computed here. */
import type { ColumnSpec, Row } from '../board/envelope';
import { plainDays, wordsOf } from '../format/format';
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
export type Answer = {
  ok: boolean; ticker: string; company: string; sub: string; facts: Fact[]; source: string; priced: boolean;
  as_of: string | null; filed: string | null; warnings: string[]; remarks: Remarks; sections: Section[]; help: string; disclaimer: string;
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
