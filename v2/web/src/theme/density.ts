/** Row density (avo 13 Dec 2026, #2187: "1A" three steps, "6A" Normal by default), the shape of `theme.ts`.
 *
 * The step is `data-density` on `<html>`; the token file turns it into `--row` and `--fs-row`, which only table and
 * list body rows read. Normal is the absence of the attribute and of the stored key, so a fresh browser writes
 * nothing. The choice is per browser (plan section 7, M1), never part of a saved view.
 */
import { useSyncExternalStore } from 'react';

export const DENSITY_KEY = 'rc-density';
export const DENSITIES = ['wide', 'normal', 'tight'] as const;
export type Density = (typeof DENSITIES)[number];
export const DENSITY_LABEL: Record<Density, string> = { wide: 'Wide', normal: 'Normal', tight: 'Tight' };
/** The row heights of the token file (`--row`), for the one place that needs the number: a windowed table's maths. */
export const ROW_PX: Record<Density, number> = { wide: 44, normal: 36, tight: 28 };

export function densityOf(stored: string | null): Density {
  return stored === 'wide' || stored === 'tight' ? stored : 'normal';
}

function store(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null; // a private window, or site data blocked: Normal, and nothing is remembered
  }
}

export function storedDensity(): Density {
  try {
    return densityOf(store()?.getItem(DENSITY_KEY) ?? null);
  } catch {
    return 'normal';
  }
}

const listeners = new Set<() => void>();
let current: Density = 'normal';

export function applyDensity(density: Density): Density {
  current = density;
  if (density === 'normal') document.documentElement.removeAttribute('data-density');
  else document.documentElement.setAttribute('data-density', density);
  listeners.forEach((on) => on());
  return density;
}

/** Write the choice and apply it. Normal removes the key. */
export function setDensity(density: Density): Density {
  try {
    if (density === 'normal') store()?.removeItem(DENSITY_KEY);
    else store()?.setItem(DENSITY_KEY, density);
  } catch {
    // the choice still applies for this page
  }
  return applyDensity(density);
}

export function applyStoredDensity(): Density {
  return applyDensity(storedDensity());
}

/** The step in force, re-rendering its reader when the slider moves. */
export function useDensity(): Density {
  return useSyncExternalStore(
    (on) => {
      listeners.add(on);
      return () => listeners.delete(on);
    },
    () => current,
    () => 'normal',
  );
}
