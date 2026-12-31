/** @vitest-environment jsdom */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { forgetTickerNames } from '../components/tickers';
import { defaults } from '../screener/filters';
import { SHARED_KEY } from '../screener/filterState';
import type { BoardData, Pack } from './data';
import { ExtraSections, type ExtrasData } from './Extras';
import { DRAWING_MS } from './load';
import Sec13fScreen from './Sec13fScreen';
import sample from './sec13f.sample.json';

/** The SEC 13F board against a door that answers from here, with the invented run of `sec13f.sample.json`: 14 names, the
 * first 6 in the envelope and the rest in two parts. */
const LISTS = {
  ok: true,
  lists: [
    { id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['CASK'] },
    { id: 'jobs', name: 'Job list', group: 'Read by the jobs', count: 0, tickers: [] },
  ],
};
const RUN = 'testrun00000';
const data = sample.data as unknown as BoardData;
const envelope = (body: unknown = data, run = RUN) => ({ run_id: run, data_asof: '2026-12-23T08:20:05Z', data: body });
const withHead = (head: object) => envelope({ ...data, head: { ...data.head, ...head } });
/** A new object on each read, as a door's answer is. */
const answer = (body: unknown, status = 200) => () =>
  Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
const partRoutes = Object.fromEntries(Object.entries(sample.parts).map(([key, d]) => [`/part/${key}`, answer({ run_id: RUN, data: d })]));
const BOARD = '/boards/module_sec_13f';
const STATE = '/api/sec_13f/v2/state';
const EXTRAS = '/api/sec_13f/CASK/extras';

function open(more: Record<string, () => Promise<Response>> = {}) {
  const routes: Record<string, () => Promise<Response>> = {
    [BOARD]: answer(envelope()),
    ...partRoutes,
    [STATE]: answer({ ok: true, stamp: data.head.stamp, drawing: false }),
    [EXTRAS]: answer(sample.extras),
    '/api/settings/tickers': answer({ tickers: [{ ticker: 'ETFX', name: 'A fund' }] }),
    '/api/watchlists': answer(LISTS),
    ...more,
  };
  const calls: string[] = [];
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    calls.push(url);
    const path = Object.keys(routes).find((end) => url.endsWith(end));
    if (path !== undefined) return routes[path]();
    return /\/part\/|extras$/.test(url) ? answer({}, 404)() : answer({ ok: true, views: {} })();
  }));
  return { ...render(<Sec13fScreen />), calls, parts: () => calls.filter((u) => u.includes('/part/')).map((u) => u.split('/part/')[1]) };
}

const FULL = ['ALDR', 'BRIO', 'CASK', 'DUNE', 'ECHO', 'FERN', 'GALE', 'HALO.B', 'IRIS', 'JUNO', 'KELP', 'LARK'];
const notices = (c: HTMLElement) => [...c.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent).join(' | ');
const tickers = (c: HTMLElement) => [...c.querySelectorAll('.rc-13f-open')].map((b) => b.textContent);
const drawn = (c: HTMLElement, n = FULL.length) => waitFor(() => expect(tickers(c)).toHaveLength(n));
const rowOf = (c: HTMLElement, ticker: string) => [...c.querySelectorAll('.rc-tr')].filter((r) => r.querySelector('.rc-13f-open')?.textContent === ticker)[0];
const names = (c: HTMLElement) => c.querySelector('[data-rc="filter-context"]')?.textContent;
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const search = (value: string) => fireEvent.change(screen.getByRole('searchbox', { name: 'Search ticker or name' }), { target: { value } });
const keep = (state: object) => window.localStorage.setItem(SHARED_KEY, JSON.stringify({ ...defaults(), ...state }));
const rail = async (c: HTMLElement) => {
  await waitFor(() => expect(c.querySelector('[data-rc="13f-detail"]')).toBeTruthy());
  return c.querySelector('[data-rc="13f-detail"]') as HTMLElement;
};

beforeEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, '', `/?view=board&board=module_sec_13f&now=${sample.now}`);
  forgetTickerNames();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('the board', () => {
  it('says what it holds, the state of its quarters, that insiders are off, and v1 help and legend in a closed fold (OF1, OF13, SH11)', async () => {
    const { container } = open();
    await drawn(container);
    expect(container.querySelector('[data-rc="13f-sub"]')?.textContent).toBe(
      '14 tickers · all 13F filers (incl. BlackRock/Vanguard/State Street) · quarterly · 2026 Q3 settled, waits for the SEC data set · 2026 Q4 still arriving');
    expect(notices(container)).toBe(data.head.notices[0]);
    const help = container.querySelector('[data-rc="13f-help"]') as HTMLDetailsElement;
    expect(help.open).toBe(false);
    expect(help.textContent).toBe(`What am I looking at?${data.head.help}${data.head.legend.join('')}`);
    expect(container.querySelector('[data-rc="panel-footer"]')?.textContent).toContain('SEC EDGAR bulk data');
  });

  it("draws v1's cells: a quarter with its change under it, the marks of % Out, an ETF's own figures (OF2)", async () => {
    const { container } = open();
    await drawn(container);
    const cells = (ticker: string) => [...rowOf(container, ticker).querySelectorAll('.rc-td')].slice(1).map((c) => c.textContent);
    expect(cells('ALDR')).toEqual([
      'ALDRAlder Instruments', 'Technology', '900.00M', '930.00M+3.3%', '960.00M+3.2%', '990.00M+3.1%', '1.01B+2.0%', '1.05B+4.0%', '700.00M—', '$220.50B', '75.0%', '+2.86%', '5']);
    expect(cells('BRIO').slice(9)).toEqual(['$14.86B', '≈102.9%†', '-1.58%', '0']);
    expect(cells('DUNE').slice(9)).toEqual(['$58.0B(+3.1%)', '1,204(+31)', '10.00M', '5']);
    expect(rowOf(container, 'BRIO').querySelector('[data-tone="neg"]')?.textContent).toBe('-2.4%');
  });

  it('a total that stands on corrected lines wears a dotted line, and the opened row lists them (#3167)', async () => {
    const { container } = open();
    await drawn(container);
    const marked = (ticker: string) => [...rowOf(container, ticker).querySelectorAll('[data-fixed]')].map((c) => c.textContent);
    expect([marked('BRIO'), marked('DUNE'), marked('ALDR')]).toEqual([['391.00M', '$14.86B'], ['180.00M'], []]);
    press('BRIO');
    const list = within(await rail(container)).getByRole('region', { name: 'Corrected lines, 2026 Q3' });
    expect([...list.querySelectorAll('[role="row"]')].map((r) => r.textContent)).toEqual([
      'FilerAs filedUsed', 'Example Capital$48.00Bvalue$780.00M', 'Sample Partners142.00Mshares14.20M', 'Invented Advisors61.00Mshares6.10M',
    ]);
    expect(list.textContent).toContain('5% of the shares and 5% of the value rest on lines of 3 filers');
  });

  it('a snapshot of an older quarter names it, and is not drawn as one of the newest (OF2)', async () => {
    const { container } = open();
    await drawn(container);
    const old = [...rowOf(container, 'KELP').querySelectorAll('[data-old]')];
    expect(old.map((c) => c.textContent)).toEqual(['$21.00M2026 Q1', '26.2%2026 Q1', '-5.00%2026 Q1', '02026 Q1']);
    expect(old[2].querySelector('[data-tone="neg"]')).toBeNull();
    expect(rowOf(container, 'ALDR').querySelector('[data-old]')).toBeNull();
  });
});

