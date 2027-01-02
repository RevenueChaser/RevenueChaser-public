/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { forgetTickerNames } from '../components/tickers';
import sample from './lists.sample.json';
import ListScreen, { type ListBoard } from './ListScreen';

/** The two lists of companies against a door that answers from here, with the invented runs of `lists.sample.json`, which
 * `app/tests/list_rows.py` writes. */
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
type Route = [when: RegExp, body: unknown, status?: number];
const ROUTES: Route[] = [
  [/\/api\/on-boards\/v2$/, sample.boards],
  [/\/api\/volatility\/v2$/, sample.volatility],
  [/\/api\/watchlists$/, { ok: true, lists: [{ id: 'core', name: 'Core', group: 'Your lists', count: 2, tickers: ['NWND', 'WDGV'] }] }],
  [/\/api\/settings\/tickers$/, { tickers: [] }],
];

let routes: Route[];
function open(board: ListBoard, address = '', more: Route[] = []) {
  window.history.replaceState(null, '', `/?view=board&board=${board}&now=2026-12-23T09:00:00Z${address}`);
  routes = [...more, ...ROUTES];
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET', body: init?.body });
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  return { ...render(<ListScreen board={board} />), calls };
}
const rowsOf = () => [...document.querySelectorAll('.rc-ls .rc-tr:not(.rc-tr-head)')] as HTMLElement[];
const tickers = () => rowsOf().map((r) => r.querySelector('.rc-td-figure')?.textContent);
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const ready = () => waitFor(() => expect(rowsOf().length).toBeGreaterThan(0));

beforeEach(() => {
  window.localStorage.clear();
  forgetTickerNames();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('On several boards: how many boards, each one with its reason, and what each board gave', async () => {
  const { calls } = open('module_on_boards');
  await ready();
  expect(tickers()).toEqual(sample.boards.rows.map((r) => r.t));
  const nwnd = rowsOf()[tickers().indexOf('NWND')].textContent;
  for (const said of ['4 of 5', 'Rule of 40, Quality', 'Balanced', 'Aligned', 'Minervini +3', '$12.4B', '14 Jan', 'in 22 days']) expect(nwnd).toContain(said);
  expect(screen.getByText('Minervini +3').closest('[title]')?.getAttribute('title')).toBe('Minervini, Weinstein, Qullamaggie, Back over 50-day');
  const strip = document.querySelector('[data-rc="list-strip"]');
  expect(strip?.querySelectorAll('[data-rc="tile"]')).toHaveLength(5);
  expect(strip?.querySelector('[data-tone="warn"]')?.textContent).toBe('Lifecycle311 Dec, older than the others');
  expect(document.body.textContent).toContain('Not tested: whether companies on several boards do better has not been measured.');
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

it('the picks leave rows out, stand in the address, and come back from it', async () => {
  open('module_on_boards');
  await ready();
  press('3 or more');
  await waitFor(() => expect(tickers()).toEqual(['FABK', 'NWND', 'TLSP']));
  await waitFor(() => expect(window.location.search).toContain('tab=3'));
  press('2 or more boards');
  press('Figures and price');
  await waitFor(() => expect(tickers()).toHaveLength(7));
  expect(tickers()).not.toContain('LTWR');
  await waitFor(() => expect(window.location.search).not.toContain('tab='));
  cleanup();
  open('module_on_boards', '&page=both&list=core&query=wood');
  await waitFor(() => expect(tickers()).toEqual(['WDGV']));
  cleanup();
  open('module_on_boards', '&tab=4&query=zzz');
  await screen.findByText('No company fits these choices.');
});

it('a board that has not run or cannot be read says so on its own tile, and the others stand', async () => {
  open('module_on_boards', '', [[/on-boards/, sample.broken]]);
  await ready();
  const strip = document.querySelector('[data-rc="list-strip"]')?.textContent;
  expect(strip).toContain('written by another version');
  expect(strip).toContain('Lifecycle—has not run yet');
  expect(rowsOf()[0].textContent).toContain('3 of 3');
});

it('Volatility: the rank on a scale of 100, a dash where there is none, and the day of an older figure', async () => {
  open('module_volatility');
  await ready();
  expect(tickers().slice(0, 3)).toEqual(['ADVW', 'CNTS', 'NWND']);
  expect((screen.getByRole('progressbar', { name: 'IV rank 74 of 100' }) as HTMLProgressElement).value).toBeCloseTo(73.68, 1);
  const line = (t: string) => rowsOf()[tickers().indexOf(t)];
  expect(line('GRPH').textContent).toContain('47.0%18 Dec');
  expect(line('PRSW').querySelector('progress')).toBeNull();
  expect(line('MRGS').querySelectorAll('.rc-ls-none')).toHaveLength(2);
  press('Rank 20 or less');
  await waitFor(() => expect(tickers()).toEqual(['FABK', 'TLSP', 'LTWR']));
  press('No report in 30 days');
  press('Rank 80 or more');
  await screen.findByText('No company fits these choices.');
});

it('a fund without a report date stays where no report is asked for', async () => {
  open('module_volatility', '&page=none');
  await ready();
  expect(tickers()).toContain('QIDX');
  expect(tickers()).not.toContain('NWND');
});

it('a header sorts the list, missing figures last, and the address keeps it', async () => {
  open('module_volatility');
  await ready();
  press(/^IV less realized/);
  await waitFor(() => expect(window.location.search).toContain('sort=gap'));
  expect(tickers()[0]).toBe('ADVW');
  expect(tickers().at(-1)).toBe('MRGS');
});

it('a row opens the company, and its tile the watch lists', async () => {
  open('module_volatility');
  await ready();
  const nwnd = rowsOf()[2];
  fireEvent.click(nwnd.querySelector('.rc-td button') as HTMLElement);
  expect((await screen.findByRole('menuitemcheckbox', { name: /Core/ })).getAttribute('aria-checked')).toBe('true');
  expect(window.location.search).toContain('board=module_volatility');
  fireEvent.click(nwnd);
  expect(window.location.search).toBe('?view=ticker&ticker=NWND');
});

it('nothing stored is said; a failed read keeps the rows, and REFRESH asks again', async () => {
  open('module_volatility', '', [[/volatility/, sample.empty]]);
  await screen.findByText('No option volatility is stored yet.');
  cleanup();
  const LOCKED = { ok: false, message: 'The store is locked by the builder.', remedy: 'Try again in a minute.' };
  open('module_volatility', '', [[/volatility/, LOCKED, 503]]);
  await screen.findByText(/The list did not load \(The store is locked by the builder\. Try again in a minute\)/);
  routes = ROUTES;
  press('REFRESH');
  await ready();
  routes = [[/volatility/, LOCKED, 503], ...ROUTES];
  await waitFor(() => expect(screen.queryByText(/did not load/)).toBeNull());
  press('REFRESH');
  await screen.findByText(/The rows below were read before/);
  expect(rowsOf()).toHaveLength(12);
});

it('SAVE keeps every pick', async () => {
  const { calls } = open('module_volatility', '&tab=high&list=core');
  await ready();
  press('SAVE');
  fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'high' } });
  fireEvent.click(screen.getAllByRole('button', { name: /^save$/i }).at(-1) as HTMLElement);
  await waitFor(() => expect(calls.some((c) => c.url.endsWith('/save'))).toBe(true));
  expect(JSON.parse(String(calls.find((c) => c.url.endsWith('/save'))?.body))).toEqual({ name: 'high', view: { v: 1, screen: { tab: 'high', page: 'all', list: 'core', query: '', sort: null } } });
});
