/** Which companies have a mark of their own, and its address on our door (contract §9.1, #1858).
 *
 * The list is read once, when the page opens, so a name without a mark costs no request: its tile is the monogram.
 */
import { useSyncExternalStore } from 'react';

let marks: Readonly<Record<string, string>> = {};
const listeners = new Set<() => void>();

/** A door that does not answer leaves every tile its monogram. */
export async function loadMarks(): Promise<void> {
  try {
    const response = await fetch('/api/v1/marks');
    if (!response.ok) return;
    marks = (await response.json()) as Record<string, string>;
    listeners.forEach((changed) => changed());
  } catch {
    // The monogram is the fallback.
  }
}

function subscribe(changed: () => void): () => void {
  listeners.add(changed);
  return () => listeners.delete(changed);
}

export function useMarkUrl(ticker: string): string | undefined {
  const held = ticker.replace('.', '-');  // a watch list writes BRK.B, the marks BRK-B
  const version = useSyncExternalStore(subscribe, () => marks[held]);
  return version === undefined ? undefined : `/api/v1/marks/${encodeURIComponent(held)}?v=${version}`;
}