describe('the list (OF3)', () => {
  it('sorts by the shares and by the change of a quarter, and the address keeps it', async () => {
    const { container } = open();
    await drawn(container);
    press('Sort by 2026 Q3 Δ%');
    await waitFor(() => expect(tickers(container).slice(0, 3)).toEqual(['CASK', 'FERN', 'DUNE']));
    expect(window.location.search).toContain('sort=ch_2026-09-30&dir=desc');
    press('Sort by 2026 Q3');
    await waitFor(() => expect(tickers(container)).toEqual(FULL));
    expect(new URLSearchParams(window.location.search).get('sort')).toBeNull();
  });

  it('never shows a ranking over a part of the rows: it says how far it is until all are in', async () => {
    let give: () => void = () => undefined;
    const late = new Promise<Response>((ok) => { give = () => void partRoutes['/part/ix-001']().then(ok); });
    const { container } = open({ '/part/ix-001': () => late });
    await drawn(container, 11); // the board's own order needs no ranking: the rows that are in stand
    press('Sort by % Out');
    await waitFor(() => expect(container.querySelector('.rc-skeleton-running')?.textContent).toBe('Loading all rows (1 of 2)…'));
    expect(tickers(container)).toEqual([]);
    await act(async () => give());
    await drawn(container);
    expect(tickers(container).slice(0, 4)).toEqual(['BRIO', 'ALDR', 'HALO.B', 'CASK']);
  });

  it('a part that did not load is said, and Try again reads it', async () => {
    let bad = true;
    const { container } = open({ '/part/ix-001': () => (bad ? answer({}, 502)() : partRoutes['/part/ix-001']()) });
    await waitFor(() => expect(notices(container)).toContain('The rows could not be loaded (HTTP 502). Press REFRESH to rebuild the board.'));
    expect(tickers(container)).toHaveLength(11); // those that are in stay
    bad = false;
    press('Try again');
    await drawn(container);
  });

  it('one part of several that did not load is said too, while the others come in after it', async () => {
    let bad = true;
    const other = (): Promise<Response> => new Promise((ok) => setTimeout(() => void partRoutes['/part/ix-001']().then(ok), 50));
    window.history.replaceState(null, '', `${window.location.search}&sort=pct_out&dir=desc`); // asks for both at once
    const { container } = open({ '/part/ix-000': () => (bad ? answer({}, 502)() : partRoutes['/part/ix-000']()), '/part/ix-001': other });
    await waitFor(() => expect(notices(container)).toContain('The rows could not be loaded (HTTP 502).'));
    await act(() => new Promise((done) => setTimeout(done, 100)));
    expect(notices(container)).toContain('The rows could not be loaded (HTTP 502).');
    bad = false;
    press('Try again');
    await drawn(container);
  });

  it('shows and hides the rows with no 13F shares, and the address keeps it', async () => {
    const { container } = open();
    await drawn(container);
    press('Show 2 rows with no 13F shares');
    await drawn(container, 14);
    expect(window.location.search).toContain('empty=1');
    press('Hide rows with no 13F shares');
    await drawn(container);
    expect(window.location.search).not.toContain('empty=1');
  });

  it('opens what the address says, and a column that has left the board is not ranked by', async () => {
    window.history.replaceState(null, '', `${window.location.search}&sort=value&dir=asc&empty=1`);
    const one = open();
    await drawn(one.container, 14);
    expect(tickers(one.container)[0]).toBe('JUNO');
    one.unmount();
    window.history.replaceState(null, '', `/?view=board&board=module_sec_13f&now=${sample.now}&sort=sh_2019-03-31&dir=asc`);
    const { container } = open();
    await drawn(container);
    expect(tickers(container)).toEqual(FULL);
  });

  it('draws a hundred at a time, and reads a part only when a page needs it', async () => {
    const N = 350;
    const pack = (start: number, n: number): Pack => {
      const all = Array.from({ length: n }, (_, i) => start + i);
      const cells = Object.fromEntries(Object.keys(data.first.cells).map((key) => [key, [all.map((i) => (i < 340 ? `${N - i}` : '—')), all.map((i) => (i < 340 ? N - i : null))]]));
      return {
        ...data.first, start, ticker: all.map((i) => `T${i}`), name: all.map((i) => `Name ${i}`), sector: all.map(() => 0), last: all.map((i) => (i < 340 ? 5 : null)), mark: [],
        cells: cells as unknown as Pack['cells'], index: all.map(() => []), market_cap: all.map(() => 1e9), gics: all.map(() => 0), theme_ids: all.map(() => []), filter_name: {},
      };
    };
    const { container, parts } = open({
      [BOARD]: answer(envelope({ ...data, row_count: N, empty_count: 10, first: pack(0, 150) })),
      '/part/ix-000': answer({ run_id: RUN, data: pack(150, 100) }),
      '/part/ix-001': answer({ run_id: RUN, data: pack(250, 100) }),
    });
    const more = (name: string) => screen.findByRole('button', { name });
    await drawn(container, 100);
    expect(parts()).toEqual([]);
    fireEvent.click(await more('Show 100 more (240 left)'));
    await more('Show 100 more (140 left)');
    await drawn(container, 200);
    expect(parts()).toEqual(['ix-000']);
    fireEvent.click(await more('Show 100 more (140 left)')); // above 200 rows the table mounts those on screen alone
    fireEvent.click(await more('Show 40 more (40 left)'));
    await waitFor(() => expect(screen.queryByRole('button', { name: /left\)$/ })).toBeNull());
    expect(parts()).toEqual(['ix-000', 'ix-001']);
    press('Sort by Value ($)');
    await more('Show 100 more (240 left)'); // a new list starts at its first page
  }, 30_000);
});

