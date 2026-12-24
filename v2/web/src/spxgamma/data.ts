/** What `/api/spxgamma/v2` answers (`module_spx_gamma/v2_split.py`): v1's page of one day as groups of blocks, every
 * sentence and number already in v1's words, so this screen and the phone's print the same text. */
import type { ChartBody } from '../board/envelope';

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
  /** `back`: the zone covers only the last so many sessions; null is the whole window. */
  zones: { name: string; lo: number; hi: number; tone: Mark; back: number | null }[];
};
export type Tornado = { kind: 'tornado'; title: string; range: number; strikes: number[]; values: number[]; texts: string[]; levels: Level[] };
export type Cumulative = { kind: 'cumulative'; title: string; strikes: number[]; values: number[]; levels: Level[] };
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
export type Answer = Page | { day: null; message: string };
/** v1's calendar: `weekday` 0 is Monday; `stored` says whether the day can be opened. */
export type Day = { day: string; weekday: number; stored: boolean; tone: Mark; title: string };

const whole = (v: number) => Math.round(v).toLocaleString('en-US');

/** Where a level stands on an axis of strikes that are not evenly apart: between its two neighbours, by its distance. */
export function between(strikes: readonly number[], value: number): number {
  const after = strikes.findIndex((s) => s >= value);
  if (after === -1) return strikes.length - 1;
  if (after === 0) return 0;
  return after - 1 + (value - strikes[after - 1]) / (strikes[after] - strikes[after - 1]);
}

export function tornadoBody(t: Tornado): ChartBody {
  return {
    kind: 'chart', xKind: 'value', yLabel: 'Net GEX', mark: 'bars', legend: 'names', compactTicks: true, axis: 'fixed', fixedRange: [-t.range, t.range],
    t: t.strikes.map((_, i) => i), categories: t.strikes.map(whole),
    series: [
      { name: 'Positive GEX (long gamma)', c: t.values.map((v) => (v >= 0 ? v : null)) },
      { name: 'Negative GEX (short gamma)', c: t.values.map((v) => (v < 0 ? v : null)) },
    ],
    markers: t.levels.map((l) => ({ x: between(t.strikes, l.value), label: `${l.label} ${whole(l.value)}` })),
    method: `${t.title}. Unit: notional. Strikes within 12% of spot; Fixed cuts the scale near the 95th percentile, and the table gives the value of a bar that runs past it.`,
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

/** The calendar as months of Monday-to-Friday weeks, as v1 draws it. */
export function months(days: readonly Day[]): { name: string; weeks: (Day | null)[][] }[] {
  const out: { name: string; weeks: (Day | null)[][] }[] = [];
  for (const d of days) {
    const name = d.day.slice(0, 7);
    if (out.at(-1)?.name !== name) out.push({ name, weeks: [] });
    const { weeks } = out[out.length - 1];
    if (weeks.length === 0 || d.weekday === 0) weeks.push([null, null, null, null, null]);
    weeks[weeks.length - 1][d.weekday] = d;
  }
  return out;
}
