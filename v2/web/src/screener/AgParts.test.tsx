/** @vitest-environment jsdom */
import { act, fireEvent, render, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ColumnSpec, Envelope, TableBody } from '../board/envelope';
import type { FromWorker } from '../hub/messages';
import { AG_DATA, cardsNotLoaded, NO_FILTER_MATCH_TEXT, NO_RUN_TEXT, thresholdsFrom } from './ag';
import sample from './ag.sample.json';
import { AG_SCREEN, AgAbout, agCell, AgRail } from './AgParts';
import type { Payload } from './kit';
import ScreenerScreen from './ScreenerScreen';
import { selectScreener } from './select';

/** Asymmetric Growth's parts (its plan, PR B): the table's own cells, the detail rail, the fold; then the whole screen
 * through its kit, over invented cards in the form the job writes. */
const HEAD = sample.head as unknown as Payload;
const START = thresholdsFrom(HEAD)!;
const view = () => selectScreener(sample.envelope as unknown as Envelope, 0, AG_DATA)!;
const RAILS = view().rails.cards;
const DETAILS = sample.parts['ag-detail-000'].tickers as unknown as Record<string, Payload>;

describe("the table's own cells", () => {
  const body = view().panels[0].body as TableBody;
  const cell = (ticker: string, key: string) => {
    const column = body.columns.find((c) => c.key === key) as ColumnSpec;
    return render(<>{agCell(column, body.rows.find((r) => r.id === ticker)!)}</>).container;
  };

  it('a signal is a chip, green with two passes, and the tier is one', () => {
    const chip = (ticker: string, key: string) => cell(ticker, key).querySelector<HTMLElement>('[data-rc="chip"]');
    expect([chip('CNTS', 'growth')!.textContent, chip('CNTS', 'growth')!.dataset.tone]).toEqual(['G 2/3', 'pos']);
    expect([chip('CNTS', 'momentum')!.textContent, chip('CNTS', 'momentum')!.dataset.tone]).toEqual(['M 1/3', 'neutral']);
    expect([chip('NWND', 'tier')!.textContent, chip('CNTS', 'tier')!.textContent, chip('PRSW', 'tier')]).toEqual(['Balanced', 'Strong', null]);
  });
});

describe('the detail rail', () => {
  const rail = (ticker: string, detail: Payload | null = DETAILS[ticker], at = START) => {
    const { container } = render(<AgRail row={RAILS[ticker]} detail={detail} head={HEAD} at={at} />);
    const section = (title: string) => container.querySelector(`[data-rc="rail-section"][aria-label="${title}"]`)!.textContent!;
    return { container, section };
  };

  it('has its six sections in one order for every card, an empty one kept', () => {
    const { container, section } = rail('GRPH');
    expect([...container.querySelectorAll('[data-rc="rail-section"]')].map((s) => s.getAttribute('aria-label'))).toEqual(['Identity', 'Metrics', 'Filings', 'Signals', 'Flags', 'Institutional']);
    expect([section('Identity'), section('Institutional')]).toEqual(['Identity—', 'Institutional—']);
  });

  it('names the company, its indexes, industry with its first theme, and the earnings day (AG11)', () => {
    const { section } = rail('NWND');
    for (const text of ['Technology', 'S&P 500', 'Nasdaq 100', 'Semiconductors/AI Infrastructure', 'Earnings Mar 3']) expect(section('Identity')).toContain(text);
  });

  it('keeps the titles while its part is not in, and shows no warning it cannot know', () => {
    const { section } = rail('PRSW', null);
    expect([section('Filings'), section('Institutional')]).toEqual(['Filings—', 'Institutional—']);
    expect(section('Flags')).not.toContain('dilution (');
  });

  it('carries every flag of the card (AG7, AG11)', () => {
    expect(rail('CNTS').section('Flags')).toBe('FlagsTechnological BreakthroughWARNING: High dilution (28.4% shares)Data checks: No debt line and no interest expense tagged: net debt read as zero debt (as on Fundamentals)');
    expect(rail('LTWR').section('Flags')).toBe('FlagsNot comparable');
  });

  it('follows the thresholds: the signals, the breakthrough and the dilution warning', () => {
    const { section } = rail('CNTS', DETAILS.CNTS, { ...START, gross_margin: 0.95, rd_intensity: 0.7, dilution: 0.5 });
    expect(section('Signals')).toContain('✗ Accelerated Growth · 1/3');
    expect(section('Flags')).toBe('FlagsData checks: No debt line and no interest expense tagged: net debt read as zero debt (as on Fundamentals)');
  });

  it('shows the Hiring line of a mega cap with its change and tooltip, "—" without an entry, none below (AG12)', () => {
    const line = (ticker: string) => rail(ticker).container.querySelector<HTMLElement>('[data-rc="hiring"]');
    expect(line('NWND')!.textContent).toBe('Hiring1,234 +23.4%');
    expect(line('NWND')!.title).toContain('Four quarters to 2026-09-30');
    expect(line('FBKM')!.textContent).toBe('Hiring—');
    expect(line('CNTS')).toBeNull();
  });

  it('has the 13F table with its verdict (AG8)', () => {
    const { section } = rail('WNGT');
    for (const text of ['13F 2026 Q3', 'Distributing', '41.0% of shares out', '+2 / -11', '110.0K / 840.0K', 'Shares QoQ (vs 2026 Q2)', '-31.0%']) expect(section('Institutional')).toContain(text);
  });
});

