/** Threshold profiles (avo 11 Dec 2026: "slidelar değiştikçe profil gibi kayıt edelim, ona göre gösterim değişsin").
 * "Default" is the scan's own thresholds and is never stored; a saved profile is a name and its slider values, and the
 * one in use comes back on the next visit.
 * shortcut: kept in this browser only (`localStorage`, as the dashboard layout); move to the settings store with the
 * Save route of the live-funnel plan (claude-coordinator board_fundamentals plan 2026-12-11_0010, PR 3). */
import { SLIDER_START, SLIDERS } from './fundSelect';

export const DEFAULT_PROFILE = 'Default';
const PROFILES_KEY = 'rc.fund.threshold-profiles.v1';
const ACTIVE_KEY = 'rc.fund.threshold-profile.v1';

export type Thresholds = Record<string, number>;

function store(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null; // a private window or blocked site data: profiles last for this page only
  }
}

/** A stored set is kept only for the sliders that exist today and only as numbers in their range; the rest start at
 * the scan's value, so an old or hand-edited entry cannot put a slider out of range. */
export function clean(raw: unknown): Thresholds {
  const out: Thresholds = { ...SLIDER_START };
  if (raw === null || typeof raw !== 'object') return out;
  for (const s of SLIDERS) {
    const v = (raw as Record<string, unknown>)[s.id];
    if (typeof v === 'number' && Number.isFinite(v) && v >= s.min && v <= s.max) out[s.id] = v;
  }
  return out;
}

export function loadProfiles(): Record<string, Thresholds> {
  try {
    const parsed = JSON.parse(store()?.getItem(PROFILES_KEY) ?? '{}') as Record<string, unknown>;
    return Object.fromEntries(
      Object.entries(parsed)
        .filter(([name]) => name.trim() !== '' && name !== DEFAULT_PROFILE)
        .map(([name, at]) => [name, clean(at)]),
    );
  } catch {
    return {};
  }
}

export function saveProfiles(profiles: Record<string, Thresholds>): void {
  try {
    store()?.setItem(PROFILES_KEY, JSON.stringify(profiles));
  } catch {
    // the profiles still apply for this page
  }
}

export function loadActive(profiles: Record<string, Thresholds>): string {
  const name = store()?.getItem(ACTIVE_KEY) ?? DEFAULT_PROFILE;
  return name in profiles ? name : DEFAULT_PROFILE;
}

export function saveActive(name: string): void {
  try {
    store()?.setItem(ACTIVE_KEY, name);
  } catch {
    // remembered for this page only
  }
}

/** A profile's sliders; Default (or a name no longer kept) is `start`, the thresholds the scan ran with. */
export function thresholdsOf(name: string, profiles: Record<string, Thresholds>, start: Thresholds = SLIDER_START): Thresholds {
  return profiles[name] ?? start;
}

/** Whether the sliders still show profile `name`; false once one was moved ("unsaved"). */
export function matching(at: Thresholds, name: string, profiles: Record<string, Thresholds>, start: Thresholds = SLIDER_START): boolean {
  const p = thresholdsOf(name, profiles, start);
  return SLIDERS.every((s) => p[s.id] === at[s.id]);
}
