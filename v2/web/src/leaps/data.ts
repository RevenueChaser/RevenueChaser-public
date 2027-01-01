/** The LEAPS board as v2 draws it: what `/api/leaps/v2` answers (v1's own payload, `module_leaps/board.py`), and the
 * rules and words of v1's page script, ported. `v1.test.ts` runs v1's own functions beside these. Pure. */
import type { ColumnSpec, Row as TableRow } from '../board/envelope';
import { MISSING } from '../format/format';
import type { Sort } from '../state/url';

export type Product = 'stocks' | 'etfs' | 'index';
type Side = 'C' | 'P';
/** What every row has: the leveraged mark only where the spine calls the name a fund. */
type Common = { t: string; side: Side; prod: Product; con: string; prem: number | null; lev?: boolean };
export type Contract = Common & {
  sym: string;
  dte: number | null;
  vol: number | null;
  oi: number | null;
  next: number | null;
  chg: number | null;
  st: string;
  share: number | null;
  ask: number | null;
  bid: number | null;
  multi: number | null;
  out: boolean;
  roll: string | null;
};
export type Print = Common & { size: number | null; at: string | null; iv: number | null; time: string | null };
export type Session = {
  session: string;
  source: string;
  source_line: string;
  scope: string;
  stored: number;
  min_sessions: number;
  collecting: boolean;
  tested: boolean;
  sessions: Array<{ date: string; contracts: number; source: string; label: string }>;
  rows: Contract[];
  prints: Print[];
  print_default: number;
  print_floors: number[];
  help: string[];
};
/** No session is stored yet: v1's own sentences for that page. */
export type Nothing = { session: null; message: string; hint: string; help: string[] };
export type Answer = Session | Nothing;

