/** The VIX board envelope as the screen reads it, and the pure helpers behind its charts. */
import { MISSING, num, plainDays, price } from '../format/format';

export type VixPositioningExpiry = {
  expiry: string;
  dte_days: number;
  /** The prior session did not hold this expiry, so there is nothing to compare. */
  new_expiry: boolean;
  call_oi_total: number;
  put_oi_total: number;
  strikes: number[];
  call_oi: number[];
  put_oi: number[];
  call_oi_change: Array<number | null>;
  put_oi_change: Array<number | null>;
};

export type VixTermExpiry = {
  expiry: string;
  dte_days: number;
  atm_strike: number | null;
  atm_iv: number | null;
  call_oi: number;
  put_oi: number;
};

export type VixHistory = {
  sessions: string[];
  front_call_oi: number[];
  vix_close: Array<number | null>;
};

export type VixData = {
  session: string | null;
  prior_session: string | null;
  /** The trading day whose close the session's open interest is: ThetaData reports it one day late. */
  oi_date: string | null;
  prior_oi_date: string | null;
  spot: number | null;
  greeks_note: string;
  positioning: { expiries: VixPositioningExpiry[] };
  term: { expiries: VixTermExpiry[] };
  history: VixHistory;
};

/** The standing note the payload always carries; kept as a fallback for a partial payload. */
export const GREEKS_NOTE =
  "Greeks are indicative: ThetaData computes VIX option greeks on the VIX spot, not on each expiry's VIX future.";

export type VixTab = 'positioning' | 'term';

/** The tab is stored in the URL as `tab=positioning|term`; anything else opens Positioning. */
export function vixTab(search: string): VixTab {
  return new URLSearchParams(search).get('tab') === 'term' ? 'term' : 'positioning';
}

/** An empty table writes a payload with a null session: the screen says so instead of drawing empty axes. */
export function isEmptyVix(data: VixData | null | undefined): boolean {
  return data === null || data === undefined || data.session === null;
}

/** `23 Dec`: an expiry's short day, in UTC so no local clock moves the day. */
export function shortExpiry(expiry: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(expiry);
  if (!match) return expiry;
  const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  const month = date.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' });
  return `${date.getUTCDate()} ${month}`;
}

/** `23 Dec · 5d`: an expiry's short day and days to expiry, in UTC so no local clock moves the day. */
export function expiryLabel(expiry: string, dteDays: number): string {
  return `${shortExpiry(expiry)} · ${num(dteDays, 0)}d`;
}

/** Mirrored bars send the second series (puts) below the zero line. */
export function negate(values: readonly number[]): number[] {
  // 0 stays 0, not -0 (a strike with no puts is not a negative zero).
  return values.map((value) => (value === 0 ? 0 : -value));
}

/** A strike axis paired with its values, for the row form of a chart series. */
export function strikePairs(
  strikes: readonly number[],
  values: readonly (number | null)[],
): Array<[number, number | null]> {
  return strikes.map((strike, index) => [strike, values[index] ?? null]);
}

/** The change chart's two series, or null when the expiry is new and has nothing to compare. */
export function changeSeries(
  expiry: VixPositioningExpiry,
): { calls: Array<[number, number | null]>; puts: Array<[number, number | null]> } | null {
  if (expiry.new_expiry) return null;
  return {
    calls: strikePairs(expiry.strikes, expiry.call_oi_change),
    puts: strikePairs(expiry.strikes, expiry.put_oi_change),
  };
}

/** The payload's ATM implied volatility is a fraction; the chart prints percent. */
export function atmPercent(atmIv: number | null): number | null {
  if (atmIv === null || !Number.isFinite(atmIv)) return null;
  return atmIv * 100;
}

/** The sentence that ends each Term structure panel, stating the chart's own numbers (CONTRACT.md §10). */
export function termSentences(
  data: Pick<VixData, 'term' | 'history'>,
): { atm: string; oi: string; front: string; close: string } {
  const { expiries } = data.term;
  const { sessions, front_call_oi, vix_close } = data.history;
  const front = expiries[0];
  // The chart's legend prints the last point; naming its expiry keeps the two figures from reading as a contradiction.
  const far = expiries.filter((expiry) => atmPercent(expiry.atm_iv) !== null).at(-1);
  const farLabel = far === expiries.at(-1) ? 'farthest expiry' : 'farthest expiry with an IV';
  const farText = far && far !== front ? ` · ${farLabel} ${shortExpiry(far.expiry)}: ${percentLabel(far.atm_iv)}` : '';
  const last = sessions.length - 1;
  let lastClose = last;
  while (lastClose >= 0 && (vix_close[lastClose] ?? null) === null) lastClose -= 1;
  return {
    atm: `Front expiry ${front ? shortExpiry(front.expiry) : MISSING}: ATM IV ${percentLabel(front?.atm_iv ?? null)}${farText}.`,
    oi: `All expiries: Calls ${num(sumDefined(expiries.map((e) => e.call_oi)))} · Puts ${num(sumDefined(expiries.map((e) => e.put_oi)))} contracts.`,
    front: `Session ${plainDays(sessions[last] ?? MISSING)}: front-month Calls ${num(front_call_oi[last] ?? null)} contracts.`,
    close: `Last close: VIX ${price(vix_close[lastClose] ?? null)} on ${plainDays(sessions[lastClose] ?? MISSING)}.`,
  };
}

function percentLabel(atmIv: number | null): string {
  const percent = atmPercent(atmIv);
  return percent === null ? MISSING : `${num(percent, 1)}%`;
}

/** Session dates as unix seconds, the x-axis of the history charts. */
export function sessionSeconds(sessions: readonly string[]): number[] {
  return sessions.map((day) => Math.floor(Date.parse(`${day}T00:00:00Z`) / 1000));
}

/** The sum of every value that is not a gap. */
export function sumDefined(values: readonly (number | null)[]): number {
  return values.reduce<number>((total, value) => (value === null ? total : total + value), 0);
}

/** A signed whole count, with the plus kept for a positive change (`+1,200`, `-340`, `0`). */
export function signedCount(value: number | null): string {
  if (value === null) return MISSING;
  return `${value > 0 ? '+' : ''}${num(value, 0)}`;
}

/** Where `x` sits on a category axis of ascending `values` (index space, as the chart's `categories` draw it):
 * an exact value is its index, a value between two is interpolated, a value outside the list is null (no marker
 * is drawn off the axis). */
export function categoryIndex(values: readonly number[], x: number): number | null {
  for (let index = 0; index < values.length; index += 1) {
    const value = values[index];
    if (value === x) return index;
    if (value > x) {
      if (index === 0) return null;
      const before = values[index - 1];
      return index - 1 + (x - before) / (value - before);
    }
  }
  return null;
}

/** A strike as the axis prints it: `17`, `17.5`. */
export function strikeLabel(strike: number): string {
  return String(strike);
}

/** `0, 1, … n-1`: the x of a category chart. */
export function indices(count: number): number[] {
  return Array.from({ length: count }, (_, index) => index);
}
