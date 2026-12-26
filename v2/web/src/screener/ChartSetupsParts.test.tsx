/** @vitest-environment jsdom */
import { act, fireEvent, render, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Envelope } from '../board/envelope';
import type { FromWorker } from '../hub/messages';
import { CHART_SETUPS_DATA, NO_FILTER_MATCH_TEXT, NO_MATCH_TEXT, NO_RUN_TEXT } from './chartSetups';
import sample from './chartSetups.sample.json';
import { ChartSetupsAbout, ChartSetupsRail } from './ChartSetupsParts';
import type { Payload } from './kit';
import ScreenerScreen from './ScreenerScreen';
import { selectScreener } from './select';

/** Chart Setups' parts, then the whole screen through its kit, over invented rows in the shape the job writes. */
const NOW = Date.parse('2026-12-25T09:00:00Z');
const HEAD = sample.head as unknown as Payload;
const view = (data: unknown = sample.envelope.data) => selectScreener({ ...sample.envelope, data } as unknown as Envelope, NOW, CHART_SETUPS_DATA)!;

it('the rail has its sections in one order for every row, an empty one kept', () => {
  const { container } = render(<ChartSetupsRail row={sample.envelope.data.episodic_pivot[0] as unknown as Payload} nowMs={NOW} />);
  const sections = [...container.querySelectorAll('[data-rc="rail-section"]')];
  expect(sections.map((s) => s.getAttribute('aria-label'))).toEqual(['Day', 'Averages', 'Range', 'Sector', 'Themes and indexes']);
  expect(sections[4].textContent).toContain('—');
});

it('the fold is closed and says which numbers are our own choice', () => {
  const { container } = render(<ChartSetupsAbout head={HEAD} />);
  expect(container.querySelector('details')!.open).toBe(false);
  expect(container.textContent).toContain('Our own choices: 10% for the gap');
});

class FakeWorker {
  static last: FakeWorker | null = null;
  onmessage: ((event: MessageEvent<FromWorker>) => void) | null = null;
  constructor() {
    FakeWorker.last = this;
  }
  postMessage() {}
  terminate() {}
}
const send = (data: unknown) => act(async () => FakeWorker.last?.onmessage?.({ data } as MessageEvent<FromWorker>));

describe('the screen', () => {
  let refuse = false;
  const fetchFn = vi.fn((url: string, _init?: RequestInit) => {
    const ok = (body: unknown) => Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response);
    if (url.endsWith('/part/chart-setups-head')) return refuse ? Promise.resolve({ ok: false, status: 502 } as Response) : ok({ data: HEAD });
    if (url.includes('/run/')) return ok({ ok: true, job_id: 'j1' });
    if (url.includes('/api/job/')) return ok({ ok: true, job: { status: 'running' } });
    return ok(url.includes('watchlists') ? { lists: [] } : {});
  });

  beforeEach(() => {
    refuse = false;
    fetchFn.mockClear();
    window.localStorage.clear();
    vi.stubGlobal('Worker', FakeWorker);
    vi.stubGlobal('fetch', fetchFn);
    window.history.replaceState(null, '', '/?view=board&board=module_chart_setups');
  });
  afterEach(() => vi.unstubAllGlobals());

  async function open(data?: unknown) {
    const { container } = render(<ScreenerScreen />);
    await send({
      kind: 'ready', board: 'module_chart_setups', runId: 'run1', asof: '2026-12-23', views: { screener: view(data) },
      fetchMs: 1, parseMs: 1, selectMs: 1, doorMs: 1, wireBytes: 1, jsonBytes: 1,
    });
    const rows = () => container.querySelectorAll('.rc-tr[data-clickable="true"]').length;
    const box = () => container.querySelector('[data-rc="setup"]')?.textContent;
    const tab = (name: string) => act(async () => fireEvent.click([...container.querySelectorAll('button')].find((b) => b.textContent?.startsWith(name))!));
    return { container, rows, box, tab };
  }

  it('each tab has its own rule over its own list', async () => {
    const { container, rows, box, tab } = await open();
    await waitFor(() => expect(box()).toContain('opens at least 10% above the last close'));
    expect([rows(), box()?.includes('Not measured')]).toEqual([3, true]);
    await tab('Squeeze');
    expect(box()).toContain('first day of a squeeze');
    expect([rows(), box()?.includes('Not measured')]).toEqual([2, true]);
    expect(container.textContent).toContain('Merger filing 16 Nov · Tailspin Toys');
    await tab('EMA 200 touch');
    expect(box()).toContain('200-day exponential average');
    expect([rows(), box()?.includes('Not measured')]).toEqual([2, true]);
  });

  it('the list never stands without "Not measured", also when the head part did not load', async () => {
    refuse = true;
    const { rows, box } = await open();
    await waitFor(() => expect(fetchFn.mock.calls.some(([url]) => String(url).endsWith('/part/chart-setups-head'))).toBe(true));
    expect([rows(), box()?.includes('Not measured')]).toEqual([3, true]);
  });

  it('a setup nobody met says so under its rule, and the other tab stands', async () => {
    const { container, rows, box, tab } = await open({ ...sample.envelope.data, episodic_pivot: [] });
    await waitFor(() => expect(box()).toContain('none on one day in three'));
    expect(container.textContent).toContain(NO_MATCH_TEXT);
    await tab('Squeeze');
    expect(rows()).toBe(2);
  });

  it('the Sector filter offers a sector that only the second tab has, and holds on both', async () => {
    const { container, rows, tab } = await open();
    await tab('Squeeze');
    await act(async () => fireEvent.click(container.querySelector('[aria-label^="Sector"]')!));
    await act(async () => fireEvent.click(container.querySelector('[data-key="Consumer Cyclical"]')!));
    expect(rows()).toBe(1);
    await tab('Episodic Pivot');
    expect(rows()).toBe(0);
    expect(container.textContent).toContain(NO_FILTER_MATCH_TEXT);
  });

  it("REFRESH presses the board's own job", async () => {
    const { container } = await open();
    await act(async () => fireEvent.click([...container.querySelectorAll('[data-rc="screen-toolbar"] button')].find((b) => b.textContent === 'REFRESH')!));
    expect(fetchFn.mock.calls.map(([url]) => String(url))).toContain('/api/v1/proxy/run/module_chart_setups');
  });

  it('no run yet says so under the name of the board', async () => {
    const { container } = render(<ScreenerScreen />);
    await send({ kind: 'down', board: 'module_chart_setups', code: 404, detail: '', fetchMs: 1 });
    await waitFor(() => expect(container.textContent).toContain(NO_RUN_TEXT));
    expect(container.querySelector('[data-rc="screen-toolbar"]')?.textContent).toContain('Chart Setups');
  });
});