/* ── v1's number forms; a missing value is v2's dash ───────────────────── */
export const money = (v: number | null): string => {
  if (v === null) return MISSING;
  const a = Math.abs(v);
  if (a >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (a >= 1e6) return `$${(v / 1e6).toFixed(1)}M`;
  return a >= 1e3 ? `$${Math.round(v / 1e3)}k` : `$${Math.round(v)}`;
};
export const int = (v: number | null): string => (v === null ? MISSING : Math.round(v).toLocaleString('en-US'));
const sign = (v: number) => (v > 0 ? '+' : v < 0 ? '−' : '');
export const signed = (v: number | null): string => (v === null ? '' : sign(v) + int(Math.abs(v)));
export const pct = (v: number | null): string => (v === null ? MISSING : `${Math.round(v * 100)}%`);
export const share = (v: number): string => sign(v) + Math.abs(v).toFixed(2);
/** The opened share's bar on a scale of -1 to +1: from the middle, in per cent of the track. */
export const barOf = (v: number): { left: number; width: number } => {
  const c = Math.max(-1, Math.min(1, v));
  const width = Math.abs(c) * 50;
  return { left: c >= 0 ? 50 : 50 - width, width };
};

/* ── why a row has no share: when the next open interest is read depends on the source (v1 #1779) ─── */
export type Why = { short: string; long: string; warn: boolean };
export function whys(source: string): Record<string, Why> {
  const why = (short: string, long: string, warn = false): Why => ({ short, long, warn });
  const noshare = why('No volume: no share', 'Open interest was read, but the day has no volume to divide by, so no share is shown.');
  /** The day itself has no open interest, so no later read can give a share: not a late read (#3063). */
  const noown = why('No open interest that day', 'No open interest for this day from the provider, so no share is shown.');
  if (source === 'uw')
    return {
      pending: why('Read next morning, 07:30 NY', 'Open interest is read the next trading morning from 07:30 New York (UW).'),
      stale: why('Stale: read did not match', 'Stale: the next-morning read did not line up with this session, so no share is shown.', true),
      missing: why('Missing from next chain', 'Missing: the contract was not in the next-morning chain, so no share is shown.', true),
      noown,
      noshare,
      unread: why('Open interest not read', 'The contract was in the next-morning chain without an open interest, so no share is shown.'),
    };
  const tag = source === 'thetadata' ? 'ThetaData, from 17:20 New York' : 'IBKR, from 16:15 New York';
  return {
    pending: why('Read next evening', `Open interest is read on the next session's evening (${tag}).`),
    stale: why('Stale: not read in time', "Stale: the next session's evening passed without reading this contract, so no share is shown.", true),
    missing: why('Missing from next read', "Missing: the next evening's snapshot finished without this contract, so no share is shown.", true),
    noown,
    noshare,
    unread: why('Open interest not read', "The next evening's snapshot had the contract without an open interest, so no share is shown."),
  };
}
const noOwn = (r: Pick<Contract, 'st' | 'oi'>) => r.st !== 'matched' && r.oi === null;
export function whyOf(r: Pick<Contract, 'st' | 'share' | 'oi' | 'next'>, source: string): Why | null {
  if (r.st === 'matched' && r.share !== null) return null;
  const all = whys(source);
  return all[noOwn(r) ? 'noown' : r.st !== 'matched' ? r.st : r.next === null ? 'unread' : 'noshare'] ?? all.pending;
}

/* ── where the reader is ───────────────────────────────────────────────── */
export const VIEWS = ['Contracts', 'Names', 'Prints'] as const;
export type View = (typeof VIEWS)[number];
export const PRODUCTS: ReadonlyArray<[Product, string]> = [['stocks', 'Stocks'], ['etfs', 'ETFs'], ['index', 'Index']];
export const SIDES: ReadonlyArray<['all' | Side, string]> = [['all', 'Calls and puts'], ['C', 'Calls'], ['P', 'Puts']];
/** The list choice "On any of my lists"; no list id holds a plus. */
export const ANY = '+any';
/** `product` null: the first group that has a contract, as v1 opens. */
export type Place = { tab: View; product: Product | null; side: 'all' | Side; leveraged: boolean; list: string | null; floor: number | null; query: string };
export const HOME: Place = { tab: 'Contracts', product: null, side: 'all', leveraged: false, list: null, floor: null, query: '' };
const LIST_ID = /^[A-Za-z0-9_:+-]+(\.[A-Za-z0-9_:+-]+)*$/; // the door's own rule for a piece of a path
const QUERY_MAX = 20;

/** From an address or a saved view; what does not fit is left at its default. */
export function placeFrom(read: (key: string) => unknown): Place {
  const said = (key: string) => String(read(key) ?? '');
  const floor = Number(said('floor') || Number.NaN);
  return {
    tab: VIEWS.find((v) => v.toLowerCase() === said('tab')) ?? HOME.tab,
    product: PRODUCTS.find(([key]) => key === said('product'))?.[0] ?? null,
    side: SIDES.find(([key]) => key === said('side'))?.[0] ?? HOME.side,
    leveraged: said('leveraged') === 'true',
    list: LIST_ID.test(said('list')) && said('list').length <= 60 ? said('list') : null,
    floor: Number.isInteger(floor) && floor > 0 ? floor : null,
    query: said('query').trim().toUpperCase().slice(0, QUERY_MAX),
  };
}
/** For a saved view: every choice that was made. */
export const placeToView = (p: Place): Record<string, unknown> => Object.fromEntries(Object.entries({ ...p, tab: p.tab.toLowerCase() }).filter(([, v]) => v !== null));
/** The address says each choice that is not the default. */
export function placeToSearch(p: Place, q: URLSearchParams): void {
  for (const key of Object.keys(HOME) as Array<keyof Place>) {
    if (p[key] === HOME[key] || p[key] === null) q.delete(key);
    else q.set(key, key === 'tab' ? p.tab.toLowerCase() : String(p[key]));
  }
}

/* ── which rows ────────────────────────────────────────────────────────── */
type Lists = ReadonlyArray<{ id: string; tickers: readonly string[] }>;
/** v1's `lpSided`: side, a search by the ticker's first letters, my lists, and the leveraged funds, which stay hidden
 * until switched on or searched for. */
function sided(place: Place, lists: Lists): (r: Common) => boolean {
  const { side, query, list, leveraged } = place;
  const mine = list === null ? null : new Set(lists.filter((l) => list === ANY || l.id === list).flatMap((l) => l.tickers));
  return (r) => (side === 'all' || r.side === side) && r.t.startsWith(query) && (mine === null || mine.has(r.t)) && (leveraged || query !== '' || !r.lev);
}

export type Name = { t: string; lev?: boolean; n: number; prem: number; vol: number; chg: number | null; read: number; calls: number; puts: number; cvol: number; pvol: number; out: number; roll: number };
/** v1's `lpNames`: a name's contracts folded into sums. */
export type Summed = Pick<Contract, 't' | 'side' | 'prem' | 'vol' | 'chg' | 'st'> & Partial<Pick<Contract, 'out' | 'roll'>>;
export function namesOf(rows: readonly Summed[]): Name[] {
  const by = new Map<string, Name>();
  for (const r of rows) {
    let g = by.get(r.t);
    if (g === undefined) {
      g = { t: r.t, n: 0, prem: 0, vol: 0, chg: null, read: 0, calls: 0, puts: 0, cvol: 0, pvol: 0, out: 0, roll: 0 };
      by.set(r.t, g);
    }
    g.n += 1;
    g.prem += r.prem ?? 0;
    g.vol += r.vol ?? 0;
    g[r.side === 'C' ? 'calls' : 'puts'] += r.prem ?? 0;
    g[r.side === 'C' ? 'cvol' : 'pvol'] += r.vol ?? 0;
    if (r.st === 'matched' && r.chg !== null) {
      g.chg = (g.chg ?? 0) + r.chg;
      g.read += 1;
    }
    if (r.out) g.out += 1;
    if (r.roll) g.roll += 1;
  }
  return [...by.values()];
}

export type Counts = Record<Product, number>;
export type Strip = Array<{ n: number; label: string; warn?: boolean }>;
export type Listed = { product: Product; moved: boolean; counts: Counts; strip: Strip; source: string; empty: string | null } & (
  | { view: 'Contracts'; rows: Contract[] }
  | { view: 'Names'; rows: Name[] }
  | { view: 'Prints'; rows: Print[] }
);

/** The rows of the picked view, the counts that follow every other choice, and the group that is really shown: a search
 * with no hit in the picked group moves to the first that has one (SPY typed on Stocks), and `moved` says so. */
export function listed(d: Session, place: Place, lists: Lists): Listed {
  const floor = floorOf(d, place);
  const from: ReadonlyArray<Contract | Print> = place.tab === 'Prints' ? d.prints.filter((p) => (p.prem ?? 0) >= floor) : d.rows;
  const kept = from.filter(sided(place, lists));
  const counts: Counts = { stocks: 0, etfs: 0, index: 0 };
  const seen = new Set<string>();
  for (const r of kept) {
    if (place.tab === 'Names' && seen.has(`${r.prod}|${r.t}`)) continue;
    seen.add(`${r.prod}|${r.t}`);
    counts[r.prod] += 1;
  }
  const first = (has: (key: Product) => boolean) => PRODUCTS.find(([key]) => has(key))?.[0];
  const asked = place.product ?? first((key) => d.rows.some((r) => r.prod === key)) ?? 'stocks';
  const product = counts[asked] === 0 && place.query !== '' ? (first((key) => counts[key] > 0) ?? asked) : asked;
  const rows = kept.filter((r) => r.prod === product);
  const names = new Set(rows.map((r) => r.t)).size;
  const base = { product, moved: product !== asked, counts, empty: rows.length > 0 ? null : emptyText(d, place) };
  if (place.tab === 'Prints') return { ...base, view: 'Prints', rows: rows as Print[], strip: [{ n: rows.length, label: 'prints' }, { n: names, label: 'names' }], source: 'Source: Unusual Whales (ended 6 Dec 2026)' };
  const contracts = rows as Contract[];
  const at = (...states: string[]) => contracts.filter((r) => !noOwn(r) && states.includes(r.st)).length;
  const [pending, without, stale] = [at('pending'), contracts.filter(noOwn).length, at('stale', 'missing')];
  const strip: Strip = [
    { n: rows.length, label: 'contracts' },
    { n: names, label: 'names' },
    { n: at('matched'), label: 'matched' },
    ...(pending > 0 ? [{ n: pending, label: 'waiting for open interest' }] : []),
    ...(without > 0 ? [{ n: without, label: 'without open interest that day' }] : []),
    { n: stale, label: 'stale or missing', warn: stale > 0 },
  ];
  return place.tab === 'Names' ? { ...base, view: 'Names', rows: namesOf(contracts), strip, source: d.source_line } : { ...base, view: 'Contracts', rows: contracts, strip, source: d.source_line };
}
export const floorOf = (d: Session, place: Place): number => (d.print_floors.includes(place.floor ?? -1) ? (place.floor as number) : d.print_default);
export const floorText = (v: number): string => (v >= 1e6 ? `$${Math.floor(v / 1e6)}M and up` : `$${Math.floor(v / 1e3)}k and up`);

function emptyText(d: Session, place: Place): string {
  if (place.query !== '' || place.list !== null) return 'Nothing matches the search or the list in this group.';
  if (place.tab !== 'Prints') return 'No contract in this group for this session.';
  return d.source === 'uw'
    ? d.prints.length > 0 ? 'No print this large in this group for this session.' : 'No prints are stored for this session.'
    : 'Prints came from Unusual Whales and end with its last session (30 Nov 2026); IBKR and ThetaData sessions have none.';
}

/* ── the tables ────────────────────────────────────────────────────────── */
/** Only Unusual Whales gave a premium and the side of a trade; the evening reads have neither. */
export const hasPremium = (d: Pick<Session, 'source'>): boolean => d.source === 'uw';

export function columnsOf(d: Session, view: View): ColumnSpec[] {
  const col = (key: string, label: string, kind: ColumnSpec['kind'], more: Partial<ColumnSpec> = {}): ColumnSpec => ({ key, label, kind, ...more });
  // Only Unusual Whales gave one; without it the column would be a dash on every row.
  const prem = view === 'Prints' || hasPremium(d) ? [col('prem', 'Premium', 'number')] : [];
  const flags = col('flags', 'Flags', 'text', { sortable: false });
  if (view === 'Prints')
    return [col('t', 'Print', 'text', { detailKey: 'con' }), ...prem, col('at', 'Side (estimate)', 'text'), col('time', 'Time (NY)', 'text'), col('size', 'Size', 'number'), col('iv', 'IV', 'number')];
  if (view === 'Names')
    return [col('t', 'Name', 'text', { detailKey: 'con' }), ...prem, col('sides', 'Calls · puts', 'text', { sortable: false }), col('vol', 'Volume', 'number'), col('chg', 'Open interest change', 'number', { detailKey: 'read' }), col('n', 'Contracts', 'number'), flags];
  return [
    col('t', 'Contract', 'text', { detailKey: 'con' }),
    ...prem,
    // Nothing is ranked by the measure itself until it is collected and tested (#746 step 6).
    col('share', 'Opened share', 'number', { sortable: !d.collecting && d.tested }),
    col('vol', 'Volume', 'number'),
    col('oi', 'Open interest', 'number', { detailKey: 'move', subSort: { key: 'chg', label: 'Change', about: 'the change in open interest, the largest rise first' } }),
    ...(hasPremium(d) ? [col('ask', 'At ask', 'number'), col('bid', 'At bid', 'number'), col('multi', 'Multi-leg', 'number')] : []),
    flags,
  ];
}

/** The sort asked for where the view can rank by it, else v1's: premium where the session has one, volume where not. */
export function sortOf(d: Session, view: View, asked: Sort | null): Sort {
  const usual: Sort = { key: view === 'Prints' || hasPremium(d) ? 'prem' : 'vol', direction: 'desc' };
  const can = asked !== null && columnsOf(d, view).some((c) => (c.key === asked.key && c.sortable !== false) || c.subSort?.key === asked.key);
  return can ? asked : usual;
}

const AT: Record<string, string> = { ask: 'At ask', bid: 'At bid', mid: 'Mid' };
export type Flag = { text: string; warn: boolean };

/** One row for the table. `cells` carry what a column sorts by; the words drawn come from `text`. */
export function tableRow(l: Listed, r: Contract | Name | Print, i: number, d: Session): TableRow {
  const row = (id: string, cells: TableRow['cells']): TableRow => ({ id, symbol: r.t, etf: l.product === 'etfs', cells: { t: r.t, ...cells } });
  if (l.view === 'Prints') {
    const p = r as Print;
    return row(`p${i}`, { con: p.con, prem: p.prem, at: AT[p.at ?? ''] ?? 'No side', time: p.time, size: p.size, iv: p.iv, 'title.at': "UW's side tag: an estimate, not who bought" });
  }
  if (l.view === 'Names') {
    const g = r as Name;
    const [calls, puts] = hasPremium(d) ? [money(g.calls), money(g.puts)] : [int(g.cvol), int(g.pvol)];
    return row(g.t, { con: `${g.n} ${g.n === 1 ? 'contract' : 'contracts'}`, prem: hasPremium(d) ? g.prem : null, sides: `Calls ${calls} · Puts ${puts}`, vol: g.vol, chg: g.chg, read: `${g.read} of ${g.n} read`, n: g.n });
  }
  const c = r as Contract;
  const matched = c.st === 'matched';
  const move = matched && c.chg !== null ? signed(c.chg) : c.st === 'pending' ? (hasPremium(d) ? 'next morning' : 'next evening') : c.st === 'stale' ? 'stale' : 'not read';
  return row(c.sym, {
    con: c.con, prem: c.prem, share: c.share, vol: c.vol, oi: matched && c.next !== null ? c.next : c.oi, move: move === '' ? null : move, chg: c.chg,
    ask: c.ask, bid: c.bid, multi: c.multi, 'title.oi': `Open interest before: ${int(c.oi)}`, 'title.share': whyOf(c, d.source)?.long ?? null,
  });
}

export function flagsOf(l: Listed, r: Contract | Name | Print): Flag[] {
  if (l.view === 'Prints') return [];
  const { out, roll } = r as Contract | Name;
  const many = l.view === 'Names';
  return [
    ...(out ? [{ text: `Beyond ±1${many ? ` × ${out}` : ''}`, warn: true }] : []),
    ...(roll ? [{ text: many ? `Possible roll × ${roll}` : `Possible roll ↔ ${roll}`, warn: false }] : []),
  ];
}

/** The words of a figure, by its column: v1's forms. */
export function textOf(key: string, v: unknown): string {
  const n = typeof v === 'number' ? v : null;
  if (key === 'prem') return money(n);
  if (key === 'share') return n === null ? MISSING : share(n);
  if (key === 'chg') return n === null ? MISSING : signed(n) || '0';
  if (['ask', 'bid', 'multi', 'iv'].includes(key)) return pct(n);
  if (['vol', 'oi', 'size', 'n'].includes(key)) return int(n);
  return v === null || v === undefined ? MISSING : String(v);
}
