/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { forgetTickerNames } from '../components/tickers';
import { defaults } from '../screener/filters';
import { SHARED_KEY } from '../screener/filterState';
import { plain } from './data';
import raw from './oipd.sample.json';
import odds from './odds.sample.json';
import OipdScreen from './OipdScreen';

/** The Implied Probability screen against a door that answers from here, with the invented names of `oipd.sample.json`:
 * SPY stands for the name v1 opens on, with ALDR's numbers. */
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
type Route = [when: RegExp, body: unknown, status?: number];
/** What the screen writes for the answers of the sample. */
const sample = plain(raw);
const SPY = { ...raw.aldr, ticker: 'SPY', sub: sample.aldr.sub.replace('ALDR', 'SPY') };
const ROUTES: Route[] = [
  [/\/api\/oipd\/v2\?ticker=ALDR(&refresh=1)?$/, raw.aldr],
  [/\/api\/oipd\/v2\?ticker=CASK(&refresh=1)?$/, raw.thin],
  [/\/api\/oipd\/v2\?ticker=BRIO(&refresh=1)?$/, raw.noquote],
  [/\/api\/oipd\/v2\?ticker=DUNE(&refresh=1)?$/, raw.nochain],
  [/\/api\/oipd\/v2(\?(ticker=SPY)?&?(refresh=1)?)?$/, SPY],
  [/\/api\/oipd\/v2\?ticker=ZZZZ$/, { ...sample.nochain, ticker: 'ZZZZ', error: 'ZZZZ is not on the option list nor in the newest served chain.' }],
  [/\/api\/oipd\/odds$/, odds],
  [/\/api\/watchlists$/, { ok: true, lists: [{ id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['ALDR'] }] }],
  [/\/api\/settings\/tickers$/, { tickers: [] }],
];
const LOCKED = { ok: false, error: 'store_locked', message: 'The store is locked by the builder.', remedy: 'Try again in a minute.' };

let routes: Route[];
function open(address = '', more: Route[] = []) {
  window.history.replaceState(null, '', `/?view=board&board=module_oipd&now=2026-12-23T22:00:00Z${address}`);
  routes = [...more, ...ROUTES];
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET', body: init?.body });
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  return { ...render(<OipdScreen />), calls };
}
const fits = (calls: Array<{ url: string }>) => calls.map((c) => c.url).filter((u) => u.startsWith('/api/oipd/'));
const picker = () => screen.getByRole('combobox', { name: 'Name to fit: ticker or name' }) as HTMLInputElement;
const part = (name: string) => document.querySelector(`[data-rc="${name}"]`);
const settled = (ticker: string) =>
  waitFor(() => {
    expect(part('oipd-sub')?.textContent).toContain(`where ${ticker} can be`);
    expect(picker().value).toMatch(new RegExp(`^${ticker} — `));
  });
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const notices = () => [...document.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent).join(' | ');
function choose(text: string) {
  fireEvent.focus(picker());
  fireEvent.change(picker(), { target: { value: text } });
  fireEvent.keyDown(picker(), { key: 'Enter' });
}

