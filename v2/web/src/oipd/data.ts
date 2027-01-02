/** The numbers of the Implied Probability screen. v1 (`module_oipd/report.py`, its page script) is the input:
 * `v1.test.ts` runs v1's own functions beside these. Every other word comes from the server. */
import type { ChartBody, SeriesSpec } from '../board/envelope';
import { MISSING, plainDays, wordsOf } from '../format/format';
import type { FilterMeta, FilterRow } from '../screener/filters';

export type Expiry = {
  date: string; dte: number; forward: number; n: number; mean: number | null; atm_iv: number | null;
  /** The lowest and the highest strike of the fit, and the server's sentence where the 5 % or 95 % point lies outside them; an older server sends
   * neither. */
  quoted?: [low: number, high: number]; past_quotes?: string | null;
  density_flag: boolean; density_note: string; density_g_min_shown: number | null;
  prob_below_spot: number | null; prob_above_spot: number | null; p_up10: number | null; p_down10: number | null;
  quantiles: Record<'p05' | 'p10' | 'p25' | 'median' | 'p75' | 'p90' | 'p95', number | null>;
  greeks: Partial<Record<'iv' | 'delta' | 'gamma' | 'vega' | 'theta', number | null>>;
  curve: { S: number[]; pdf: number[]; cdf: number[] };
  smile: { k_mkt: number[]; iv_mkt: number[]; k_fit: number[]; iv_fit: number[] };
};
export type Fan = { dte: number[]; quantiles: Record<'0.05' | '0.25' | '0.50' | '0.75' | '0.95', number[]> };
/** The text, the tint (0 to 4, negative for red) and whether the strike leads its expiry. */
export type MapCell = [text: string, step: number, lead: boolean];
export type Measure = {
  key: string; label: string; caption: string; low: boolean; shown: string; gaps: string; spot: string; spot_at: number;
  tiles: Array<{ label: string; value: string; lines: string }>;
  expiries: Array<{ day: string; dte: number }>;
  rows: Array<{ strike: string; cells: MapCell[] }>;
  totals: string[];
};
/** What the straddle of a fitted expiry prices, in percent, and that range around the close; nulls without both quotes. */
export type Move = { date: string; move: number | null; low: number | null; high: number | null };
/** Put and call volatility at 25 delta of a fitted expiry, and the first less the second. */
export type Skew = { date: string; put: number | null; call: number | null; skew: number | null };
type Dated = { value: number | null; as_of: string | null };
/** The figures above the charts (`app/option_figures.py` `beside_a_fit`); `words` says why some could not be read,
 * `unread` which. */
export type Options = { words: string | null; unread: Array<'move' | 'volatility'>; moves: Move[]; iv30: Dated; iv_rank: Dated; iv_rv: Dated };
export type Name = FilterRow & { dim?: boolean };
export type Answer = {
  ticker: string; asof: string | null; spot: number | null; source: string; generated_at: string;
  expiries: Expiry[]; fan: Fan | null; warnings: string[]; error: string | null;
  sub: string; sync: string; share_price: string; disclaimer: string; help: string;
  boxes: Array<{ value: string; label: string; line: string }>;
  map: { note: string; measures: Measure[] } | null;
  skew: Skew[]; options: Options;
  /** Null where the option list could not be read; `error` says so. */
  universe: Name[] | null;
  filters: FilterMeta;
};

export type Tone = 'pos' | 'neg' | 'accent' | undefined;
export type Figure = { label: string; value: string; line: string; tone: Tone };

// v1's forms: `pct`, `num`; a dash where there is no value.
export const pct = (x: number | null | undefined) => (x == null ? MISSING : `${(x * 100).toFixed(1)}%`);
export const num = (x: number | null | undefined, d = 2) => (x == null ? MISSING : Number(x).toFixed(d));