describe('an opened row', () => {
  it('has its snapshot, its charts, its quarters and what the store knows beside them; the table gives it room (OF5, OF6, OF7)', async () => {
    const { container } = open();
    await drawn(container);
    press('CASK');
    const side = await rail(container);
    expect(screen.getByRole('button', { name: 'CASK' }).getAttribute('aria-expanded')).toBe('true');
    expect(container.querySelector('.rc-13f-sector')).toBeNull();
    const says = (label: string) => side.querySelector(`section[aria-label="${label}"]`)?.textContent;
    expect(says('Snapshot as of 2026 Q3')).toContain('Insider buys 90d$1.25M · 3 ✱4 open-market buy(s) by 3 insider(s)');
    expect(says('Shares per quarter')).toContain("40,000,000 shares on today's basis; 80,000,000 as filed, split factor 2.0");
    expect(says('⚠ Where the filer flow breaks')).toContain('Harbor Lane Capital (31.00M)');
    await waitFor(() => expect(says('5% owners (13D / 13G)')).toContain('Harbor Lane Capital13G → 13D2026-11-2013D: may seek influence9.4%47,000,000 shares'));
    expect(says('5% owners (13D / 13G)')).toContain('2 holders of 5% or more by their newest filing in three years.');
    expect(says('Short pressure (Reg SHO, fails to deliver)')).toContain('On the Reg SHO threshold list, 2 list days in a row up to 2026-12-21.');
    expect(says('Fund swaps (N-PORT)')).toContain('Levered funds, swap at 50% of net assets or more: $88M long (1 fund). Other funds: $3M short (1 fund).');
    expect(says('Convertible notes held')).toContain('$52M principal across 1 note, 1 filer, 2026 Q3.');
    const options = side.querySelector('section[aria-label="Options held (put and call exposure)"]') as HTMLElement;
    expect(options.textContent).toContain('82% of these dollars are market makers and banks (grey), 18% funds (blue).');
    expect(options.textContent).toContain('Quill Advisorsread in contracts$14M1.2M sh—');
    fireEvent.click(within(options).getByText('Market makers and banks'));
    expect(options.textContent).toContain('Big Market Maker$36M3.0M sh$30M2.5M sh');
    press('Expand the charts');
    expect([...container.querySelectorAll('[data-rc="13f-charts"] h3')].map((h) => h.textContent)).toEqual([
      "CASK — 13F shares (today's share basis)", 'Close (same basis)', 'Market value held ($)', 'Holders']);
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close' }));
    expect(container.querySelector('[data-rc="13f-charts"]')).toBeNull();
    press('CASK');
    await waitFor(() => expect(container.querySelector('[data-rc="13f-detail"]')).toBeNull());
  });

  it("has the company's lobbying: eight quarters, the star of one not complete, and who filed (OF17)", async () => {
    const { container } = open();
    await drawn(container);
    press('CASK');
    const side = await rail(container);
    const part = () => side.querySelector('section[aria-label="Lobbying spend (LDA)"]') as HTMLElement;
    await waitFor(() => expect(part()).not.toBeNull());
    expect(part().textContent).toContain('$3.10M in 2026 Q2, from the company’s own report.');
    const lines = [...part().querySelectorAll('li')];
    expect(lines.map((x) => x.textContent)).toEqual([
      '2026 Q3$980K*', '2026 Q2$3.10M', '2026 Q1$2.64M', '2025 Q4$2.40M', '2025 Q3$2.48M', '2025 Q2—', '2025 Q1$2.10M', '2024 Q4$1.90M']);
    expect(lines.map((x) => x.hasAttribute('data-partial'))).toEqual([true, ...Array(7).fill(false)]);
    expect(lines[1].querySelector('i')?.style.width).toBe('100%');
    expect(lines[5].querySelector('i')).toBeNull();
    expect(part().textContent).toContain('* Not complete: not every report is filed or fetched yet');
    expect([...part().querySelectorAll('[role="row"]')].map((x) => x.textContent)).toEqual([
      'FilerForAmount', 'CASK SYSTEMS INCin-houseCASK SYSTEMS INC$3.10M', 'PIER NINE ADVISORS LLCCASK SYSTEMS INC$90Knot added', 'NORTHGATE PUBLIC POLICYCASK SYSTEMS INC$60Knot added']);
    expect(part().textContent).toContain('Source: LDA.gov, retrieved 2026-12-23. Senate Office of Public Records cannot vouch for the data');
  });

  it('says when the lobbying is what outside firms report, and how many of the filers it shows (OF17)', () => {
    const one = { quarter: '2026q3', amount: 100_000, in_house: false, partial: false };
    const filers = [{ filer: 'FIRM A', client: 'ACME INC', in_house: false, amount: 60_000, counted: true }];
    const bare = { options: { filers: 0 }, prn: { rows: [] } };
    const data = { ...bare, lobbying: { quarters: [one], newest: one, filers, total: 12, retrieved: null } } as unknown as ExtrasData;
    const { container, rerender } = render(<ExtraSections data={data} />);
    expect(container.textContent).toContain('$100K in 2026 Q3, the income its outside firms report.');
    expect(container.textContent).toContain('First 1 of 12 filers shown.');
    expect(container.textContent).not.toContain('Not complete');
    rerender(<ExtraSections data={{ ...bare, lobbying: { ...data.lobbying, quarters: [], filers: [] } } as unknown as ExtrasData} />);
    expect(container.textContent).toBe('');
  });

  it('without its extras keeps its own numbers and says so', async () => {
    const { container } = open({ [EXTRAS]: answer({}, 502) });
    await drawn(container);
    press('CASK');
    const side = await rail(container);
    await waitFor(() => expect(side.textContent).toContain('Owners, short pressure, swaps and options did not load. Open the row again.'));
    expect(side.textContent).toContain('Net flow+7.80%');
  });

  it('of the address opens, also when a filter hides its row; a ticker that is not here is said (#1238)', async () => {
    const at = (ticker: string) => window.history.replaceState(null, '', `/?view=board&board=module_sec_13f&now=${sample.now}&open=${ticker}`);
    keep({ mc: { b: [], min: 9e15, max: null } });
    at('CASK');
    const one = open();
    const side = await rail(one.container);
    expect(tickers(one.container)).toEqual([]);
    await waitFor(() => expect(side.textContent).toContain('Net flow+7.80%'));
    act(() => void fireEvent.click(screen.getByRole('button', { name: 'Ticker page' })));
    expect(window.location.search).toBe('?view=ticker&ticker=CASK');
    one.unmount();
    at('ETFX');
    const { container } = open();
    await waitFor(() => expect(notices(container)).toContain('ETFX is not on this board: no 13F filer reported it.'));
  });

  it('a detail that did not load is said, and Try again reads it', async () => {
    let bad = true;
    const { container } = open({ '/part/rows-007': () => (bad ? answer({}, 502)() : partRoutes['/part/rows-007']()) });
    await drawn(container);
    press('CASK');
    await waitFor(() => expect(notices(container)).toContain('CASK did not load (HTTP 502).'));
    bad = false;
    press('Try again');
    await rail(container);
  });

  it('the warning mark opens the list of filers that stopped or started, without opening the row (OF4)', async () => {
    const { container } = open();
    await drawn(container);
    expect(container.querySelectorAll('.rc-13f-mark')).toHaveLength(1);
    press('Filer breaks for CASK');
    const dialog = await screen.findByRole('dialog');
    await waitFor(() => expect([...dialog.querySelectorAll('.rc-13f-breaks b')].map((b) => b.textContent)).toEqual(['2026 Q3', '2026 Q1']));
    expect(dialog.textContent).toContain('CASK: where the filer flow breaks');
    expect(dialog.textContent).toContain('1 filer started filing, 4.00M sharesQuill Advisors (4.00M)');
    expect(container.querySelector('[data-rc="13f-detail"]')).toBeNull();
  });
});