beforeEach(() => {
  window.localStorage.clear();
  forgetTickerNames();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('opens on the name v1 opens on, with what was fitted, its warnings and v1 words, and starts nothing (IP2, IP8, IP10, SH11)', async () => {
  const { calls } = open();
  await settled('SPY');
  expect(part('oipd-sub')?.textContent).toContain(`Last sync: ${sample.aldr.sync}`);
  // v1's boxes: the ticker and the price stand in the bar above, the other two under the fan.
  expect(part('oipd-fit')?.textContent).toBe('Fitted: 4 expiries of 274 contracts, up to 365 days ahead · r = 4.13% · DGS10 21 Dec 2026');
  const banner = document.querySelector('[data-rc="banner"]')?.textContent;
  for (const warning of sample.aldr.warnings) expect(banner).toContain(warning);
  expect(part('oipd-disclaimer')?.textContent).toBe(sample.aldr.disclaimer);
  expect(part('oipd-help')?.textContent).toContain(sample.aldr.help);
  expect(part('panel-footer')?.textContent).toContain('live read');
  await waitFor(() => expect(calls.some((c) => c.url === '/api/settings/tickers')).toBe(true));
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
  expect(fits(calls)).toEqual(['/api/oipd/v2']);
});

it('the fan and each expiry: tabs, eight figures, three charts, quantiles and Greeks; a flagged one is muted and says why (IP3, IP4, IP5, IP7)', async () => {
  open('&ticker=ALDR');
  await settled('ALDR');
  expect(document.querySelector('[aria-label="Market-implied price fan"]')?.textContent).toMatch(/median.*spot.*5–95%.*25–75%/);
  const days = screen.getByRole('group', { name: 'Expiry' });
  expect(within(days).getAllByRole('button').map((b) => b.textContent)).toEqual(['31 Dec · 9d', '20 Mar · 88d', '21 May · 150d', '15 Jul · 205d']);
  const one = part('oipd-expiry') as HTMLElement;
  expect(within(one).getByRole('heading', { level: 2 }).textContent).toBe('31 Dec 2026 · 9 days · forward 103.53 · 16 strikes');
  for (const label of ['Density by price at expiry', 'Cumulative probability by price at expiry', 'Implied volatility by log strike over forward'])
    expect(within(one).getByLabelText(label)).toBeTruthy();
  expect(one.querySelectorAll('.rc-op-figures > div')).toHaveLength(8);
  expect(one.textContent).not.toContain('statistics unreliable');
  expect(part('oipd-past-quotes')).toBeNull();
  press('21 May · 150d');
  expect(one.textContent).toContain('density clipped 118.24%: statistics unreliable');
  expect(one.querySelector('.rc-op-figures')?.hasAttribute('data-muted')).toBe(true);
  await waitFor(() => expect(window.location.search).toContain('expiry=2027-05-21'));
  press('31 Dec · 9d');
  await waitFor(() => expect(window.location.search).not.toContain('expiry='));
});

/** The label, the figure and the line of each tile. */
const tiles = () => [...(part('oipd-boxes') as Element).children].map((t) => [...t.children].map((x) => x.textContent));

it('one sentence and four figures over the charts: the move of the expiry picked and the volatility of the name, each with its close (#3267)', async () => {
  open('&ticker=ALDR');
  await settled('ALDR');
  expect(part('oipd-says')?.textContent).toBe('Options price a move of about ±4.3% by 31 Dec 2026, from $98.97 to $107.87.');
  const volatility = [['IV30', '38.6%', 'close of 22 Dec 2026'], ['IV rank', '41', 'close of 22 Dec 2026'], ['IV30 less realized', '+4.7 pts', 'close of 22 Dec 2026']];
  expect(tiles()).toEqual([['Expected move', '±4.3%', 'by 31 Dec 2026 · close of 22 Dec 2026'], ...volatility]);
  press('21 May · 150d');
  // The line and the tile keep their place, so the button that was pressed does not move.
  expect(part('oipd-says')?.textContent).toBe('No expected move by 21 May 2027: no two quotes at the money.');
  expect(tiles()).toEqual([['Expected move', '—', 'no two quotes at the money'], ...volatility]);
  expect(document.querySelector('.rc-op')?.textContent).not.toMatch(/\b(buy|sell)\b/i);
});

it('a figure without a history is a dash that says why, and a store that could not be read is no missing quote (#3267)', async () => {
  const none = { value: null, as_of: null };
  const moves = raw.aldr.options.moves.map((m) => ({ ...m, move: null, low: null, high: null }));
  open('&ticker=ALDR', [[/\/api\/oipd\/v2\?ticker=ALDR$/, { ...raw.aldr, options: { ...raw.aldr.options, iv_rank: none } }],
    [/ticker=ALDR&refresh=1$/, { ...raw.aldr, options: { words: 'The expected move could not be read (gone).', unread: ['move', 'volatility'], moves, iv30: none, iv_rank: none, iv_rv: none } }]]);
  await settled('ALDR');
  expect(tiles()[2]).toEqual(['IV rank', '—', 'needs a year of history']);
  press('REFRESH');
  await waitFor(() => expect(notices()).toContain('The expected move could not be read (gone)'));
  expect(part('oipd-says')).toBeNull();
  expect(tiles().map(([, value, line]) => [value, line])).toEqual(Array(4).fill(['—', 'could not be read']));
  expect(part('oipd-expiry')).not.toBeNull();
});

it('a volatility that could not be read says nothing of an expiry without quotes (#3267)', async () => {
  const none = { value: null, as_of: null };
  const moves = raw.aldr.options.moves.map((m) => ({ ...m, move: null, low: null, high: null }));
  open('&ticker=ALDR', [[/\/api\/oipd\/v2\?ticker=ALDR$/, { ...raw.aldr, options: { words: 'The volatility figures could not be read (gone).', unread: ['volatility'], moves, iv30: none, iv_rank: none, iv_rv: none } }]]);
  await settled('ALDR');
  expect(part('oipd-says')?.textContent).toBe('No expected move by 31 Dec 2026: no two quotes at the money.');
  expect(tiles().map(([, , line]) => line)).toEqual(['no two quotes at the money', ...Array(3).fill('could not be read')]);
  expect(notices()).toContain('The volatility figures could not be read (gone).');
});

it('put minus call volatility of each expiry, in points, with the picked one marked; no table without one (#3260)', async () => {
  open('&ticker=ALDR', [[/\/api\/oipd\/v2\?ticker=CASK$/, { ...raw.aldr, ticker: 'CASK', sub: raw.aldr.sub.replace('ALDR', 'CASK'), skew: raw.aldr.skew.map((s) => ({ ...s, put: null, call: null, skew: null })) }]]);
  await settled('ALDR');
  const lines = () => [...(part('oipd-skew') as Element).querySelectorAll('tr')].map((r) => [...r.children].map((c) => c.textContent));
  expect(lines()).toEqual([
    ['Expiry', 'Put', 'Call', 'Gap, pts'], ['31 Dec 2026', '41.8%', '39.7%', '+2.1'], ['20 Mar 2027', '35.2%', '31.1%', '+4.1'],
    ['21 May 2027', '—', '—', '—'], ['15 Jul 2027', '33.8%', '34.2%', '-0.4'],
  ]);
  const marked = () => part('oipd-skew')?.querySelector('[aria-current]')?.firstElementChild?.textContent;
  expect(marked()).toBe('31 Dec 2026');
  press('20 Mar · 88d');
  expect(marked()).toBe('20 Mar 2027');
  choose('CASK');
  await settled('CASK');
  expect(part('oipd-skew')).toBeNull();
});

it('days and short codes are written out; the ids stay', () => {
  expect(plain({ date: '2026-12-31', sync: 'Tuesday, December 22, 2026 EOD', line: 'OI as of 2026-12-22', asof: '2026-12-22' })).toEqual(
    { date: '2026-12-31', sync: 'Tuesday, December 22, 2026, at the close', line: 'open interest as of 22 Dec 2026', asof: '2026-12-22' },
  );
  // The company OI keeps its name.
  expect(plain({ ticker: 'OI', sub: 'where OI can be on 2026-12-31' }).sub).toBe('where OI can be on 31 Dec 2026');
});

it('an expiry whose 5% or 95% point lies outside its quoted strikes says which end (#2773)', async () => {
  open('&ticker=ALDR&expiry=2027-05-21');
  await settled('ALDR');
  expect(part('oipd-past-quotes')?.textContent).toMatch(/^The 5% point lies below the lowest quoted strike used \(76\)/);
  expect(document.querySelector('[aria-label="Density by price at expiry"]')?.textContent).toContain('PDF past the quotes');
  press('15 Jul · 205d');
  expect(part('oipd-past-quotes')?.textContent).toMatch(/^The 5% and 95% points lie outside the quoted strikes used \(70 to 145\)/);
});

it('reads the odds of a typed price at once, from the share price on (IP6)', async () => {
  open('&ticker=ALDR');
  await settled('ALDR');
  const box = screen.getByRole('spinbutton', { name: 'Chance of ending below' }) as HTMLInputElement;
  expect(box.value).toBe('103.42');
  expect(document.querySelector('output')?.textContent).toMatch(/^Below 103.42: \d+\.\d% · above 103.42: \d+\.\d%$/);
  const before = document.querySelector('output')?.textContent;
  fireEvent.change(box, { target: { value: '95' } });
  expect(document.querySelector('output')?.textContent).toMatch(/^Below 95: /);
  expect(document.querySelector('output')?.textContent).not.toBe(before);
  fireEvent.change(box, { target: { value: '' } });
  expect(document.querySelector('output')?.textContent).toBe('Enter a price to read the implied odds.');
});

it('the expiry map: leaders, strikes by expiry with the share price between them, totals and coverage, for each measure (IP9)', async () => {
  open('&ticker=ALDR');
  await settled('ALDR');
  expect(part('oipd-map')).toBeNull();
  press('Expiry map');
  expect(part('oipd-expiry')).toBeNull();
  const [gamma, vega] = sample.aldr.map.measures;
  const lines = () => [...(part('oipd-map') as Element).querySelectorAll('tr')].map((r) => [...r.children].map((c) => c.textContent));
  const wanted = (m: typeof gamma) => {
    const rows = m.rows.map((r) => [r.strike, ...r.cells.map(([text, , lead]) => `${lead ? '★ ' : ''}${text}`)]);
    rows.splice(m.spot_at, 0, [m.spot]);
    return [['Strike $', ...m.expiries.map((e) => `${e.day} ${e.dte}d`)], ...rows, ['All strikes', ...m.totals]];
  };
  expect(lines()).toEqual(wanted(gamma));
  const text = part('oipd-map')?.textContent;
  for (const words of [sample.aldr.map.note, gamma.caption, gamma.shown, gamma.gaps, ...gamma.tiles.map((t) => `${t.label}${t.value}${t.lines}`)]) expect(text).toContain(words);
  const tinted = [...(part('oipd-map') as Element).querySelectorAll('tbody td[data-step]')].length;
  expect(tinted).toBe(gamma.rows.flatMap((r) => r.cells).filter(([, step]) => step !== 0).length);
  press('Vega');
  expect(lines()).toEqual(wanted(vega));
  await waitFor(() => expect(window.location.search).toContain('tab=map&measure=vega'));
});

it('another name is fitted when it is picked, and only its own numbers are drawn (IP1)', async () => {
  let give: () => void = () => undefined;
  const { calls } = open();
  await settled('SPY');
  const answer = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url, init) => (String(url).endsWith('ticker=ALDR') ? new Promise((done) => (give = () => void answer(url, init).then(done))) : answer(url, init)));
  choose('ALDR');
  await waitFor(() => expect(document.body.textContent).toContain('Fitting the stored chain of ALDR…'));
  expect(part('oipd-sub')).toBeNull();
  expect(part('oipd-boxes')).toBeNull();
  give();
  await settled('ALDR');
  expect(picker().value).toBe('ALDR — Alder Systems');
  // The address follows the drawn page in an effect of its own.
  await waitFor(() => expect(window.location.search).toContain('ticker=ALDR'));
  expect(fits(calls)).toEqual(['/api/oipd/v2', '/api/oipd/v2?ticker=ALDR']);
});

