/** @vitest-environment jsdom */
import { act, fireEvent, render, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ColumnSpec, Envelope, Row, TableBody } from '../board/envelope';
import type { FromWorker } from '../hub/messages';
import type { Payload } from './kit';
import ScreenerScreen from './ScreenerScreen';
import { selectScreener } from './select';
import { HELP_TEXT, NO_RECLAIM_TEXT, NO_RUN_TEXT, RECLAIM_NOTE, SWING_DATA } from './swing';
import sample from './swing.sample.json';
import { SwingAbout, swingCell, SwingRail } from './SwingParts';

/** Swing Potential's parts (Swing plan steps 4 and 5): the table's own cells, the detail rail, the fold; then the whole
 * screen through its kit, over invented rows in the shape the job writes. */
const NOW = Date.parse('2026-12-10T00:00:00Z');
const HEAD = sample.head as unknown as Payload;
const ROWS = sample.envelope.data.rows as unknown as Payload[];
const RULES = sample.parts['swing-gates-000'].tickers.NWND as unknown as Payload;
const view = () => selectScreener(sample.envelope as unknown as Envelope, NOW, SWING_DATA)!;

describe("the table's own cells", () => {
  const body = view().panels[0].body as TableBody;
  const cell = (key: string, row: Row) => {
    const column = body.columns.find((c) => c.key === key) as ColumnSpec;
    return render(<>{swingCell(column, row, 'text')}</>).container;
  };

  it('the bar runs from the stop to the target with a mark at the entry; no bar without a target', () => {
    const bar = cell('levels', body.rows[0]);
    expect(bar.querySelector('.rc-range-low')?.textContent).toBe('$37.16');
    expect(bar.querySelector('.rc-range-high')?.textContent).toBe('$46.94');
    expect(parseFloat(bar.querySelector<HTMLElement>('.rc-range-dot')!.style.left)).toBeCloseTo(33.33, 1);
    expect(cell('levels', body.rows[3]).querySelector('[data-rc="range-bar"]')).toBeNull();
  });

  it('a gate chip carries its letter and score, green when it passed and red when not', () => {
    const chip = (key: string, i: number) => cell(key, body.rows[i]).querySelector<HTMLElement>('[data-rc="chip"]')!;
    expect([chip('minervini', 0).textContent, chip('minervini', 0).dataset.tone]).toEqual(['M 8/8', 'pos']);
    expect([chip('weinstein', 1).textContent, chip('weinstein', 1).dataset.tone]).toEqual(['W 2/5', 'neg']);
  });

  it('the 1M change takes the colour of its sign', () => {
    const tone = (i: number) => cell('change_1m', body.rows[i]).querySelector<HTMLElement>('.rc-td-tone')?.dataset.tone;
    expect([tone(0), tone(1)]).toEqual(['pos', 'neg']);
  });
});

describe('the detail rail', () => {
  it('has its six sections in one order for every row, an empty one kept', () => {
    const { container } = render(<SwingRail row={ROWS[2]} rules={null} head={HEAD} />);
    const sections = [...container.querySelectorAll('[data-rc="rail-section"]')];
    expect(sections.map((s) => s.getAttribute('aria-label'))).toEqual(['Sector', 'Levels', 'Methods', 'Direction', 'Themes and indexes', 'Flags']);
    expect(sections[0].textContent).toContain('Technology · Software');
    expect(sections[4].textContent).toContain('—');
    expect(sections[5].textContent).toContain('Old price');
  });

  it('shows at most three themes, then the indexes (SW5)', () => {
    const { container } = render(<SwingRail row={ROWS[0]} rules={null} head={HEAD} />);
    const section = container.querySelector('[data-rc="rail-section"][aria-label="Themes and indexes"]')!;
    expect([...section.querySelectorAll('[data-rc="chip"]')].map((c) => c.textContent)).toEqual(['Robotics', 'Defence', 'Space', 'S&P 500']);
  });

  it('the slider moves the target, the bar and the line under it, and another row starts at its own (SW6, SW12)', () => {
    const { container, rerender } = render(<SwingRail row={ROWS[0]} rules={RULES} head={HEAD} />);
    const said = (rc: string) => container.querySelector(`[data-rc="${rc}"]`)?.textContent;
    const slider = () => container.querySelector<HTMLInputElement>('input[type="range"]');
    expect([slider()!.min, slider()!.max, slider()!.step, slider()!.value]).toEqual(['1', '5', '0.1', '2']);
    fireEvent.change(slider()!, { target: { value: '3' } });
    expect(said('levels')).toBe('Stop $37.16 · Entry $40.42 · Target $50.20');
    expect(said('levels-caption')).toBe('(R:R 3.0 · RS +99 · ATR 4.0% · Stop 8.1%)');
    expect(parseFloat(container.querySelector<HTMLElement>('.rc-range-dot')!.style.left)).toBeCloseTo(25, 1);
    rerender(<SwingRail row={ROWS[1]} rules={RULES} head={HEAD} />);
    expect(said('levels')).toBe('Stop $11.00 · Entry $12.50 · Target $15.50');
    rerender(<SwingRail row={ROWS[3]} rules={RULES} head={HEAD} />);
    expect(slider()).toBeNull();
  });

  it('a gate shows its verdict and score, three rules, then all of them (SW7)', () => {
    const { container } = render(<SwingRail row={ROWS[0]} rules={RULES} head={HEAD} />);
    const first = () => container.querySelectorAll('[data-rc="gate"]')[0];
    expect(first().textContent).toContain('Minervini TrendPASS 8/8');
    expect(first().querySelectorAll('[data-rc="rule"]')).toHaveLength(3);
    fireEvent.click(first().querySelector('button')!);
    expect(first().querySelectorAll('[data-rc="rule"]')).toHaveLength(8);
  });
});

