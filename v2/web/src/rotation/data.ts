/** What the dashboard answers for the Sector Rotation board (`module_sector_rotation/v2_split.py`), and v1's page script
 * (`module_sector_rotation/report.py` `JS`, `RRG_JS`; `heatmap.py` `PANEL_JS`) as plain functions: which funds stand on the
 * map, what a dot says, and what the stock heatmap counts, colours and calls its parts. */
import type { ColumnSpec, Row } from '../board/envelope';
import { plainDays } from '../format/format';

export type Quadrant = 'LEADING' | 'WEAKENING' | 'LAGGING' | 'IMPROVING';
export const QUADRANTS: readonly Quadrant[] = ['LEADING', 'IMPROVING', 'WEAKENING', 'LAGGING'];
/** RS-Ratio and RS-Momentum, 100 in the middle, and the Sunday that ends the week. */
export type Point = [number, number, string];
/** What the page fills in after it stands (`/api/rotation/v2/extras`). */
export type Money = {
  flow_1w: { pct: number | null; text: string; title: string }; flow_4w: { pct: number | null; text: string; title: string };
  holders: Words; held: Words; owners_title: string;
};
export type Extras = { early_note: string; funds: Record<string, Money> };
type Words = { n: number | null; text: string };
export type Fund = {
  ticker: string; name: string; group: string; by_data: string; quadrant: string; early: boolean; watch: boolean; holds: boolean;
  rs_1w: number | null; rs_1m: number | null; rs_3m: number | null; ratio: number | null; momentum: number | null; close: number | null; price: string;
  points: (Point | null)[] | null; weeks_in_quadrant: number | null; differs: string;
  /** The count of weeks stopped at a week that is not stored: the run may be longer. */
  weeks_at_least: boolean;
} & Money;
export type Named = { ticker: string; name: string };
export type Ranked = Named & { quadrant: string; ratio: string; differs: string };
export type MacroRow = Named & { block: string; last: string; last_date: string; chg_1w: Words; chg_4w: Words; chg_13w: Words; pct_1y: number | null; spark: number[] };
type Side = { rows: (Named & { score: number })[]; empty: string };
export type UpVolume = { asof: string; up: Side; down: Side; partial: string; about: string[] };
export type Board = {
  as_of: string; fetched: string; count: number; sub: string; help: string[]; notes: string[]; counts: Record<string, number>;
  early: Named[]; early_note: string; breakdowns: Named[]; strongest: Ranked[]; weakest: Ranked[];
  groups: string[]; industry: string[]; themes: Record<string, string[]>; rows: Fund[]; macro: { note: string; rows: MacroRow[] } | null; up_volume: UpVolume;
  /** What the trail buttons cannot draw: the weeks that are not stored; empty when all are. */
  trail_note: string;
};
/** The board as its first read brings it, without the slow parts. */
export type Main = Omit<Board, 'rows' | 'early_note'> & { rows: Omit<Fund, keyof Money>[] };
export type Answer = Main | { as_of: null; message: string; help: string[]; up_volume: UpVolume };
export type Holding = Named & { weight: number; industry?: string; rs_1w?: number | null; rs_1m?: number | null; rs_3m?: number | null; close?: number | null };
export type Holdings = {
  ticker: string; kind: 'industries' | 'holdings'; title: string; rows: Holding[]; source: string;
  link: { label: string; url: string; licence: string } | null; empty: string;
};
export type Stop = { ratio: number; momentum: number; quadrant: string; rs_1w: number | null; rs_1m: number | null; rs_3m: number | null };
export type Trail = {
  weeks: { week: string; day: string; label: string }[]; start: string | null; end: string | null;
  etfs: (Named & { group: string; points: (Stop | null)[] })[];
};

/** The first read with the slow parts, or with a word in their place: "…" while they are read, "—" when they could not be. */
export function withExtras(b: Main, more: Extras | null, failed: boolean): Board {
  const word = more === null && !failed ? '…' : '—';
  const blank = { pct: null, n: null, text: word, title: '' };
  const none: Money = { flow_1w: blank, flow_4w: blank, holders: blank, held: blank, owners_title: '' };
  return { ...b, early_note: more?.early_note ?? word, rows: b.rows.map((f) => ({ ...f, ...(more?.funds[f.ticker] ?? none) })) };
}