it('the list has the names with no fittable expiry last and says so; one can still be picked (IP1, IP8)', async () => {
  open('&ticker=ALDR');
  await settled('ALDR');
  fireEvent.focus(picker());
  fireEvent.keyDown(picker(), { key: 'ArrowDown' });
  const rows = screen.getAllByRole('option').map((o) => o.textContent);
  expect(rows).toEqual(['ALDRAlder Systems', 'BRIOBrio Holdings', 'DUNEDune Energy', 'SPYSPY', 'CASKCask Foods · no fittable expiry', 'ECHOECHO · no fittable expiry']);
  choose('CASK');
  await settled('CASK');
  expect(notices()).toContain(sample.thin.error);
  expect(part('oipd-boxes')).toBeNull();
  // The map does not depend on the fit: v1 draws it under the error.
  expect(part('oipd-map')?.querySelectorAll('tbody tr').length).toBe(sample.thin.map!.measures[0].rows.length + 1);
});

it.each([['BRIO', sample.noquote.error], ['DUNE', sample.nochain.error]])('%s says why nothing is fitted (IP8)', async (ticker, error) => {
  open(`&ticker=${ticker}`);
  await settled(ticker);
  expect(notices()).toContain(error);
  expect(document.body.textContent?.includes('Nothing to show yet.')).toBe(ticker === 'DUNE');
});

