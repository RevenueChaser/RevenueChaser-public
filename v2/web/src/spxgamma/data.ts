/** What `/api/spxgamma/v2` answers (`module_spx_gamma/v2_split.py`): v1's page of one day as groups of blocks, every
 * sentence and number already in v1's words, so this screen and the phone's print the same text. */
import type { ChartBody } from '../board/envelope';
import { plainDays, wordsOf } from '../format/format';

export type Mark = '' | 'pos' | 'neg' | 'amber' | 'spot' | 'flip';
/** A cell is its text, or its text with a tone. */
export type Cell = string | { t: string; tone: Mark };
export type Level = { label: string; value: number };

export type WeekChart = {
  kind: 'week'; w: number; h: number; left: number; right: number; top: number; bottom: number; label: string;
  bars: { x: number; y: number; w: number; h: number; tone: Mark; title: string }[];
  grid: { y: number; label: string }[];
  ticks: { x: number; label: string }[];
  spot: { x: number; label: string } | null;
  flip: { x: number; label: string } | null;
};
export type MapChart = {
  kind: 'map'; title: string; lines: string[]; lo: number; hi: number; dates: string[]; closes: (number | null)[]; levels: Level[];
  /** `back`: the zone covers only the last so many sessions; null is the whole window. `said`: the zone's ends in the legend. */
  zones: { name: string; lo: number; hi: number; tone: Mark; back: number | null; said: string }[];
};
export type Tornado = { kind: 'tornado'; title: string; range: number; strikes: number[]; values: number[]; texts: string[]; levels: Level[]; /** Only a single stock's chart has one. */ unit?: string };
export type Cumulative = { kind: 'cumulative'; title: string; strikes: number[]; values: number[]; levels: Level[] };
/** v1's four level tiles in v1's order; `at` is null for a level the day has not. */
export type LevelLine = { kind: 'levels'; spot: number | null; flip: number | null; rows: { label: string; value: string; note: string; at: number | null }[] };
export type Card = { title: string; tag: string; badges?: { t: string; tone: Mark; title?: string }[]; legs: { t: string; tone: Mark }[]; blocks: Block[] };

export type Block =
  | WeekChart | MapChart | Tornado | Cumulative
  | { kind: 'note'; text: string; tone: '' | 'foot' }
  | { kind: 'head'; text: string }
  | { kind: 'pairs'; rows: { k: string; v: string; tone: Mark; more: string }[] }
  | { kind: 'table'; head: string[]; rows: Cell[][]; note: string }
  | { kind: 'cards'; cards: Card[] }
  | { kind: 'list'; items: string[] }
  | { kind: 'fold'; title: string; blocks: Block[] }
  | { kind: 'steps'; rows: { n: number; step: string; reading: string; state: string; tone: Mark; on: boolean }[] }
  | { kind: 'verdict'; label: string; value: string; note: string }
  | { kind: 'hero'; label: string; value: string; note: string }
  | LevelLine
  /** `mark` stands on the expiry that goes next. */
  | { kind: 'expiries'; rows: { name: string; value: number; text: string; mark: string }[]; total: string }
  /** Net GEX by strike and expiry: `step` is the signed tint, 0 to 4, `lead` the largest of its column; `outside` is what lies past the strikes shown. */
  | {
      kind: 'grid'; columns: { name: string; note: string }[]; totals: string[]; spot: string; spot_at: number;
      rows: { strike: string; outside: boolean; cells: { t: string; step: number; lead: boolean }[] }[];
    }
  | { kind: 'tiles'; tiles: { label: string; value: string; note: string; tone: Mark }[] }
  | { kind: 'rules'; rows: { k: string; v: string }[] }
  | { kind: 'odds'; rows: { name: string; pct: string; text: string; hourly: string; tone: Mark }[] }
  | { kind: 'legend'; rows: Cell[] }
  | { kind: 'zones'; rows: { name: string; range: string; gamma: string; note: string; tone: Mark }[] }
  | { kind: 'bands'; rows: { title: string; tag: string; tone: Mark; value: string; text: string }[] }
  | { kind: 'chain'; rows: { icon: string; label: string; text: string }[] }
  | { kind: 'scale'; rows: string[][] }
  | { kind: 'bias'; text: string; tone: Mark; facts: { label: string; value: string }[] };

export type Group = { id: string; title: string; label: string; fold: boolean; blocks: Block[] };
export type Page = {
  day: string; newest: string | null; built_from: string; banners: string[]; builder: string; title: string;
  chips: { t: string; tone: Mark }[]; line: string; help: string[]; groups: Group[]; footer: string; source: string;
};
/** `names` comes with a single stock's page (`module_spx_gamma/v2_stock.py`): the picker's names, `day` null for one without a recent chain. */
export type Answer = (Page | { day: null; message: string }) & { names?: { t: string; day: string | null }[] };
/** v1's sentences as a reader writes them: `2026-08-14` is `14 Aug 2026`, `EOD` the close. Two dates stay ISO: `day`, which
 * the address and the calendar ask by, and a chart's own `dates`. The report's section numbers are left off: only some groups have one. */