/** A number as v1's server writes it: an exact half goes to the even digit, where `toFixed` rounds it up (2.25 is 2.2). */
export function fixed(v: number, digits: 1 | 2): string {
  if ((Math.abs(v) * 2 ** (digits + 1)) % 2 !== 1) return v.toFixed(digits);
  const down = Math.floor(Math.abs(v) * 10 ** digits);
  return ((Math.sign(v) * (down + (down % 2))) / 10 ** digits).toFixed(digits);
}
/** What a move reads as with one digit: -0.03 is no move, so it takes no sign and no tone. */
export const read1 = (v: number) => Number(fixed(v, 1)) || 0;
export const signed = (v: number | null | undefined) => (v == null ? '—' : read1(v) === 0 ? '0.0%' : `${v < 0 ? '' : '+'}${fixed(v, 1)}%`);
export const title = (word: string) => word.charAt(0) + word.slice(1).toLowerCase();
/** v1 `_ticker_label`. */
export const labelOf = (n: Named) => (n.name === '' ? n.ticker : `${n.ticker} — ${n.name}`);

/** Every choice of the page. */
export type Place = {
  page: 'Map' | 'Trail'; group: string; theme: string | null; weeks: number; tab: 'Rotation' | 'Price, flows, owners'; universe: string | null; period: string; scale: 'Fixed' | 'By spread'; look: 'Map' | 'List';
  /** The trail page's weeks, by the Sunday that ends each; without them the last eight. */
  start: string | null; end: string | null;
};
export const HOME: Place = { page: 'Map', group: 'sector', theme: null, weeks: 8, tab: 'Rotation', universe: null, period: '1D', scale: 'Fixed', look: 'Map', start: null, end: null };
export const TRAILS = [4, 8, 13] as const;
/** A choice's own word in an address; the first of each pair is how the page opens. */
const WORDS: Record<string, string> = { Trail: 'trail', 'Price, flows, owners': 'flows', 'By spread': 'by-spread', List: 'list' };
/** The page as an address or a saved view keeps it: only what differs from how it opens. */
export function placeToView(p: Place): Record<string, string | number> {
  const kept = (Object.keys(HOME) as (keyof Place)[]).filter((key) => p[key] !== HOME[key] && p[key] !== null);
  return Object.fromEntries(kept.map((key) => [key, WORDS[String(p[key])] ?? (p[key] as string | number)]));
}
export function placeFrom(read: (key: string) => unknown): Place {
  const text = (key: string) => {
    const v = read(key);
    return typeof v === 'string' && v !== '' ? v : null;
  };
  const weeks = Number(read('weeks'));
  const [start, end] = ['start', 'end'].map(text);
  const range = [start, end].every((d) => d !== null && /^\d{4}-\d\d-\d\d$/.test(d)) ? { start, end } : { start: null, end: null };
  return {
    ...range,
    page: text('page') === 'trail' ? 'Trail' : 'Map', group: text('group') ?? HOME.group, theme: text('theme'), weeks: TRAILS.find((n) => n === weeks) ?? HOME.weeks,
    tab: text('tab') === 'flows' ? 'Price, flows, owners' : 'Rotation',
    universe: text('universe'), period: text('period') ?? HOME.period, scale: text('scale') === 'by-spread' ? 'By spread' : 'Fixed', look: text('look') === 'list' ? 'List' : 'Map',
  };
}

/** v1 `rowVisible`: a theme shows its own funds whatever their group; the industry layer holds rows of other groups too. */
export function shows(f: { ticker: string; group: string }, d: Pick<Board, 'themes' | 'industry'>, p: Pick<Place, 'group' | 'theme'>): boolean {
  if (p.theme !== null) return (d.themes[p.theme] ?? []).includes(f.ticker);
  return f.group === p.group || (p.group === 'industry' && d.industry.includes(f.ticker));
}

/** One fund's path on the map; `note` is said in full at its newest point, `stops` at each of a trail's points. */
export type Path = { ticker: string; label: string; quadrant: string; differs: string; points: (Point | null)[]; note: string[]; stops?: (string[] | null)[] };

/** The map's paths, as v1 `drawRRG` picks them: funds with a point this week, the last `weeks` weeks of each. */
export function pathsOf(d: Board, p: Place): Path[] {
  return d.rows
    .filter((f) => shows(f, d, p) && f.points !== null && f.points[f.points.length - 1] !== null)
    .map((f) => ({ ticker: f.ticker, label: f.ticker, quadrant: f.quadrant, differs: f.differs, points: (f.points ?? []).slice(-p.weeks), note: dotWords(f) }));
}
/** What v1's tooltip says of a dot (`rrgTip`), but a move that reads as zero takes no sign, as in the table. */
export function dotWords(f: Fund): string[] {
  const last = f.points?.[f.points.length - 1];
  // Written by v1's page script, not by its server: an exact half goes up here.
  const move = (v: number | null) => (v === null ? '—' : `${Number(v.toFixed(1)) > 0 ? '+' : ''}${v.toFixed(1).replace(/^-(?=0\.0$)/, '')}%`);
  return [
    `${f.ticker} ${f.name}`,
    ...(last == null ? [] : [`Ratio ${last[0].toFixed(1)} · Momentum ${last[1].toFixed(1)}`]),
    `${f.quadrant.toLowerCase()} for ${f.weeks_at_least ? 'at least ' : ''}${f.weeks_in_quadrant} wk · vs SPY 4w ${move(f.rs_1m)} · 12w ${move(f.rs_3m)}`,
    ...(f.differs === '' ? [] : [`position in ${f.differs.toLowerCase()}, held by the band`]),
  ];
}