it('a name that is not on the option list is said, and the first name opens (IP8, SH16)', async () => {
  const { calls } = open('&ticker=ZZZZ');
  await settled('SPY');
  await waitFor(() => expect(notices()).toContain('ZZZZ is not on the option list nor in the newest served chain. Add it on the Watch lists board'));
  expect(fits(calls)).toEqual(['/api/oipd/v2?ticker=ZZZZ', '/api/oipd/v2?ticker=SPY']);
});

it('the option list could not be read: its sentence, and REFRESH asks again (IP8)', async () => {
  const error = 'The option list could not be read (locked). Try again in a moment.';
  const { calls } = open('', [[/\/api\/oipd\/v2/, { ...sample.nochain, ticker: 'SPY', sub: SPY.sub, error, universe: null }]]);
  await waitFor(() => expect(notices()).toContain(error));
  routes = ROUTES;
  press('REFRESH');
  await waitFor(() => expect(part('oipd-boxes')).toBeTruthy());
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

it('REFRESH fits the open name anew; the pick after it takes what the dashboard kept', async () => {
  const { calls } = open('&ticker=ALDR');
  await settled('ALDR');
  press('REFRESH');
  await waitFor(() => expect(fits(calls)).toEqual(['/api/oipd/v2?ticker=ALDR', '/api/oipd/v2?ticker=ALDR&refresh=1']));
  await waitFor(() => expect(screen.getByRole('button', { name: 'REFRESH' }).hasAttribute('disabled')).toBe(false));
  choose('BRIO');
  await settled('BRIO');
  expect(fits(calls).at(-1)).toBe('/api/oipd/v2?ticker=BRIO');
});

it('a job of the dashboard that wrote the board has it read again, without the work of a REFRESH (SH20)', async () => {
  const { calls } = open('&ticker=ALDR');
  await settled('ALDR');
  act(() => void window.dispatchEvent(new CustomEvent('rc-job-ended', { detail: { id: 'x', module: 'x', status: 'done', produces: ['module_oipd'] } })));
  await waitFor(() => expect(fits(calls)).toEqual(['/api/oipd/v2?ticker=ALDR', '/api/oipd/v2?ticker=ALDR']));
});

it('an answer that comes after another name was picked is not drawn', async () => {
  let late: () => void = () => undefined;
  open('&ticker=ALDR');
  await settled('ALDR');
  const answer = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url, init) => (String(url).endsWith('ticker=CASK') ? new Promise((done) => (late = () => void answer(url, init).then(done))) : answer(url, init)));
  choose('CASK');
  await waitFor(() => expect(document.body.textContent).toContain('Fitting the stored chain of CASK…'));
  choose('BRIO');
  await settled('BRIO');
  await act(async () => late());
  await settled('BRIO');
  expect(notices()).toContain(sample.noquote.error);
});

