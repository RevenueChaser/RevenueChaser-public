/** The Portfolio board as the dashboard answers it (`module_portfolio/v2.py`, #1818): IBKR's own figures, their shares and
 * differences. What is written here is how they read on the screen. Pure. */
import type { ChartBody, SortDirection } from '../board/envelope';
import { compareValues, currencyLabel, dayText, MISSING, parseAsof } from '../format/format';

export type Position = {
  id: string;
  ticker: string | null;
  symbol: string | null;
  name: string | null;
  etf: boolean;
  kind: string;
  sector: string;
  /** The share an option is on; a share's own id. */
  group: string;
  underlying: string | null;
  currency: string;
  quantity: number;
  /** Since the report before; null where there is none. */
  moved: number | null;
  cost_price: number | null;
  price: number | null;
  value: number;
  value_base: number;
  share: number | null;
  pnl: number | null;
  pnl_share: number | null;
  pnl_base: number | null;
  strike: number | null;
  put_call: string | null;
  expiry: string | null;
  next_report: string | null;
  boards: string[];
};
export type Account = { name: string; base: string | null };
type Common = { warnings: string[]; accounts: Account[] };
export type Held = Common & {
  state: 'ok';
  /** Only in the invented report of the tests and the pictures; the dashboard never says it. */
  sample?: true;
  account: number;
  base: string | null;
  day: string;
  read_at: number;
  value: number;
  cash: number | null;
  cash_share: number | null;
  change: number | null;
  change_since: string | null;
  pnl: number | null;
  pnl_share: number | null;
  moved_since: string | null;
  values: Array<{ d: string; v: number }>;
  positions: Position[];
  sectors: Array<{ sector: string; value: number; share: number | null }>;
  currencies: Array<{ currency: string; amount: number }>;
};
export type Answer = Held | (Common & { state: 'empty' | 'no_key'; message: string });

const MINUS = '-';
/** `-€1,200`: the sign, the currency, the figure. `signed` also writes the plus. */
export function money(value: number | null, symbol: string, { digits = 0, signed = false } = {}): string {
  if (value === null) return MISSING;
  const text = Math.abs(value).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const zero = Number(text.replace(/,/g, '')) === 0;
  return `${zero ? '' : value < 0 ? MINUS : signed ? '+' : ''}${symbol}${text}`;
}

/** A share of the account or a gain, `23.0%`. */
export function share(value: number | null, signed = false): string {
  if (value === null) return MISSING;
  const text = (Math.abs(value) * 100).toFixed(1);
  return `${text === '0.0' ? '' : value < 0 ? MINUS : signed ? '+' : ''}${text}%`;
}

/** A count of shares or contracts, with the fraction a fractional share has. */
export const count = (n: number, signed = false) =>
  `${n < 0 ? MINUS : signed && n > 0 ? '+' : ''}${Math.abs(n).toLocaleString('en-US', { maximumFractionDigits: 4 })}`;

/** The sign of each currency on the screen, the code where two share one (`US$`, `C$`); a code is followed by a space. */
export function symbolsOf(d: Held): (code: string | null) => string {
  const all = [...new Set([d.base ?? '', ...d.positions.map((p) => p.currency), ...d.currencies.map((c) => c.currency)])].filter(Boolean);
  return (code) => {
    if (code === null) return '';
    const label = currencyLabel(code, all);
    return /[A-Z]$/.test(label) ? `${label} ` : label;
  };
}

export const day = (iso: string, nowMs: number) => dayText(parseAsof(iso) as number, nowMs);

/** `Tue 22 Dec`. */
export const weekday = (iso: string, nowMs: number) =>
  `${new Date(parseAsof(iso) as number).toLocaleString('en-US', { weekday: 'short', timeZone: 'UTC' })} ${day(iso, nowMs)}`;

/** Whole days from today in Amsterdam to a day; negative once it is past. */
export function daysTo(iso: string, nowMs: number): number {
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Amsterdam' }).format(nowMs);
  return Math.round((Date.parse(iso) - Date.parse(today)) / 86_400_000);
}
export const inDays = (n: number) => (n < 0 ? 'expired' : n === 0 ? 'today' : n === 1 ? '1 day' : `${n} days`);

