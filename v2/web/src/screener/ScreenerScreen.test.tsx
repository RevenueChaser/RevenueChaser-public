/** @vitest-environment jsdom */
import { act, fireEvent, render, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ColumnSpec, Envelope, PanelSpec } from '../board/envelope';
import type { FromWorker } from '../hub/messages';
import { LOADING_TEXT } from './fund';
import sample from './fundamentals.sample.json';
import ScreenerScreen, { boardFrom, filtersApply, sortFor } from './ScreenerScreen';
import { selectScreener } from './select';

/** The screener screen's own rules (review of PR 2042: findings 11, 13, 16, 18, 19), over the curated sample. */
const NOW = Date.parse('2026-12-10T00:00:00Z');

describe('the screen rules as functions', () => {
  it('reads only a known screener board from ?board=, else Fundamentals (finding 18)', () => {
    expect(boardFrom('?view=board&board=module_swing_potential')).toBe('module_swing_potential');
    expect(boardFrom('?view=board&board=../proxy/api/settings/status')).toBe('module_fundamentals');
    expect(boardFrom('?view=board')).toBe('module_fundamentals');
  });

  it('filters the first table panel only, whatever its id (finding 11)', () => {
    const a = { id: 'swing-potential' } as PanelSpec;
    const b = { id: 'other' } as PanelSpec;
    expect(filtersApply([a, b], a)).toBe(true);
    expect(filtersApply([a, b], b)).toBe(false);
    expect(filtersApply([a, b], undefined)).toBe(false);
  });

  it('keeps a sort across tabs only where the column exists (finding 19)', () => {
    const cols = [{ key: 'price' }, { key: 'sector' }] as ColumnSpec[];
    expect(sortFor({ key: 'ro40', direction: 'desc' }, cols)).toBeNull();
    expect(sortFor({ key: 'price.d1', direction: 'asc' }, cols)).toEqual({ key: 'price.d1', direction: 'asc' });
    expect(sortFor(null, cols)).toBeNull();
  });
});

/** The hub worker, stood in for: the test hands the screen the worker's answer. */
class FakeWorker {
  static last: FakeWorker | null = null;
  onmessage: ((event: MessageEvent<FromWorker>) => void) | null = null;
  constructor() {
    FakeWorker.last = this;
  }
  postMessage() {}
  terminate() {}
}

function ready(): FromWorker {
  const envelope = sample as unknown as Envelope;
  return {
    kind: 'ready', board: 'module_fundamentals', runId: 'sample0000', asof: '2026-12-08',
    views: { screener: selectScreener(envelope, NOW) }, fetchMs: 1, parseMs: 1, selectMs: 1, doorMs: 1, wireBytes: 1, jsonBytes: 1,
  };
}

/** The door: the countries part refuses; everything else answers. */
const fetchFn = vi.fn((url: string) => {
  if (url.includes('/part/fund-countries')) return Promise.resolve({ ok: false, json: () => Promise.resolve(null) } as Response);
  return Promise.resolve({ ok: true, json: () => Promise.resolve(url.includes('watchlists') ? { lists: [] } : { data: {} }) } as Response);
});

describe('the screen', () => {
  beforeEach(() => {
    fetchFn.mockClear();
    vi.stubGlobal('Worker', FakeWorker);
    vi.stubGlobal('fetch', fetchFn);
    window.history.replaceState(null, '', '/?view=board&board=module_fundamentals');
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('loads as skeleton rows naming what runs, in the work area and the status bar (finding 13, W18)', () => {
    const { container } = render(<ScreenerScreen />);
    expect(container.querySelector('[data-rc="skeleton"]')?.textContent).toContain(LOADING_TEXT);
    expect(container.querySelector('[data-rc="status-bar"]')?.textContent).toContain(LOADING_TEXT);
  });

  it('asks for the countries again after a refused answer (finding 16)', async () => {
    const { container } = render(<ScreenerScreen />);
    act(() => FakeWorker.last?.onmessage?.({ data: ready() } as MessageEvent<FromWorker>));
    const rows = () => [...container.querySelectorAll<HTMLElement>('.rc-tr[data-clickable="true"]')];
    await waitFor(() => expect(rows().length).toBeGreaterThan(1));
    const asked = () => fetchFn.mock.calls.filter(([url]) => String(url).includes('/part/fund-countries')).length;
    await act(async () => fireEvent.click(rows()[0]));
    await waitFor(() => expect(asked()).toBe(1));
    await act(async () => fireEvent.click(rows()[1]));
    await waitFor(() => expect(asked()).toBe(2));
  });
});