it('no share price and no fan: a dash, an empty price box and a sentence, never a blank panel (IP3, IP6)', async () => {
  open('&ticker=ALDR', [[/ticker=ALDR$/, { ...sample.aldr, spot: null, share_price: '—', fan: null, expiries: sample.aldr.expiries.filter((e) => e.density_flag) }]]);
  await settled('ALDR');
  expect(document.body.textContent).toContain('Every fitted expiry is flagged, so no fan is drawn.');
  expect(part('oipd-expiry')?.textContent).toContain('below —');
  expect((screen.getByRole('spinbutton', { name: 'Chance of ending below' }) as HTMLInputElement).value).toBe('');
});

it('an address that holds no ticker opens the first name and says so', async () => {
  const { calls } = open('&ticker=NOT%2FA%20TICKER');
  await settled('SPY');
  expect(fits(calls)).toEqual(['/api/oipd/v2']);
  await waitFor(() => expect(notices()).toContain('NOT/A TICKER is not on the option list'));
});

it('a locked store: says why and what to do, and REFRESH fits again while the numbers stay (SH9a, SH9b)', async () => {
  open('', [[/\/api\/oipd\/v2/, LOCKED, 503]]);
  await waitFor(() => expect(notices()).toBe('The board did not load (The store is locked by the builder. Try again in a minute). Press Refresh to try again.'));
  routes = ROUTES;
  press('REFRESH');
  await settled('SPY');
  routes = [[/\/api\/oipd\/v2/, LOCKED, 503], ...ROUTES];
  press('REFRESH');
  await waitFor(() => expect(notices()).toContain('The numbers below were read before'));
  expect(part('oipd-boxes')).toBeTruthy();
});