export const isOption = (p: Position) => p.expiry !== null && p.put_call !== null;
/** `200 Call · 15 Jan 2027`. */
export function contract(p: Position, nowMs: number): string {
  const side = p.put_call === 'C' ? 'Call' : p.put_call === 'P' ? 'Put' : (p.put_call ?? '');
  return [`${p.strike === null ? '' : count(p.strike)} ${side}`.trim(), p.expiry === null ? '' : day(p.expiry, nowMs)].filter(Boolean).join(' · ');
}
export const called = (p: Position) => p.ticker ?? p.underlying ?? p.symbol ?? p.name ?? p.id;

export type SortKey = 'name' | 'quantity' | 'cost_price' | 'price' | 'value_base' | 'pnl_base' | 'pnl_share' | 'next_report' | 'boards';
export type Sort = { key: SortKey; direction: SortDirection };
export const LARGEST: Sort = { key: 'value_base', direction: 'desc' };

function keyOf(p: Position, key: SortKey): number | string | null {
  if (key === 'name') return called(p);
  if (key === 'value_base') return Math.abs(p.value_base); // a short stands where its size puts it
  if (key === 'boards') return p.boards.length;
  return p[key];
}

/** The rows in the order they are drawn: a share, then the options on it. An option on a share or an index that is not held
 * leads its own group. The groups are sorted by their first row. */
export function ordered(positions: readonly Position[], sort: Sort): Array<{ p: Position; under: boolean }> {
  const groups = new Map<string, Position[]>();
  for (const p of positions) groups.set(p.group, [...(groups.get(p.group) ?? []), p]);
  const each = [...groups.values()].map((g) => [...g].sort((a, b) => Number(isOption(a)) - Number(isOption(b)) || (a.expiry ?? '').localeCompare(b.expiry ?? '')));
  each.sort(([a], [b]) => compareValues(keyOf(a, sort.key), keyOf(b, sort.key), sort.direction) || Math.abs(b.value_base) - Math.abs(a.value_base));
  return each.flatMap((g) => g.map((p, i) => ({ p, under: i > 0 })));
}

/** The option that expires first, from today on. */
export function nextExpiry(positions: readonly Position[], nowMs: number): Position | null {
  const coming = positions.filter((p) => isOption(p) && daysTo(p.expiry as string, nowMs) >= 0);
  return coming.reduce<Position | null>((first, p) => (first === null || (p.expiry as string) < (first.expiry as string) ? p : first), null);
}

/** A future has no share of the account, so it is never the largest. */
export const largest = (positions: readonly Position[]) =>
  positions.filter((p) => p.share !== null).reduce<Position | null>((top, p) => (top === null || Math.abs(p.value_base) > Math.abs(top.value_base) ? p : top), null);

export const RANGES = ['1M', '3M', '6M', '1Y'] as const;
export type Range = (typeof RANGES)[number];
const MONTHS: Record<Range, number> = { '1M': 1, '3M': 3, '6M': 6, '1Y': 12 };

/** The days of the range, counted back from the newest one. */
export function within(values: Held['values'], range: Range): Held['values'] {
  if (values.length === 0) return [];
  const [y, m, d] = values[values.length - 1].d.split('-').map(Number);
  const last = new Date(Date.UTC(y, m - MONTHS[range], 0)).getUTCDate(); // 31 March back one month is the end of February
  const from = new Date(Date.UTC(y, m - 1 - MONTHS[range], Math.min(d, last))).toISOString().slice(0, 10);
  return values.filter((v) => v.d >= from);
}

export function chartOf(d: Held, range: Range, symbol: string, nowMs: number): ChartBody {
  const shown = within(d.values, range);
  const [first, last] = [shown[0], shown[shown.length - 1]];
  const moved = first === undefined || first === last ? '' : ` ${money(last.v - first.v, symbol, { signed: true })} since ${day(first.d, nowMs)}.`;
  return {
    kind: 'chart',
    xKind: 'time',
    yLabel: `Account value${symbol === '' ? '' : `, ${symbol.trim()}`}`,
    decimals: 0,
    compactTicks: true,
    method: `IBKR's own value of each day. Deposits and withdrawals are in it.${moved}`,
    t: shown.map((v) => Date.parse(v.d) / 1000),
    series: [{ name: 'Account value', c: shown.map((v) => v.v) }],
  };
}
