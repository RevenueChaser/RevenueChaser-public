/** The Investors, ETFs, Congress and Insiders tabs as the screen reads them (the board's plan, section 4.5): what the dashboard
 * answers, and v1's words for it (`module_sec_13f/report.py` `INVESTORS_JS`, `ETFS_JS`, `CONGRESS_JS`); Insiders is v2's own. Pure. */
import type { ChartBody, ColumnSpec, Row } from '../board/envelope';
import { compact, num, price } from '../format/format';
import type { InsiderTrade } from '../ticker/data';
import { money, quarterOf, shares, type Head } from './data';

/** The numbers of one of v1's figures (`module_sec_13f/v2_split.lines_of`). */
export type Lines = { x: string[]; lines: Array<{ name: string; y: Array<number | null> }> };
export type TypePart = { label: string; note: string; holdings: Lines | null; sectors: Lines | null; flow: Lines | null };
export type Filer = {
  cik: string;
  name: string;
  note: string;
  period: string | null;
  /** `filed_*` stands on a number the build corrected: what the filing had (#3167). */
  holdings: Array<{ ticker: string; weight: number | null; value: number | null; shares: number | null; change: number | null; filed_shares?: number; filed_value?: number }>;
  style: { period?: string | null; quarters?: number; names?: number | null; value?: number | null; top10_share?: number | null; turnover?: number | null; held_share?: number | null } | null;
  tags: string[];
  series: Lines | null;
};
export type EtfHolding = { ticker: string | null; name: string | null; isin: string | null; country: string | null; weight?: number | null; value: number | null; shares?: number | null; change?: number | 'new' | 'changed' | null };
export type Etf = {
  etf: string;
  name: string | null;
  quarters: Array<{ quarter: string; report_date: string }>;
  quarter: string;
  prev_quarter?: string | null;
  view: { holdings: EtfHolding[]; exited: EtfHolding[]; positions: number; value: number; no_ticker: number; new: number | null; exits: number | null };
};
export type Trade = {
  ticker: string;
  asset: string | null;
  tag: string | null;
  member: string | null;
  office: string;
  owner: string | null;
  type: string | null;
  type_raw: string | null;
  amount: string;
  traded: string | null;
  date_bad: boolean;
  filed: string;
  lag: number | null;
  url: string | null;
  /** The share's move in percent from the trade day's close to its newest, and SPY's over the same sessions (#3268). `to`
   * is that newest session where it is an old one. */
  since?: { pct: number; spy: number | null; to: string | null } | null;
};
export type Congress = { days: number; priced_to?: string | null; rows: Trade[]; no_ticker: number; repeats: number; paper: Array<{ member: string | null; office: string; filed: string; url: string | null }> };

const count = (v: number | null | undefined) => (v === null || v === undefined ? '—' : Math.round(v).toLocaleString('en-US'));
const pct = (v: number | null | undefined, digits = 1) => (v === null || v === undefined ? '—' : `${v.toFixed(digits)}%`);
const share = (v: number | null | undefined) => pct(v === null || v === undefined ? v : v * 100);

/* ── what the tabs remember ────────────────────────────────────────────── */
export const TABS = ['Tickers', 'Investors', 'ETFs', 'Congress', 'Insiders'] as const;
export type Tab = (typeof TABS)[number];
const asTab = (key: unknown): Tab => TABS.find((t) => t.toLowerCase() === key) ?? 'Tickers';
export const WINDOWS: ReadonlyArray<[key: string, label: string]> = [['12', '3 years'], ['20', '5 years'], ['all', 'All quarters']];

/** Where the reader is on the board beside the Tickers table. Null: v1's default, or the last one picked here. */
export type Place = { tab: Tab; mode: 'filer' | 'group'; filer: string | null; window: string; type: string | null; etf: string | null; etfQuarter: string | null; congressQuery: string; insiderQuery: string; insiderTrades: 'sided' | 'all' };
export const HOME: Place = { tab: 'Tickers', mode: 'filer', filer: null, window: '20', type: null, etf: null, etfQuarter: null, congressQuery: '', insiderQuery: '', insiderTrades: 'sided' };
const SEGMENT = /^[A-Za-z0-9_:+-]+(\.[A-Za-z0-9_:+-]+)*$/; // the door's own rule for a piece of a path
const TEXT_MAX = 60; // `core/view_store.py` keeps no longer text in a saved view
const id = (v: unknown) => (typeof v === 'string' && v.length <= TEXT_MAX && SEGMENT.test(v) ? v : null);
/** v1's own (`module_sec_13f/report.py`), for a board that is not there to say them: a filer and an ETF are live reads. */
export const DEFAULTS: Head['defaults'] = { filer: '1067983', etf: 'VTI', type: 'value_investor' };

