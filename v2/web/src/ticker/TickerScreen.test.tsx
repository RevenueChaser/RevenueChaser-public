/** @vitest-environment jsdom */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import type { Answer as Financials } from '../financials/data';
import financials from '../financials/financials.sample.json';
import news from '../news/news.sample.json';
import type { Answer } from './data';
import file from './ticker.sample.json';
import TickerScreen from './TickerScreen';

/** The ticker page against a door that answers from here. `ticker.sample.json` is what the route itself answers for the
 * invented companies (`app/tests/company_rows.py` `web_sample`). */
const sample = file as unknown as Record<'full' | 'alone' | 'turnaround' | 'unknown' | 'broken', Answer>;
type Route = [when: RegExp, body: unknown, status?: number];
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
const models = { ...(financials.nord as unknown as Financials), ok: true };
const ROUTES: Route[] = [
  ...Object.entries({ NWND: sample.full, LONE: sample.alone, INTC: sample.turnaround, ZZZZ: sample.unknown }).map(([t, body]): Route => [new RegExp(`/api/company/v2\\?ticker=${t}(&refresh=1)?$`), body]),
  [/\/api\/financials\/v2\?ticker=/, models],
  [/\/api\/news\/ticker\//, { ok: true, ...news.stock.AAAA }],
  [/\/api\/news\/call\//, { ok: true, card: news.call.AAAA }],
  [/\/api\/watchlists$/, { ok: true, lists: [{ id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['NWND'] }] }],
];

function open(address = 'ticker=NWND', more: Route[] = []) {
  window.history.replaceState(null, '', `/?view=ticker&now=2026-12-23T09:00:00Z&${address}`);
  const calls: Array<{ url: string; method: string }> = [];
  const routes = [...more, ...ROUTES];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: String(url).replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET' });
    const hit = routes.find(([when]) => when.test(String(url)));
    return hit === undefined ? json({}, 404) : json(hit[1], hit[2]);
  }));
  return { ...render(<TickerScreen />), calls };
}
const part = (name: string) => document.querySelector(`[data-rc="${name}"]`);
const card = (board: string) => document.querySelector<HTMLElement>(`.rc-tk-card[data-board="${board}"]`);
const settled = (ticker = 'NWND') => waitFor(() => expect(part('ticker-head')?.textContent).toContain(ticker));
const own = (calls: Array<{ url: string }>) => calls.map((c) => c.url).filter((u) => /company|financials|news|watchlists/.test(u));

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

