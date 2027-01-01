/** @vitest-environment jsdom */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { forgetTickerNames } from '../components/tickers';
import { defaults } from '../screener/filters';
import { SHARED_KEY } from '../screener/filterState';
import ValueChainScreen from './ValueChainScreen';

/** The Value Chain board against a door that answers from here. Every company, link and list is invented. */
const company = (ticker: string, more: object = {}) => ({
  ticker, name: `${ticker} Corp`, sector: 'Technology', industry: 'Semis', market_cap: 5e10, earnings_date: null, form: '10-K',
  filed: '2026-02-06', quality: 'ok', unnamed_customers: 0, index_set: 0, gics_codes: [], theme_ids: [], ...more,
});
const COMPANIES = [
  company('AAA', { theme_ids: ['t1'], unnamed_customers: 2 }),
  company('BBB', { sector: 'Energy', industry: 'Oil', market_cap: 1e9, index_set: 1, earnings_date: '2026-12-16' }),
  company('CCC', { quality: 'short;3' }),
];
const link = (src: string, dst: string, more: object = {}) => ({
  src, dst, dst_ticker: dst, relation: 'customer', snippet: `${src} sells to ${dst}.`, share_pct: null, hop: 1, incoming: false, ...more,
});
const MARK = { value_usd: 2.5e9, funds: 12, period_to: '2026-06-30', filed_last: '2026-08-01', issuer_names: 'ROCKET INC' };
const GRAPHS = {
  AAA: {
    links: [
      link('AAA', 'BOTH', { share_pct: 12.5 }),
      link('BOTH', 'AAA', { focal_relation: 'supplier', incoming: true }),
      link('AAA', 'Rocket Inc', { private_mark: MARK }),
    ],
    positions: {},
  },
};
const HEAD = { tiles: [], notes: [], help: { profile: 'are shown too.', fetch: 'Fetch reads' }, filters: { themes: { t1: { label: 'Chips', level: 'coarse', parent: null } } } };
const LISTS = {
  ok: true,
  lists: [
    { id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['AAA'] },
    { id: 'jobs', name: 'Job list', group: 'Read by the jobs', count: 0, tickers: [] },
  ],
};
const envelope = (companies: object[] = COMPANIES, asOf: string | null = '2026-12-09T03:22:13') => ({
  run_id: 'testrun00000', data_asof: '2026-12-09T03:22:13Z',
  data: { as_of: asOf, companies, index_sets: [['sp500'], ['dow']], theme_run: null, default_focal: 'AAA', graph_part_prefix: 'graph-', graph_shards: 1 },
});
const answer = (body: unknown, status = 200) => () =>
  Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) } as Response);

function open(more: Record<string, () => Promise<Response>> = {}, address = '') {
  if (address !== '') window.history.replaceState(null, '', `/?view=board&board=module_value_chain${address}`);
  const routes: Record<string, () => Promise<Response>> = {
    '/boards/module_value_chain': answer(envelope()),
    '/part/vc-head': answer({ data: HEAD }),
    '/part/graph-00': answer({ data: { tickers: GRAPHS } }),
    '/api/settings/tickers': answer({ tickers: [...COMPANIES, { ticker: 'ETFX', name: 'A fund' }, { ticker: 'AA', name: 'Another' }] }),
    '/api/watchlists': answer(LISTS),
    ...more,
  };
  const calls: string[] = [];
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    calls.push(url);
    const path = Object.keys(routes).find((end) => url.endsWith(end));
    return path === undefined ? answer({ ok: true, views: {} })() : routes[path]();
  }));
  return { ...render(<ValueChainScreen />), calls };
}

const picker = () => screen.getByRole('combobox', { name: 'Focal company: ticker or name' }) as HTMLInputElement;
const settled = (ticker = 'AAA') => waitFor(() => expect(picker().value).toBe(`${ticker} — ${ticker} Corp`));
const names = (c: HTMLElement) => c.querySelector('[data-rc="filter-context"]')?.textContent;
const notices = (c: HTMLElement) => [...c.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent).join(' | ');
function choose(box: HTMLElement, text: string) {
  fireEvent.focus(box);
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: 'Enter' });
}

beforeEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, '', '/?view=board&board=module_value_chain&now=2026-12-15T10:00:00Z');
  forgetTickerNames();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null); // jsdom has no canvas: labels are measured by length
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('the board', () => {
  it('says what the links are and when they were last read (VC1)', async () => {
    const { container } = open();
    await settled();
    expect(container.querySelector('[data-rc="vc-sub"]')?.textContent).toBe(
      'Supplier and customer links stated in the latest 10-K or 20-FLast sync: 9 Dec 2026');
    const footers = [...container.querySelectorAll('[data-rc="panel-footer"]')].map((f) => f.textContent);
    expect(footers.length).toBeGreaterThan(0);
    for (const foot of footers) expect(foot).toContain(' · as of 9 Dec 04:22 · 6d ago · ');
  });

  it('writes the legend, the filing line, each link with its words and source, and the customers without a name (VC3)', async () => {
    const { container } = open();
    await settled();
    await waitFor(() => expect(container.querySelectorAll('[data-rc="vc-evidence"] > li')).toHaveLength(3));
    expect(container.querySelector('[data-rc="vc-legend"]')?.textContent).toContain('Supplier — sells to the focal company');
    expect(container.querySelector('[data-rc="vc-focal"]')?.textContent).toMatch(/10-K · filed 6 Feb 2026$/);
    const first = container.querySelector('[data-rc="vc-evidence"] > li')?.textContent;
    for (const part of ["AAA's filing names BOTH as a possible customer", "12.5% of AAA's sales", 'AAA sells to BOTH.', '10-K, 6 Feb 2026'])
      expect(first).toContain(part);
    expect(container.textContent).toContain('Also 2 unnamed customers: the filing does not name them.');
    choose(picker(), 'CCC');
    await settled('CCC');
    expect(container.querySelector('[data-rc="vc-focal"]')?.textContent).toContain('text: short;3 — item not fully extracted');
    await waitFor(() => expect(notices(container)).toContain('No supplier or customer links found for this company.'));
  });

  it('marks a company on both sides, and names the funds that hold a private one on hover (VC5, KVC2)', async () => {
    const { container } = open();
    await waitFor(() => expect(container.querySelector('[data-rc="vc-graph"]')).toBeTruthy());
    expect([...container.querySelectorAll('g[data-dual="true"]')].map((g) => g.getAttribute('data-node'))).toEqual(['BOTH']);
    expect(container.querySelector('g[data-node="Rocket Inc"] title')?.textContent).toBe('Rocket Inc\nRegistered funds: $2.5bn · 12 funds');
  });

  it('has no Fetch press, as in v1; REFRESH asks only for the redraw (VC7, SH6i)', async () => {
    const { calls } = open({ '/run/module_value_chain/refresh': answer({ ok: false, error: 'busy' }, 409) });
    await settled();
    expect(screen.queryByRole('button', { name: /fetch/i })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'REFRESH' }));
    await screen.findByText('Refresh refused: busy');
    expect(calls.filter((url) => url.includes('/run/'))).toEqual(['/api/v1/proxy/run/module_value_chain/refresh']);
  });

  it('a locked store: REFRESH says who holds it and what to do, and the board stays (SH9a)', async () => {
    // v1 starts the job (202) and the job ends on `StoreLockedError`, whose text is the headline and the remedy.
    const error = 'The database is currently locked by another process: python (PID 7). Close it and retry.';
    open({
      '/run/module_value_chain/refresh': answer({ ok: true, job_id: 'j1' }, 202),
      '/api/job/j1': answer({ ok: true, job: { status: 'error', error } }),
    });
    await settled();
    fireEvent.click(screen.getByRole('button', { name: 'REFRESH' }));
    await screen.findByText(`Refresh failed: ${error}`, {}, { timeout: 10_000 }); // the first poll is after 2 s
    expect(picker().value).toBe('AAA — AAA Corp');
  }, 15_000);

  it('no data yet is not a failure: it says how the links come; a door that is down says so (SH9b)', async () => {
    const empty = open({ '/boards/module_value_chain': answer({ detail: 'no envelope yet' }, 404) }, '&open=BBB');
    await waitFor(() => expect(notices(empty.container)).toContain('No companies with supplier / customer links yet. Fetch reads them from the stored SEC filings.'));
    expect(empty.container.querySelector('[data-rc="vc-sub"]')?.textContent).toContain('Last sync: no sync yet');
    expect(empty.container.querySelector('[data-rc="freshness"]')?.textContent).toBe('no data');
    await waitFor(() => expect(notices(empty.container)).toContain('BBB is not on this board.'));
    empty.unmount();
    const down = open({ '/boards/module_value_chain': answer({}, 502) });
    await waitFor(() => expect(notices(down.container)).toContain('Could not load the Value Chain board.HTTP 502. Reload the page to try again; the stored links are kept.'));
    expect(down.container.textContent).not.toContain('Last sync');
  });

  it('says over the tiles when the last sync missed data, and nothing after a clean one or a Refresh (VC2, SH10)', async () => {
    const health = { provider: 'SEC EDGAR', calls: 10, failed: 2, auth_error: null, failures: [{ endpoint: 'AAA.1', error: 'timeout' }] };
    const missed = open({ '/part/vc-head': answer({ data: { ...HEAD, provider_health: health } }) });
    await waitFor(() => expect(notices(missed.container)).toContain(
      'Data incomplete. 2 of 10 SEC EDGAR calls failed (e.g. AAA.1: timeout). This board may be missing rows — run Fetch again later.'));
    missed.unmount();
    const clean = open({ '/part/vc-head': answer({ data: { ...HEAD, provider_health: { ...health, failed: 0, failures: [] } } }) });
    await screen.findByRole('button', { name: 'Theme (10-K): All themes' });
    expect(notices(clean.container)).not.toContain('Data incomplete');
    clean.unmount();
    const refreshed = open(); // a Refresh makes no calls, so its part has no health
    await screen.findByRole('button', { name: 'Theme (10-K): All themes' });
    expect(notices(refreshed.container)).not.toContain('Data incomplete');
  });

  it('carries the help of v1 with the words of the run (SH11)', async () => {
    const { container } = open();
    await waitFor(() => expect(container.querySelector('[data-rc="vc-help"]')?.textContent).toContain('are shown too.'));
    expect(container.querySelector('[data-rc="vc-help"] summary')?.textContent).toBe('What am I looking at?');
    expect(container.querySelector('[data-rc="vc-help"]')?.textContent).toContain('Refresh redraws the board from the stored links with no network call.');
  });

  it('says in its help where a customer comes from, as v1 (#2637)', async () => {
    const { container } = open();
    await waitFor(() => expect(container.querySelector('[data-rc="vc-help"]')?.textContent).toContain('or from Compustat when the filing tags none'));
    expect(container.querySelector('[data-rc="vc-help"]')?.textContent).toContain("When a share is Compustat's and not the filing's, the row says so.");
  });
});

