/** Every string a v2 screen prints, from contract §3 and §7. Pure functions, so the rules are testable.
 *
 * English, every string (contract §3). Turkish is only what Claude writes to avo, never what a screen shows.
 */
import type { SortDirection, Value } from '../board/envelope';

/** A currency is its symbol, not its code, and it is said once (contract §3). */
export const CURRENCY_SYMBOLS: Record<string, string> = {
  USD: '$',
  EUR: '€',
  GBP: '£',
  JPY: '¥',
  TRY: '₺',
  // The other dollars carry the same glyph. They are here so that `currencyLabel` can see the clash at all:
  // without them a CAD column would print the bare code and the `US$` / `C$` rule would never fire.
  CAD: '$',
  AUD: '$',
  NZD: '$',
  HKD: '$',
  SGD: '$',
};

/** Two currencies sharing one symbol in one view need their code (contract §3): `US$` / `C$`. */
const SHARED_SYMBOL: Record<string, string[]> = { $: ['USD', 'CAD', 'AUD', 'NZD', 'HKD', 'SGD'] };

export function currencySymbol(code: string): string {
  return CURRENCY_SYMBOLS[code.toUpperCase()] ?? code.toUpperCase();
}

/** The label for a currency in a view: its symbol alone, or a disambiguated code where two share one. */
export function currencyLabel(code: string, alsoInView: readonly string[] = []): string {
  const upper = code.toUpperCase();
  const symbol = currencySymbol(upper);
  const sharers = SHARED_SYMBOL[symbol] ?? [];
  const clash = alsoInView.some((other) => other.toUpperCase() !== upper && sharers.includes(other.toUpperCase()));
  if (!clash) return symbol;
  return upper === 'USD' ? 'US$' : `${upper.slice(0, 1)}${symbol}`;
}

/** A missing value leaves its cell empty and shows "—"; it never becomes a zero (contract §11). */
export const MISSING = '—';

export function isMissing(value: unknown): boolean {
  return value === null || value === undefined || value === '' || (typeof value === 'number' && !Number.isFinite(value));
}

/** A plain number with the precision the column asks for, grouped, tabular everywhere by CSS. */
export function num(value: Value, precision = 0): string {
  if (isMissing(value)) return MISSING;
  const n = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(n)) return MISSING;
  return n.toLocaleString('en-US', { minimumFractionDigits: precision, maximumFractionDigits: precision });
}

/** A compact figure: `$1.2B`. The symbol comes before the figure, once (contract §3). */
export function compact(value: Value, symbol = ''): string {
  if (isMissing(value)) return MISSING;
  const n = Number(value);
  if (!Number.isFinite(n)) return MISSING;
  const sign = n < 0 ? '-' : '';
  const abs = Math.abs(n);
  const units: Array<[number, string]> = [
    [1e12, 'T'],
    [1e9, 'B'],
    [1e6, 'M'],
    [1e3, 'K'],
  ];
  for (const [size, suffix] of units) {
    if (abs >= size) {
      const scaled = abs / size;
      const digits = scaled >= 100 ? 0 : 1;
      return `${sign}${symbol}${scaled.toFixed(digits)}${suffix}`;
    }
  }
  return `${sign}${symbol}${abs.toFixed(abs >= 100 ? 0 : 2)}`;
}

/** A signed percentage, which is how every change is written. */
export function pct(value: Value, precision = 2): string {
  if (isMissing(value)) return MISSING;
  const n = Number(value);
  if (!Number.isFinite(n)) return MISSING;
  const sign = n > 0 ? '+' : '';
  return `${sign}${n.toFixed(precision)}%`;
}

