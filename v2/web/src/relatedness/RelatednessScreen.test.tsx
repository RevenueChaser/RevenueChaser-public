/** @vitest-environment jsdom */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { forgetTickerNames } from '../components/tickers';
import { defaults } from '../screener/filters';
import { SHARED_KEY } from '../screener/filterState';
import { partKey } from './data';
import RelatednessScreen from './RelatednessScreen';
import sample from './relatedness.sample.json';

/** The Relatedness board against a door that answers from here, with the invented run of `relatedness.sample.json`. */
const LISTS = {
  ok: true,
  lists: [
    { id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['ALDR'] },
    { id: 'jobs', name: 'Job list', group: 'Read by the jobs', count: 0, tickers: [] },
  ],
};
const RUN = 'testrun00000';
const envelope = (data: object = sample.data, run = RUN) => ({ run_id: run, data_asof: '2026-12-20T21:20:05Z', data });
/** A new object on each read, as a door's answer is. */
const answer = (body: unknown, status = 200) => () =>
  Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
const partRoutes = Object.fromEntries(Object.entries(sample.parts).map(([key, data]) => [`/part/${key}`, answer({ run_id: RUN, data })]));
const ALDR = `/part/${sample.keys.ALDR}`;

function open(more: Record<string, () => Promise<Response>> = {}) {
  const routes: Record<string, () => Promise<Response>> = {
    '/boards/module_relatedness': answer(envelope()),
    '/part/rel-head': answer({ run_id: RUN, data: sample.head }),
    ...partRoutes,
    '/api/settings/tickers': answer({ tickers: [{ ticker: 'ETFX', name: 'A fund' }, ...sample.data.companies] }),
    '/api/watchlists': answer(LISTS),
    ...more,
  };
  const calls: string[] = [];
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    calls.push(url);
    const path = Object.keys(routes).find((end) => url.endsWith(end));
    if (path !== undefined) return routes[path]();
    return url.includes('/part/') ? answer({}, 404)() : answer({ ok: true, views: {} })();
  }));
  return { ...render(<RelatednessScreen />), calls };
}

const picker = () => screen.getByRole('combobox', { name: 'Focal company: ticker or name' }) as HTMLInputElement;
const nameOf = (ticker: string) => sample.data.companies.find((c) => c.ticker === ticker)?.name;
const settled = (ticker = 'ALDR') => waitFor(() => expect(picker().value).toBe(`${ticker} — ${nameOf(ticker)}`));
const notices = (c: HTMLElement) => [...c.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent).join(' | ');
const rows = (c: HTMLElement) => [...c.querySelectorAll('.rc-rel-peer b')].map((b) => b.textContent);
const drawn = (c: HTMLElement, n = 10) => waitFor(() => expect(rows(c)).toHaveLength(n));
const names = (c: HTMLElement) => c.querySelector('[data-rc="filter-context"]')?.textContent;
function choose(box: HTMLElement, text: string) {
  fireEvent.focus(box);
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: 'Enter' });
}
const keep = (state: object) => window.localStorage.setItem(SHARED_KEY, JSON.stringify({ ...defaults(), ...state }));

beforeEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, '', `/?view=board&board=module_relatedness&now=${sample.now}`);
  forgetTickerNames();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('the board', () => {
  it('says what it measures, when it was last read, and v1 help in a closed fold (RE1, SH11)', async () => {
    const { container } = open();
    await drawn(container);
    expect(container.querySelector('[data-rc="rel-sub"]')?.textContent).toBe(
      'Business similarity from 10-K Item 1 / 20-F Item 4 — not price, not supply chainLast sync: Sunday, December 20, 2026 21:20 UTC');
    expect(container.querySelector('[data-rc="panel-footer"]')?.textContent).toContain(' · as of 20 Dec 22:20 · 2d ago · ');
    const help = container.querySelector('[data-rc="rel-help"]') as HTMLDetailsElement;
    expect(help.open).toBe(false);
    expect(help.textContent).toBe(`What am I looking at?${sample.head.help}`);
  });

  it('draws the four tiles with every reason of Pending (RE2)', async () => {
    const { container } = open();
    await drawn(container);
    const tiles = [...container.querySelectorAll('[data-rc="rel-tiles"] [data-rc="tile"]')].map((t) => t.textContent);
    expect(tiles).toEqual(sample.head.tiles.map((t) => `${t.label}${t.value}${t.lines.join(' · ')}`));
  });

  it('opens on the first company: its tile before the ticker, its badges, its class and its other share class (RE4)', async () => {
    const { container } = open();
    await drawn(container);
    const focal = () => container.querySelector('[data-rc="rel-focal"]') as HTMLElement;
    expect(focal().textContent).toContain('ALDR — Alder Grid Systems');
    expect(focal().querySelector('[data-rc="symbol-tile"]')?.nextElementSibling?.textContent).toBe('ALDR');
    choose(picker(), 'HOLT-B');
    await settled('HOLT-B');
    expect(focal().querySelector('p')?.textContent).toBe('Communication Services · Broadcasting · also HOLT-A');
    choose(picker(), 'CSTL');
    await settled('CSTL');
    expect([...focal().querySelectorAll('.rc-chip')].map((c) => [c.textContent, c.getAttribute('title')])).toEqual([
      ['stale', 'Profiled under an older model/prompt; refreshes on the next run'], ['writer-1', 'Profile written by desk/writer-1']]);
  });

  it('a row has the tile, the name, the badges, the figures and the shared tags (RE5, RE8)', async () => {
    const { container } = open();
    await drawn(container);
    const row = container.querySelectorAll('.rc-rel .rc-tr')[2];
    expect([...row.children].map((c) => c.textContent)).toEqual([
      'CS', `CSTL — ${nameOf('CSTL')} stalewriter-1workflow automationgrid operatorsusage-based subscriptionsfield service teamsindustrial customersdata integrationcloud hosting`,
      '0.79', '99.2', '7', '0.56', '0.46', '0.23', '0.34', '0.27']);
    const none = container.querySelectorAll('.rc-rel .rc-tr')[5];
    expect([...none.children].slice(5).map((c) => c.textContent)).toEqual(['—', '—', '—', '—', '—']);
  });

  it('opens with ten, shows all on the press, and a new company opens short again (RE6)', async () => {
    const { container } = open();
    await drawn(container);
    fireEvent.click(screen.getByRole('button', { name: 'Show all 12 related companies (2 more)' }));
    await drawn(container, 12);
    expect(window.location.search).toContain('focal=ALDR&all=1');
    choose(picker(), 'BRIO');
    await drawn(container, 2);
    expect(window.location.search).not.toContain('all=1');
    choose(picker(), 'ALDR');
    await drawn(container, 10);
  });

  it('sorts all of them by a column, and the address keeps it', async () => {
    const { container } = open();
    await drawn(container);
    fireEvent.click(screen.getByRole('button', { name: 'Sort by 5d' }));
    expect(rows(container).slice(0, 2)).toEqual(['MOSS', 'LARK']);
    expect(window.location.search).toContain('sort=d5&dir=desc');
    fireEvent.click(screen.getByRole('button', { name: 'Sort by Score' }));
    expect(new URLSearchParams(window.location.search).get('sort')).toBe(null);
  });

  it('opens what the address says', async () => {
    window.history.replaceState(null, '', `${window.location.search}&focal=ALDR&all=1&sort=beyond&dir=asc`);
    const { container } = open();
    await drawn(container, 12);
    expect(rows(container)[0]).toBe('MOSS');
  });

  it('"stale" on every company is one line, not a badge on each (RE4, RE8)', async () => {
    const companies = sample.data.companies.map((c) => ({ ...c, stale: true }));
    const { container } = open({ '/boards/module_relatedness': answer(envelope({ ...sample.data, companies })) });
    await drawn(container);
    expect(container.querySelector('[data-rc="rel-stale"]')?.textContent).toBe('All 13 companies: profiled under an older model/prompt; refreshes on the next run.');
    expect([...container.querySelectorAll('.rc-rel .rc-chip')].map((c) => c.textContent)).not.toContain('stale');
  });
});