it('the filters and the search narrow the names to pick from; the open name stays and nothing is fitted again (SH13, SH14)', async () => {
  window.localStorage.setItem(SHARED_KEY, JSON.stringify({ v: 1, ...defaults(), index: 'Russell 2000' }));
  const { calls } = open('&ticker=ALDR');
  await settled('ALDR');
  await waitFor(() => expect(part('filter-context')?.textContent).toContain('2 names'));
  expect(picker().value).toBe('ALDR — Alder Systems');
  fireEvent.focus(picker());
  fireEvent.keyDown(picker(), { key: 'ArrowDown' });
  expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['ALDRAlder Systems', 'BRIOBrio Holdings', 'CASKCask Foods · no fittable expiry']);
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search ticker or name' }), { target: { value: 'cask' } });
  await waitFor(() => expect(part('filter-context')?.textContent).toContain('1 names'));
  expect(fits(calls)).toEqual(['/api/oipd/v2?ticker=ALDR']);
});

const THEMED = { ...sample.aldr, filters: { ...sample.aldr.filters, themes: { t1: { label: 'Chips', level: 'coarse', parent: null } } }, universe: sample.aldr.universe.map((n) => (n.ticker === 'ALDR' ? { ...n, theme_ids: ['t1'], earnings_date: 1798588800 } : n)) };
const MENUS = [
  ['Index', 'they are names on this board that pass your other filters', 'Russell 2000', '2'],
  ['Market cap', 'Latest market value', 'Small $300M – 2B', '2'],
  ['Sector', 'Up to four GICS levels', 'Energysector', '1'],
  ['Theme (10-K)', '10-K business description', 'Chipscoarse', '1'],
  ['Earnings', 'by calendar week', 'In 1 wk · W53 (from Dec 28)', '1'],
];
it.each(MENUS)('%s: a count on each choice, its (i) text, and the names to pick follow (IP1, SH13)', async (label, about, choice, count) => {
  const { container } = open('&ticker=ALDR', [[/ticker=ALDR$/, THEMED]]);
  await settled('ALDR');
  fireEvent.click(screen.getByRole('button', { name: `About ${label}` }));
  expect(container.querySelector('.rc-filter-about')?.textContent).toContain(about);
  fireEvent.click(container.querySelector(`.rc-filter[aria-label^="${label}:"]`) as Element);
  const menu = () => part('filter-menu') as HTMLElement;
  const row = () => [...menu().querySelectorAll('button, label')].find((el) => el.textContent?.trim() === `${choice}${count}`) as HTMLElement | undefined;
  if (row() === undefined) for (const f of menu().querySelectorAll('[data-key^="family:"]')) if (row() === undefined) fireEvent.click(f);
  fireEvent.click(row()?.querySelector('input') ?? (row() as HTMLElement));
  if (label === 'Market cap') fireEvent.click(within(menu()).getByRole('button', { name: 'Apply' }));
  await waitFor(() => expect(part('filter-context')?.textContent).toContain(`${count} names; 1 filter is on`));
  expect(picker().value).toBe('ALDR — Alder Systems');
});