/** From an address or a saved view; what does not fit is left at its default. v1's `#investors`, `#etfs` and `#congress`
 * open their tab too. */
export function placeFrom(read: (key: string) => unknown, hash = ''): Place {
  const window = read('window');
  const text = (key: string) => {
    const v = read(key);
    return typeof v === 'string' ? v.slice(0, TEXT_MAX) : '';
  };
  return {
    tab: asTab(read('tab') ?? hash.slice(1)),
    mode: read('mode') === 'group' ? 'group' : 'filer',
    filer: id(read('filer')),
    window: WINDOWS.some(([key]) => key === window) ? (window as string) : HOME.window,
    type: id(read('type')),
    etf: id(read('etf')),
    etfQuarter: id(read('etfQuarter')),
    congressQuery: text('congressQuery'),
    insiderQuery: text('insiderQuery'),
    insiderTrades: read('insiderTrades') === 'all' ? 'all' : 'sided',
  };
}
/** What the address says of the place: the tab and the picks of that tab, each where it is not the default. */
export function placeToSearch(place: Place, q: URLSearchParams): void {
  const mine: Record<Tab, Array<keyof Place>> = { Tickers: [], Investors: ['mode', ...(place.mode === 'filer' ? (['filer', 'window'] as const) : (['type'] as const))], ETFs: ['etf', 'etfQuarter'], Congress: ['congressQuery'], Insiders: ['insiderQuery', 'insiderTrades'] };
  for (const key of Object.keys(HOME) as Array<keyof Place>) {
    const value = key === 'tab' ? place.tab.toLowerCase() : place[key];
    const said = key === 'tab' ? place.tab !== HOME.tab : mine[place.tab].includes(key) && value !== HOME[key];
    if (said && value !== null) q.set(key, value);
    else q.delete(key);
  }
}
/** v1's keys: the last filer, ETF and investor type picked in this browser stand where the address names none. */
const KEYS = { filer: 'rc.sec13f.filer', etf: 'rc.sec13f.etf', type: 'rc.sec13f.type' } as const;
type Remembered = keyof typeof KEYS;
export function withRemembered(place: Place): Place {
  const next = { ...place };
  for (const key of Object.keys(KEYS) as Remembered[]) {
    try {
      next[key] ??= id(window.localStorage.getItem(KEYS[key]));
    } catch {
      return next; // no storage in this browser: v1's defaults
    }
  }
  return next;
}
export function remember(key: Remembered, value: string): void {
  try {
    window.localStorage.setItem(KEYS[key], value);
  } catch {
    // not kept: nothing on the page depends on it
  }
}
/** A place as a saved view keeps it: with the picks on the screen, so that a default stays that pick when another one is
 * remembered later. */
export const placeToView = (place: Place, defaults: Head['defaults'] = DEFAULTS) => ({
  ...place,
  tab: place.tab.toLowerCase(),
  filer: place.filer ?? defaults.filer,
  etf: place.etf ?? defaults.etf,
  type: place.type ?? defaults.type,
});

/* ── the charts ────────────────────────────────────────────────────────── */
const OTHER = 'Other';
const short = (label: string) => label.replace(/^20(\d\d) /, '$1 ');
const frame = (x: readonly string[], method: string): Omit<ChartBody, 'series'> => ({ kind: 'chart', xKind: 'value', yLabel: '', t: x.map((_, i) => i), categories: x.map(short), method });

/** The quarters that every filer has closed. A line ends there: a quarter still arriving is a part of itself, and v1's
 * note under the chart names it. */
function closed(lines: Lines, mark: string): { x: string[]; lines: Lines['lines']; left: string } {
  const n = lines.x.filter((label) => !label.endsWith(mark)).length;
  const left = lines.x.slice(n).map((label) => label.slice(0, -mark.length));
  return { x: lines.x.slice(0, n), lines: lines.lines.map((l) => ({ name: l.name, y: l.y.slice(0, n) })), left: left.length === 0 ? '' : ` The lines end before ${left.join(', ')}.` };
}
/** The named holdings as lines. v1 stacks them with "Other" on top; a chart here has at most six lines, so what is left
 * is said in the line under it. */
