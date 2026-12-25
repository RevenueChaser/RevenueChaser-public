/** @vitest-environment jsdom */
import { act, fireEvent, render, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ColumnSpec, Envelope, Row, TableBody } from '../board/envelope';
import type { FromWorker } from '../hub/messages';
import type { Payload } from './kit';
import { LIFECYCLE_DATA, NO_RUN_TEXT } from './lifecycle';
import sample from './lifecycle.sample.json';
import { LifecycleAbout, lifecycleCell, LifecycleRail } from './LifecycleParts';
import ScreenerScreen from './ScreenerScreen';
import { selectScreener } from './select';

/** Lifecycle's parts, then the whole screen through its kit, over invented rows in the shape the job writes. */
const NOW = Date.parse('2026-12-25T09:00:00Z');
const HEAD = sample.head as unknown as Payload;
const ROWS = sample.envelope.data.rows as unknown as Payload[];
const view = () => selectScreener(sample.envelope as unknown as Envelope, NOW, LIFECYCLE_DATA)!;

describe("the table's own cells", () => {
  const body = view().panels[0].body as TableBody;
  const chip = (key: string, row: Row) => {
    const column = body.columns.find((c) => c.key === key) as ColumnSpec;
    return render(<>{lifecycleCell(column, row, 'text')}</>).container.querySelector<HTMLElement>('[data-rc="chip"]')!;
  };

  it('the group and the business are chips in their own colour', () => {
    expect([chip('column', body.rows[0]).textContent, chip('column', body.rows[0]).dataset.tone]).toEqual(['Aligned', 'pos']);
    expect([chip('stage', body.rows[2]).textContent, chip('stage', body.rows[2]).dataset.tone]).toEqual(['Loss', 'neg']);
  });
});

describe('the detail rail', () => {
  it('has its seven sections in one order for every row, an empty one kept', () => {
    const { container } = render(<LifecycleRail row={ROWS[3]} nowMs={NOW} />);
    const sections = [...container.querySelectorAll('[data-rc="rail-section"]')];
    expect(sections.map((s) => s.getAttribute('aria-label'))).toEqual(['Why here', 'Peak and low', 'Chart', 'Business', 'Sector', 'Themes and indexes', 'Flags']);
    expect(sections[3].textContent).toContain('—');
  });
});

describe('the fold', () => {
  it('is closed and says everything that is not measured', () => {
    const { container } = render(<LifecycleAbout head={HEAD} />);
    expect(container.querySelector('details')!.open).toBe(false);
    expect([...container.querySelectorAll('[data-rc="unproven"]')].map((p) => p.textContent)).toEqual(sample.head.unproven);
    expect(container.querySelector('[data-rc="scan-line"]')?.textContent).toContain('5 shown of 5,423 scanned');
  });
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
    if (url.endsWith('/part/lifecycle-head')) return refuse ? Promise.resolve({ ok: false, status: 502 } as Response) : ok({ data: HEAD });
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
    window.history.replaceState(null, '', '/?view=board&board=module_lifecycle');
  });
  afterEach(() => vi.unstubAllGlobals());

  async function open() {
    const { container } = render(<ScreenerScreen />);
    await send({
      kind: 'ready', board: 'module_lifecycle', runId: 'run1', asof: '2026-12-23', views: { screener: view() },
      fetchMs: 1, parseMs: 1, selectMs: 1, doorMs: 1, wireBytes: 1, jsonBytes: 1,
    });
    const rows = () => container.querySelectorAll('.rc-tr[data-clickable="true"]').length;
    await waitFor(() => expect(rows()).toBeGreaterThan(0));
    const tab = (name: string) => act(async () => fireEvent.click([...container.querySelectorAll('button')].find((b) => b.textContent?.startsWith(name))!));
    return { container, rows, tab };
  }

  it('the warning stands over every tab before anything is clicked', async () => {
    const { container, rows, tab } = await open();
    const said = () => container.querySelector('[data-rc="screener"]')?.textContent;
    await waitFor(() => expect(said()).toContain('A screen, not a tested buy signal. Not measured yet:'));
    expect(rows()).toBe(5);
    for (const [name, n] of [['Aligned', 2], ['Turning', 2], ['Desert', 1]] as const) {
      await tab(name);
      expect(rows()).toBe(n);
      expect(said()).toContain('A screen, not a tested buy signal.');
    }
  });

  it('the list never stands without its warning, also when the head part did not load', async () => {
    refuse = true;
    const { container, rows } = await open();
    await waitFor(() => expect(fetchFn.mock.calls.some(([url]) => String(url).endsWith('/part/lifecycle-head'))).toBe(true));
    expect(rows()).toBe(5);
    expect(container.querySelector('[data-rc="screener"]')?.textContent).toContain('A screen, not a tested buy signal.');
  });

  it('a filter holds on every tab', async () => {
    const { container, rows, tab } = await open();
    const chip = () => [...container.querySelectorAll('[role="group"][aria-label="Business"] button')].find((b) => b.textContent === 'Fewer shares');
    await act(async () => fireEvent.click(container.querySelector('[aria-label="Business: None"]')!));
    await act(async () => fireEvent.click(chip()!));
    expect(rows()).toBe(1);
    await tab('Aligned');
    expect(rows()).toBe(1);
    await tab('Desert');
    expect(rows()).toBe(0);
    expect(container.textContent).toContain('No company matches the current filters.');
  });

  it("REFRESH presses the board's own job", async () => {
    const { container } = await open();
    await act(async () => fireEvent.click([...container.querySelectorAll('[data-rc="screen-toolbar"] button')].find((b) => b.textContent === 'REFRESH')!));
    expect(fetchFn.mock.calls.map(([url]) => String(url))).toContain('/api/v1/proxy/run/module_lifecycle');
  });

  it('no run yet says so under the name of the board', async () => {
    const { container } = render(<ScreenerScreen />);
    await send({ kind: 'down', board: 'module_lifecycle', code: 404, detail: '', fetchMs: 1 });
    await waitFor(() => expect(container.textContent).toContain(NO_RUN_TEXT));
    expect(container.querySelector('[data-rc="screen-toolbar"]')?.textContent).toContain('Lifecycle');
  });
});
