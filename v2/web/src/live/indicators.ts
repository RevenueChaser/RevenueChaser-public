/** What the live chart is asked for: a bar size and its indicators (#1684). The door has the one registry
 * (`GET /api/v1/indicators`, `core/chart_indicators.py`) and calculates; nothing here knows a formula.
 */

export interface Param { name: string; min: number; max: number; step: number }
export interface IndicatorRow {
  id: string;
  label: string;
  /** The rule in one sentence, for under the chart. */
  rule: string;
  pane: 'price' | 'own';
  presets: number[][];
  params: Param[];
}
export interface Registry { sizes: number[]; limits: Record<IndicatorRow['pane'], number>; indicators: IndicatorRow[] }

/** `ind` holds the door's keys, `ema:20`, in the order they were added: the order is the colour. */
export interface Choice { tf: number; ind: string[] }

/** One day a candle: these are read from the prices store (`bars.ts` `startDaily`), not from the ingest's minutes. */
export const DAY = 1440;

/** How a button names a bar size: `15m`, `1h`, `1D`. */
export const sizeName = (minutes: number): string => (minutes === DAY ? '1D' : minutes % 60 === 0 ? `${minutes / 60}h` : `${minutes}m`);

export const PLAIN: Choice = { tf: 1, ind: [] };
const KEY = /^[a-z]+(:\d+(\.\d+)?)*$/;
const STORE = 'rc-live-chart';

/** The choice as the door is asked for it; nothing for the plain chart. */
export function query({ tf, ind }: Choice): string {
  return `${tf === 1 ? '' : `&tf=${tf}`}${ind.length === 0 ? '' : `&ind=${ind.join(',')}`}`;
}

function parse(q: URLSearchParams): Choice {
  const tf = Number(q.get('tf') ?? 1);
  return { tf: Number.isInteger(tf) && tf > 0 ? tf : 1, ind: [...new Set((q.get('ind') ?? '').split(',').filter((k) => KEY.test(k)))] };
}

/** The address first, so a link opens as it was sent; else what this device chose last. */
export function startChoice(address: URLSearchParams): Choice {
  if (address.has('tf') || address.has('ind')) return parse(address);
  try {
    return parse(new URLSearchParams(window.localStorage.getItem(STORE) ?? ''));
  } catch {
    return PLAIN;
  }
}

export function keepChoice(choice: Choice): void {
  const q = new URLSearchParams(window.location.search);
  q.delete('tf');
  q.delete('ind');
  const kept = query(choice);
  window.history.replaceState(null, '', `${window.location.pathname}?${q.toString()}${kept}`);
  try {
    window.localStorage.setItem(STORE, kept.slice(1));
  } catch {
    // A device that keeps nothing still has the address.
  }
}

export const idOf = (key: string) => key.split(':')[0];
export const valuesOf = (key: string) => key.split(':').slice(1).map(Number);
const keyOf = (id: string, values: number[]) => [id, ...values].join(':');

/** Without what the registry does not know or allow, and each key as the door writes it (`bb:20:2.0` is `bb:20:2`): an old
 * address must not leave the chart empty. */
export function clean(choice: Choice, registry: Registry): Choice {
  const left = { ...registry.limits };
  const ind = [...new Set(choice.ind.map((key) => keyOf(idOf(key), valuesOf(key))))].filter((key) => {
    const row = registry.indicators.find((r) => r.id === idOf(key));
    const values = valuesOf(key);
    const fits = row !== undefined && values.length === row.params.length
      && row.params.every((p, i) => values[i] >= p.min && values[i] <= p.max && values[i] % p.step === 0);
    return fits && left[row.pane]-- > 0;
  });
  const tf = registry.sizes.includes(choice.tf) ? choice.tf : 1;
  const next = { tf, ind };
  return query(next) === query(choice) ? choice : next;
}

/** The key `Add` puts on: the first preset that is not on yet, then the last one a step longer. */
export function nextKey(row: IndicatorRow, on: string[]): string | null {
  const free = row.presets.map((p) => keyOf(row.id, p)).find((k) => !on.includes(k));
  if (free !== undefined || row.params.length === 0) return free ?? null;
  const values = [...row.presets[row.presets.length - 1]];
  while (values[0] + row.params[0].step <= row.params[0].max) {
    values[0] += row.params[0].step;
    if (!on.includes(keyOf(row.id, values))) return keyOf(row.id, values);
  }
  return null;
}

export function withValue(key: string, i: number, value: number): string {
  const values = valuesOf(key);
  values[i] = value;
  return keyOf(idOf(key), values);
}

let loaded: Promise<Registry> | undefined;

/** Once per page; a failed read is tried again by the next chart that asks. */
export function loadRegistry(fetchFn: typeof fetch = fetch): Promise<Registry> {
  loaded ??= fetchFn('/api/v1/indicators').then(async (r) => {
    if (!r.ok) throw new Error(`indicators: ${r.status}`);
    const got = (await r.json()) as Partial<Registry> & { day?: number };
    // Another answer than the registry must cost the choices, not the screen.
    if (!got.sizes || !got.limits || !got.indicators) throw new Error('indicators: not a registry');
    return { ...(got as Registry), sizes: got.day === DAY ? [...got.sizes, DAY] : got.sizes };
  }).catch((e: unknown) => {
    loaded = undefined;
    throw e;
  });
  return loaded;
}

/** For tests: the next read asks the door again. */
export function forgetRegistry(): void {
  loaded = undefined;
}
