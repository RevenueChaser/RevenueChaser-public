/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { forgetTickerNames } from '../components/tickers';
import sample from './leaps.sample.json';
import LeapsScreen from './LeapsScreen';

/** The LEAPS screen against a door that answers from here, with the invented sessions of `leaps.sample.json`. */
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
type Route = [when: RegExp, body: unknown, status?: number];
const ROUTES: Route[] = [
  [/\/api\/leaps\/v2\?session=2026-11-30$/, sample.uw],
  [/\/api\/leaps\/v2/, sample.newest],
  [/\/api\/watchlists$/, { ok: true, lists: [{ id: 'core', name: 'Core', group: 'Your lists', count: 2, tickers: ['AAPL', 'SPY'] }] }],
  [/\/api\/settings\/tickers$/, { tickers: [] }],
];
const LOCKED = { ok: false, error: 'store_locked', message: 'The store is locked by the builder.', remedy: 'Try again in a minute.' };

let routes: Route[];
function open(address = '', more: Route[] = []) {
  window.history.replaceState(null, '', `/?view=board&board=module_leaps&now=2026-12-23T22:00:00Z${address}`);
  routes = [...more, ...ROUTES];
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET', body: init?.body });
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  return { ...render(<LeapsScreen />), calls };
}
const lines = () => [...document.querySelectorAll('.rc-lp .rc-tr:not(.rc-tr-head)')].map((r) => r.textContent ?? '');
const heads = () => [...document.querySelectorAll('.rc-lp .rc-th-cell')].map((r) => r.textContent ?? '');
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const pick = (label: string, value: string) => fireEvent.change(screen.getByRole('combobox', { name: label }), { target: { value } });
const ready = () => waitFor(() => expect(lines().length).toBeGreaterThan(0));