export function holdingsBody(all: Lines, note: string, mark: string): ChartBody {
  const { x, lines, left } = closed(all, mark);
  const other = lines.find((l) => l.name === OTHER)?.y;
  const rest = other === undefined || x.length === 0 ? '' : ` ${OTHER} is not drawn: ${pct(other[other.length - 1])} in ${x[x.length - 1]}.`;
  return { ...frame(x, note + rest + left), yLabel: '%', decimals: 1, series: lines.filter((l) => l.name !== OTHER).map((l) => ({ name: l.name, c: l.y })) };
}
/** One small chart a sector, all on one scale. */
export function sectorBodies(all: Lines, mark: string): Array<{ name: string; body: ChartBody }> {
  const { x, lines } = closed(all, mark);
  const top = Math.max(0, ...lines.flatMap((l) => l.y.map((v) => v ?? 0))) || 1;
  return lines.map((l) => ({ name: l.name, body: { ...frame(x, ''), decimals: 1, fixedRange: [0, top * 1.08], series: [{ name: '%', c: l.y }] } }));
}
/** Bought and sold on one axis, and the net below on its own. "Sold" comes negative. */
export function flowBodies({ x, lines }: Lines, mark: string): { gross: ChartBody; net: ChartBody } {
  const pick = (names: string[]) => lines.filter((l) => names.includes(l.name)).map((l) => ({ name: l.name, c: l.y }));
  const last = x[x.length - 1];
  const of = `The numbers are those of ${last.endsWith(mark) ? `${last.slice(0, -mark.length)}, filed so far` : last}.`;
  const bars = { mark: 'bars' as const, compactTicks: true, legend: 'last' as const, decimals: 0 };
  return {
    gross: { ...frame(x, `Dollars that filers in both quarters bought (up) and sold (down). ${of}`), ...bars, series: pick(['Bought', 'Sold']) },
    net: { ...frame(x, `Bought less sold. ${of}`), ...bars, series: pick(['Net']) },
  };
}

/* ── one filer ─────────────────────────────────────────────────────────── */
export type Tile = { label: string; value: string };
export function filerTiles({ style }: Filer): Tile[] {
  const s = style ?? {};
  return [
    { label: `13F book${s.period ? `, ${quarterOf(s.period)}` : ''}`, value: money(s.value) },
    { label: 'Names held', value: s.names == null ? '—' : String(s.names) },
    { label: 'Top-10 weight', value: share(s.top10_share) },
    { label: 'Turnover', value: s.turnover == null ? '—' : `${share(s.turnover)} / q` },
  ];
}
export function styleLines({ style: s }: Filer): Array<{ label: string; value: string; note: string }> {
  if (s === null) return [];
  return [
    { label: 'Turnover', value: `${share(s.turnover)} / q`, note: `Half the summed change of the names' weights, median over the last ${s.quarters} quarters` },
    { label: 'Holding period', value: share(s.held_share), note: `of the book in names held in every one of those ${s.quarters} quarters` },
    { label: 'Concentration', value: share(s.top10_share), note: "the ten largest names' share of the book" },
    { label: 'Breadth', value: `${s.names} names`, note: `in ${quarterOf(s.period)}` },
  ];
}
/** A cell as v1 draws it. The row keeps the plain value, which is what a sort reads. */
export type Drawn = { text: string; tone?: 'pos' | 'neg' | 'zero'; tag?: string; sub?: string; link?: { text: string; url: string | null }; after?: string; bar?: number; fixed?: boolean };
const toneOf = (v: number): Drawn['tone'] => (v > 0 ? 'pos' : v < 0 ? 'neg' : 'zero');
export const moved = (change: number | null): Drawn =>
  change === null ? { text: '—', tone: 'zero' } : { text: Math.abs(change) < 0.05 ? 'unchanged' : `${change > 0 ? '+' : ''}${change.toFixed(1)}%`, tone: toneOf(change) };

