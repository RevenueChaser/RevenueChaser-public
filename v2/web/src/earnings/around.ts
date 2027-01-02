/** "Moves around earnings" (avo, 26 Dec 2026, C47): the answer of `/api/earnings/v2/around` (`module_earnings_radar/around.py`) and
 * the words, lines and scale the panel draws of it. No rule and no score reads any of this. */
import type { Window } from './data';

export type Basis = 'own' | 'rel';
export type Line = Array<number | null>;
export type View = { line: Line | null; moves: Line };
export type Report = {
  day: string; day0: string; known: boolean; eps: number | null; est: number | null; beat: boolean | null; unsure: string; also: string[]; counts: boolean; cut: boolean;
  own: View; rel: View | null;
};
export type Mean = { n: number; line: Line | null; partial: number | null };
export type Averages = { all: Mean; beat: Mean; not: Mean; mean: Line; rose: Array<[number, number]> };
/** A session before a report: what was traded in big option trades, `[bullish, bearish]` dollars, or null when none was counted; `why` when it was not read. */
export type OptionDay = { day: string; why: string; short: [number, number] | null; leaps: [number, number] | null };
export type OptionDays = { day: string; places: OptionDay[] };
export type Around = {
  ticker: string; days: number[]; before: number[]; after: number[]; needs: number; side_needs: number; asof: string | null; none: string; why: string;
  sector: { fund: string; name: string } | null; reports: Report[]; implied: { pct: number; up: number; down: number } | null;
  coming: { day: string; out: boolean; day0: string; known: boolean; own: View; rel: View | null } | null;
  windows: Record<Window, Record<Basis, Averages>>; flow: { reports: OptionDays[]; failed: boolean; unlisted?: string[] } | null;
};

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export const dayOf = (iso: string): string => `${Number(iso.slice(8, 10))} ${MONTHS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`;
/** A ratio as "+4.2"; the unit stands in the head of the table and on the axis. */
export const points = (v: number | null | undefined): string => {
  if (v === null || v === undefined) return '—';
  const said = (v * 100).toFixed(1);
  return Number(said) > 0 ? `+${said}` : Number(said) === 0 ? '0.0' : said;
};
export const percent = (v: number | null | undefined): string => (v === null || v === undefined ? '—' : `${points(v)}%`);
export const toneOf = (v: number | null): 'pos' | 'neg' | undefined => (v === null || Number((v * 100).toFixed(1)) === 0 ? undefined : v > 0 ? 'pos' : 'neg');

/** What a report brought, in the numbers of its own row: the surprise is never summed over rows, whose EPS can be of two kinds (#2777). */
export function epsWords(r: Report): string {
  if (r.eps === null || r.est === null) return r.eps === null ? 'EPS not stored' : 'no estimate stored';
  const by = Math.abs(r.eps - r.est).toFixed(2);
  if (r.eps === r.est) return 'met the estimate';
  return `${r.beat ? 'beat' : 'missed'} by $${by === '0.00' ? Math.abs(r.eps - r.est).toFixed(3) : by}`;
}

/** Why a report's row differs from the others: its hour, its day, its prices. */
export function rowNotes(r: Report): string[] {
  return [
    ...(r.known ? [] : ['hour not known']),
    ...(r.also.length === 0 ? [] : [`these weeks also hold the report of ${r.also.map(dayOf).join(' and ')}`]),
    ...(r.unsure !== '' ? [`another source says ${dayOf(r.unsure)}: not in the averages`] : []),
    ...(r.own.line === null ? ['no price from four weeks before: not in the averages'] : []),
  ];
}

/** "4 weeks before", "the last close before the report", "1 day after". */
export function whenOf(day: number): string {
  if (day === 0) return 'the last close before the report';
  const n = Math.abs(day);
  return `${n % 5 === 0 ? `${n / 5} week${n === 5 ? '' : 's'}` : `${n} day${n === 1 ? '' : 's'}`} ${day < 0 ? 'before' : 'after'}`;
}

/** The panel's lines: the past reports, the one that stands out (the coming report, else the newest) and the averages. */
export function drawn(a: Around, window: Window, basis: Basis, split: boolean) {
  const past = a.reports.slice(0, Number(window));
  const averages = a.windows[window][basis];
  const lead = a.coming ?? past[0];
  const mean = (key: 'all' | 'beat' | 'not', name: string, token: string) => ({ key, name, token, ...averages[key] });
  return {
    past, averages,
    lead: { name: a.coming === null ? `Newest report, ${dayOf(lead.day)}` : `${a.coming.out ? 'Report just out' : 'Coming report'}, ${dayOf(lead.day)}`, line: lead[basis]?.line ?? null },
    others: (a.coming === null ? past.slice(1) : past).map((r) => r[basis]?.line ?? null).filter((l): l is Line => l !== null),
    means: split ? [mean('beat', 'Beat', '--pos'), mean('not', 'Did not beat', '--neg')] : [mean('all', 'Average', '--data-1')],
  };
}

/** Round steps of 1, 2 or 5 over every value drawn, 0 always among them. */
export function scale(values: readonly number[]): { lo: number; hi: number; ticks: number[] } {
  const [min, max] = [Math.min(0, ...values), Math.max(0, ...values)];
  const wide = Math.max(max - min, 0.02) * 1.08;
  const raw = wide / 5;
  const size = 10 ** Math.floor(Math.log10(raw));
  const by = ([1, 2, 5].find((n) => raw / size <= n) ?? 10) * size;
  const [lo, hi] = [min - (wide - (max - min)) / 2, max + (wide - (max - min)) / 2];
  const ticks: number[] = [];
  for (let i = Math.ceil(lo / by); i * by <= hi; i++) ticks.push(i * by || 0);
  return { lo, hi, ticks };
}

/** An SVG path over the places that have a value; a missing one breaks the line. */
export function pathOf(line: Line, x: (i: number) => number, y: (v: number) => number, from = 0, to = line.length - 1): string {
  let pen = false;
  let out = '';
  for (let i = Math.max(0, from); i <= to; i++) {
    const v = line[i];
    if (v !== null) out += `${pen ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`;
    pen = v !== null;
  }
  return out;
}

export const lastOf = (line: Line): number => line.reduce((last: number, v, i) => (v === null ? last : i), -1);