/** The trail page's paths: a dot a week, each with v1's words. */
export function trailPaths(t: Trail, d: Pick<Board, 'themes' | 'industry'>, p: Place, hidden: ReadonlySet<string>): Path[] {
  const weeks = t.weeks.filter((w) => t.start !== null && t.end !== null && w.week >= t.start && w.week <= t.end);
  return t.etfs
    .filter((e) => shows(e, d, p) && !hidden.has(e.ticker))
    .map((e) => {
      const stops = e.points.map((s, i) =>
        s === null
          ? null
          : [`${labelOf(e)}`, `${plainDays(weeks[i].day)} (${weeks[i].label}) · ${title(s.quadrant)}`, `RS-Ratio ${s.ratio.toFixed(2)} · RS-Momentum ${s.momentum.toFixed(2)}`,
              `RS 1W ${signed(s.rs_1w)} · 1M ${signed(s.rs_1m)} · 3M ${signed(s.rs_3m)}`],
      );
      const last = e.points.reduce((at, s, i) => (s === null ? at : i), 0);
      return {
        ticker: e.ticker, label: e.name === '' ? e.ticker : e.name, quadrant: e.points[last]?.quadrant ?? '', differs: '', stops, note: stops[last] ?? [labelOf(e)],
        points: e.points.map((s, i) => (s === null ? null : [s.ratio, s.momentum, weeks[i].week])),
      };
    });
}

/** v1's thirteen columns; the name stands under its ticker. */
const COLUMNS: readonly ColumnSpec[] = [
  { key: 'ticker', label: 'Ticker', kind: 'text', detailKey: 'name', subSort: { key: 'name', label: 'Name', about: 'name' } },
  { key: 'quadrant', label: 'Quadrant', kind: 'text' },
  { key: 'rs_1w', label: 'RS 1W', kind: 'number' },
  { key: 'rs_1m', label: 'RS 1M', kind: 'number' },
  { key: 'rs_3m', label: 'RS 3M', kind: 'number' },
  { key: 'ratio', label: 'RS-Ratio', kind: 'number' },
  { key: 'momentum', label: 'RS-Momentum', kind: 'number' },
  { key: 'close', label: 'Price', kind: 'number' },
  { key: 'flow_1w', label: 'Flow 1W', kind: 'number' },
  { key: 'flow_4w', label: 'Flow 4W', kind: 'number' },
  { key: 'holders', label: 'Holders', kind: 'number' },
  { key: 'held', label: '$ held', kind: 'number' },
];
/** Beside the map there is room for half of them: a switch shows the fund's place, or its price, flows and owners. */
export const columnsOf = (tab: Place['tab']): ColumnSpec[] => COLUMNS.filter((_, i) => i === 0 || i < 7 === (tab === 'Rotation'));
/** v1's header tooltips. */
export const ABOUT: Record<string, string> = {
  close: 'Total-return close of the last completed week the session stands for, the close the RS numbers are measured on',
  flow: "Change in the fund's shares outstanding times its price, as a % of its size at the window's start (SSGA's own daily count for the 11 Select Sector SPDRs where it is stored, and an SSGA cell says so; otherwise Compustat's daily count, one session behind the issuer)",
  flow_1w: 'Last 5 sessions',
  flow_4w: 'Last 21 sessions',
  holders: 'Institutions holding it in the newest settled 13F quarter, change on the quarter before',
  held: 'Dollars those institutions hold, change on the quarter before; no % for an ETF, whose units change daily',
};
/** A cell in v1's words. */
export function cellOf(f: Fund, key: string): string {
  switch (key) {
    case 'quadrant': return title(f.quadrant);
    case 'rs_1w': case 'rs_1m': case 'rs_3m': return signed(f[key]);
    case 'ratio': case 'momentum': return f[key] === null ? '—' : fixed(f[key], 1);
    case 'close': return f.price;
    case 'flow_1w': case 'flow_4w': case 'holders': case 'held': return f[key].text;
    default: return f.ticker;
  }
}
/** The sign a cell's number is coloured by; the axes turn at 100. */
export function signOf(f: Fund, key: string): number | null {
  switch (key) {
    case 'rs_1w': case 'rs_1m': case 'rs_3m': return f[key] === null ? null : read1(f[key]);
    case 'ratio': case 'momentum': return f[key] === null ? null : read1(f[key] - 100);
    case 'flow_1w': case 'flow_4w': return f[key].pct;
    default: return null;
  }
}
/** Sorted by its quadrant a list stands as v1's does: Leading, Improving, Weakening, Lagging, the strongest momentum first. */
export function tableRow(f: Fund, place: number): Row {
  return {
    id: f.ticker, ...(f.watch ? { symbol: f.ticker, etf: true } : {}),
    cells: {
      ticker: f.ticker, name: f.name, 'title.name': f.by_data === '' ? f.name : `${f.name}, by holdings: ${f.by_data}`, quadrant: place, rs_1w: f.rs_1w, rs_1m: f.rs_1m, rs_3m: f.rs_3m, ratio: f.ratio, momentum: f.momentum, close: f.close,
      flow_1w: f.flow_1w.pct, flow_4w: f.flow_4w.pct, holders: f.holders.n, held: f.held.n,
    },
  };
}

