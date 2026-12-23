/** The option flow of the opened ticker (#1684), read from the door's `GET /api/v1/flow/<sym>` (`v2/live/flow.py`).
 *
 * The ingest holds the contracts only while a screen sends `flow=` on its quotes request. The figures are IBKR's
 * batched updates: no single prints, and the side is an estimate from the bid/ask midpoint.
 */
import { startStored } from './bars';
import { amsterdamTime, compact, MISSING, num } from '../format/format';

/** One contract. Money is in dollars; the `5` figures are this minute's and the four before it. */
export interface Contract {
  id: number;
  /** YYYYMMDD. */
  exp: string;
  strike: number;
  right: string;
  bid: number | null;
  ask: number | null;
  last: number | null;
  vol: number | null;
  /** The day's premium, volume x VWAP; `null` where IBKR sent no VWAP. */
  prem: number | null;
  /** The premium that traded since the panel was opened. */
  seen: number;
  vol5: number;
  prem5: number;
  above5: number;
  below5: number;
}

export interface Flow {
  ts: number;
  spot: number | null;
  since: number | null;
  /** The option market's own hours. */
  open: boolean;
  contracts: Contract[];
  /** Chosen contracts IBKR refused; they are not in `contracts`. */
  refused?: number;
  /** Contracts with only delayed prices; they are in `contracts`, with empty figures. */
  delayed?: number;
  error?: string;
}

export const FLOW_MS = 1_000;
/** The ingest writes once a second while the market is open, so figures older than this are not live. */
export const OLD_S = 10;

export function startFlow(sym: string, onFlow: (flow: Flow) => void, fetchFn: typeof fetch = fetch): () => void {
  return startStored('flow', FLOW_MS, sym, onFlow, fetchFn);
}

export const isOld = (flow: Flow, nowMs: number): boolean => flow.open && nowMs / 1000 - flow.ts > OLD_S;

export function expiries(flow: Flow): string[] {
  return [...new Set(flow.contracts.map((c) => c.exp))].sort();
}

export interface StrikeRow {
  strike: number;
  call?: Contract;
  put?: Contract;
}

/** One expiry's strikes, ascending; a strike with only one side keeps its row. */
export function strikes(flow: Flow, exp: string): StrikeRow[] {
  const rows = new Map<number, StrikeRow>();
  for (const c of flow.contracts) {
    if (c.exp !== exp) continue;
    const row = rows.get(c.strike) ?? { strike: c.strike };
    row[c.right === 'C' ? 'call' : 'put'] = c;
    rows.set(c.strike, row);
  }
  return [...rows.values()].sort((a, b) => a.strike - b.strike);
}

/** Which side of the midpoint the last five minutes' premium leaned to, as a share of what had a side; `''` when no
 * trade had one. */
export function lean(c: Contract): string {
  const sided = c.above5 + c.below5;
  if (sided <= 0) return '';
  if (Math.abs(c.above5 - c.below5) / c.prem5 < 0.02) return 'balanced'; // of all the premium (avo's rule)
  const [share, side] = c.above5 > c.below5 ? [c.above5, 'ask'] : [c.below5, 'bid'];
  return `${Math.round((share / sided) * 100)}% ${side}`;
}

/** The buckets start empty when the panel opens: until five minutes were seen, the column says since when. */
export const fullFive = (flow: Flow): boolean => flow.since === null || flow.ts - flow.since >= 300;

/** What is missing from the table and why, or `''`. */
export function gaps(flow: Flow): string {
  const { refused = 0, delayed = 0 } = flow;
  const total = flow.contracts.length + refused;
  return [
    refused > 0 ? `IBKR refused ${refused} of ${total} contracts.` : '',
    delayed > 0 ? `${delayed} of ${total} contracts have only delayed prices; their figures stay empty.` : '',
  ].filter(Boolean).join(' ');
}

/** When each contract joined. The server counts one from zero when the price moves and its strike comes in. */
export interface Joined {
  since: number | null;
  at: Map<number, number>;
}

/** shortcut: a contract that joined before this screen's first answer counts from the start; the server's own time per contract would fix it. */
export function join(before: Joined | null, flow: Flow): Joined {
  const known = before !== null && before.since === flow.since ? before.at : null;
  const first = flow.since ?? flow.ts;
  return { since: flow.since, at: new Map(flow.contracts.map((c) => [c.id, known === null ? first : known.get(c.id) ?? flow.ts])) };
}

export interface Stored {
  flow: Flow;
  joined: Joined;
}

/** The next answer beside what is drawn. Opened again after the close, the server has no contracts: the last table stays. */
export function take(before: Stored | null, next: Flow): Stored {
  if (before !== null && before.flow.contracts.length > 0 && !next.open && next.contracts.length === 0) {
    return { ...before, flow: { ...before.flow, open: false } };
  }
  return { flow: next, joined: join(before === null ? null : before.joined, next) };
}

/** What the last-five-minutes columns really hold for the expiry on screen. */
export function fiveLabel(flow: Flow, joined: Joined, exp: string | undefined): string {
  const started = flow.since ?? 0;
  const late = flow.contracts.some((c) => {
    const at = joined.at.get(c.id) ?? started;
    return c.exp === exp && at > started && flow.ts - at < 300;
  });
  if (late) return 'up to 5 min';
  return fullFive(flow) ? '5 min' : `since ${amsterdamTime(flow.since! * 1000)}`;
}

const count = (n: number): string => (n < 1_000 ? num(n) : compact(n));

/** A cell: the premium, and the small line under it. */
export interface Cell {
  figure: string;
  detail: string;
}

export function lastFive(c: Contract | undefined): Cell {
  if (c === undefined || c.vol5 <= 0) return { figure: MISSING, detail: '' };
  return { figure: compact(c.prem5), detail: [count(c.vol5), lean(c)].filter(Boolean).join(' · ') };
}

/** The day so far. Without a VWAP the premium is only what was seen while the panel was open, and it says "partial". */
export function wholeDay(c: Contract | undefined): Cell {
  if (c === undefined || !c.vol) return { figure: MISSING, detail: '' };
  if (c.prem !== null) return { figure: compact(c.prem), detail: count(c.vol) };
  if (c.seen > 0) return { figure: compact(c.seen), detail: 'partial' };
  return { figure: MISSING, detail: count(c.vol) };
}
