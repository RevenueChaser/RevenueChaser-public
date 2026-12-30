/** @vitest-environment jsdom */
import { act, fireEvent, render, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ColumnSpec, Envelope, PanelSpec } from '../board/envelope';
import type { FromWorker } from '../hub/messages';
import { defaults } from './filters';
import { SHARED_KEY } from './filterState';
import { LOADING_TEXT, NO_LIVE_FUNNEL_TEXT } from './fund';
import { FUND_DATA } from './fundSelect';
import sample from './fundamentals.sample.json';
import { boardFrom } from '../components/boards';
import ScreenerScreen, { filtersApply, sortFor } from './ScreenerScreen';
import { selectScreener } from './select';

/** The screener screen's own rules (review of PR 2042: findings 11, 13, 16, 18, 19), over the curated sample. */
const NOW = Date.parse('2026-12-10T00:00:00Z');

describe('the screen rules as functions', () => {
  it('reads only a known screener board from ?board=, else Fundamentals (finding 18)', () => {
    expect(boardFrom('?view=board&board=module_fundamentals')).toBe('module_fundamentals');
    expect(boardFrom('?view=board&board=module_swing_potential')).toBe('module_swing_potential');
    expect(boardFrom('?view=board&board=module_asymmetric_growth')).toBe('module_asymmetric_growth');
    // No layout yet: an empty page with the wrong Refresh job is worse than none (#2387).
    expect(boardFrom('?view=board&board=module_relatedness')).toBe('module_fundamentals');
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
    views: { screener: selectScreener(envelope, NOW, FUND_DATA) }, fetchMs: 1, parseMs: 1, selectMs: 1, doorMs: 1, wireBytes: 1, jsonBytes: 1,
  };
}

/** The door: the countries part refuses; everything else answers. */
const door = (url: string) => {
  if (url.includes('/part/fund-countries')) return Promise.resolve({ ok: false, json: () => Promise.resolve(null) } as Response);
  return Promise.resolve({ ok: true, json: () => Promise.resolve(url.includes('watchlists') ? { lists: [] } : { data: {} }) } as Response);
};
const fetchFn = vi.fn(door);

describe('the screen', () => {
  beforeEach(() => {
    fetchFn.mockClear();
    fetchFn.mockImplementation(door);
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

  it('opens on the company of the address, also when a filter hides its row; one no list holds is said (#1238)', async () => {
    window.localStorage.setItem(SHARED_KEY, JSON.stringify({ ...defaults(), mc: { b: [], min: 9e15, max: null } }));
    const at = (ticker: string) => {
      window.history.replaceState(null, '', `/?view=board&board=module_fundamentals&open=${ticker}`);
      const screen = render(<ScreenerScreen />);
      act(() => FakeWorker.last?.onmessage?.({ data: ready() } as MessageEvent<FromWorker>));
      return screen;
    };
    const one = at('TSM');
    await waitFor(() => expect(one.container.querySelector('[data-rc="detail-rail"]')?.textContent).toContain('TSM'));
    expect(one.container.querySelectorAll('.rc-tr[data-clickable="true"]')).toHaveLength(0);
    one.unmount();
    const { container } = at('ZZZZ');
    await waitFor(() => expect(container.querySelector('[data-rc="notice"]')?.textContent).toBe('ZZZZ is not on this board.'));
    expect(container.querySelector('[data-rc="detail-rail"]')).toBeNull();
    window.localStorage.clear();
  });

  it('a moved slider without the live funnel says the list stays as scanned (#2176 L19)', async () => {
    const { container } = render(<ScreenerScreen />);
    act(() => FakeWorker.last?.onmessage?.({ data: ready() } as MessageEvent<FromWorker>));
    await waitFor(() => expect(container.querySelector('[data-rc="slider"] input')).not.toBeNull());
    const said = () => container.textContent?.includes(NO_LIVE_FUNNEL_TEXT);
    const total = container.querySelectorAll('.rc-tr[data-clickable="true"]').length;
    expect(said()).toBe(false);
    // L8: without the funnel the counts are cards, and the line says so.
    expect(container.querySelector('[data-rc="slider-denominator"]')?.textContent).toMatch(/of \d+ cards$/);
    await act(async () => fireEvent.change(container.querySelector('[data-rc="slider"] input')!, { target: { value: '60' } }));
    await waitFor(() => expect(said()).toBe(true));
    expect(container.querySelectorAll('.rc-tr[data-clickable="true"]').length).toBe(total);
  });

  it('ADD takes a column off the table and brings it back, never the first one, and its sort goes with it (#2198)', async () => {
    window.localStorage.clear();
    window.history.replaceState(null, '', '/?view=board&board=module_fundamentals&sort=ro40&dir=asc');
    const { container } = render(<ScreenerScreen />);
    const add = () => [...container.querySelectorAll<HTMLElement>('[data-rc="screen-toolbar"] .rc-button')].find((b) => b.textContent === 'ADD')!;
    expect(add().title).toBe('No table is on screen to add a column to');
    act(() => FakeWorker.last?.onmessage?.({ data: ready() } as MessageEvent<FromWorker>));
    const items = () => [...container.querySelectorAll<HTMLElement>('[data-rc="add-menu"] [role="menuitemcheckbox"]')];
    const heads = () => container.querySelectorAll('.rc-th-cell').length;
    await waitFor(() => expect(items().length).toBeGreaterThan(1));
    const order = () => [...container.querySelectorAll('.rc-tr[data-clickable="true"]')].map((row) => row.textContent?.slice(0, 8)).join();
    const all = heads();
    const byRo40 = order();
    expect(items().length).toBe(all - 1);
    const sorted = items().find((item) => item.textContent?.endsWith('Rule of 40'))!;
    await act(async () => fireEvent.click(sorted));
    expect(heads()).toBe(all - 1);
    expect(order()).not.toBe(byRo40);
    await act(async () => fireEvent.click(sorted));
    expect(heads()).toBe(all);
    expect(order()).toBe(byRo40);
    await act(async () => fireEvent.click(sorted));
    expect(heads()).toBe(all - 1); // off again at the first press
    window.localStorage.clear();
  });

  it('SAVE carries the hidden columns the board has, and RESET and a picked view set them (#2198)', async () => {
    window.localStorage.setItem('rc-hidden.module_fundamentals', '["roic","gone column"]');
    const saved: unknown[] = [];
    const View = { v: 1, screen: { hidden: ['period', 'ro40'] } };
    fetchFn.mockImplementation(((url: string, init?: RequestInit) => {
      if (!url.includes('/settings/views/')) return door(url);
      if (init?.body) saved.push(JSON.parse(String(init.body)));
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true, views: { Two: View } }) } as Response);
    }) as typeof door);
    const { container, findByText, getByText, getByRole } = render(<ScreenerScreen />);
    act(() => FakeWorker.last?.onmessage?.({ data: ready() } as MessageEvent<FromWorker>));
    const off = () => [...container.querySelectorAll('[data-rc="add-menu"] [aria-checked="false"]')].map((el) => el.textContent);
    // Period and FCF margin step aside for the saved screens' rail (#2388).
    await waitFor(() => expect(off()).toEqual(['Period', 'FCF margin', 'ROIC']));
    await act(async () => fireEvent.click(getByText('SAVE')));
    fireEvent.change(getByRole('textbox', { name: 'Name' }), { target: { value: 'One' } });
    await act(async () => fireEvent.click(getByText('Save')));
    expect((saved[0] as { view: { screen: { hidden: string[] } } }).view.screen.hidden).toEqual(['roic']);
    // The saved screens' rail (#2388) names the view too; LAYOUTS is the menu under test here.
    await act(async () => fireEvent.click(await findByText('Two', { selector: '.rc-views-pick' })));
    expect(off()).toEqual(['Period', 'FCF margin', 'Rule of 40']);
    await act(async () => fireEvent.click(getByText('RESET')));
    expect(off()).toEqual(['Period', 'FCF margin']);
    window.localStorage.clear();
  });

  it("the saved screens' rail stands beside the table, and ADD brings back a column that made room for it (#2388)", async () => {
    window.localStorage.clear();
    window.history.replaceState(null, '', '/?view=board&board=module_fundamentals&sort=fcf_margin&dir=asc');
    fetchFn.mockImplementation(((url: string) =>
      url.includes('/settings/views/')
        ? Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true, views: { Two: { v: 1, screen: { thresholds: { gone_slider: 1 } } } } }) } as Response)
        : door(url)) as typeof door);
    const { container } = render(<ScreenerScreen />);
    const rail = () => container.querySelector('[data-rc="saved-screens"]');
    await act(async () => undefined);
    expect(rail()).toBeNull(); // no table yet
    act(() => FakeWorker.last?.onmessage?.({ data: ready() } as MessageEvent<FromWorker>));
    await waitFor(() => expect(rail()?.textContent).toContain('Two'));
    const heads = () => [...container.querySelectorAll('.rc-th-cell')].map((el) => el.textContent ?? '');
    const sorted = () => container.querySelector('[aria-sort="ascending"], [aria-sort="descending"]');
    expect(heads().some((h) => h.includes('FCF margin'))).toBe(false);
    expect(sorted()).toBeNull();
    // Nothing sorts by a column that is not on screen, and opening the detail does not move the rows either.
    const order = () => [...container.querySelectorAll('.rc-tr[data-clickable="true"]')].map((el) => el.querySelector('.rc-td-figure')?.textContent).join();
    const unsorted = order();
    fireEvent.click(container.querySelector('.rc-tr[data-clickable="true"]')!);
    expect(rail()).toBeNull(); // the open detail takes its place
    expect(order()).toBe(unsorted);
    fireEvent.click(container.querySelector('[data-rc="detail-rail"] [aria-label="Close"]')!);
    expect(rail()).not.toBeNull();
    const item = [...container.querySelectorAll<HTMLElement>('[data-rc="add-menu"] [role="menuitemcheckbox"]')].find((el) => el.textContent === 'FCF margin')!;
    await act(async () => fireEvent.click(item));
    expect(heads().some((h) => h.includes('FCF margin'))).toBe(true);
    expect(sorted()).not.toBeNull();
    expect(order()).not.toBe(unsorted);
    await act(async () => fireEvent.click(item)); // it steps aside again, and is not taken off at every width
    expect(heads().some((h) => h.includes('FCF margin'))).toBe(false);
    expect(window.localStorage.getItem('rc-hidden.module_fundamentals') ?? '').not.toContain('fcf_margin');
    // A view saved with the thresholds the scan ran at differs from the screen in nothing.
    expect(rail()?.textContent).not.toContain('Own thresholds');
    await act(async () => fireEvent.click([...rail()!.querySelectorAll('button')].find((el) => el.textContent?.includes('Two'))!));
    expect(rail()?.querySelector('[aria-pressed="true"]')?.textContent).toContain('Two');
    expect(rail()?.textContent).not.toContain('Changed, not saved');
  });

  it('beside the open detail ADD lists the columns that stepped aside, unticked, and a tick brings one back (#2689)', async () => {
    window.localStorage.clear();
    const { container } = render(<ScreenerScreen />);
    act(() => FakeWorker.last?.onmessage?.({ data: ready() } as MessageEvent<FromWorker>));
    const items = () => [...container.querySelectorAll<HTMLElement>('[data-rc="add-menu"] [role="menuitemcheckbox"]')];
    const off = () => items().filter((el) => el.getAttribute('aria-checked') === 'false').map((el) => el.textContent);
    const heads = () => [...container.querySelectorAll('.rc-th-cell')].map((el) => el.textContent ?? '');
    await waitFor(() => expect(items().length).toBeGreaterThan(1));
    const all = items().length;
    expect(off()).toEqual([]);
    fireEvent.click(container.querySelector('.rc-tr[data-clickable="true"]')!);
    expect(items().length).toBe(all);
    expect(off()).toEqual(expect.arrayContaining(['Period', 'FCF margin', 'ROIC']));
    const roic = () => items().find((el) => el.textContent?.endsWith('ROIC'))!;
    expect(heads().some((h) => h.includes('ROIC'))).toBe(false);
    await act(async () => fireEvent.click(roic()));
    expect(heads().some((h) => h.includes('ROIC'))).toBe(true);
    await act(async () => fireEvent.click(roic())); // it steps aside again, and stays on without the detail
    expect(heads().some((h) => h.includes('ROIC'))).toBe(false);
    fireEvent.click(container.querySelector('[data-rc="detail-rail"] [aria-label="Close"]')!);
    expect(off()).toEqual([]);
    window.localStorage.clear();
  });

  it('a sort in the address by a column this width does not show orders nothing (#2689)', async () => {
    window.localStorage.clear();
    const order = async (sort: string) => {
      window.history.replaceState(null, '', `/?view=board&board=module_fundamentals${sort}`);
      const { container, unmount } = render(<ScreenerScreen />);
      act(() => FakeWorker.last?.onmessage?.({ data: ready() } as MessageEvent<FromWorker>));
      await waitFor(() => expect(container.querySelector('.rc-tr[data-clickable="true"]')).not.toBeNull());
      const names = [...container.querySelectorAll('.rc-tr[data-clickable="true"]')].map((el) => el.querySelector('.rc-td-figure')?.textContent);
      unmount();
      return names;
    };
    const plain = await order('');
    expect(await order('&sort=ro40&dir=asc')).not.toEqual(plain);
    expect(await order('&sort=sector&dir=desc')).toEqual(plain); // Sector stands from 1884 px only
  });

  it('FU9: the pool stays under the selected rows whatever the sort', async () => {
    const { container, getByRole, getByText } = render(<ScreenerScreen />);
    const answer = ready() as Extract<FromWorker, { kind: 'ready' }>;
    const envelope = sample as unknown as Envelope;
    const data = {
      rows: [],
      turnaround: [{ ticker: 'LOW', ebit_margin_fy0: 0.01 }, { ticker: 'MID', ebit_margin_fy0: 0.2 }],
      turnaround_pool: [{ ticker: 'TOP', ebit_margin_fy0: 0.9 }],
    };
    answer.views = { screener: selectScreener({ layout: envelope.layout, data }, NOW, FUND_DATA) };
    act(() => FakeWorker.last?.onmessage?.({ data: answer } as MessageEvent<FromWorker>));
    fireEvent.click(await waitFor(() => getByText('Turnaround 2')));
    fireEvent.click(getByText('Show the pool (1)'));
    fireEvent.click(getByRole('button', { name: 'Sort by EBIT margin' }));
    const rows = [...container.querySelectorAll('.rc-tr[data-clickable="true"]')].map((r) => r.querySelector('.rc-td-figure')?.textContent);
    expect(rows).toEqual(['MID', 'LOW', 'TOP']);
  });

  it('REFRESH runs the job, reads running and is greyed with its reason meanwhile, then reloads the envelope (D7 = B)', async () => {
    let finish: () => void = () => undefined;
    const done = new Promise<void>((resolve) => (finish = resolve));
    fetchFn.mockImplementation((url: string) => {
      if (url.endsWith('/proxy/run/module_fundamentals'))
        return Promise.resolve({ ok: true, status: 202, json: () => Promise.resolve({ ok: true, job_id: 'j1' }) } as Response);
      if (url.includes('/proxy/api/job/'))
        return done.then(() => ({ ok: true, status: 200, json: () => Promise.resolve({ ok: true, job: { status: 'done' } }) }) as Response);
      return Promise.resolve({ ok: true, json: () => Promise.resolve(url.includes('watchlists') ? { lists: [] } : { data: {} }) } as Response);
    });
    const { container } = render(<ScreenerScreen />);
    act(() => FakeWorker.last?.onmessage?.({ data: ready() } as MessageEvent<FromWorker>));
    const first = FakeWorker.last;
    const button = () => [...container.querySelectorAll<HTMLButtonElement>('[data-rc="screen-toolbar"] button')].find((b) => b.textContent === 'REFRESH')!;
    expect(button().getAttribute('aria-disabled')).toBeNull();
    await act(async () => fireEvent.click(button()));
    expect(button().getAttribute('aria-disabled')).toBe('true');
    expect(button().title).toBe('A refresh is running');
    expect(container.querySelector('[data-rc="screen-toolbar"]')?.textContent).toContain('running');
    finish();
    // The first poll waits the press's 2 s pause.
    await waitFor(() => expect(FakeWorker.last).not.toBe(first), { timeout: 4000 });
    expect(button().getAttribute('aria-disabled')).toBeNull();
    expect(fetchFn.mock.calls.some(([url]) => String(url).endsWith('/proxy/api/job/j1'))).toBe(true);
  });

  it('no run yet says so, or that the universe is loading; a door that is down is another text (SH9b, SH9d)', async () => {
    const down = (code?: number) =>
      act(async () => FakeWorker.last?.onmessage?.({ data: { kind: 'down', board: 'module_fundamentals', code, detail: 'door answered 502', fetchMs: 1 } } as MessageEvent<FromWorker>));
    let jobs: object[] = [{ module: 'module_news', status: 'running' }, { module: 'swing', status: 'done' }];
    let tickers: object[] = [{ ticker: 'TOP', name: '' }];
    const json = (body: object) => Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response);
    fetchFn.mockImplementation((url: string) =>
      url.endsWith('/proxy/api/jobs') ? json({ jobs }) : url.endsWith('/api/settings/tickers') ? json({ tickers }) : door(url));
    const { container, findByText, queryByText } = render(<ScreenerScreen />);
    await down(404);
    await findByText('No Fundamentals data yet. Click Refresh to generate it.');
    expect(container.querySelector('[data-rc="freshness"]')?.textContent).toBe('no data');
    expect(queryByText('module_fundamentals')).toBeNull(); // the board's name stands, not its key
    jobs = [{ module: 'swing', status: 'running' }];
    tickers = [];
    await down(404);
    await findByText('Loading universe… the board fills in when the universe job finishes.');
    const before = FakeWorker.last;
    jobs = [];
    await waitFor(() => expect(FakeWorker.last).not.toBe(before), { timeout: 12_000 }); // the job ended: the board is asked for again
    await down(502);
    await findByText('The scan did not load (door answered 502).');
    expect(queryByText(/Loading universe/)).toBeNull();
  }, 20_000);

  it('another board\'s job is not "Loading universe" when a universe is stored (SH9d)', async () => {
    const json = (body: object) => Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response);
    fetchFn.mockImplementation((url: string) =>
      url.endsWith('/proxy/api/jobs') ? json({ jobs: [{ module: 'swing', status: 'running' }] })
        : url.endsWith('/api/settings/tickers') ? json({ tickers: [{ ticker: 'TOP', name: '' }] }) : door(url));
    const { findByText, queryByText } = render(<ScreenerScreen />);
    await act(async () => FakeWorker.last?.onmessage?.({ data: { kind: 'down', board: 'module_fundamentals', code: 404, detail: '', fetchMs: 1 } } as MessageEvent<FromWorker>));
    await findByText('No Fundamentals data yet. Click Refresh to generate it.');
    expect(queryByText(/Loading universe/)).toBeNull();
  });

  it('a job that met a locked store: REFRESH shows who holds it and what to do, and the table stays (SH9a)', async () => {
    const error = 'The database is currently locked by another process: python (PID 7). Close it and retry.';
    fetchFn.mockImplementation((url: string) => {
      if (url.includes('/proxy/run/')) return Promise.resolve({ ok: true, status: 202, json: () => Promise.resolve({ ok: true, job_id: 'j1' }) } as Response);
      if (url.includes('/proxy/api/job/')) return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true, job: { status: 'error', error } }) } as Response);
      return door(url);
    });
    const { container, findByText } = render(<ScreenerScreen />);
    act(() => FakeWorker.last?.onmessage?.({ data: ready() } as MessageEvent<FromWorker>));
    const button = [...container.querySelectorAll<HTMLButtonElement>('[data-rc="screen-toolbar"] button')].find((b) => b.textContent === 'REFRESH')!;
    await act(async () => fireEvent.click(button));
    await findByText(`Refresh failed: ${error}`, {}, { timeout: 10_000 }); // the first poll is after 2 s
    expect(container.querySelectorAll('.rc-tr[data-clickable="true"]').length).toBeGreaterThan(0);
  }, 15_000);

  it('a refused REFRESH shows the answer and leaves the press on (D7 = B)', async () => {
    fetchFn.mockImplementation((url: string) =>
      Promise.resolve(
        url.includes('/proxy/run/')
          ? ({ ok: false, status: 400, json: () => Promise.resolve({ ok: false, error: 'UW token expired' }) } as Response)
          : ({ ok: true, json: () => Promise.resolve(url.includes('watchlists') ? { lists: [] } : { data: {} }) } as Response),
      ),
    );
    const { container, findByText } = render(<ScreenerScreen />);
    const button = [...container.querySelectorAll<HTMLButtonElement>('[data-rc="screen-toolbar"] button')].find((b) => b.textContent === 'REFRESH')!;
    await act(async () => fireEvent.click(button));
    await findByText('Refresh refused: UW token expired');
    expect(button.getAttribute('aria-disabled')).toBeNull();
  });
});