describe('the fold', () => {
  it("is closed and carries v1's scan line, funnel, methodology and help (SW2, SH11)", () => {
    const { container } = render(<SwingAbout head={HEAD} />);
    expect(container.querySelector('details')!.open).toBe(false);
    expect(container.querySelector('[data-rc="scan-line"]')?.textContent).toBe('Data: close of 8 Dec · 4 shown of 3,520 scanned · 12 left out for a data gap');
    expect(container.querySelector('[data-rc="funnel"]')?.textContent).toContain('No bars −12 · needs a look — AAAA, BBBB and 10 more');
    expect(container.querySelectorAll('[data-rc="methodology"] tbody tr')).toHaveLength(2);
    for (const text of [HELP_TEXT, 'Universe: identity spine', 'Regime RISK-OFF']) expect(container.textContent).toContain(text);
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
const withReclaim = (rows: unknown[]) => {
  const e = structuredClone(sample.envelope) as unknown as { layout: { panels: unknown[] }; data: Record<string, unknown> };
  e.layout.panels.push(sample.reclaim.panel);
  e.data.reclaims = rows;
  return selectScreener(e as unknown as Envelope, NOW, SWING_DATA)!;
};
const answer = (runId: string, screener = view()): FromWorker => ({
  kind: 'ready', board: 'module_swing_potential', runId, asof: '2026-12-08', views: { screener },
  fetchMs: 1, parseMs: 1, selectMs: 1, doorMs: 1, wireBytes: 1, jsonBytes: 1,
});

describe('the screen', () => {
  let refuse = false;
  let partRun: string | undefined;
  const fetchFn = vi.fn((url: string, _init?: RequestInit) => {
    const ok = (body: unknown) => Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response);
    const part = /\/part\/(.+)$/.exec(url)?.[1];
    if (part === 'swing-head') return ok({ data: HEAD });
    if (part !== undefined) return refuse ? Promise.resolve({ ok: false, status: 502 } as Response) : ok({ run_id: partRun, data: sample.parts[part as 'swing-gates-000'] });
    if (url.includes('/run/')) return ok({ ok: true, job_id: 'j1' });
    if (url.includes('/api/job/')) return ok({ ok: true, job: { status: 'running' } });
    return ok(url.includes('watchlists') ? { lists: [] } : {});
  });
  const asked = (part: string) => fetchFn.mock.calls.filter(([url]) => String(url).endsWith(`/part/${part}`)).length;

  beforeEach(() => {
    refuse = false;
    partRun = undefined;
    fetchFn.mockClear();
    window.localStorage.clear();
    vi.stubGlobal('Worker', FakeWorker);
    vi.stubGlobal('fetch', fetchFn);
    window.history.replaceState(null, '', '/?view=board&board=module_swing_potential');
  });
  afterEach(() => vi.unstubAllGlobals());

  const reclaimTab = (container: HTMLElement) => [...container.querySelectorAll('button')].find((b) => b.textContent?.startsWith('Reclaim'));

  async function open(screener = view()) {
    const { container } = render(<ScreenerScreen />);
    await act(async () => FakeWorker.last?.onmessage?.({ data: answer('run1', screener) } as MessageEvent<FromWorker>));
    const rows = () => [...container.querySelectorAll<HTMLElement>('.rc-tr[data-clickable="true"]')];
    await waitFor(() => expect(rows().length).toBeGreaterThan(0));
    const press = async (ticker: string) => {
      await act(async () => fireEvent.click(rows().find((r) => r.textContent?.includes(ticker))!));
    };
    const rules = () => container.querySelectorAll('[data-rc="detail-rail"] [data-rc="rule"]').length;
    return { container, rows, press, rules };
  }

  it('opens on the names that pass Minervini; its chip taken off shows every one (SW3, SW4)', async () => {
    const { container, rows } = await open();
    expect(rows()).toHaveLength(2);
    expect(container.querySelector('[data-rc="panel-footer"]')?.textContent).toMatch(/^2 of 4 setups/);
    await act(async () => fireEvent.click(container.querySelector('[aria-label="Methods: Minervini"]')!));
    await act(async () => fireEvent.click(container.querySelector('[role="group"][aria-label="Methods"] button')!));
    expect(rows()).toHaveLength(4);
  });

  it('has no Reclaim tab until the job writes the list', async () => {
    const { container } = await open();
    expect(reclaimTab(container)).toBeUndefined();
  });

  it('the Reclaim tab shows every name of its list and says the rule', async () => {
    const { container, rows, press } = await open(withReclaim(sample.reclaim.rows));
    await act(async () => fireEvent.click(reclaimTab(container)!));
    expect(rows()).toHaveLength(2); // the ticked Minervini hides none of them
    expect(container.querySelector('[data-rc="turn-note"]')?.textContent).toBe(RECLAIM_NOTE);
    expect(container.querySelector('[data-rc="panel-footer"]')?.textContent).toMatch(/^2 of 2 names/);
    await press('TRCK');
    expect(asked('swing-gates-001')).toBe(1);
  });

  it('a session without a Reclaim says so', async () => {
    const { container } = await open(withReclaim([]));
    await act(async () => fireEvent.click(reclaimTab(container)!));
    expect(container.textContent).toContain(NO_RECLAIM_TEXT);
  });

  it("reads a row's rules from the part it names, once a run, and again after a Refresh", async () => {
    const { container, press, rules } = await open();
    await press('NWND');
    await waitFor(() => expect(rules()).toBeGreaterThan(0));
    await press('ADVT');
    expect([asked('swing-gates-000'), asked('swing-gates-001'), asked('swing-gates')]).toEqual([1, 0, 0]);
    await act(async () => FakeWorker.last?.onmessage?.({ data: answer('run2') } as MessageEvent<FromWorker>));
    await waitFor(() => expect(container.querySelector('[data-rc="detail-rail"]')?.textContent).toContain('Price above 150 & 200-day MA'));
    expect(asked('swing-gates-000')).toBe(2);
  });

  it("a part of another run is never shown under this run's scores, and is asked again with the table", async () => {
    partRun = 'run2';
    const { press, rules } = await open();
    const first = FakeWorker.last;
    await press('NWND');
    await waitFor(() => expect(asked('swing-gates-000')).toBe(1));
    expect(rules()).toBe(0);
    await waitFor(() => expect(FakeWorker.last).not.toBe(first)); // the board is read again: its run is the older one
    partRun = 'run1';
    await press('ADVT');
    await waitFor(() => expect(rules()).toBeGreaterThan(0));
  });

  it('a part that did not load leaves titles and scores, and the next click asks again (W15)', async () => {
    refuse = true;
    const { container, press, rules } = await open();
    await press('NWND');
    await waitFor(() => expect(asked('swing-gates-000')).toBe(1));
    expect(rules()).toBe(0);
    expect(container.querySelector('[data-rc="detail-rail"]')?.textContent).toContain('Minervini Trend');
    refuse = false;
    await press('ADVT');
    await waitFor(() => expect(rules()).toBeGreaterThan(0));
    expect(asked('swing-gates-000')).toBe(2);
  });

  it("REFRESH presses v1's own job as a redraw, never a Fetch (SW10)", async () => {
    const { container } = await open();
    await act(async () => fireEvent.click([...container.querySelectorAll('[data-rc="screen-toolbar"] button')].find((b) => b.textContent === 'REFRESH')!));
    const run = fetchFn.mock.calls.find(([url]) => String(url).includes('/run/'))!;
    expect([run[0], run[1]?.body]).toEqual(['/api/v1/proxy/run/swing', 'no_fetch=1']);
  });

  it('no run yet says so under the name of the board (SH9b)', async () => {
    const { container } = render(<ScreenerScreen />);
    await act(async () => FakeWorker.last?.onmessage?.({ data: { kind: 'down', board: 'module_swing_potential', code: 404, detail: '', fetchMs: 1 } } as MessageEvent<FromWorker>));
    await waitFor(() => expect(container.textContent).toContain(NO_RUN_TEXT));
    expect(container.querySelector('[data-rc="screen-toolbar"]')?.textContent).toContain('Swing Potential');
  });
});