it('the filters are kept from the other boards and in the address, a dropped one is said, and they can be this board alone (SH14, SH15)', async () => {
  window.localStorage.setItem(SHARED_KEY, JSON.stringify({ v: 1, ...defaults(), gics: { key: 'Utilities', label: 'Utilities', level: 1 } }));
  open('&ticker=ALDR');
  await settled('ALDR');
  expect(document.querySelector('.rc-filter-notes')?.textContent).toBe('Saved sector “Utilities” has no names on this board, so it was cleared.');
  act(() => void window.dispatchEvent(new StorageEvent('storage', { key: SHARED_KEY, newValue: JSON.stringify({ index: 'S&P 500' }) })));
  await waitFor(() => expect(part('filter-context')?.textContent).toContain('2 names; 1 filter is on'));
  press('Reset all');
  await waitFor(() => expect(part('filter-context')?.textContent).toContain('6 names; no filter is on'));
  expect(decodeURIComponent(window.location.hash)).toContain('"index":"all"');
  fireEvent.click(screen.getByRole('checkbox', { name: 'Same filters on every board' }));
  expect(window.localStorage.getItem(`${SHARED_KEY}.module_oipd`)).not.toBeNull();
});

it('Enter takes the exact ticker, never a name that only holds its letters (SH16)', async () => {
  open('&ticker=ALDR', [[/\/api\/settings\/tickers$/, { tickers: [{ ticker: 'AL', name: 'Another' }] }]]);
  await settled('ALDR');
  fireEvent.focus(picker());
  fireEvent.change(picker(), { target: { value: 'al' } });
  await waitFor(() => expect(screen.getAllByRole('option')[0].textContent).toBe('ALAnother · not on this board'));
  fireEvent.keyDown(picker(), { key: 'Enter' });
  await waitFor(() => expect(notices()).toContain('AL is not on the option list'));
  await settled('ALDR');
});

it('the watch lists open from the tile beside the box: its count, the groups, a refusal in words, Escape closes (SH12)', async () => {
  open('&ticker=ALDR', [[/\/tick\/ALDR$/, { ok: false, error: 'the job owns this list' }, 409]]);
  await settled('ALDR');
  await waitFor(() => expect(document.querySelector('[data-rc="oipd-pick"] .rc-symbol-count')?.textContent).toBe('1'));
  press('ALDR — watch lists');
  expect([...document.querySelectorAll('.rc-sheet-group')].map((g) => g.textContent)).toEqual(['Your lists']);
  const core = screen.getByRole('menuitemcheckbox', { name: /Core/ });
  expect(core.getAttribute('aria-checked')).toBe('true');
  expect(screen.getByRole('menuitem', { name: 'Open Watch lists' })).toBeTruthy();
  await act(async () => fireEvent.click(core));
  await waitFor(() => expect(part('watch-refused')?.textContent).toBe('Not changed: the job owns this list'));
  fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
  await waitFor(() => expect(part('watchlist-sheet')).toBeNull());
});

it('keeps the name and the view in a saved view, never the expiry', async () => {
  const { calls } = open('&ticker=ALDR&tab=map&measure=vanna');
  await settled('ALDR');
  expect(part('oipd-map')?.textContent).toContain('Net vanna');
  press('SAVE');
  fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'vanna' } });
  fireEvent.click(screen.getAllByRole('button', { name: /^save$/i }).at(-1) as HTMLElement);
  await waitFor(() => expect(calls.some((c) => c.url.endsWith('/save'))).toBe(true));
  const { view } = JSON.parse(String(calls.find((c) => c.url.endsWith('/save'))?.body)) as { view: { screen: Record<string, unknown> } };
  expect(view.screen).toEqual({ filters: defaults(), query: '', focal: 'ALDR', tab: 'map', measure: 'vanna' });
});

const shownOdds = () => waitFor(() => expect(part('oipd-odds')).toBeTruthy());