beforeEach(() => {
  window.localStorage.clear();
  forgetTickerNames();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('the head: how far the collecting is, each session with its size and source, and another one read when picked (LE1)', async () => {
  const { calls } = open();
  await ready();
  expect(screen.getByRole('progressbar', { name: '1 of 20 sessions stored' })).toBeTruthy();
  expect(screen.getByText('1 / 20 sessions')).toBeTruthy();
  expect(document.body.textContent).toContain('183+ days · every contract with volume · every name');
  expect([...document.querySelectorAll('select[aria-label="Session"] option')].map((o) => o.textContent)).toEqual(['Tue 22 Dec 2026 · 13 contracts · IBKR', 'Mon 30 Nov 2026 · 4 contracts · UW']);
  expect(window.location.search).not.toContain('session=');
  pick('Session', '2026-11-30');
  await waitFor(() => expect(heads().join()).toContain('At ask'));
  expect(calls.filter((c) => c.url.startsWith('/api/leaps/')).map((c) => c.url)).toEqual(['/api/leaps/v2', '/api/leaps/v2?session=2026-11-30']);
  // The address is written in an effect after that render, so it may come a moment later.
  await waitFor(() => expect(window.location.search).toContain('session=2026-11-30'));
  // The whole of v1's answer to a finished but untested collecting.
  cleanup();
  open('', [[/\/api\/leaps\//, { ...sample.newest, collecting: false, stored: 21 }]]);
  await screen.findByText('21 sessions stored, not tested yet: raw numbers only.');
});

it('three views with their columns; a row says why it has no share, and its flags (LE2, LE4)', async () => {
  open('&session=2026-11-30');
  await ready();
  expect(heads().map((h) => h.replace(/[^A-Za-z.(): ·-].*$/, ''))).toEqual(['Contract', 'Premium', 'Opened share', 'Volume', 'Open interestChange', 'At ask', 'At bid', 'Multi-leg', 'Flags']);
  expect(screen.getByRole('img', { name: 'Opened share +0.76 on a scale from minus 1 to plus 1' })).toBeTruthy();
  expect(screen.getByText('Stale: read did not match').closest('[title]')?.getAttribute('title')).toContain('the next-morning read did not line up');
  press('Names');
  await waitFor(() => expect(lines()[1]).toContain('Calls $4.3M · Puts $51k'));
  press('Prints');
  await waitFor(() => expect(lines()).toHaveLength(2));
  expect(lines()[0]).toContain('$2.1M');
  press('$100k and up');
  await waitFor(() => expect(lines()).toHaveLength(3));
  cleanup();
  open();
  await ready();
  expect(screen.getByText('Beyond ±1')).toBeTruthy();
  expect(screen.getByText('Possible roll ↔ C320 Jan 2028')).toBeTruthy();
  for (const why of ['Read next evening', 'Stale: not read in time', 'Missing from next read', 'No volume: no share', 'Open interest not read']) expect(screen.getByText(why)).toBeTruthy();
  expect(screen.queryByText('?')).toBeNull();
});

it('product, side, leveraged funds, my lists and the search narrow the rows and stand in the address (LE3)', async () => {
  open();
  await ready();
  press('Puts');
  await waitFor(() => expect(lines()).toHaveLength(3));
  press('Calls and puts');
  press(/^ETFs/);
  await waitFor(() => expect(lines()).toHaveLength(2));
  press('Leveraged funds shown');
  await waitFor(() => expect(lines()).toHaveLength(3));
  pick('My lists', 'core');
  await waitFor(() => expect(lines()).toHaveLength(2));
  await waitFor(() => expect(new URLSearchParams(window.location.search).get('list')).toBe('core'));
  const q = new URLSearchParams(window.location.search);
  expect([q.get('product'), q.get('leveraged'), q.get('list'), q.get('side')]).toEqual(['etfs', 'true', 'core', null]);
  pick('My lists', '');
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search a ticker' }), { target: { value: ' vix' } });
  await waitFor(() => expect(lines()).toHaveLength(1));
  expect(screen.getByRole('button', { name: /^Index 1/ }).getAttribute('aria-pressed')).toBe('true');
  // Cleared, it stays in the group it moved to, as v1 does.
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search a ticker' }), { target: { value: '' } });
  await waitFor(() => expect(screen.getByRole('button', { name: /^Index \d/ }).getAttribute('aria-pressed')).toBe('true'));
  // A sort by the change ranks the largest rise first.
  press(/^Stocks/);
  press('Sort by the change in open interest, the largest rise first');
  await waitFor(() => expect(lines()[0]).toContain('+8,920'));
  await waitFor(() => expect(window.location.search).toContain('sort=chg'));
});

it("no row, the index button and v1's help (LE5, SH11)", async () => {
  open();
  await ready();
  press(/^Index products/);
  await waitFor(() => expect(lines().join()).toContain('VIX'));
  expect(screen.queryByRole('button', { name: /^Index products/ })).toBeNull();
  press('Prints');
  await screen.findByText(/^Prints came from Unusual Whales and end with its last session/);
  const help = document.querySelector('[data-rc="leaps-help"]');
  expect(help?.querySelector('summary')?.textContent).toBe('What am I looking at?');
  expect(help?.querySelectorAll('p')).toHaveLength(sample.newest.help.length);
  expect(help?.textContent).toContain('There is no Fetch on this tab');
});

it("a name's button opens its contracts (LE6)", async () => {
  open('&tab=names');
  await ready();
  press('AAPL ›');
  await waitFor(() => expect(lines()).toHaveLength(3));
  expect(lines().every((t) => t.includes('AAPL'))).toBe(true);
  expect((screen.getByRole('searchbox', { name: 'Search a ticker' }) as HTMLInputElement).value).toBe('AAPL');
});

it('the count strip follows the rows and names the source (LE7)', async () => {
  open();
  await ready();
  const strip = () => document.querySelector('[data-rc="leaps-counts"]')?.textContent;
  expect(strip()).toBe('8 contracts3 names5 matched1 waiting for open interest2 stale or missingSource: IBKR, read each evening');
  press('Puts');
  await waitFor(() => expect(strip()).toContain('3 contracts3 names'));
});

it('a locked store: says why and what to do, and REFRESH reads again while the rows stay (SH9a)', async () => {
  const { calls } = open('', [[/\/api\/leaps\//, LOCKED, 503]]);
  await screen.findByText(/The store is locked by the builder\. Try again in a minute/);
  routes = ROUTES;
  press('REFRESH');
  await ready();
  routes = [[/\/api\/leaps\//, LOCKED, 503], ...ROUTES];
  press('REFRESH');
  await screen.findByText(/The rows below were read before/);
  expect(lines()).toHaveLength(8);
  // A session that could not be read is read again when it is picked again.
  const asked = () => calls.filter((c) => c.url === '/api/leaps/v2?session=2026-11-30').length;
  pick('Session', '2026-11-30');
  await waitFor(() => expect(asked()).toBe(1));
  await screen.findByText(/The rows below were read before/);
  routes = ROUTES;
  pick('Session', '2026-11-30');
  await waitFor(() => expect(heads().join()).toContain('At ask'));
  expect(asked()).toBe(2);
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

it("no session stored yet: v1's sentence and its hint (SH9c)", async () => {
  open('', [[/\/api\/leaps\//, sample.nothing]]);
  await screen.findByText('No data yet: the first session is still being collected.');
  expect(document.body.textContent).toContain('The first session appears once that read has run.');
  expect(lines()).toHaveLength(0);
});

it('the watch lists open from the tile left of the ticker, ticked where the name is on one (SH12)', async () => {
  const { calls } = open('', [[/tick/, { ok: true, on: true }]]);
  await ready();
  const tile = document.querySelector('.rc-lp .rc-tr:not(.rc-tr-head) .rc-td') as HTMLElement;
  fireEvent.click(tile.querySelector('button') as HTMLElement);
  const core = await screen.findByRole('menuitemcheckbox', { name: /Core/ });
  expect(core.getAttribute('aria-checked')).toBe('true');
  fireEvent.click(core);
  await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.url === '/api/watchlists/core/tick/AAPL')).toBe(true));
});

it('SAVE keeps every pick but the session', async () => {
  const { calls } = open('&session=2026-11-30&tab=names&side=C');
  await ready();
  press('SAVE');
  fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'calls' } });
  fireEvent.click(screen.getAllByRole('button', { name: /^save$/i }).at(-1) as HTMLElement);
  await waitFor(() => expect(calls.some((c) => c.url.endsWith('/save'))).toBe(true));
  expect(JSON.parse(String(calls.find((c) => c.url.endsWith('/save'))?.body))).toEqual({ name: 'calls', view: { v: 1, screen: { tab: 'names', side: 'C', leveraged: false, query: '', sort: null } } });
});
