import { describe, expect, it } from 'vitest';

import { changedBoards, p95 } from './stats';

describe('which boards the version poll refetches (#1787, #1757)', () => {
  const loaded = new Map([
    ['module_fundamentals', 'e5494df69099'],
    ['module_sec_13f', '00113499adf5'],
  ]);

  it('refetches only a board whose run moved', () => {
    expect(changedBoards(loaded, { module_fundamentals: 'e5494df69099', module_sec_13f: '0a1b2c3d4e5f' })).toEqual(['module_sec_13f']);
  });

  it('refetches nothing when every run is the one drawn', () => {
    expect(changedBoards(loaded, { module_fundamentals: 'e5494df69099', module_sec_13f: '00113499adf5' })).toEqual([]);
  });

  it('keeps the rows of a board whose envelope is gone, rather than fetching a 404', () => {
    expect(changedBoards(loaded, { module_fundamentals: null, module_sec_13f: '00113499adf5' })).toEqual([]);
  });

  it('ignores a board no widget drew', () => {
    expect(changedBoards(loaded, { module_relatedness: '749ec20f3686', module_fundamentals: 'e5494df69099' })).toEqual([]);
  });
});

describe('the door latency the status bar shows (#1790)', () => {
  it('is the nearest-rank 95th percentile of the last minute', () => {
    const samples = Array.from({ length: 20 }, (_, index) => ({ at: 100_000, ms: index + 1 }));
    expect(p95(samples, 100_000)).toBe(19);
  });

  it('forgets answers older than the window', () => {
    expect(p95([{ at: 0, ms: 900 }, { at: 70_000, ms: 4 }], 70_000)).toBe(4);
  });

  it('says nothing rather than zero when there is no answer', () => {
    expect(p95([], 1_000)).toBeNull();
    expect(p95([{ at: 0, ms: 5 }], 61_000)).toBeNull();
  });
});