describe('the states of the board (RE7)', () => {
  it('no run, no peers, peers that did not load, and a door that is down each say so (RE7, SH9b)', async () => {
    const empty = open({ '/boards/module_relatedness': answer({}, 404), '/part/rel-head': answer({}, 404) });
    await waitFor(() => expect(notices(empty.container)).toBe('No profiles yet. The weekly Sunday run (RC-Relatedness-OffPeak) copies them from the SEC service.'));
    empty.unmount();
    const down = open({ '/boards/module_relatedness': answer({}, 502) });
    await waitFor(() => expect(notices(down.container)).toBe('The board did not load (HTTP 502). Reload the page.'));
    down.unmount();
    let bad = true;
    const good = partRoutes[ALDR];
    const { container } = open({ [ALDR]: () => (bad ? answer({}, 502)() : good()), [`/part/${partKey('CSTL', 512)}`]: answer({}, 404) });
    await waitFor(() => expect(notices(container)).toContain('The peers did not load.'));
    bad = false;
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await drawn(container);
    choose(picker(), 'MOSS');
    await waitFor(() => expect(notices(container)).toContain('No peers.'));
    choose(picker(), 'CSTL'); // its part is not there
    await settled('CSTL');
    await waitFor(() => expect(notices(container)).toContain('No peers.'));
  });

  it('a run without its totals says how to get them, and the rows stay', async () => {
    const { container } = open({ '/part/rel-head': answer({}, 404) });
    await drawn(container);
    expect(notices(container)).toBe('The totals of this run are not stored. Press Refresh to write them.');
    expect(container.querySelector('[data-rc="rel-tiles"]')).toBeNull();
  });

  it.each([
    ['did not answer', answer({}, 502)],
    ['are of another run', answer({ run_id: 'newrun000000', data: sample.head })],
  ])('totals that %s are not drawn, and no job is asked for', async (_, head) => {
    const { container } = open({ '/part/rel-head': head });
    await drawn(container);
    expect(notices(container)).toBe('The totals of this run did not load. Reload the page.');
    expect(container.querySelector('[data-rc="rel-tiles"]')).toBeNull();
  });

  it('peers of another run are never drawn: the board is read again, once', async () => {
    let board = envelope();
    const { container, calls } = open({
      '/boards/module_relatedness': () => {
        const now = board;
        board = envelope(sample.data, 'newrun000000');
        return answer(now)();
      },
      [ALDR]: answer({ run_id: 'newrun000000', data: (sample.parts as Record<string, unknown>)[sample.keys.ALDR] }),
    });
    await drawn(container);
    expect(calls.filter((u) => u.endsWith('/boards/module_relatedness'))).toHaveLength(2);
  });

  it('peers of an old run that stay old say that they did not load', async () => {
    const { container, calls } = open({ [ALDR]: answer({ run_id: 'oldrun000000', data: {} }) });
    await waitFor(() => expect(notices(container)).toContain('The peers did not load.'));
    expect(calls.filter((u) => u.endsWith('/boards/module_relatedness'))).toHaveLength(2);
  });

  it('Try again reads the board too, once the newer run is whole', async () => {
    let board = envelope();
    const { container } = open({
      '/boards/module_relatedness': () => answer(board)(),
      [ALDR]: answer({ run_id: 'newrun000000', data: (sample.parts as Record<string, unknown>)[sample.keys.ALDR] }),
    });
    await waitFor(() => expect(notices(container)).toContain('The peers did not load.'));
    board = envelope(sample.data, 'newrun000000');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await drawn(container);
  });

  it('says over the tiles when a run missed data (RE1, SH10)', async () => {
    const health = { provider: 'yfinance', calls: 10, failed: 2, auth_error: null, failures: [{ endpoint: 'A', error: 'timeout' }] };
    const { container } = open({ '/part/rel-head': answer({ run_id: RUN, data: { ...sample.head, provider_health: health } }) });
    await waitFor(() => expect(notices(container)).toBe(
      'Data incomplete. 2 of 10 Yahoo Finance calls failed (e.g. A: timeout). This board may be missing rows — run Fetch again later.'));
  });
});