/** A price keeps the precision its market quotes (contract §3): under 1 is four places, otherwise two. */
export function price(value: Value, symbol = '', precision?: number): string {
  if (isMissing(value)) return MISSING;
  const n = Number(value);
  if (!Number.isFinite(n)) return MISSING;
  const digits = precision ?? (Math.abs(n) < 1 ? 4 : 2);
  return `${symbol}${n.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

/** The sign a value carries, which is the only thing that picks `--pos` or `--neg`. */
export function signTone(value: Value): 'pos' | 'neg' | 'neutral' {
  if (isMissing(value)) return 'neutral';
  const n = Number(value);
  if (!Number.isFinite(n) || n === 0) return 'neutral';
  return n > 0 ? 'pos' : 'neg';
}

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** `44m ago`, in English, for the panel footer and the freshness dot (contract §3, §7). */
export function age(asofMs: number | null, nowMs: number): string {
  if (asofMs === null || !Number.isFinite(asofMs)) return 'as-of unknown';
  const delta = nowMs - asofMs;
  if (delta < 0) return 'just now';
  if (delta < MINUTE) return 'just now';
  if (delta < HOUR) return `${Math.floor(delta / MINUTE)}m ago`;
  if (delta < DAY) return `${Math.floor(delta / HOUR)}h ago`;
  return `${Math.floor(delta / DAY)}d ago`;
}

/** Amsterdam is the one clock a v2 screen shows (contract §7). */
export function amsterdamTime(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms)) return 'unknown';
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Amsterdam',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(ms));
}

const NY_DAY = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' });
const AMSTERDAM_DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Amsterdam', day: 'numeric', month: 'short' });
/** The New York day a time falls on, `2026-12-23`: the store's session date. */
export const nyDay = (ms: number): string => NY_DAY.format(ms);
export const sameSession = (a: number, b: number): boolean => nyDay(a) === nyDay(b);

/** `19:00` for a time of today's New York day, `23 Dec 19:00` for an older one. */
export function stamp(ms: number, nowMs: number): string {
  return sameSession(ms, nowMs) ? amsterdamTime(ms) : `${AMSTERDAM_DAY.format(ms)} ${amsterdamTime(ms)}`;
}

export function parseAsof(asof: string | null): number | null {
  if (!asof) return null;
  const ms = Date.parse(asof);
  return Number.isFinite(ms) ? ms : null;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** Every ISO day in a sentence as a reader writes it: `filed 2026-11-03` is `filed 3 Nov 2026`, `04 Jan` is `4 Jan` and `02-06 Nov` `2-6 Nov`. A day
 * inside a file name or a link is part of that name and stays. */
export const plainDays = (text: string): string =>
  text
    .replace(/(?<![\w/=-])(\d{4})-(0[1-9]|1[0-2])-(\d{2})(?![\w-])/g, (_, y: string, m: string, d: string) => `${Number(d)} ${MONTHS[Number(m) - 1]} ${y}`)
    .replace(/(?<![.\w])0(\d)(?=(?:[-–]\d{1,2})? (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b)/g, '$1');

/** `RISK-ON` as `Risk-on`, `PASS` as `Pass`: a code word is drawn as a word. */
export const codeWord = (code: string): string => (/^[A-Z][A-Z-]+$/.test(code) ? code.charAt(0) + code.slice(1).toLowerCase() : code);

/** A whole answer with every sentence through `say`; the fields named in `keep` hold ids, not words, and stay. */
export function wordsOf<T>(answer: T, keep: readonly string[], say: (text: string) => string = plainDays): T {
  const walk = (v: unknown): unknown => {
    if (typeof v === 'string') return say(v);
    if (Array.isArray(v)) return typeof v[0] === 'number' ? v : v.map(walk);
    if (v === null || typeof v !== 'object') return v;
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, keep.includes(k) ? x : walk(x)]));
  };
  return walk(answer) as T;
}

/** A run's own time as the status bar says it: `23 Dec 00:10` in Amsterdam, a bare day as `22 Dec 2026`, other words as they are. */
export const asofWords = (asof: string): string => {
  const ms = /^\d{4}-\d{2}-\d{2}T/.test(asof) ? parseAsof(asof) : null;
  return ms === null ? plainDays(asof) : `${AMSTERDAM_DAY.format(ms)} ${amsterdamTime(ms)}`;
};

/** A data day with no clock time (`2026-12-10`): a daily close, a weekly print, a filing date. */
export const DAY_ONLY = /^\d{4}-\d{2}-\d{2}$/;

/** `9 Dec` this year, `9 Dec 2025` another, read in UTC (as `core/funnel._day_text`). */
export function dayText(ms: number, nowMs: number): string {
  const d = new Date(ms);
  const day = `${d.getUTCDate()} ${d.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })}`;
  return d.getUTCFullYear() === new Date(nowMs).getUTCFullYear() ? day : `${day} ${d.getUTCFullYear()}`;
}

/** When a value is from: `23:36` for a timestamp; `10 Dec` for a day with no clock time (`10 Dec 2025` in another
 * year), never the `01:00` a bare date parses to (UTC midnight in Amsterdam). */
export function asofText(asof: string | null, nowMs: number): string {
  const ms = parseAsof(asof);
  if (ms === null || asof === null || !DAY_ONLY.test(asof)) return amsterdamTime(ms);
  return dayText(ms, nowMs);
}

/** `source · as of 23:36 · 44m ago · build 1f2c9ab` — contract §7, in that exact order; a day-only as-of prints
 * `as of 10 Dec · 1d ago`, one nobody knows says so once. `dated` is for a run of days ago, whose clock time alone says
 * nothing: `as of 27 Dec 22:15 · 4d ago` (#3452). */
export function footerLine(spec: { source: string; asof: string | null; nowMs: number; build: string; dated?: boolean }): string {
  const ms = parseAsof(spec.asof);
  return [
    spec.source,
    `as of ${spec.dated === true && spec.asof !== null ? asofWords(spec.asof) : asofText(spec.asof, spec.nowMs)}`,
    ...(ms === null ? [] : [age(ms, spec.nowMs)]),
    spec.build,
  ].join(' · ');
}

/** A long value is written `figure · detail`, at most 15 characters per part (contract §11). */
export const PART_LIMIT = 15;

export function clampPart(text: string, limit = PART_LIMIT): string {
  return text.length <= limit ? text : `${text.slice(0, limit - 1)}…`;
}

/** A row whose value in the sorted column is missing sinks to the bottom whichever way it points (§11). */
export function compareValues(a: Value, b: Value, direction: SortDirection): number {
  const aMissing = isMissing(a);
  const bMissing = isMissing(b);
  if (aMissing && bMissing) return 0;
  if (aMissing) return 1;
  if (bMissing) return -1;
  const an = typeof a === 'number' ? a : Number(a);
  const bn = typeof b === 'number' ? b : Number(b);
  const numeric = Number.isFinite(an) && Number.isFinite(bn);
  const order = numeric ? Math.sign(an - bn) : String(a).localeCompare(String(b), 'en');
  return direction === 'asc' ? order : -order;
}

/** The first tap sorts descending, the second reverses (contract §11). */
export function nextSort(
  current: { key: string; direction: SortDirection } | null,
  key: string,
): { key: string; direction: SortDirection } {
  if (!current || current.key !== key) return { key, direction: 'desc' };
  return { key, direction: current.direction === 'desc' ? 'asc' : 'desc' };
}

export type SortSpec = { key: string; direction: SortDirection };

/** The header press of a table whose rows avo orders by hand (Watch lists, as v1's): `first` is the way the column
 * points on its first press, the second press turns it round, the third gives the hand order back (no sort).
 * `add` (Shift) keeps the sorted column and puts this one after it; two columns at most, the older one leaves. */
export function nextHandSort(current: readonly SortSpec[], key: string, first: SortDirection, add: boolean): readonly SortSpec[] {
  const found = current.find((s) => s.key === key);
  if (found === undefined) return add ? [...current, { key, direction: first }].slice(-2) : [{ key, direction: first }];
  if (current.length === 1 && !add && found.direction !== first) return [];
  if (current.length > 1 && !add) return [{ key, direction: first }];
  return current.map((s) => (s === found ? { key, direction: s.direction === 'desc' ? 'asc' : 'desc' } : s));
}

/** Only the active column carries a caret, pointing the way the values run (contract §11). */
export function caretFor(
  current: { key: string; direction: SortDirection } | null,
  key: string,
): '▾' | '▴' | '' {
  if (!current || current.key !== key) return '';
  return current.direction === 'desc' ? '▾' : '▴';
}