export const FILER_COLUMNS: ColumnSpec[] = [
  { key: 'ticker', label: 'Ticker', kind: 'text' },
  { key: 'weight', label: 'Weight', kind: 'number' },
  { key: 'value', label: 'Value', kind: 'number' },
  { key: 'change', label: 'Shares vs prior', kind: 'number' },
];
export type Drawing = { row: Row; drawn: Record<string, Drawn> };
const bar = (weight: number | null | undefined, top: number | null | undefined) => (weight ?? 0) / (top || 1);
const filed = (v: number | undefined, say: (v: number) => string): Partial<Drawn> => (v === undefined ? {} : { fixed: true, sub: say(v) });
export const filerRows = (d: Filer, nameOf: (ticker: string) => string): Drawing[] =>
  d.holdings.map((h) => ({
    row: { id: h.ticker, symbol: h.ticker, cells: { ticker: h.ticker, weight: h.weight, value: h.value, change: h.change } },
    drawn: { ticker: { text: h.ticker, sub: nameOf(h.ticker) }, weight: { text: pct(h.weight), bar: bar(h.weight, d.holdings[0].weight) }, value: { text: money(h.value), ...filed(h.filed_value, (v) => `filed ${money(v)}`) }, change: { ...moved(h.change), ...filed(h.filed_shares, (v) => `${shares(h.shares)}, filed ${shares(v)}`) } },
  }));

/* ── one ETF ───────────────────────────────────────────────────────────── */
export function etfTiles(d: Etf): Tile[] {
  const v = d.view;
  return [
    { label: 'Report date', value: d.quarters.find((q) => q.quarter === d.quarter)?.report_date ?? '—' },
    { label: 'Stock positions', value: count(v.positions) },
    { label: 'Stock value', value: money(v.value) },
    { label: `New / sold out vs ${d.prev_quarter || 'quarter before'}`, value: v.new === null ? '—' : `+${v.new} / −${v.exits}` },
  ];
}
export const ETF_COLUMNS: ColumnSpec[] = [
  { key: 'holding', label: 'Holding', kind: 'text' },
  { key: 'weight', label: 'Weight', kind: 'number' },
  { key: 'value', label: 'Value', kind: 'number' },
  { key: 'shares', label: 'Shares', kind: 'number' },
  { key: 'change', label: 'Change in shares', kind: 'number' },
];
export const SOLD_COLUMNS: ColumnSpec[] = [ETF_COLUMNS[0], { key: 'value', label: 'Value before', kind: 'number' }];
/** `new` ranks by all its shares, because that is what was bought; a new CUSIP and no quarter before rank last. */
function changeOf({ change, shares }: EtfHolding): { value: number | null; drawn: Drawn } {
  if (change === 'new') return { value: shares ?? null, drawn: { text: 'new', tone: 'pos' } };
  if (change === 'changed') return { value: null, drawn: { text: 'new CUSIP', tone: 'zero' } };
  if (change === null || change === undefined) return { value: null, drawn: { text: '—', tone: 'zero' } };
  return { value: change, drawn: { text: `${change > 0 ? '+' : change < 0 ? '−' : ''}${count(Math.abs(change))}`, tone: toneOf(change) } };
}
export const etfRows = (holdings: readonly EtfHolding[]): Drawing[] =>
  holdings.map((h, i) => {
    const change = changeOf(h);
    const holding = h.ticker || h.name || h.isin || '—';
    return {
      row: {
        id: String(i),
        ...(h.ticker ? { symbol: h.ticker } : {}),
        cells: { holding, weight: h.weight ?? null, value: h.value, shares: h.shares ?? null, change: change.value },
      },
      drawn: {
        holding: h.ticker ? { text: holding, sub: h.name ?? '' } : { text: holding, tag: 'no ticker', sub: [h.isin, h.country].filter(Boolean).join(' · ') },
        weight: { text: pct(h.weight, 2), bar: bar(h.weight, holdings[0].weight) },
        value: { text: money(h.value) },
        shares: { text: count(h.shares) },
        change: change.drawn,
      },
    };
  });