describe('a picked company', () => {
  it('that is not on the board is said, and the open one stays (#2627)', async () => {
    const { container } = open();
    await settled();
    choose(picker(), 'ETFX');
    await waitFor(() => expect(notices(container)).toContain('ETFX is not on this board: it has no supplier or customer link.AAA stays open.'));
    expect(picker().value).toBe('AAA — AAA Corp');
    choose(picker(), 'CCC');
    await settled('CCC');
    expect(notices(container)).not.toContain('ETFX');
  });

  it('that the filters hide is said, and the words go when it can be seen again (#2627)', async () => {
    const { container } = open();
    await settled();
    const search = screen.getByRole('searchbox', { name: 'Search ticker or name' });
    fireEvent.change(search, { target: { value: 'AAA' } });
    await waitFor(() => expect(names(container)).toContain('1 names'));
    choose(picker(), 'BBB');
    await waitFor(() => expect(notices(container)).toContain('BBB is hidden by your filters.AAA stays open.'));
    fireEvent.change(search, { target: { value: '' } });
    await waitFor(() => expect(notices(container)).not.toContain('BBB'));
    fireEvent.change(search, { target: { value: 'AAA' } });
    await waitFor(() => expect(names(container)).toContain('1 names'));
    expect(notices(container)).not.toContain('BBB');
    expect(picker().value).toBe('AAA — AAA Corp');
  });

  it('Enter takes the exact ticker, never a name that only holds its letters (#2677, SH16)', async () => {
    const { container } = open();
    await settled();
    fireEvent.focus(picker());
    fireEvent.change(picker(), { target: { value: 'aa' } });
    const listed = () => within(container.querySelector('[data-rc="vc-pick"]') as HTMLElement).getAllByRole('option').map((o) => o.textContent);
    await waitFor(() => expect(listed()).toEqual(['AAAnother · not on this board', 'AAAAAA Corp']));
    fireEvent.keyDown(picker(), { key: 'Enter' });
    await waitFor(() => expect(notices(container)).toContain('AA is not on this board'));
    expect(picker().value).toBe('AAA — AAA Corp');
  });

  it('text that is no ticker says nothing false: Enter leaves the list and its words (#2627)', async () => {
    const { container } = open();
    await settled();
    choose(picker(), 'zzzz');
    await waitFor(() => expect(container.querySelector('[data-rc="vc-pick"] [role="listbox"]')?.textContent).toBe('No matches — try fewer letters'));
    expect(notices(container)).not.toContain('not on this board');
  });

  it('of the address opens, or is said when the filters hide it or it is not here, and the open one stays (#1238)', async () => {
    const here = open({}, '&open=bbb');
    await settled('BBB');
    here.unmount();
    window.localStorage.setItem(SHARED_KEY, JSON.stringify({ ...defaults(), mc: { b: [], min: 1e10, max: null } }));
    const hidden = open({}, '&open=BBB');
    await waitFor(() => expect(notices(hidden.container)).toContain('BBB is hidden by your filters.AAA stays open.'));
    hidden.unmount();
    window.localStorage.clear();
    const away = open({}, '&open=ZZZZ');
    await waitFor(() => expect(notices(away.container)).toContain('ZZZZ is not on this board.AAA stays open.'));
  });

  it('Enter opens no near match while the full ticker list is not there; the arrows still choose (#2677)', async () => {
    let arrive = (_: Response) => undefined as void;
    const { container } = open({ '/api/settings/tickers': () => new Promise<Response>((resolve) => { arrive = resolve; }) });
    await settled();
    const pick = container.querySelector('[data-rc="vc-pick"]') as HTMLElement;
    choose(picker(), 'bb');
    expect(pick.textContent).toContain('BBBBBB CorpLoading the full ticker list…');
    expect(pick.querySelector('[aria-selected="true"]')).toBeNull();
    await act(async () => arrive(await answer({ tickers: [{ ticker: 'BB', name: 'Another' }] })()));
    expect(within(pick).getAllByRole('option')[0].textContent).toBe('BBAnother · not on this board');
    fireEvent.keyDown(picker(), { key: 'Enter' });
    await waitFor(() => expect(notices(container)).toContain('BB is not on this board: it has no supplier or customer link.'));
    expect(picker().value).toBe('AAA — AAA Corp');
  });

  it('with a list that did not load, a row is taken only when it is chosen (#2677)', async () => {
    const { container } = open({ '/api/settings/tickers': answer({}, 502) });
    await settled();
    choose(picker(), 'bb');
    await waitFor(() => expect(container.querySelector('[data-rc="vc-pick"]')?.textContent).toContain('The full ticker list did not load'));
    expect(picker().value).toBe('bb');
    fireEvent.keyDown(picker(), { key: 'ArrowUp' });
    fireEvent.keyDown(picker(), { key: 'Enter' });
    await settled('BBB');
  });

  it('a row chosen with the arrows stays that company when the list changes (#2677)', async () => {
    let arrive = (_: Response) => undefined as void;
    const more = [...COMPANIES, company('CCB')];
    const { container } = open({
      '/boards/module_value_chain': answer(envelope(more)),
      '/api/settings/tickers': () => new Promise<Response>((resolve) => { arrive = resolve; }),
    });
    await settled();
    const chosen = () => container.querySelector('[data-rc="vc-pick"] [aria-selected="true"]')?.textContent;
    choose(picker(), 'cc');
    fireEvent.keyDown(picker(), { key: 'ArrowDown' });
    fireEvent.keyDown(picker(), { key: 'ArrowDown' });
    expect(chosen()).toBe('CCCCCC Corp');
    await act(async () => arrive(await answer({ tickers: [{ ticker: 'CC', name: 'Another' }] })()));
    expect(within(container.querySelector('[data-rc="vc-pick"]') as HTMLElement).getAllByRole('option')).toHaveLength(3);
    expect(chosen()).toBe('CCCCCC Corp');
    fireEvent.keyDown(picker(), { key: 'Enter' });
    await settled('CCC');
  });

  it('Escape lets a chosen row go: Enter then opens the list, not a company, without the full ticker list (#2677)', async () => {
    const { container } = open({ '/api/settings/tickers': answer({}, 502) });
    await settled();
    choose(picker(), 'bb');
    fireEvent.keyDown(picker(), { key: 'ArrowDown' });
    fireEvent.keyDown(picker(), { key: 'Escape' });
    expect(container.querySelector('[data-rc="vc-pick"] [role="listbox"]')).toBeNull();
    fireEvent.keyDown(picker(), { key: 'Enter' });
    expect(container.querySelector('[data-rc="vc-pick"] [role="listbox"]')).toBeTruthy();
    expect(picker().value).toBe('bb');
  });

  it('comes back with a saved view (KVC1)', async () => {
    open({ '/views/module_value_chain': answer({ ok: true, views: { Mine: { v: 1, screen: { focal: 'CCC' } } } }) });
    await settled();
    fireEvent.click(await screen.findByRole('menuitemradio', { name: 'Mine', hidden: true }));
    await settled('CCC');
  });
});