/** The server's sentences as a reader writes them: `2026-12-22` is `22 Dec 2026`, `OI` open interest, `EOD` the close. */
const said = (text: string): string => plainDays(text).replace(/ EOD$/, ', at the close');
const saidOi = (text: string): string => said(text).replace(/\bOI\b/g, 'open interest');
/** On the page of the company OI (O-I Glass) the letters are its name and stay. */
export const plain = <T,>(d: T): T => wordsOf(d, ['ticker', 'asof', 'generated_at', 'date', 'key', 'universe', 'filters'], (d as { ticker?: unknown }).ticker === 'OI' ? said : saidOi);

/** v1 `kpis`, its codes in words. A chance is neither good nor bad, so only the two moves carry a colour; the numbers of a
 * flagged density carry none: they are not to be relied on. */
export function figures(e: Expiry, spot: number | null): Figure[] {
  const rows: Figure[] = [
    { label: 'Median', value: num(e.quantiles.median), line: '50th percentile', tone: 'accent' },
    { label: '9 in 10 outcomes', value: `${num(e.quantiles.p05, 0)} – ${num(e.quantiles.p95, 0)}`, line: '5–95% band', tone: undefined },
    { label: 'Ends lower', value: pct(e.prob_below_spot), line: `below ${num(spot)}`, tone: undefined },
    { label: 'Ends higher', value: pct(e.prob_above_spot), line: `above ${num(spot)}`, tone: undefined },
    { label: 'Up 10% or more', value: pct(e.p_up10), line: 'from the share price', tone: 'pos' },
    { label: 'Down 10% or more', value: pct(e.p_down10), line: 'from the share price', tone: 'neg' },
    { label: 'Implied volatility', value: pct(e.atm_iv), line: 'at the forward', tone: undefined },
    { label: 'Fit check (g-min)', value: num(e.density_g_min_shown, 3), line: e.density_note, tone: 'pos' },
  ];
  return e.density_flag ? rows.map((r, i) => ({ ...r, tone: i === rows.length - 1 ? 'neg' : undefined })) : rows;
}

const UNREAD = 'could not be read';
/** The sentence above the charts, of the expiry picked. An expiry without a move keeps the line; only a store that could
 * not be read has none, and its notice says so. */
export function expects(d: Answer, e: Expiry): string | null {
  const m = d.options.moves.find((x) => x.date === e.date);
  if (m?.move != null) return `Options price a move of about ±${num(m.move, 1)}% by ${plainDays(e.date)}, from $${num(m.low)} to $${num(m.high)}.`;
  return !d.options.unread.includes('move') ? `No expected move by ${plainDays(e.date)}: no two quotes at the money.` : null;
}
/** The four tiles: the move of the expiry picked, then the name's 30-day volatility; each says the close it is of. */
export function tiles(d: Answer, e: Expiry): Array<{ label: string; value: string; line: string }> {
  const { iv30, iv_rank, iv_rv, unread } = d.options;
  const move = d.options.moves.find((x) => x.date === e.date)?.move ?? null;
  const of = (day: string | null, missing: string, part: 'move' | 'volatility' = 'volatility') => (day !== null ? `close of ${plainDays(day)}` : unread.includes(part) ? UNREAD : missing);
  return [
    { label: 'Expected move', value: move === null ? MISSING : `±${num(move, 1)}%`, line: move === null ? of(null, 'no two quotes at the money', 'move') : `by ${plainDays(e.date)} · ${of(d.asof, '')}` },
    { label: 'IV30', value: iv30.value === null ? MISSING : `${num(iv30.value, 1)}%`, line: of(iv30.as_of, 'not stored') },
    { label: 'IV rank', value: num(iv_rank.value, 0), line: of(iv_rank.as_of, 'needs a year of history') },
    { label: 'IV30 less realized', value: iv_rv.value === null ? MISSING : `${iv_rv.value > 0 ? '+' : ''}${num(iv_rv.value, 1)} pts`, line: of(iv_rv.as_of, 'not stored') },
  ];
}
/** What v1's boxes said beside the ticker and the price: how much was fitted, how far ahead, and at which rate. */
export const fitLine = (d: Answer): string => {
  const [, , fitted, horizon] = d.boxes;
  return fitted === undefined || horizon === undefined ? '' : `Fitted: ${fitted.value} ${fitted.value === '1' ? 'expiry' : 'expiries'} ${fitted.line}, up to ${horizon.value} days ahead · ${horizon.line}`;
};
/** The put minus call table, in points; empty where no expiry has both sides. */
export const skewRows = (d: Answer): Array<{ date: string; day: string; put: string; call: string; gap: string }> =>
  d.skew.every((s) => s.skew === null) ? [] : d.skew.map((s) => ({
    date: s.date, day: plainDays(s.date), put: pct(s.put), call: pct(s.call),
    gap: s.skew === null ? MISSING : `${s.skew > 0 ? '+' : ''}${num(s.skew * 100, 1)}`,
  }));

