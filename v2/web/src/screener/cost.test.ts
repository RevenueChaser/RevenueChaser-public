/** @vitest-environment jsdom */
import { describe, expect, it } from 'vitest';

import { costItems } from './ScreenerScreen';

/** Plan step 6, rule R10: the status bar carries the screen's cost, amber over its budget. */
describe('the status-bar cost', () => {
  it('names requests, door, worker, envelope and heap, in that order', () => {
    const items = costItems({ doorMs: 12.4, workerMs: 30.2, wireBytes: 164_650 }, 3, 120);
    expect(items.map((i) => `${i.label} ${i.value}`)).toEqual(['requests 3', 'door 12 ms', 'worker 30 ms', 'envelope 161 kB', 'JS heap 120 MB']);
    expect(items.some((i) => i.over)).toBe(false);
  });

  it('marks the door, the envelope and the heap over their budgets', () => {
    const items = costItems({ doorMs: 51, workerMs: 1, wireBytes: 301 * 1024 }, 1, 301);
    expect(items.filter((i) => i.over).map((i) => i.label)).toEqual(['door', 'envelope', 'JS heap']);
  });

  it('says so before the board is in, and when the envelope came from the cache', () => {
    expect(costItems(null, 2, null).map((i) => i.value)).toEqual(['2', '—', '—', '—', 'not given by this browser']);
    expect(costItems({ doorMs: 1, workerMs: 1, wireBytes: 0 }, 2, null)[3].value).toBe('cached');
  });
});