describe('the shared filters on this board', () => {
  const keep = (state: object) => window.localStorage.setItem(SHARED_KEY, JSON.stringify({ ...defaults(), ...state }));

  const MENUS = [
    ['Index', 'they are names on this board that pass your other filters', 'dow', '1'],
    ['Market cap', 'Latest market value', 'Small $300M – 2B', '1'],
    ['Sector', 'Up to four GICS levels', 'Technologysector', '2'],
    ['Theme (10-K)', '10-K business description', 'Chipscoarse', '1'],
    ['Earnings', 'by calendar week', 'This week · W51 (from Dec 14)', '1'],
  ];
  it.each(MENUS)('%s: a count on each choice, its (i) text, and the list follows the pick (VC4, SH13)', async (label, about, choice, count) => {
    const { container } = open();
    await settled();
    await screen.findByRole('button', { name: 'Theme (10-K): All themes' });
    fireEvent.click(screen.getByRole('button', { name: `About ${label}` }));
    expect(container.querySelector('.rc-filter-about')?.textContent).toContain(about);
    fireEvent.click(container.querySelector(`.rc-filter[aria-label^="${label}:"]`) as Element);
    const menu = () => container.querySelector('[data-rc="filter-menu"]') as HTMLElement;
    if (label === 'Index') fireEvent.click(menu().querySelector('[data-key="family:Other"]') as Element); // a family opens in place
    const row = [...menu().querySelectorAll('button, label')].find((el) => el.textContent?.trim() === `${choice}${count}`) as HTMLElement;
    fireEvent.click(row.querySelector('input') ?? row);
    if (label === 'Market cap') fireEvent.click(within(menu()).getByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(names(container)).toContain(`${count} names; 1 filter is on`));
  });

  it('are kept from the other boards and in the address, and a chip or Reset all takes them off (SH14, SH15)', async () => {
    keep({ index: 'dow' });
    const { container } = open();
    await settled('BBB');
    expect(names(container)).toContain('1 names; 1 filter is on');
    expect(decodeURIComponent(window.location.hash)).toBe('');
    fireEvent.click(screen.getByRole('button', { name: /^Remove Index/ }));
    await waitFor(() => expect(names(container)).toContain('3 names; no filter is on'));
    expect(decodeURIComponent(window.location.hash)).toContain('"index":"all"');
    act(() => void window.dispatchEvent(new StorageEvent('storage', { key: SHARED_KEY, newValue: JSON.stringify({ index: 'dow' }) })));
    await waitFor(() => expect(names(container)).toContain('1 names; 1 filter is on'));
    fireEvent.click(screen.getByRole('button', { name: 'Reset all' }));
    await waitFor(() => expect(names(container)).toContain('3 names; no filter is on'));
  });

  it('say when a kept sector has no names here, and can be this board alone (SH14)', async () => {
    keep({ gics: { key: 'Utilities', label: 'Utilities', level: 1 } });
    const { container } = open();
    await settled();
    expect(container.querySelector('.rc-filter-notes')?.textContent).toBe('Saved sector “Utilities” has no names on this board, so it was cleared.');
    const linked = screen.getByRole('checkbox', { name: 'Same filters on every board' }) as HTMLInputElement;
    expect(linked.checked).toBe(true);
    fireEvent.click(linked);
    expect(window.localStorage.getItem(`${SHARED_KEY}.module_value_chain`)).not.toBeNull();
  });
});