describe('the states of the board', () => {
  it('no run, a run from before this screen, and a door that is down each say so (OF3, SH9c)', async () => {
    const none = open({ [BOARD]: answer({}, 404) });
    await waitFor(() => expect(notices(none.container)).toBe('No SEC 13F data stored yet. The hourly builder reads the SEC Form 13F data sets; press REFRESH when they are in.'));
    none.unmount();
    const old = open({ [BOARD]: answer(envelope({ rows: [] })) });
    await waitFor(() => expect(notices(old.container)).toBe('The stored run is older than this screen. Press REFRESH to build it again.'));
    old.unmount();
    const down = open({ [BOARD]: answer({}, 502) });
    await waitFor(() => expect(notices(down.container)).toBe('The board did not load (HTTP 502). Reload the page.'));
  });

  it('rows of another run are never mixed in: the board is read again, once', async () => {
    let board = envelope();
    const newer = (key: 'ix-000' | 'ix-001') => answer({ run_id: 'newrun000000', data: sample.parts[key] });
    const { container, calls } = open({
      [BOARD]: () => {
        const now = board;
        board = envelope(data, 'newrun000000');
        return answer(now)();
      },
      '/part/ix-000': newer('ix-000'),
      '/part/ix-001': newer('ix-001'),
    });
    await drawn(container);
    expect(calls.filter((u) => u.endsWith(BOARD))).toHaveLength(2);
    expect(container.querySelector('[data-rc="panel-footer"]')?.textContent).toContain('build newrun00');
  });

  it('a part of another run under an envelope that stays the old one is a failure in words, not an endless wait', async () => {
    let run = 'newrun000000';
    const { container, calls } = open({ '/part/rows-007': () => answer({ run_id: run, data: sample.parts['rows-007'] })() });
    await drawn(container);
    press('CASK');
    await waitFor(() => expect(notices(container)).toContain('CASK did not load (the board is being drawn again).'));
    expect(calls.filter((u) => u.endsWith(BOARD))).toHaveLength(2);
    run = RUN;
    press('Try again');
    await rail(container);
  });

  it('asks again while a draw runs, also after an answer that failed, and reads the new rows when it ends (OF18)', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const says = [answer({ ok: true, stamp: 'n', drawing: true }), answer({}, 502), answer({ ok: true, stamp: data.head.stamp, drawing: false })];
      let asked = 0;
      const { container, calls } = open({ [STATE]: () => says[Math.min(asked++, 2)]() });
      const boards = () => calls.filter((u) => u.endsWith(BOARD)).length;
      await waitFor(() => expect(notices(container)).toContain('The board is being drawn'));
      await act(() => vi.advanceTimersByTimeAsync(DRAWING_MS + 100));
      expect([asked, boards()]).toEqual([2, 1]);
      expect(notices(container)).toContain('The board is being drawn');
      await act(() => vi.advanceTimersByTimeAsync(DRAWING_MS + 100));
      await waitFor(() => expect(boards()).toBe(2));
      await waitFor(() => expect(notices(container)).not.toContain('The board is being drawn'));
    } finally {
      vi.useRealTimers();
    }
  });

  it('a newer build in the store and a draw that is running are said; the board is not drawn again by itself (OF13)', async () => {
    const stale = open({ [STATE]: answer({ ok: true, stamp: 'newer', drawing: false }) });
    await waitFor(() => expect(notices(stale.container)).toContain('A newer ownership build (or a new day) is in the store. REFRESH redraws this page (about 5 minutes).'));
    expect(stale.calls.filter((u) => u.includes('/run/'))).toEqual([]);
    stale.unmount();
    const { container } = open({ [STATE]: answer({ ok: true, stamp: 'newer', drawing: true }) });
    await waitFor(() => expect(notices(container)).toContain('The board is being drawn (about 5 minutes). This page reads it again when it is done.'));
    expect(screen.getByRole('button', { name: 'REFRESH' }).getAttribute('aria-disabled')).toBe('true');
  });

  it('says over the table when a run missed data (SH10)', async () => {
    const health = { provider: 'yfinance', calls: 10, failed: 2, auth_error: null, failures: [{ endpoint: 'A', error: 'timeout' }] };
    const { container } = open({ [BOARD]: answer(withHead({ provider_health: health })) });
    await waitFor(() => expect(notices(container)).toContain('Data incomplete. 2 of 10 Yahoo Finance calls failed'));
  });

  it('REFRESH asks for the store-only run, there is no Fetch press, and a locked store is said while the rows stay (OF12, SH9a)', async () => {
    const error = 'The database is currently locked by another process: python (PID 7). Close it and retry.';
    const { container, calls } = open({
      '/run/module_sec_13f': answer({ ok: true, job_id: 'j1' }, 202),
      '/api/job/j1': answer({ ok: true, job: { status: 'error', error } }),
    });
    await drawn(container);
    expect(screen.queryByRole('button', { name: /fetch/i })).toBeNull();
    press('REFRESH');
    await screen.findByText(`Refresh failed: ${error}`, {}, { timeout: 10_000 }); // the first poll is after 2 s
    expect(calls.filter((u) => u.includes('/run/'))).toEqual(['/api/v1/proxy/run/module_sec_13f']);
    expect(tickers(container)).toEqual(FULL);
  }, 15_000);
});