it('Fed & CPI: asked for when it is opened, every block with its rows, and no ticker beside it (#1819)', async () => {
  const { calls } = open();
  await settled('SPY');
  expect(fits(calls)).toEqual(['/api/oipd/v2']);
  press('Fed & CPI');
  await shownOdds();
  expect(fits(calls)).toEqual(['/api/oipd/v2', '/api/oipd/odds']);
  const view = part('oipd-odds') as HTMLElement;
  for (const words of [odds.read, odds.note]) expect(view.textContent).toContain(words);
  const blocks = [...odds.fed, ...odds.inflation];
  expect(within(view).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(blocks.map((b) => b.title));
  expect([...view.querySelectorAll('table')].map((t) => [...t.querySelectorAll('tr')].map((r) => [...r.children].map((c) => c.textContent)))).toEqual(
    blocks.map((b) => [odds.columns, ...b.rows]),
  );
  for (const b of blocks) for (const words of [b.about, b.line]) expect(view.textContent).toContain(words ?? '');
  for (const name of ['oipd-boxes', 'oipd-pick', 'oipd-sub', 'oipd-map', 'oipd-expiry', 'oipd-help']) expect(part(name)).toBeNull();
  await waitFor(() => expect(window.location.search).toContain('tab=odds'));
  press('REFRESH');
  await waitFor(() => expect(fits(calls)).toEqual(['/api/oipd/v2', '/api/oipd/odds', '/api/oipd/odds']));
  press('Probability');
  expect(part('oipd-boxes')).toBeTruthy();
  await waitFor(() => expect(window.location.search).not.toContain('tab='));
});

it('Fed & CPI opens from the address while the chain does not load, and an old read is amber (#1819)', async () => {
  open('&tab=odds', [[/\/api\/oipd\/v2/, LOCKED, 503], [/\/api\/oipd\/odds$/, { ...odds, old: true }]]);
  await shownOdds();
  expect(notices()).toBe('');
  expect(part('oipd-odds')?.querySelector('[data-tone="amber"]')?.textContent).toBe(odds.read);
  press('Probability');
  await waitFor(() => expect(notices()).toContain('The board did not load'));
});

it('Fed & CPI with nothing stored, with no open contract, and with a store that cannot be read (#1819)', async () => {
  open('&tab=odds', [[/\/api\/oipd\/odds$/, LOCKED, 503]]);
  await waitFor(() => expect(notices()).toBe('The odds did not load (The store is locked by the builder. Try again in a minute). Press Refresh to try again.'));
  const none = { title: 'Fed decision', about: null, line: 'No open contract for this release', rows: [] };
  routes = [[/\/api\/oipd\/odds$/, { ...odds, fed: [none] }], ...ROUTES];
  press('REFRESH');
  await shownOdds();
  expect(notices()).toBe('');
  expect(part('oipd-odds')?.textContent).toContain('Fed decisionNo open contract for this release');
  routes = [[/\/api\/oipd\/odds$/, LOCKED, 503], ...ROUTES];
  press('REFRESH');
  await waitFor(() => expect(notices()).toContain('The odds below were read before'));
  routes = [[/\/api\/oipd\/odds$/, { ...odds, read: 'Not read yet', old: true, fed: [], inflation: [] }], ...ROUTES];
  press('REFRESH');
  await waitFor(() => expect(part('oipd-odds')?.textContent).toContain('Not read yet'));
  expect(part('oipd-odds')?.querySelector('table')).toBeNull();
});

it('Fed & CPI for another login: the refusal alone, and the odds read before go (#1819)', async () => {
  open('&tab=odds');
  await shownOdds();
  routes = [[/\/api\/oipd\/odds$/, { ok: false, error: "This view opens with its owner's login only." }, 403], ...ROUTES];
  press('REFRESH');
  await waitFor(() => expect(notices()).toBe("This view opens with its owner's login only."));
  expect(part('oipd-odds')).toBeNull();
});

it('a view that this name does not have is off and says why; the odds stay open to it (#1819)', async () => {
  open('&ticker=DUNE');
  await waitFor(() => expect(notices()).toContain(sample.nochain.error));
  const view = within(screen.getByRole('group', { name: 'View' }));
  expect(view.getByRole('button', { name: 'Expiry map' }).title).toBe('No expiry map for this name');
  expect(view.getByRole('button', { name: 'Expiry map' }).getAttribute('aria-disabled')).toBe('true');
  press('Fed & CPI');
  await shownOdds();
});
