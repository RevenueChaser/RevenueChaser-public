/** Fundamentals' saved scan settings (live-funnel plan PR 5, avo J1 11 Dec 2026): the seven slider thresholds and the
 * board's own filters, saved in the ops store through the door and used by the next scan (decision G1). The store is
 * append-only, so Defaults undoes a Save. A slider at the scan's value is no change (#2175 M3), so moving one back there
 * does not take a pending Save back. */
import { keysFrom } from './fundSelect';

export const SETTINGS_URL = '/api/v1/proxy/api/settings/board/module_fundamentals';

export type SettingRow = {
  key: string;
  label: string;
  kind: string;
  value: number;
  default: number;
  overridden: boolean;
  lo: number | null;
  hi: number | null;
  choices: number[] | null;
};
export type ChangeSet = { change_id: number; at: number; by: string | null; changes: Array<{ key: string; from: number | null; to: number | null; default: boolean }> };
export type Saved = { settings: SettingRow[]; history: ChangeSet[] };

/** The board's own filters, edited beside the sliders (J1): the two floors, the type filter, the sector cut. */
export const FILTER_KEYS = ['MIN_PRICE', 'MIN_DOLLAR_VOLUME', 'OPERATING_ONLY', 'CUT_FINANCIALS', 'CUT_REAL_ESTATE'] as const;
export const SWITCHES: ReadonlySet<string> = new Set(['OPERATING_ONLY', 'CUT_FINANCIALS', 'CUT_REAL_ESTATE']);

export const KEY_NAMES: Readonly<Record<string, string>> = {
  RO40_MIN: 'Rule of 40',
  GROWTH_MIN: 'Growth',
  ROIC_MIN: 'ROIC',
  GM_MIN: 'Gross margin',
  ND_EBITDA_MAX: 'Net debt / EBITDA',
  DIST_52W_MAX: 'Distance under the 52-week high',
  RS_6M_MIN: '6-month RS vs SPY',
  MIN_PRICE: 'Minimum price ($)',
  MIN_DOLLAR_VOLUME: 'Minimum daily dollar volume ($)',
  OPERATING_ONLY: 'Operating companies only',
  CUT_FINANCIALS: 'Drop Financial Services',
  CUT_REAL_ESTATE: 'Drop Real Estate',
};

/** The price and dollar-volume sliders (avo 12 Dec 2026, "burayı da slider yap"): fixed stops on a log-like scale, so
 * the defaults ($5, $250K) sit mid-track instead of at the left edge of a 0-100 / 0-50M line. */
export const FILTER_STOPS: Readonly<Record<string, readonly number[]>> = {
  MIN_PRICE: [0, 1, 2, 3, 5, 7.5, 10, 15, 20, 30, 50, 100],
  MIN_DOLLAR_VOLUME: [0, 50_000, 100_000, 250_000, 500_000, 1e6, 2e6, 5e6, 10e6, 20e6, 50e6],
};
export const SLIDER_NAMES: Readonly<Record<string, string>> = { MIN_PRICE: 'Minimum price', MIN_DOLLAR_VOLUME: 'Minimum daily dollar volume' };

/** The stops inside the setting's own bounds. */
export function stopsFor(key: string, lo: number | null, hi: number | null): number[] {
  return (FILTER_STOPS[key] ?? []).filter((v) => (lo === null || v >= lo) && (hi === null || v <= hi));
}
/** The index of the stop nearest a value: a value saved off the scale (from v1's settings card) sits there until moved. */
export function nearestStop(stops: readonly number[], v: number): number {
  return stops.reduce((best, s, i) => (Math.abs(s - v) < Math.abs(stops[best] - v) ? i : best), 0);
}
/** A slider's value in words: $5, $7.5, $250K, $1M. */
export function fmtStop(key: string, v: number): string {
  return key === 'MIN_DOLLAR_VOLUME' ? `$${new Intl.NumberFormat('en-US', { notation: 'compact' }).format(v)}` : `$${v}`;
}