/* ── Congress ──────────────────────────────────────────────────────────── */
const TYPES: Record<string, [string, Drawn['tone']]> = { buy: ['Buy', 'pos'], sell: ['Sell', 'neg'], sell_partial: ['Sell (partial)', 'neg'], exchange: ['Exchange', 'zero'] };
/** A bought put is no bet on a rise, so an option has no tone. */
export function tradeOf(t: Trade): Drawn {
  const [text, tone] = TYPES[t.type ?? ''] ?? [t.type_raw || '—', 'zero'];
  return { text, tone: t.tag === 'option' ? 'zero' : tone };
}
export function dayOf(iso: string | null, now: Date): string {
  if (!iso) return '—';
  const d = new Date(`${iso}T00:00:00Z`);
  return d.toLocaleDateString('en-US', { day: 'numeric', month: 'short', timeZone: 'UTC', ...(d.getUTCFullYear() === now.getUTCFullYear() ? {} : { year: 'numeric' }) });
}
export const CONGRESS_COLUMNS: ColumnSpec[] = [
  { key: 'ticker', label: 'Ticker', kind: 'text' },
  { key: 'member', label: 'Member', kind: 'text' },
  { key: 'trade', label: 'Trade', kind: 'text' },
  { key: 'amount', label: 'Amount', kind: 'text', sortable: false }, // a band in words: nothing to rank by
  { key: 'traded', label: 'Traded', kind: 'text', subSort: { key: 'filed', label: 'Filed', about: 'the day it was filed' } },
  { key: 'since', label: 'Price since', kind: 'number', subSort: { key: 'spy', label: 'SPY', about: 'what SPY did over the same days' } },
];
/** Only a bought share has a tone: a price that rose is no gain to one who sold, and an option is not the share. */
function sinceOf(t: Trade, now: Date): Drawn {
  if (!t.since) return { text: '—', tone: 'zero' };
  const { pct: own, spy, to } = t.since;
  const drawn = moved(own);
  return { ...drawn, tone: tradeOf(t).tone === 'pos' && drawn.text !== 'unchanged' ? drawn.tone : 'zero', sub: (spy === null ? '' : `SPY ${moved(spy).text}`) + (to === null ? '' : `${spy === null ? '' : ' · '}to ${dayOf(to, now)}`) };
}
export const congressRows = (trades: readonly Trade[], now: Date): Drawing[] =>
  trades.map((t, i) => ({
    row: { id: String(i), symbol: t.ticker, cells: { ticker: t.ticker, member: t.member, trade: tradeOf(t).text, amount: t.amount, traded: t.traded, filed: t.filed, since: t.since?.pct ?? null, spy: t.since?.spy ?? null } },
    drawn: {
      ticker: { text: t.ticker, tag: t.tag ?? undefined, sub: t.asset ?? '' },
      member: { text: t.member || '—', sub: t.office + (t.owner ? ` · ${t.owner}` : '') },
      trade: tradeOf(t),
      traded: { text: dayOf(t.traded, now), sub: t.date_bad ? 'date unreadable · ' : '', link: { text: `filed ${dayOf(t.filed, now)}`, url: t.url }, after: t.lag === null ? '' : ` · ${t.lag} d` },
      since: sinceOf(t, now),
    },
  }));
export function matchTrades(trades: readonly Trade[], query: string): readonly Trade[] {
  const q = query.trim().toLowerCase();
  return q === '' ? trades : trades.filter((t) => [t.ticker, t.asset, t.member].some((s) => (s ?? '').toLowerCase().includes(q)));
}
export function congressCaption(d: Congress, hits: number, query: string, now: Date): string {
  const n = (v: number) => v.toLocaleString('en-US');
  if (d.rows.length === 0) return 'No trade to list.';
  if (hits === 0) return 'No trade matches.';
  return (
    (query.trim() === '' ? '' : `${n(hits)} of `) +
    `${n(d.rows.length)} trades reported in the last ${d.days} days, newest report first (${dayOf(d.rows[0].filed, now)}).` +
    (d.no_ticker ? ` Not listed: ${n(d.no_ticker)} whose asset we could not match to a US ticker (such as municipal and Treasury bonds).` : '') +
    (d.repeats ? ` ${n(d.repeats)} repeated on a later report, shown once.` : '') +
    (d.priced_to ? ` Price since: the share's move from the close of the trade day to ${dayOf(d.priced_to, now)}, without dividends, and SPY's over the same days.` : d.priced_to === null ? ' The prices could not be read, so Price since is empty.' : '')
  );
}

