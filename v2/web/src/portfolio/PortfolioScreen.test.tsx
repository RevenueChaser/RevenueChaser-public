/** @vitest-environment jsdom */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { loadMarks } from '../components/marks';
import { chartOf, count, largest, money, nextExpiry, ordered, share, symbolsOf, within as days, type Held, type Position } from './data';
import sample from './portfolio.sample.json';
import PortfolioScreen from './PortfolioScreen';

/** The Portfolio screen against a door that answers from here, with the invented report of `portfolio.sample.json`. No
 * account, holding or amount in it is anybody's. */
const HELD = sample as unknown as Held;
const NOW = Date.parse('2026-12-24T09:20:00Z');
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);

function open(answer: unknown = sample, status = 200) {
  window.history.replaceState(null, '', '/?view=board&board=module_portfolio&now=2026-12-24T09:20:00Z');
  const calls: Array<{ url: string; method: string }> = [];
  const next = { answer, status };
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET' });
    if (/\/api\/portfolio\/v2/.test(url)) return json(next.answer, next.status);
    return json({ ok: true, lists: [] });
  }));
  return { ...render(<PortfolioScreen />), calls, next };
}
const table = () => screen.findByRole('table', { name: 'Positions' });
const names = (t: HTMLElement) => [...t.querySelectorAll('tbody th b')].map((b) => b.textContent);
const row = (t: HTMLElement, name: string) => [...t.querySelectorAll('tbody tr')].find((r) => r.querySelector('b')?.textContent === name) as HTMLElement;
const cells = (r: HTMLElement) => [...r.querySelectorAll('td')].map((c) => c.textContent);
const reads = (calls: Array<{ url: string }>) => calls.map((c) => c.url).filter((u) => u.startsWith('/api/portfolio'));

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

it('the five figures of the report, each with what it is compared to (KPF1)', async () => {
  const { container } = open();
  await table();
  const tiles = [...container.querySelectorAll('.rc-tile')].map((t) => [...t.children].map((c) => c.textContent));
  expect(tiles).toEqual([
    ['Account value', '€147,272', '+€1,956 since 22 Dec, deposits included'],
    ['Cash', '€15,120', '10.3% of the account'],
    ['Unrealised profit / loss', '+€22,873', '+18.2% on its cost'],
    ['Largest position', '23.0%', 'NVDA'],
    ['Next option expiry', '22 days', 'NVDA 200 Call · 15 Jan 2027'],
  ]);
  expect(container.querySelector('[data-rc="panel-footer"]')?.textContent).toBe('IBKR Flex report · as of 23 Dec · 1d ago · read 08:55');
});

it('the positions, the largest first, an option under its share, a short where its size puts it (KPF2)', async () => {
  open();
  const t = await table();
  expect(names(t)).toEqual(['NVDA', '200 Call · 15 Jan 2027', 'VOO', 'MSFT', 'BRK-B', 'ASML HOLDING NV', 'SPX 6,400 Put · 19 Mar 2027', 'US TREASURY 4 1/4 11/15/34', 'TSLA']);
  expect(cells(row(t, 'NVDA'))).toEqual(['200+20 since Tue 22 Dec', '$121.30', '$188.40', '$37,68023.0%', '+$13,420+55.3%', '24 Feb 2027', 'Fundamentals, Swing Potential, Asymmetric Growth']);
  expect(cells(row(t, 'ASML HOLDING NV'))).toEqual(['12', '€702.00', '€905.40', '€10,8657.4%', '+€2,441+29.0%', '—', '—']);
  expect(cells(row(t, 'TSLA')).slice(0, 5)).toEqual(['-15', '$455.00', '$412.00', '-$6,180-3.8%', '+$645+9.5%']);
  expect(row(t, 'NVDA').querySelector('small')?.textContent).toBe('NVIDIA Corporation · Technology');
  expect(row(t, '200 Call · 15 Jan 2027').textContent).toContain('Option · 22 days left');
});

it('a press on a header sorts, a second one turns it round, and an option stays under its share (KPF2)', async () => {
  open();
  const t = await table();
  fireEvent.click(within(t).getByRole('button', { name: 'Sort by profit or loss in percent' }));
  expect(names(t).slice(0, 3)).toEqual(['NVDA', '200 Call · 15 Jan 2027', 'ASML HOLDING NV']);
  fireEvent.click(within(t).getByRole('button', { name: 'Sort by profit or loss in percent' }));
  expect(names(t)[0]).toBe('SPX 6,400 Put · 19 Mar 2027');
  fireEvent.click(within(t).getByRole('button', { name: 'Sort by Next report' }));
  expect(names(t).slice(0, 2)).toEqual(['NVDA', '200 Call · 15 Jan 2027']);
  expect(names(t).slice(-1)).toEqual(['US TREASURY 4 1/4 11/15/34']);
  expect(within(t).getAllByRole('columnheader').filter((h) => h.getAttribute('aria-sort') !== null).map((h) => h.getAttribute('aria-sort'))).toEqual(['descending']);
});