/** `[ticker, name, sector, industry, billions, change per period]`, as v1's heatmap embeds a stock. */
export type Stock = [string, string, string, string, number, ...(number | null)[]];
export type Heat = { as_of: string; periods: string[]; stops: number[]; stocks: Stock[]; universes: { id: string; name: string; idx: number[] }[] };
/** What the heatmap shows: one universe, one period, and a sector opened alone or none. */
export type HeatView = { names: Stock[]; period: number; stop: number; open: string | null };

export const pct2 = (v: number | null) => (v === null ? '—' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(2)}%`);
export const cap = (b: number) => (b >= 1000 ? `$${(b / 1000).toFixed(2)}T` : b >= 1 ? `$${Math.round(b)}B` : `$${Math.round(b * 1000)}M`);
export const moved = (s: Stock, period: number) => (s[5 + period] ?? null) as number | null;

export function heatView(h: Heat, p: Place, open: string | null): HeatView {
  const universe = h.universes.find((u) => u.id === p.universe) ?? h.universes[0];
  const period = Math.max(0, h.periods.indexOf(p.period));
  const names = (universe?.idx ?? []).map((i) => h.stocks[i]).filter((s) => open === null || s[2] === open);
  // By spread: the 90th percentile of the moves shown, so a quiet day has colours too (v1 `stop`).
  const moves = names.map((s) => moved(s, period)).filter((v): v is number => v !== null).map(Math.abs).sort((a, b) => a - b);
  const stop = p.scale === 'Fixed' || moves.length === 0 ? h.stops[period] : Math.max(0.5, moves[Math.floor((moves.length - 1) * 0.9)]);
  return { names, period, stop, open };
}
/** How strongly a move colours its tile, in percent of the tone; null keeps the plain surface (v1 `colour`). */
export function strength(v: number | null, stop: number): { tone: 'pos' | 'neg'; share: number } | null {
  if (v === null) return null;
  const t = Math.max(-1, Math.min(1, v / stop));
  return { tone: t >= 0 ? 'pos' : 'neg', share: Math.round(Math.abs(t) ** 0.75 * 78) + 6 };
}
export type HeatGroup = { name: string; members: Stock[]; v: number; avg: number | null };
/** Sectors, or the industries of the open one, each with its cap-weighted move (v1 `groups`). */
export function heatGroups({ names, period, open }: HeatView): HeatGroup[] {
  const by = new Map<string, Stock[]>();
  names.forEach((s) => {
    const key = open === null ? s[2] : s[3];
    by.set(key, [...(by.get(key) ?? []), s]);
  });
  return [...by].map(([name, members]) => {
    const known = members.filter((s) => moved(s, period) !== null);
    const weight = known.reduce((sum, s) => sum + s[4], 0);
    return { name, members, v: members.reduce((sum, s) => sum + s[4], 0), avg: weight === 0 ? null : known.reduce((sum, s) => sum + s[4] * (moved(s, period) as number), 0) / weight };
  });
}
/** The legend's steps and its sentence (v1 `drawRamp`). */
export function ramp({ stop, period }: HeatView, scale: Place['scale'], periods: readonly string[]): { steps: { v: number; text: string }[]; words: string } {
  return {
    steps: [-1, -2 / 3, -1 / 3, 0, 1 / 3, 2 / 3, 1].map((f) => {
      const v = f * stop;
      return { v, text: v === 0 ? '0' : `${v > 0 ? '+' : '−'}${Math.abs(v).toFixed(stop < 4 ? 1 : 0)}` };
    }),
    words: `${scale === 'Fixed' ? `Colour scale fixed at ±${stop}% for ${periods[period]}` : `Colour scale ±${stop.toFixed(1)}%: 90 % of the names shown moved less over ${periods[period]}`} (a move past it is full colour).`,
  };
}