it('one company on one page: who it is, its price, the valuation and a card per board, in five reads and no job', async () => {
  const { calls } = open();
  await settled();
  await waitFor(() => expect(card('module_financials')?.textContent).toContain('$64.48'));
  await waitFor(() => expect(card('module_news')?.textContent).toContain('Earnings call 2026Q4 · Raised'));
  expect(part('ticker-head')?.textContent).toMatch(/Northwind Semiconductor.*Nasdaq.*Technology.*Semiconductors.*S&P 500.*Reports24 Dec, before open/);
  expect(part('ticker-quote')?.textContent).toMatch(/^\$399\.00\+0\.25% on the close before.*Market cap \$500B of 21 Dec.*Close of 22 Dec.*52 weeks/);
  expect([...document.querySelectorAll('[data-rc="ticker-returns"] .rc-tile-label')].map((e) => e.textContent)).toEqual(['1W', '1M', '3M', '6M', 'YTD', '1Y', '3Y', '5Y']);
  // the menu's order, News among the boards that the page's own read brings
  expect([...document.querySelectorAll('[data-rc="ticker-cards"] > .rc-tk-card')].map((e) => e.getAttribute('data-board'))).toEqual([
    'options', 'short', 'module_news', 'module_fundamentals', 'module_swing_potential', 'module_asymmetric_growth', 'module_leaps', 'module_earnings_radar',
    'module_sec_13f', 'module_value_chain', 'module_relatedness', 'module_comovement', 'analysts', 'module_watchlists',
  ]);
  expect(part('ticker-absent')).toBeNull();
  expect(card('analysts')?.textContent).toMatch(/December 2026, 41 ratings.*Strong buy11.*Buy23.*Hold6.*Sell1.*Strong sell0/);
  expect(card('analysts')?.querySelector('a')).toBeNull();
  expect(card('module_watchlists')?.textContent).toContain('Core1 name');
  expect(own(calls).sort()).toEqual(['/api/company/v2?ticker=NWND', '/api/financials/v2?ticker=NWND', '/api/news/call/NWND', '/api/news/ticker/NWND', '/api/watchlists']);
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

it('REFRESH reads again past what the door kept; a read that fails keeps what stood', async () => {
  const { calls } = open();
  await settled();
  calls.length = 0;
  fireEvent.click(screen.getByRole('button', { name: 'REFRESH' }));
  await waitFor(() => expect(own(calls)).toEqual(expect.arrayContaining(['/api/company/v2?ticker=NWND&refresh=1', '/api/financials/v2?ticker=NWND&refresh=1', '/api/watchlists'])));
  vi.stubGlobal('fetch', vi.fn(() => json({ ok: false, error: 'the door is away' }, 502)));
  await waitFor(() => expect(screen.getByRole('button', { name: 'REFRESH' }).hasAttribute('disabled') || screen.getByRole('button', { name: 'REFRESH' }).getAttribute('aria-disabled') === 'true').toBe(false));
  fireEvent.click(screen.getByRole('button', { name: 'REFRESH' }));
  await waitFor(() => expect(document.body.textContent).toContain('it could not be read again now (the door is away)'));
  expect(part('ticker-head')?.textContent).toContain('Northwind Semiconductor');
});

it('a company on no board: no empty cards, one line that says why for each', async () => {
  open('ticker=LONE');
  await settled('LONE');
  expect([...document.querySelectorAll('[data-rc="ticker-cards"] > .rc-tk-card')].map((e) => e.getAttribute('data-board'))).toEqual(['module_news', 'module_watchlists']);
  expect(document.body.textContent).toContain('No card on this page for Welcome, Portfolio, SPX Gamma, VIX, Sector Rotation, Credit Report, On several boards, Lifecycle, Chart Setups, Volatility, Backtest.');
  expect(part('ticker-absent')?.textContent).toContain('LEAPS (no far-dated contract in the newest session)');
  expect(document.body.textContent).toContain('No daily bars stored for LONE.');
  expect(document.body.textContent).toContain('No analyst rating counts stored.');
  expect(document.body.textContent).toContain('No insider trade stored for the last 12 months.');
  expect(document.body.textContent).toContain('No option figures stored.');
  expect(document.body.textContent).toContain('No analyst action stored for the last 12 months.');
  expect(document.body.textContent).not.toContain('no return by month');   // the page says already that there are no bars
  expect(document.body.textContent).toContain('No short interest stored.');
  expect(card('insiders')).toBeNull();
  expect(part('ticker-chart')).toBeNull();
});

it('each board that could not be read says why on its own card, and the others stand', async () => {
  open('ticker=NWND', [[/\/api\/company\/v2/, sample.broken]]);
  await settled();
  expect(card('module_sec_13f')?.textContent).toContain('The board is being written: its parts are of two runs.');
  expect(card('module_asymmetric_growth')?.textContent).toContain('written by another version');
  expect(card('module_value_chain')?.textContent).toContain('No data yet');
  expect(card('module_fundamentals')?.textContent).toContain('44.9');
  expect(document.body.textContent).toContain('the prices file is being replaced');
  expect(card('analysts')?.textContent).toContain('Could not be read');
  expect(card('insiders')?.textContent).toContain('Could not be read');
  expect(card('short')?.textContent).toContain('Could not be read');
  expect(card('options')?.textContent).toContain('Could not be read');
  expect(card('targets')?.textContent).toContain('Could not be read');
  expect(card('months')?.textContent).toContain('Could not be read');
});

it('the insider trades: buys and sales first, the others and the older ones a press away, and marks on the closes', async () => {
  open();
  await settled();
  const rows = () => [...(card('insiders')?.querySelectorAll('tbody tr') ?? [])].map((r) => r.textContent);
  expect(rows()).toHaveLength(8);
  expect(rows()[0]).toBe('18 DecStone AveryChief Executive OfficerSale10b5-1 plan8,000$397.06$3.2M');
  expect(card('insiders')?.textContent).toContain('4 buys and 5 sales on the open market, 5 other trades');
  expect(card('insiders')?.textContent).toContain('SEC Form 4');
  fireEvent.click(screen.getByRole('button', { name: 'Show all 9' }));
  expect(rows()).toHaveLength(9);
  fireEvent.click(screen.getByRole('button', { name: 'All' }));
  expect(rows()).toHaveLength(14);
  expect(rows()[4]).toBe('2 DecVale RobinChief Financial OfficerGrant20,000——');
  fireEvent.click(screen.getByRole('button', { name: 'Show the newest 8' }));
  expect(rows()).toHaveLength(8);
  expect(part('ticker-chart')?.textContent).toMatch(/Insider sale ▼.*Insider buy ▲/);
});

it('the short interest: every figure with the day it is of', async () => {
  open();
  await settled();
  const rows = [...(card('short')?.querySelectorAll('tbody tr') ?? [])].map((r) => [...r.children].map((c) => c.textContent));
  expect(rows[0]).toEqual(['Short % of float', '4.2%', '15 Dec']);
  expect(rows[4]).toEqual(['Borrow fee, a year', '0.25%', '22 Dec']);
  expect(rows[6]).toEqual(['Fails to deliver', '48,310', '27 Nov']);
  expect(card('short')?.textContent).not.toMatch(/\b(buy|sell|bullish|bearish)\b/i);
});

it('the option figures: the move first, every figure with its session, and no word on what to do', async () => {
  open();
  await settled();
  const rows = [...(card('options')?.querySelectorAll('tbody tr') ?? [])].map((r) => [...r.children].map((c) => c.textContent));
  expect(rows[0]).toEqual(['Expected move', '±3.3% by 24 Dec', '22 Dec']);
  expect(rows.map((r) => r[2])).toEqual(Array.from({ length: 8 }, () => '22 Dec'));
  expect(card('options')?.textContent).toContain('Walls and flip are not tested as price levels.');
  expect(card('options')?.textContent).not.toMatch(/\b(buy|sell|bullish|bearish)\b/i);
});

it('the price targets: the average first, the newest actions, the older ones a press away, and what was not tested', async () => {
  open();
  await settled();
  const rows = () => [...(card('targets')?.querySelectorAll('tbody tr') ?? [])].map((r) => r.textContent);
  expect(card('targets')?.querySelector('.rc-tile')?.textContent).toBe('Average target$418.004.8% above the last close');
  expect(rows()).toHaveLength(8);
  expect(rows()[0]).toBe('16 DecDunlin CapitalHold$340.00from $350.00');
  fireEvent.click(screen.getByRole('button', { name: 'Show all 13' }));
  expect(rows().at(-1)).toBe('15 JanAlder ResearchBuy$1,600.00before the split');
  expect(card('targets')?.textContent).toContain('It is not tested here as a signal.');
  expect(card('targets')?.textContent).toMatch(/Close.*Price target/);
});

it('the returns by month: the averages over the years, the running month marked, and what was not tested', async () => {
  open();
  await settled();
  const rows = [...(card('months')?.querySelectorAll('tbody tr') ?? [])].map((r) => [...r.children].map((c) => c.textContent));
  expect(rows.map((r) => r[0])).toEqual(['Average', 'Median', 'Years up', '2026', '2025', '2024', '2023', '2022', '2021', '2020', '2019']);
  expect(rows[3].slice(-2)).toEqual(['+4.2*', '+175.2*']);
  expect(card('months')?.querySelectorAll('tbody tr')[4].children[3].getAttribute('data-step')).toBe('-3');
  expect(card('months')?.textContent).toContain('Not tested as a signal.');
});

it('an answer kept from an older server has neither look back, and the page stands', async () => {
  const older = Object.fromEntries(Object.entries(sample.full).filter(([key]) => key !== 'targets' && key !== 'months'));
  open('ticker=NWND', [[/\/api\/company\/v2/, older]]);
  await settled();
  expect([card('targets'), card('months')]).toEqual([null, null]);
  expect(card('insiders')).not.toBeNull();
});

it('a company whose insiders only got shares has no buy or sale to show, and says so', async () => {
  const granted = structuredClone(sample.full) as Answer & { insiders: { rows: Array<{ side: string | null }> } };
  granted.insiders.rows = granted.insiders.rows.filter((r) => r.side === null);
  open('ticker=NWND', [[/\/api\/company\/v2/, granted]]);
  await settled();
  expect(card('insiders')?.textContent).toContain('No buy or sale on the open market. All shows the other trades.');
  expect(part('ticker-chart')?.textContent).not.toContain('Insider');
});

it('a slice its reader cannot read is that card’s fault alone', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
  const odd = structuredClone(sample.full);
  for (const c of odd.cards) if (c.board === 'module_comovement') c.slice = { groups: null };
  open('ticker=NWND', [[/\/api\/company\/v2/, odd]]);
  await settled();
  expect(card('module_comovement')?.textContent).toContain('Co-movement could not be drawn from its file.');
  expect(card('module_leaps')?.textContent).toContain('7,855');
  vi.restoreAllMocks();
});

it('an unknown ticker, and none at all, are said in words', async () => {
  const { unmount } = open('ticker=ZZZZ');
  await waitFor(() => expect(document.body.textContent).toContain('ZZZZ is not in the ticker list.'));
  expect(part('ticker-cards')).toBeNull();
  unmount();
  const none = open('');
  expect(document.body.textContent).toContain('No ticker in the address.');
  none.unmount();
  const { calls } = open('ticker=..%2Fx');
  expect(document.body.textContent).toContain('“../x” is not a ticker.');
  expect(own(calls)).toEqual(['/api/watchlists']);
});

it('a related company is a press away, and nothing of the last one stays on its page', async () => {
  const next = { ...structuredClone(sample.alone), ticker: 'BRIO', name: 'Brio Payments Holdings' };
  open('ticker=NWND&range=5Y', [[/\/api\/company\/v2\?ticker=BRIO$/, next]]);
  await settled();
  act(() => void fireEvent.click(screen.getByRole('link', { name: 'BRIO · Brio Payments Holdings' })));
  expect(window.location.search).toBe('?view=ticker&ticker=BRIO');
  expect(document.body.textContent).not.toContain('Northwind');
  await settled('BRIO');
});

it('the range is a press, and the address keeps it', async () => {
  open();
  await settled();
  expect(part('ticker-chart')?.textContent).toContain('the last 253 sessions');
  fireEvent.click(screen.getByRole('button', { name: '1M' }));
  expect(new URLSearchParams(window.location.search).get('range')).toBe('1M');
  expect(part('ticker-chart')?.textContent).toContain('the last 22 sessions');
});