it('the tile left of the ticker opens the watch lists; what has no ticker of ours has no tile (KPF3)', async () => {
  open();
  const t = await table();
  const tile = within(row(t, 'NVDA')).getByRole('button', { name: 'NVDA — watch lists' });
  expect(tile.compareDocumentPosition(row(t, 'NVDA').querySelector('b') as Element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  for (const name of ['ASML HOLDING NV', 'US TREASURY 4 1/4 11/15/34', '200 Call · 15 Jan 2027']) expect(row(t, name).querySelector('button')).toBeNull();
  fireEvent.click(tile);
  await waitFor(() => expect(document.querySelector('[data-rc="watchlist-sheet"]')).toBeTruthy());
});

it('the shares by sector, cash in them, and the cash of each currency (KPF4)', async () => {
  open();
  await table();
  const lines = (name: string) => [...screen.getByRole('table', { name }).querySelectorAll('tr')].map((r) => [...r.children].map((c) => c.textContent).filter(Boolean));
  expect(lines('By sector')[0]).toEqual(['Technology', '39.5%', '€58,214']);
  expect(lines('By sector')).toContainEqual(['Cash', '10.3%', '€15,120']);
  expect(lines('By sector')).toContainEqual(['Consumer Discretionary', '-3.8%', '-€5,562']);
  expect(lines('Cash by currency')).toEqual([['EUR', '€6,120.25'], ['USD', '$10,000.17']]);
});

it('says what is wrong with the report in one place, and nothing when nothing is (KPF5)', async () => {
  const { container } = open();
  await table();
  expect(container.querySelector('[data-rc="notice"]')).toBeNull();
  const said = ['The IBKR key ends in 12 days. Make a new one.', 'A newer report should be here by now.'];
  const other = open({ ...sample, warnings: said });
  await waitFor(() => expect([...other.container.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent)).toEqual([said.join(' ')]));
});

it('without a key it waits and shows no figure (KPF5, SH9b)', async () => {
  const { container } = open({ ok: true, state: 'no_key', message: 'Waiting for the IBKR key.', warnings: [], accounts: [] });
  expect((await screen.findByText('Waiting for the IBKR key.')).closest('[data-rc="notice"]')).toBeTruthy();
  expect(container.querySelectorAll('[data-rc="notice"]')).toHaveLength(1);
  expect(container.querySelector('.rc-tile, table, canvas')).toBeNull();
});

it('before the first report it still says when the key ends (KPF5)', async () => {
  const { container } = open({ ok: true, state: 'empty', message: 'Waiting for the first report.', warnings: ['The IBKR key ends in 12 days. Make a new one.'], accounts: [] });
  await screen.findByText('Waiting for the first report.');
  expect([...container.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent)).toEqual(['Waiting for the first report.', 'The IBKR key ends in 12 days. Make a new one.']);
});

it('REFRESH reads again and starts nothing; a store that cannot be read says so and the figures stay (KPF6, SH9a)', async () => {
  const { calls, next } = open();
  await table();
  Object.assign(next, { answer: { ok: false, error: 'store_locked', message: 'The store is locked by the builder.', remedy: 'Try again in a minute.' }, status: 503 });
  fireEvent.click(screen.getByRole('button', { name: 'REFRESH' }));
  await screen.findByText(/could not be read now \(The store is locked by the builder\. Try again in a minute\)/);
  expect(names(await table())).toHaveLength(9);
  expect(reads(calls)).toEqual(['/api/portfolio/v2', '/api/portfolio/v2']);
  expect(calls.filter((c) => c.method !== 'GET')).toEqual([]);
});

it('names no holding in any request: every tile is the monogram, also where a mark is held (KPF7)', async () => {
  vi.stubGlobal('fetch', vi.fn(() => json({ NVDA: 'v1', MSFT: 'v1' })));
  await act(loadMarks);
  const { calls } = open();
  const t = await table();
  expect(t.querySelector('img')).toBeNull();
  expect(t.querySelector('.rc-symbol-letters')?.textContent).toBe('NV');
  expect(calls.filter((c) => /NVDA|MSFT/.test(c.url))).toEqual([]);
  vi.stubGlobal('fetch', vi.fn(() => json({})));
  await act(loadMarks);
});

it('another login gets the refusal and nothing else (KPF7)', async () => {
  const { container } = open({ ok: false, error: "This board opens with its owner's login only." }, 403);
  await screen.findByText("This board opens with its owner's login only");
  expect(container.querySelector('.rc-tile, table')).toBeNull();
});

it('leaves nothing in the address or the browser, and keeps no saved view (KPF7)', async () => {
  const { calls } = open();
  const t = await table();
  const before = window.location.href;
  fireEvent.click(within(t).getByRole('button', { name: 'Sort by Value' }));
  fireEvent.click(screen.getByRole('button', { name: '3M' }));
  expect(window.location.href).toBe(before);
  const kept = JSON.stringify({ ...window.localStorage }) + JSON.stringify({ ...window.sessionStorage });
  for (const word of ['NVDA', '147', '789']) expect(kept).not.toContain(word);
  expect(screen.getByRole('button', { name: 'SAVE' }).getAttribute('title')).toBe('This board keeps no saved views');
  expect(calls.filter((c) => c.url.includes('/settings/views/'))).toEqual([]);
});

it('a press on a ticker opens its page, and the address left behind names no holding (KPF7, KPF9)', async () => {
  open();
  const t = await table();
  const before = window.location.href;
  expect(within(row(t, '200 Call · 15 Jan 2027')).queryByRole('button')).toBeNull();
  const left = vi.spyOn(window.history, 'replaceState');
  fireEvent.click(within(row(t, 'NVDA')).getByRole('button', { name: 'NVDA' }));
  expect(window.location.search).toBe('?view=ticker&ticker=NVDA');
  expect(left).not.toHaveBeenCalled();
  left.mockRestore();
  window.history.replaceState(null, '', before);
});

it('two accounts are picked one at a time (KPF8)', async () => {
  const accounts = [{ name: '…456', base: 'USD' }, { name: '…789', base: 'EUR' }];
  const { calls } = open({ ...sample, accounts });
  await table();
  fireEvent.click(screen.getByRole('button', { name: '…789' }));
  await waitFor(() => expect(reads(calls)).toEqual(['/api/portfolio/v2', '/api/portfolio/v2?account=1']));
});

it('the value line counts its range back from the newest day and says what it is not', () => {
  const values = ['2025-12-31', '2026-02-27', '2026-02-28', '2026-03-31'].map((d, i) => ({ d, v: 100 + i }));
  expect(days(values, '1M').map((v) => v.d)).toEqual(['2026-02-28', '2026-03-31']);
  expect(days(values, '3M').map((v) => v.d)).toEqual(values.map((v) => v.d));
  expect(days([], '1Y')).toEqual([]);
  const body = chartOf({ ...HELD, values }, '1M', '€', NOW);
  expect(body.method).toBe("IBKR's own value of each day. Deposits and withdrawals are in it. +€1 since 28 Feb.");
  expect(body.series).toEqual([{ name: 'Account value', c: [102, 103] }]);
});

it('figures: a sign stands before the currency, nothing is minus zero, two dollars get their letters', () => {
  expect([money(-1234.5, '$'), money(12, '€', { signed: true }), money(-0.2, '$'), money(null, '$')]).toEqual(['-$1,235', '+€12', '$0', '—']);
  expect([share(-0.0004), share(0.1234, true), share(null), count(0.12345), count(-15, true)]).toEqual(['0.0%', '+12.3%', '—', '0.1235', '-15']);
  const both = symbolsOf({ ...HELD, base: 'USD', currencies: [{ currency: 'CAD', amount: 1 }, { currency: 'CHF', amount: 1 }], positions: [] });
  expect([both('USD'), both('CAD'), both('CHF')]).toEqual(['US$', 'C$', 'CHF ']);
});

it('an account without positions or options has no largest one and no expiry; a past expiry is not the next', () => {
  expect([largest([]), nextExpiry([], NOW), ordered([], { key: 'name', direction: 'asc' })]).toEqual([null, null, []]);
  const option = HELD.positions.find((p) => p.expiry !== null) as Position;
  expect(nextExpiry([{ ...option, expiry: '2026-12-23' }], NOW)).toBeNull();
  expect(nextExpiry([{ ...option, expiry: '2026-12-24' }], NOW)?.expiry).toBe('2026-12-24');
});