/* ── Insiders ──────────────────────────────────────────────────────────── */
/** The ticker page's rows (`InsiderTrade`), each with its ticker and the day it was first filed. */
export type FiledTrade = InsiderTrade & { ticker: string; filed: string };
/** `total`: of all trades filed in those days, of which the newest are in `rows`. */
export type FiledTrades = { days: number; total: number; rows: FiledTrade[] };
export const INSIDER_COLUMNS: ColumnSpec[] = [
  { key: 'ticker', label: 'Ticker', kind: 'text' },
  { key: 'insider', label: 'Insider', kind: 'text' },
  { key: 'trade', label: 'Trade', kind: 'text' },
  { key: 'traded', label: 'Traded', kind: 'text', subSort: { key: 'filed', label: 'Filed', about: 'the day it was filed' } },
  { key: 'shares', label: 'Shares', kind: 'number' },
  { key: 'price', label: 'Price', kind: 'number' },
  { key: 'value', label: 'Value', kind: 'number' },
];
const SIDES = { buy: 'pos', sale: 'neg' } as const;
export const insiderRows = (trades: readonly FiledTrade[], nameOf: (ticker: string) => string, now: Date): Drawing[] =>
  trades.map((t, i) => ({
    row: { id: String(i), symbol: t.ticker, cells: { ticker: t.ticker, insider: t.name, trade: t.trade, traded: t.day, filed: t.filed, shares: t.shares, price: t.price, value: t.value } },
    drawn: {
      ticker: { text: t.ticker, sub: nameOf(t.ticker) },
      insider: { text: t.others === 0 ? t.name : `${t.name} and ${t.others} more`, sub: t.role },
      trade: { text: t.trade, tone: t.side === null ? 'zero' : SIDES[t.side], sub: t.notes.join(' · ') },
      traded: { text: dayOf(t.day, now), sub: `filed ${dayOf(t.filed, now)}` },
      shares: { text: num(t.shares) },
      price: { text: price(t.price, '$') },
      value: { text: compact(t.value, '$') },
    },
  }));
/** The trades of a ticker, a company or an insider: the buys and sales on the open market, or `all`. */
export function matchInsiders(trades: readonly FiledTrade[], query: string, all: boolean, nameOf: (ticker: string) => string): readonly FiledTrade[] {
  const q = query.trim().toLowerCase();
  return trades.filter((t) => (all || t.side !== null) && (q === '' || [t.ticker, nameOf(t.ticker), t.name].some((s) => s.toLowerCase().includes(q))));
}
export function insiderCaption(d: FiledTrades, shown: readonly FiledTrade[], query: string, now: Date): string {
  const count = (side: InsiderTrade['side'], word: string) => {
    const n = shown.filter((t) => t.side === side).length;
    return `${n.toLocaleString('en-US')} ${word}${n === 1 ? '' : 's'}`;
  };
  const cut = d.total > d.rows.length ? `the newest ${d.rows.length.toLocaleString('en-US')} of ${d.total.toLocaleString('en-US')} trades` : '';
  if (shown.length === 0) return query.trim() === '' ? `No trade filed in the last ${d.days} days.` : `No trade matches${cut === '' ? '' : ` among ${cut}`}.`;
  const other = shown.some((t) => t.side === null) ? `, ${count(null, 'other trade')}` : '';
  return `Filed in the last ${d.days} days, newest first (${dayOf(d.rows[0].filed, now)}): ${count('buy', 'buy')} and ${count('sale', 'sale')} on the open market${other}.${cut === '' ? '' : ` Listed: ${cut}.`}`;
}

/* ── the two cards under Investors ─────────────────────────────────────── */
export type ReportedBy = { total: number; filers: Array<{ cik: string; filer_name: string | null; period: string | null; partial: boolean; managers: string[] }> };
export type Reveal = { cik: string; filer_name: string | null; period: string | null; filed: string; days_late: number; value: number | null; names: number; top_issuer: string | null };
export function reportedCaption(d: ReportedBy, query: string): string {
  if (d.filers.length === 0) return query === '' ? 'Nothing stored yet.' : 'No filer or manager matches.';
  return `${d.total}${d.total === 1 ? ' filer' : ' filers'} in ${quarterOf(d.filers[0].period)}${query === '' ? ' file a combination report or name other managers.' : ' match.'}`;
}
export const managersOf = (m: readonly string[]) => (m.length === 0 ? 'not named' : m.slice(0, 3).join(', ') + (m.length > 3 ? ` +${m.length - 3} more` : ''));