describe('the shared filters on this board (OF11)', () => {
  const MENUS = [
    ['Index', 'S&P 500', '3'],
    ['Market cap', 'Small $300M – 2B', '2'],
    ['Sector', 'Technologysector', '2'], // four of the sample's names; two have no shares and are hidden
    ['Theme (10-K)', 'Artificial intelligencecoarse', '2'],
  ];
  it.each(MENUS)('%s: a count on each choice, its (i) text, and the list follows the pick (OF11, SH13)', async (label, choice, count) => {
    const { container } = open();
    await drawn(container);
    press(`About ${label}`);
    expect(container.querySelector('.rc-filter-about')?.textContent?.length).toBeGreaterThan(20);
    fireEvent.click(container.querySelector(`.rc-filter[aria-label^="${label}:"]`) as Element);
    const menu = () => container.querySelector('[data-rc="filter-menu"]') as HTMLElement;
    const row = () => [...menu().querySelectorAll('button, label')].find((el) => el.textContent?.trim() === `${choice}${count}`) as HTMLElement | undefined;
    await waitFor(() => {
      if (row() === undefined) for (const f of menu().querySelectorAll('[data-key^="family:"]')) if (row() === undefined) fireEvent.click(f);
      expect(row()).toBeTruthy();
    });
    fireEvent.click(row()?.querySelector('input') ?? (row() as HTMLElement));
    if (label === 'Market cap') fireEvent.click(within(menu()).getByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(names(container)).toContain(`${count} of 14 names; 1 filter is on`));
  });

  it('there is no Earnings here, and one kept from another board neither filters nor is lost', async () => {
    keep({ earn: '1', earnFilter: true });
    const { container } = open();
    await drawn(container);
    expect(container.querySelector('.rc-filter[aria-label^="Earnings"]')).toBeNull();
    expect(names(container)).toContain('14 names; no filter is on');
    search('dune index');
    await waitFor(() => expect(tickers(container)).toEqual(['DUNE'])); // v1 searches the name the identity store holds
    expect(window.localStorage.getItem(SHARED_KEY)).toContain('"earnFilter":true');
  });

  it('are kept from the other boards and in the address, and can be this board alone (SH14, SH15)', async () => {
    keep({ gics: { key: 'Utilities', label: 'Utilities', level: 1 }, theme: { key: 'gone', label: 'Gone', level: 1 } });
    const { container } = open();
    await waitFor(() => expect(tickers(container)).toEqual(['GALE']));
    expect(container.querySelector('.rc-filter-notes')?.textContent).toBe('Saved theme “Gone” no longer exists, so it was cleared.');
    press('Remove Sector Utilities · sector');
    await drawn(container);
    act(() => void window.dispatchEvent(new StorageEvent('storage', { key: SHARED_KEY, newValue: JSON.stringify({ index: 'S&P 500' }) })));
    await waitFor(() => expect(tickers(container)).toEqual(['ALDR', 'BRIO', 'GALE']));
    press('Reset all');
    await drawn(container);
    expect(decodeURIComponent(window.location.hash)).toContain('"index":"all"');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Same filters on every board' }));
    expect(window.localStorage.getItem(`${SHARED_KEY}.module_sec_13f`)).not.toBeNull();
    search('zzz');
    await waitFor(() => expect(notices(container)).toContain('No names match the filters.'));
  });

  it('a saved view brings back the search, the sort and the rows with no shares', async () => {
    const view = { query: 'o', sort: { key: 'ch_2026-09-30', direction: 'asc' }, showEmpty: true };
    const { container } = open({ '/views/module_sec_13f': answer({ ok: true, views: { Mine: { v: 1, screen: view } } }) });
    await drawn(container);
    fireEvent.click(await screen.findByRole('menuitemradio', { name: 'Mine', hidden: true }));
    await waitFor(() => expect(tickers(container)).toContain('NOVA'));
    expect(tickers(container)[0]).toBe('HALO.B');
    expect((screen.getByRole('searchbox', { name: 'Search ticker or name' }) as HTMLInputElement).value).toBe('o');
  });
});

describe('the watch lists', () => {
  it('open from the tile left of the ticker: a count, two groups, a refusal in words, Escape closes (SH12)', async () => {
    const { container } = open({ '/tick/BRIO': answer({ ok: false, error: 'the job owns this list' }, 409) });
    await drawn(container);
    await waitFor(() => expect(rowOf(container, 'CASK').querySelector('.rc-symbol-count')?.textContent).toBe('1'));
    expect(rowOf(container, 'BRIO').firstElementChild?.querySelector('[data-rc="symbol-tile"]')).toBeTruthy();
    press('BRIO — watch lists');
    expect([...container.querySelectorAll('.rc-sheet-group')].map((g) => g.textContent)).toEqual(['Your lists', 'Read by the jobs']);
    expect(screen.getByRole('menuitem', { name: 'Open Watch lists' })).toBeTruthy();
    await act(async () => fireEvent.click(screen.getAllByRole('menuitemcheckbox')[1]));
    await waitFor(() => expect(container.querySelector('[data-rc="watch-refused"]')?.textContent).toBe('Not changed: the job owns this list'));
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    await waitFor(() => expect(container.querySelector('[data-rc="watchlist-sheet"]')).toBeNull());
  });
});