describe('REFRESH', () => {
  it('asks only for the store-only run, and there is no Fetch press', async () => {
    const { container, calls } = open({ '/run/module_relatedness/refresh': answer({ ok: false, error: 'busy' }, 409) });
    await drawn(container);
    expect(screen.queryByRole('button', { name: /fetch/i })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'REFRESH' }));
    await screen.findByText('Refresh refused: busy');
    expect(calls.filter((u) => u.includes('/run/'))).toEqual(['/api/v1/proxy/run/module_relatedness/refresh']);
  });

  it('a locked store: REFRESH says who holds it, and the board stays (SH9a)', async () => {
    const error = 'The database is currently locked by another process: python (PID 7). Close it and retry.';
    const { container } = open({
      '/run/module_relatedness/refresh': answer({ ok: true, job_id: 'j1' }, 202),
      '/api/job/j1': answer({ ok: true, job: { status: 'error', error } }),
    });
    await drawn(container);
    fireEvent.click(screen.getByRole('button', { name: 'REFRESH' }));
    await screen.findByText(`Refresh failed: ${error}`, {}, { timeout: 10_000 }); // the first poll is after 2 s
    expect(rows(container)).toHaveLength(10);
  }, 15_000);
});

describe('a picked company', () => {
  it('that is not here, or that the filters hide, is said, and the open one stays (RE3)', async () => {
    const { container } = open();
    await drawn(container);
    choose(picker(), 'ETFX');
    await waitFor(() => expect(notices(container)).toContain('ETFX is not on this board: it has no business profile.ALDR stays open.'));
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search ticker or name' }), { target: { value: 'alder' } });
    await waitFor(() => expect(names(container)).toContain('1 names'));
    choose(picker(), 'BRIO');
    await waitFor(() => expect(notices(container)).toContain('BRIO is hidden by your filters.ALDR stays open.'));
  });

  it('Enter takes the exact ticker, never a name that only holds its letters (SH16)', async () => {
    const { container } = open({ '/api/settings/tickers': answer({ tickers: [{ ticker: 'AL', name: 'Another' }, ...sample.data.companies] }) });
    await drawn(container);
    fireEvent.focus(picker());
    fireEvent.change(picker(), { target: { value: 'al' } });
    const first = () => within(container.querySelector('[data-rc="rel-pick"]') as HTMLElement).getAllByRole('option')[0].textContent;
    await waitFor(() => expect(first()).toBe('ALAnother · not on this board'));
    fireEvent.keyDown(picker(), { key: 'Enter' });
    await waitFor(() => expect(notices(container)).toContain('AL is not on this board'));
    await settled('ALDR');
  });

  it('comes back with a saved view: the company, the open fold and the sort', async () => {
    const view = { focal: 'ALDR', allPeers: true, sort: { key: 'd5', direction: 'desc' } };
    const { container } = open({ '/views/module_relatedness': answer({ ok: true, views: { Mine: { v: 1, screen: view } } }) });
    await drawn(container);
    choose(picker(), 'BRIO');
    await drawn(container, 2);
    fireEvent.click(await screen.findByRole('menuitemradio', { name: 'Mine', hidden: true }));
    await drawn(container, 12);
    expect(rows(container)[0]).toBe('MOSS');
  });
});