/** v1 `quantTable`: the price at each quantile, the forward and the mean. */
export function quantiles(e: Expiry): Array<[string, string]> {
  const q = e.quantiles;
  return [
    ['5%', num(q.p05)], ['10%', num(q.p10)], ['25%', num(q.p25)], ['50% (median)', num(q.median)],
    ['75%', num(q.p75)], ['90%', num(q.p90)], ['95%', num(q.p95)], ['Forward', num(e.forward)], ['Mean (RND)', num(e.mean)],
  ];
}
export const unreliable = (e: Expiry) => (e.density_flag ? `${e.density_note}: statistics unreliable` : null);

/** v1 `greeksTable`; null where v1 says "No ATM Greeks." */
export function greeks(e: Expiry): Array<[string, string]> | null {
  const g = e.greeks;
  if (!g.iv) return null;
  return [['IV (ATM)', pct(g.iv)], ['Delta (call)', num(g.delta, 3)], ['Gamma', num(g.gamma, 4)], ['Vega /1%', num(g.vega, 4)], ['Theta /day', num(g.theta, 4)]];
}

/** v1 `interp`: a straight line between two points of the curve, and its ends past them. */
export function interp(xs: number[], ys: number[], x: number): number | null {
  if (xs.length === 0) return null;
  if (x <= xs[0]) return ys[0];
  const i = xs.findIndex((at) => x <= at);
  if (i === -1) return ys[ys.length - 1];
  const t = (x - xs[i - 1]) / (xs[i] - xs[i - 1]);
  return ys[i - 1] + t * (ys[i] - ys[i - 1]);
}
/** v1 `query`: the odds of ending below and above a typed price. Past either end the curve only gives a bound (#3064). */
export function odds(e: Expiry, typed: string): string {
  const x = parseFloat(typed);
  if (!Number.isFinite(x)) return 'Enter a price to read the implied odds.';
  const { S, cdf } = e.curve;
  const below = interp(S, cdf, x);
  if (below === null) return MISSING;
  const [lt, gt] = x < S[0] ? ['under ', 'over '] : x > S[S.length - 1] ? ['over ', 'under '] : ['', ''];
  return `Below ${x}: ${lt}${pct(below)} · above ${x}: ${gt}${pct(1 - below)}`;
}

export const tabOf = (e: Expiry) => `${plainDays(e.date).slice(0, -5)} · ${e.dte}d`;
export const titleOf = (e: Expiry) => `${plainDays(e.date)} · ${e.dte}${e.dte === 1 ? ' day' : ' days'} · forward ${num(e.forward)} · ${e.n} strikes`;

// ── the charts: v1's traces, one y-axis each (design contract §10) ──────────────────────────────────────────

/** v1 `fanChart`: the two bands around the median over the expiries, and the share price. */
export function fanChart(fan: Fan, spot: number | null): ChartBody {
  const q = fan.quantiles;
  const last = fan.dte.length - 1;
  return {
    kind: 'chart', xKind: 'value', yLabel: 'Price at expiry', t: fan.dte,
    series: [{ name: 'median', c: q['0.50'] }, ...(spot === null ? [] : [{ name: 'spot', c: fan.dte.map(() => spot) }])],
    bands: [
      { name: '5–95%', low: q['0.05'], high: q['0.95'] },
      { name: '25–75%', low: q['0.25'], high: q['0.75'] },
    ],
    method: `Price at expiry by days to expiry, read from each fitted distribution. At ${fan.dte[last]} days the median is ${num(q['0.50'][last])} and nine in ten outcomes lie between ${num(q['0.05'][last])} and ${num(q['0.95'][last])}.`,
  };
}