describe('the watch lists on the focal company', () => {
  it('the tile wears its count and opens the two groups; a refusal says why; Escape closes (SH12)', async () => {
    const { container } = open({ '/tick/AAA': answer({ ok: false, error: 'the job owns this list' }, 409) });
    await settled();
    const tile = screen.getByRole('button', { name: 'AAA — watch lists' });
    await waitFor(() => expect(container.querySelector('[data-rc="vc-focal"] .rc-symbol-count')?.textContent).toBe('1'));
    fireEvent.click(tile);
    expect([...container.querySelectorAll('.rc-sheet-group')].map((g) => g.textContent)).toEqual(['Your lists', 'Read by the jobs']);
    expect(screen.getAllByRole('menuitemcheckbox').map((i) => i.textContent)).toEqual(['✓Core1', 'Job list0']);
    expect(screen.getByRole('menuitem', { name: 'Open Watch lists' })).toBeTruthy();
    await act(async () => fireEvent.click(screen.getAllByRole('menuitemcheckbox')[1]));
    await waitFor(() => expect(container.querySelector('[data-rc="watch-refused"]')?.textContent).toBe('Not changed: the job owns this list'));
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    await waitFor(() => expect(container.querySelector('[data-rc="watchlist-sheet"]')).toBeNull());
  });
});