describe('the shared filters on this board', () => {
  const MENUS = [
    ['Index', 'they are names on this board that pass your other filters', 'Russell 2000', '8'],
    ['Market cap', 'Latest market value', 'Small $300M – 2B', '2'],
    ['Sector', 'Up to four GICS levels', 'Technologysector', '7'],
    ['Earnings', 'by calendar week', 'In 1 wk · W53 (from Dec 28)', '1'],
  ];
  it.each(MENUS)('%s: a count on each choice, its (i) text, and the list follows the pick (RE3, SH13)', async (label, about, choice, count) => {
    const { container } = open();
    await drawn(container);
    fireEvent.click(screen.getByRole('button', { name: `About ${label}` }));
    expect(container.querySelector('.rc-filter-about')?.textContent).toContain(about);
    fireEvent.click(container.querySelector(`.rc-filter[aria-label^="${label}:"]`) as Element);
    const menu = () => container.querySelector('[data-rc="filter-menu"]') as HTMLElement;
    const row = () => [...menu().querySelectorAll('button, label')].find((el) => el.textContent?.trim() === `${choice}${count}`) as HTMLElement | undefined;
    if (row() === undefined) for (const f of menu().querySelectorAll('[data-key^="family:"]')) if (row() === undefined) fireEvent.click(f);
    fireEvent.click(row()?.querySelector('input') ?? (row() as HTMLElement));
    if (label === 'Market cap') fireEvent.click(within(menu()).getByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(names(container)).toContain(`${count} names; 1 filter is on`));
  });

  it('there is no Theme here, and one kept from another board neither filters nor is lost (RE3)', async () => {
    keep({ theme: { key: 't1', label: 'Chips', level: 1 } });
    const { container } = open();
    await drawn(container);
    expect(container.querySelector('.rc-filter[aria-label^="Theme"]')).toBeNull();
    expect(names(container)).toContain('13 names; no filter is on');
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search ticker or name' }), { target: { value: 'dune' } });
    await settled('DUNE');
    fireEvent.click(screen.getByRole('button', { name: 'Reset all' }));
    await waitFor(() => expect(names(container)).toContain('13 names; no filter is on'));
    expect(window.localStorage.getItem(SHARED_KEY)).toContain('"key":"t1"');
  });

  it('a filter that hides the open company moves to the first that passes; the peer list is never filtered (RE3)', async () => {
    keep({ gics: { key: 'Financial Services', label: 'Financial Services', level: 1 } });
    const { container } = open();
    await settled('BRIO');
    await drawn(container, 2);
    expect(rows(container)).toEqual(['ALDR', 'JUNO']);
    fireEvent.click(screen.getByRole('button', { name: 'Reset all' }));
    await waitFor(() => expect(names(container)).toContain('13 names; no filter is on'));
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search ticker or name' }), { target: { value: 'zzz' } });
    await waitFor(() => expect(notices(container)).toBe('No companies match the current filters.'));
  });

  it('are kept from the other boards and in the address, and can be this board alone (SH14, SH15)', async () => {
    keep({ gics: { key: 'Utilities', label: 'Utilities', level: 1 } });
    const { container } = open();
    await drawn(container);
    expect(container.querySelector('.rc-filter-notes')?.textContent).toBe('Saved sector “Utilities” has no names on this board, so it was cleared.');
    act(() => void window.dispatchEvent(new StorageEvent('storage', { key: SHARED_KEY, newValue: JSON.stringify({ index: 'S&P 500' }) })));
    await waitFor(() => expect(names(container)).toContain('5 names; 1 filter is on'));
    fireEvent.click(screen.getByRole('button', { name: 'Reset all' }));
    await waitFor(() => expect(names(container)).toContain('13 names; no filter is on'));
    expect(decodeURIComponent(window.location.hash)).toContain('"index":"all"');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Same filters on every board' }));
    expect(window.localStorage.getItem(`${SHARED_KEY}.module_relatedness`)).not.toBeNull();
  });
});

describe('the watch lists', () => {
  it('open from the tile of the company and of each peer: a count, two groups, a refusal in words, Escape closes (RE4, RE6, SH12)', async () => {
    const { container } = open({ '/tick/BRIO': answer({ ok: false, error: 'the job owns this list' }, 409) });
    await drawn(container);
    await waitFor(() => expect(container.querySelector('[data-rc="rel-focal"] .rc-symbol-count')?.textContent).toBe('1'));
    expect(container.querySelector('.rc-rel .rc-tr:nth-child(2) > :first-child [data-rc="symbol-tile"]')).toBeTruthy(); // left of the name
    fireEvent.click(screen.getByRole('button', { name: 'BRIO — watch lists' }));
    expect([...container.querySelectorAll('.rc-sheet-group')].map((g) => g.textContent)).toEqual(['Your lists', 'Read by the jobs']);
    expect(screen.getAllByRole('menuitemcheckbox').map((i) => i.textContent)).toEqual(['Core1', 'Job list0']);
    expect(screen.getByRole('menuitem', { name: 'Open Watch lists' })).toBeTruthy();
    await act(async () => fireEvent.click(screen.getAllByRole('menuitemcheckbox')[1]));
    await waitFor(() => expect(container.querySelector('[data-rc="watch-refused"]')?.textContent).toBe('Not changed: the job owns this list'));
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    await waitFor(() => expect(container.querySelector('[data-rc="watchlist-sheet"]')).toBeNull());
  });
});