/** A curve over the prices, its parts past the quoted strikes as a dashed series of their own: no quote holds them (#2773). */
function byQuotes(e: Expiry, name: string, values: number[]): { series: SeriesSpec[]; note: string } {
  const [low, high] = e.quoted ?? [-Infinity, Infinity];
  const past = e.curve.S.map((s) => s < low || s > high);
  if (!past.includes(true)) return { series: [{ name, c: values }], note: '' };
  return {
    series: [
      { name, c: values.map((v, i) => (past[i] ? null : v)) },
      // It starts on the last quoted point, so the line has no hole.
      { name: `${name} past the quotes`, partialFrom: past.indexOf(true), c: values.map((v, i) => (past[i] || past[i - 1] || past[i + 1] ? v : null)) },
    ],
    note: ` Dashed: outside the quoted strikes used, ${low} to ${high}, where the curve is an estimate.`,
  };
}

/** v1 `distChart` draws these two on two y-axes in one box; here they stand under each other on the same prices. */
export function densityChart(e: Expiry): ChartBody {
  const { series, note } = byQuotes(e, 'PDF', e.curve.pdf);
  return {
    kind: 'chart', xKind: 'value', yLabel: 'Density', t: e.curve.S, legend: 'names',
    series,
    method: `How the implied probability is spread over the price at expiry. Half of it lies between ${num(e.quantiles.p25)} and ${num(e.quantiles.p75)}.${note}`,
  };
}
export function cumulativeChart(e: Expiry): ChartBody {
  const { series, note } = byQuotes(e, 'CDF', e.curve.cdf);
  return {
    kind: 'chart', xKind: 'value', yLabel: 'Cumulative', t: e.curve.S, legend: 'names',
    series,
    method: `The probability of ending below each price. It reaches one half at ${num(e.quantiles.median)}.${note}`,
  };
}

/** v1 `smileChart`: the market's volatilities as points and the fitted line through them, on one x-axis. */
export function smileChart(e: Expiry): ChartBody {
  const { k_mkt, iv_mkt, k_fit, iv_fit } = e.smile;
  const t = [...new Set([...k_mkt, ...k_fit])].sort((a, b) => a - b);
  const at = (ks: number[], ivs: number[]) => {
    const by = new Map(ks.map((k, i) => [k, ivs[i] * 100]));
    return t.map((k) => by.get(k) ?? null);
  };
  return {
    kind: 'chart', xKind: 'value', yLabel: 'Implied vol %', t, legend: 'names',
    series: [
      { name: 'SVI fit', c: at(k_fit, iv_fit), joined: true },
      { name: 'Market IV', c: at(k_mkt, iv_mkt), mark: 'points' },
    ],
    method: `Implied volatility by log(K / F), the strike against the forward: ${k_mkt.length} quotes and the curve fitted to them.`,
  };
}

// ── the address and the saved view ──────────────────────────────────────────────────────────────────────────

export type Place = { tab: 'prob' | 'map' | 'odds'; measure: string | null };
export function placeFrom(get: (key: string) => unknown): Place {
  const [tab, measure] = [get('tab'), get('measure')];
  return { tab: tab === 'map' || tab === 'odds' ? tab : 'prob', measure: typeof measure === 'string' && measure !== '' ? measure : null };
}
/** The picker's names: the ones with no fittable expiry last, still there to be picked (avo 10 Dec 2026). */
export const listed = (names: readonly Name[]) => [...names].sort((a, b) => Number(a.dim ?? false) - Number(b.dim ?? false));
export const THIN = 'no fittable expiry';