const said = (text: string): string => plainDays(text).replace(/ EOD\b/g, ' close').replace(/\bREFRESH\b/g, 'Refresh').replace(/^\d+ · (?=[A-Z])/, '');
export const plain = <T,>(answer: T): T => wordsOf(answer, ['day', 'newest', 'built_from', 'dates'], said);
/** A card's tag in words: `BEARISH_BREAKOUT` is `Bearish breakout`, `TREND` is `Trend`; "Flow — unknown" beside Flow says nothing
 * its own sentence does not. */
export const tagText = (tag: string): string => (/ — unknown$/.test(tag) ? '' : /^[A-Z][A-Z_]{4,}$/.test(tag) ? tag[0] + tag.slice(1).toLowerCase().replaceAll('_', ' ') : tag);
/** v1's calendar: `weekday` 0 is Monday; `stored` says whether the day can be opened. */
export type Day = { day: string; weekday: number; stored: boolean; tone: Mark; title: string };

const whole = (v: number) => Math.round(v).toLocaleString('en-US');
/** A strike as it is listed: 392.5 stays 392.5. */
export const strikeText = (v: number) => v.toLocaleString('en-US', { maximumFractionDigits: 2 });

/** Where a level stands on an axis of strikes that are not evenly apart: between its two neighbours, by its distance. */
export function between(strikes: readonly number[], value: number): number {
  const after = strikes.findIndex((s) => s >= value);
  if (after === -1) return strikes.length - 1;
  if (after === 0) return 0;
  return after - 1 + (value - strikes[after - 1]) / (strikes[after] - strikes[after - 1]);
}

export function tornadoBody(t: Tornado): ChartBody {
  // A stock's level needs its cents, an index level in the thousands does not; and nobody knows the dealers' side of a stock.
  const [level, up, down] = t.unit === undefined
    ? [whole, 'Positive GEX (long gamma)', 'Negative GEX (short gamma)'] as const
    : [strikeText, 'Calls outweigh puts', 'Puts outweigh calls'] as const;
  return {
    kind: 'chart', xKind: 'value', yLabel: 'Net GEX', mark: 'bars', legend: 'names', compactTicks: true, axis: 'fixed', fixedRange: [-t.range, t.range],
    t: t.strikes.map((_, i) => i), categories: t.strikes.map(strikeText),
    series: [
      { name: up, c: t.values.map((v) => (v >= 0 ? v : null)) },
      { name: down, c: t.values.map((v) => (v < 0 ? v : null)) },
    ],
    markers: t.levels.map((l) => ({ x: between(t.strikes, l.value), label: `${l.label} ${level(l.value)}` })),
    method: `${t.title}. Unit: ${t.unit ?? 'notional'}. Strikes within 12% of ${t.unit === undefined ? 'spot' : 'the close'}; Fixed cuts the scale near the 95th percentile, and the table gives the value of a bar that runs past it.`,
  };
}

export function cumulativeBody(c: Cumulative): ChartBody {
  return {
    kind: 'chart', xKind: 'value', yLabel: 'Cumulative Net GEX', legend: 'names', compactTicks: true,
    t: c.strikes, series: [{ name: 'Cumulative Net GEX', c: c.values }],
    markers: c.levels.map((l) => ({ x: l.value, label: `${l.label} ${whole(l.value)}` })),
    method: `${c.title}: the running sum of Net GEX over the strikes within 5% of spot, from the lowest up.`,
  };
}

/** The levels from the lowest price up; the ones that print the same price are one, with all their names and notes. */
export function byPrice(rows: LevelLine['rows']): { name: string; value: string; note: string; at: number }[] {
  const out: { name: string; value: string; note: string; at: number }[] = [];
  for (const { label, value, note, at } of rows) {
    if (at === null) continue;
    const same = out.find((o) => o.value === value);
    if (same === undefined) out.push({ name: label, value, note, at });
    else {
      same.name += ` · ${label}`;
      same.note = [same.note, note].filter(Boolean).join(' · ');
    }
  }
  return out.sort((a, b) => a.at - b.at);
}

/** Moves labels apart that would stand on each other, keeping their order and staying inside `lo`..`hi`. */
export function spread(at: readonly number[], gap: number, lo: number, hi: number): number[] {
  const order = at.map((y, i) => ({ y, i })).sort((a, b) => a.y - b.y);
  let last = lo - gap;
  for (const o of order) last = o.y = Math.max(o.y, last + gap);
  last = hi + gap;
  for (const o of [...order].reverse()) last = o.y = Math.min(o.y, last - gap);
  const out: number[] = [];
  for (const o of order) out[o.i] = o.y;
  return out;
}