describe('the fold', () => {
  it("is closed and carries v1's title, dates, funnel, methodology with its note, and help (AG1, AG2, AG4)", () => {
    const { container } = render(<AgAbout head={HEAD} />);
    expect(container.querySelector('details')!.open).toBe(false);
    expect(container.querySelector('[data-rc="funnel"]')?.textContent).toContain('No annual report on file −11 · needs a look — AAAZ, BBBZ and 9 more');
    expect(container.querySelectorAll('[data-rc="methodology"] tbody tr')).toHaveLength(11);
    expect([...container.querySelectorAll<HTMLTableCellElement>('[data-rc="methodology"] td[rowspan]')].map((td) => td.rowSpan).filter((n) => n > 1)).toEqual([3]);
    for (const text of ['Asymmetric Growth Hunter', 'Universe: identity spine', 'Last sync: Wednesday, December 23, 2026 EOD', 'Prices: session 2026-12-22', String(HEAD.methodology_note), String(HEAD.help)])
      expect(container.textContent).toContain(text);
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

describe('the screen', () => {
  let head: Payload;
  let views: Record<string, unknown>;
  const fetchFn = vi.fn((url: string, init?: RequestInit) => {
    const ok = (body: unknown) => Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response);
    const part = /\/part\/(.+)$/.exec(url)?.[1];
    if (part === 'ag-head') return ok({ data: head });
    if (part !== undefined) return ok({ data: sample.parts[part as 'ag-detail-000'] });
    if (url.includes('/settings/views/')) {
      const body = init?.body ? (JSON.parse(String(init.body)) as { name: string; view: unknown }) : null;
      if (body !== null) views = { ...views, [body.name]: body.view };
      return ok({ ok: true, views });
    }
    if (url.includes('/run/')) return ok({ ok: true, job_id: 'j1' });
    if (url.includes('/api/job/')) return ok({ ok: true, job: { status: 'running' } });
    return ok(url.includes('watchlists') ? { lists: [] } : {});
  });

  beforeEach(() => {
    head = HEAD;
    views = {};
    fetchFn.mockClear();
    window.localStorage.clear();
    vi.stubGlobal('Worker', FakeWorker);
    vi.stubGlobal('fetch', fetchFn);
    window.history.replaceState(null, '', '/?view=board&board=module_asymmetric_growth');
  });
  afterEach(() => vi.unstubAllGlobals());

  const send = (data: unknown) => act(async () => FakeWorker.last?.onmessage?.({ data } as MessageEvent<FromWorker>));
  async function open() {
    const { container } = render(<ScreenerScreen />);
    await send({
      kind: 'ready', board: 'module_asymmetric_growth', runId: 'run1', asof: '2026-12-22', views: { screener: view() },
      fetchMs: 1, parseMs: 1, selectMs: 1, doorMs: 1, wireBytes: 1, jsonBytes: 1,
    });
    await waitFor(() => expect(container.querySelector('[data-rc="thresholds"]')).not.toBeNull());
    const names = () => [...container.querySelectorAll<HTMLElement>('.rc-tr[data-clickable="true"]')].map((r) => /[A-Z]{4}/.exec(r.querySelectorAll('.rc-td')[1].textContent!)![0]);
    const pick = (group: string, name: string) =>
      act(async () => fireEvent.click([...container.querySelectorAll(`[role="group"][aria-label="${group}"] button`)].find((b) => b.textContent === name)!));
    const range = (label: string, value: number) =>
      act(async () => fireEvent.change(container.querySelector(`input[type="range"][aria-label="${label}"]`)!, { target: { value: String(value) } }));
    const tiles = () => Object.fromEntries([...container.querySelectorAll('[data-rc="scan-item"]')].map((t) => [t.querySelector('.rc-scan-label')!.textContent, t.querySelector('.rc-scan-value')!.textContent]));
    return { container, names, pick, range, tiles };
  }

  it('opens on the two tiers; each tier tab and points tab shows its own cards (AG5)', async () => {
    const { container, names, pick } = await open();
    expect(names()).toEqual(['NWND', 'FBKM', 'ADVW', 'TLSP', 'CNTS']);
    expect(container.querySelector('[data-rc="panel-footer"]')?.textContent).toMatch(/^5 of 9 candidates/);
    await pick('Tier', 'Strong');
    expect(names()).toEqual(['CNTS']);
    await pick('Tier', 'ALL');
    expect(names()).toHaveLength(9);
    await pick('Points', '<5');
    expect(names()).toEqual(['WNGT', 'PRSW', 'GRPH']);
  });

  it('opens on every card, and says why, while a card is from before the tiers (AG1)', async () => {
    head = { ...HEAD, old_rows: true, old_rows_text: 'These cards were scored before v14.' };
    const { container, names } = await open();
    await waitFor(() => expect(names()).toHaveLength(9));
    expect(container.textContent).toContain('These cards were scored before v14.');
  });

  it('a slider counts the points and the tiles again, and moves no card and no tier; Reset defaults puts it back (AG3)', async () => {
    const { container, names, range, tiles } = await open();
    const points = () => [...container.querySelectorAll('.rc-tr[data-clickable="true"]')].map((r) => /\d\/\d/.exec(r.textContent!)![0]);
    const [before, order, counts] = [points(), names(), tiles()];
    expect(before).toEqual(['8/8', '7/8', '7/8', '7/9', '5/9']);
    await range('Gross margin ≥', 75);
    expect(points()).toEqual(['7/8', '7/8', '6/8', '6/9', '5/9']);
    expect(names()).toEqual(order);
    expect(tiles()).toMatchObject({ Balanced: counts.Balanced, Strong: counts.Strong });
    expect(tiles()['8-7 pts']).not.toBe(counts['8-7 pts']);
    await act(async () => fireEvent.click(container.querySelector('[data-rc="thresholds-reset"]')!));
    expect([points(), tiles()]).toEqual([before, counts]);
  });

  it('the number box sets the slider, also between its steps, and an empty box changes nothing (AG3)', async () => {
    const { container } = await open();
    const box = container.querySelector('input[aria-label="Revenue growth ≥ (number)"]')!;
    const value = () => box.closest('[data-rc="slider"]')!.querySelector('[data-rc="slider-value"]')!.textContent;
    await act(async () => fireEvent.change(box, { target: { value: '33' } }));
    expect(value()).toBe('33%');
    await act(async () => fireEvent.change(box, { target: { value: '' } }));
    expect(value()).toBe('33%');
  });

  it('a tick box taken off passes its rule on every card, also without a figure (AG3)', async () => {
    const { container, pick } = await open();
    await pick('Tier', 'ALL');
    const last = () => [...container.querySelectorAll('.rc-tr[data-clickable="true"]')].at(-1)!.textContent!;
    expect(last()).toContain('0/');
    const box = [...container.querySelectorAll('[data-rc="thresholds"] label')].find((l) => l.textContent!.startsWith(' FCF > 0 required'))!.querySelector('input')!;
    await act(async () => fireEvent.click(box));
    expect(last()).toContain('1/');
  });

  it('a saved view keeps the thresholds and both tabs, and brings all three back', async () => {
    const { container, names, pick, range } = await open();
    const press = (text: string) => act(async () => fireEvent.click([...container.querySelectorAll('button')].find((b) => b.textContent === text)!));
    const shown = () => ({
      names: names(),
      pressed: [...container.querySelectorAll('[data-rc="tab-rows"] button[aria-pressed="true"]')].map((b) => b.textContent),
      margin: container.querySelector<HTMLInputElement>('input[type="range"][aria-label="Gross margin ≥"]')!.value,
    });
    const start = shown();
    await range('Gross margin ≥', 75);
    await pick('Tier', 'ALL');
    await pick('Points', '6-5');
    const mine = shown();
    expect(mine).not.toEqual(start);
    await press('SAVE');
    await act(async () => fireEvent.change(container.ownerDocument.querySelector('.rc-views-name input')!, { target: { value: 'Mine' } }));
    await act(async () => fireEvent.click([...container.ownerDocument.querySelectorAll('button')].find((b) => b.textContent === 'Save')!));
    expect(views).toMatchObject({ Mine: { screen: { thresholds: { gross_margin: 0.75, tier: 4, points: 2 } } } });
    await press('RESET');
    expect(shown()).toEqual(start);
    await act(async () => fireEvent.click([...container.querySelectorAll('.rc-views-pick')].find((b) => b.textContent!.endsWith('Mine'))!));
    expect(shown()).toEqual(mine);
    expect(container.textContent).not.toContain('Changed, not saved');
  });

  it("no card left says so in v1's words (AG9)", async () => {
    const { container, pick } = await open();
    await pick('Tier', 'Strong');
    await pick('Points', '8-7');
    expect(container.textContent).toContain(NO_FILTER_MATCH_TEXT);
  });

  it("reads a card's filings from the part it names", async () => {
    const { container } = await open();
    await act(async () => fireEvent.click(container.querySelector('.rc-tr[data-clickable="true"]')!));
    await waitFor(() => expect(container.querySelector('[data-rc="detail-rail"]')?.textContent).toContain('FY2026 vs FY2025 · revenue 2026-06-30'));
  });

  it("REFRESH presses v1's own job as a redraw, never a Fetch (AG10)", async () => {
    const { container } = await open();
    await act(async () => fireEvent.click([...container.querySelectorAll('[data-rc="screen-toolbar"] button')].find((b) => b.textContent === 'REFRESH')!));
    const run = fetchFn.mock.calls.find(([url]) => String(url).includes('/run/'))!;
    expect([run[0], run[1]?.body]).toEqual(['/api/v1/proxy/run/module_asymmetric_growth', 'no_fetch=1']);
  });

  it('no run yet, no stored scan, and a door that is down, each in its own words (AG9, SH9b)', async () => {
    const { container } = render(<ScreenerScreen />);
    await send({ kind: 'down', board: 'module_asymmetric_growth', code: 502, detail: 'HTTP 502', fetchMs: 1 });
    expect(container.textContent).toContain(cardsNotLoaded('HTTP 502'));
    await send({ kind: 'down', board: 'module_asymmetric_growth', code: 404, detail: '', fetchMs: 1 });
    await waitFor(() => expect(container.textContent).toContain(NO_RUN_TEXT));
    expect(AG_SCREEN.noData({ ...HEAD, no_data_message: 'No scan stored yet.' })).toBe('No scan stored yet.');
    expect(AG_SCREEN.noData(HEAD)).toBeNull();
  });
});