/** Every saved value by key. */
export function savedValues(saved: Saved | null): Record<string, number> {
  return Object.fromEntries((saved?.settings ?? []).map((r) => [r.key, r.value]));
}

/** What a Save would send: each key whose wanted value (the sliders, then the filters being edited) differs from the
 * saved one. An empty object means there is nothing to save. With `scan` (the thresholds the last scan ran with), a
 * slider still at the scan's value is not a change (#2175 M3): after a Save and a reload the sliders start at the scan,
 * and the line must stay "saved", not offer to write the old values back. */
export function changesFor(at: Record<string, number>, filters: Record<string, number>, saved: Saved | null,
                           scan?: Record<string, number>): Record<string, number> {
  const now = savedValues(saved);
  const base = scan === undefined ? null : keysFrom(scan);
  const sliders = Object.entries(keysFrom(at)).filter(([k, v]) => base === null || base[k] !== v);
  const want = { ...Object.fromEntries(sliders), ...filters };
  return Object.fromEntries(Object.entries(want).filter(([k, v]) => k in now && now[k] !== v));
}

/** The line beside Save, one of three states (plan 3.3): the sliders are not saved; saved but not yet scanned; or the
 * sliders, the saved settings and the scan agree. `scan` is the thresholds the last scan ran with; `overrides` the
 * saved values it ran with (`fund-head.setting_overrides`): a board filter not named there ran at its default (#2176
 * L16). Without `overrides` (an older payload) only the thresholds are compared. */
export function saveState(pending: number, saved: Saved | null, scan: Record<string, number>,
                          overrides?: Record<string, number>): 'moved' | 'next' | 'same' {
  if (pending > 0) return 'moved';
  const now = savedValues(saved);
  if (Object.entries(keysFrom(scan)).some(([k, v]) => k in now && now[k] !== v)) return 'next';
  const filters = overrides === undefined ? [] : (saved?.settings ?? []).filter((r) => (FILTER_KEYS as readonly string[]).includes(r.key));
  return filters.some((r) => r.value !== (overrides?.[r.key] ?? r.default)) ? 'next' : 'same';
}

export function fmtSetting(key: string, v: number | null): string {
  if (v === null) return 'default';
  if (SWITCHES.has(key)) return v ? 'on' : 'off';
  return key === 'MIN_DOLLAR_VOLUME' ? v.toLocaleString('en-US') : String(v);
}

async function answer(r: Response): Promise<{ ok?: boolean; errors?: string[]; settings?: SettingRow[]; history?: ChangeSet[] }> {
  try {
    return (await r.json()) as { ok?: boolean; errors?: string[]; settings?: SettingRow[]; history?: ChangeSet[] };
  } catch {
    return {};
  }
}

export async function loadSaved(fetchFn: typeof fetch = fetch): Promise<Saved | string> {
  try {
    const r = await fetchFn(SETTINGS_URL, { cache: 'no-store' });
    const a = await answer(r);
    if (!r.ok || !Array.isArray(a.settings)) return `Saved settings did not load (HTTP ${r.status})`;
    return { settings: a.settings, history: a.history ?? [] };
  } catch (error) {
    return `Saved settings did not load: ${error instanceof Error ? error.message : String(error)}`;
  }
}

/** Save (`changes`) or Defaults (`null`); `null` back when it worked, else the sentence that says why not. */
export async function press(changes: Record<string, number> | null, fetchFn: typeof fetch = fetch): Promise<string | null> {
  try {
    const r = await fetchFn(`${SETTINGS_URL}/${changes === null ? 'reset' : 'save'}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-RC-Panel': 'v2' },
      body: JSON.stringify(changes === null ? {} : { changes }),
    });
    const a = await answer(r);
    return r.ok && a.ok ? null : `Not saved: ${(a.errors ?? []).join('; ') || `HTTP ${r.status}`}`;
  } catch (error) {
    return `Not saved: ${error instanceof Error ? error.message : String(error)}`;
  }
}
