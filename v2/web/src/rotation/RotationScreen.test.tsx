/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { forgetTickerNames } from '../components/tickers';
import { plainDays } from '../format/format';
import { withExtras, type Board, type Extras, type Main } from './data';
import sample from './rotation.sample.json';
import RotationScreen from './RotationScreen';

/** The Sector Rotation screen against a door that answers from here, with the invented funds of `rotation.sample.json`
 * (written by `module_sector_rotation/tests/rotation_rows.py`). */
const board = withExtras(sample.board as unknown as Main, sample.extras as unknown as Extras, false);
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
type Route = [when: RegExp, body: unknown, status?: number];
const ROUTES: Route[] = [
  [/\/api\/rotation\/v2$/, sample.board],
  [/\/api\/rotation\/v2\/extras$/, sample.extras],
  [/\/api\/rotation\/v2\/heatmap$/, sample.heatmap],
  ...Object.entries(sample.holdings).map(([t, h]): Route => [new RegExp(`/api/rotation/v2/holdings\\?ticker=${t}$`), h]),
  [/\/api\/rotation\/v2\/trail/, sample.trail],
  [/\/api\/watchlists$/, { ok: true, lists: [{ id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['SEAA'] }] }],
  [/\/api\/settings\/tickers$/, { tickers: [] }],
];
const LOCKED: Route = [/\/api\/rotation\/v2$/, { ok: false, error: 'The store is locked by a job.', remedy: 'Try again when it is done.' }, 503];

let routes: Route[];
function open(address = '', more: Route[] = []) {
  window.history.replaceState(null, '', `/?view=board&board=module_sector_rotation&now=2027-03-13T13:00:00Z${address}`);
  routes = [...more, ...ROUTES];
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET', body: init?.body });
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  return { ...render(<RotationScreen />), calls };
}
const part = (name: string) => document.querySelector(`[data-rc="${name}"]`) as HTMLElement;
const ready = () =>
  waitFor(() => {
    expect(part('rotation-heatmap')).toBeTruthy();
    expect(document.body.textContent).not.toContain('Reading the heatmap');
  });
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const reads = (calls: Array<{ url: string }>) => calls.map((c) => c.url).filter((u) => u.startsWith('/api/rotation'));
/** The table's lines as their cells' words; the first cell holds the ticker over the name. */
const lines = () => within(part('rotation-table')).getAllByRole('row').slice(1).map((r) => within(r).getAllByRole('cell').map((c) => c.textContent));
const tickers = () => lines().map((r) => board.rows.find((f) => `${f.ticker}${f.name}` === r[1] || `${f.ticker}${f.name}` === r[0])?.ticker);
const dots = () => [...document.querySelectorAll('.rc-ro-dot')].map((g) => g.querySelector('text')?.textContent);
const dot = (label: string) => [...document.querySelectorAll('.rc-ro-dot')].find((g) => g.querySelector('text')?.textContent === label) as Element;
const row = (ticker: string) => within(part('rotation-table')).getByText(ticker).closest('[role="row"]') as HTMLElement;
const inGroup = (group: string) => board.rows.filter((f) => f.group === group).map((f) => f.ticker);
const query = () => new URLSearchParams(window.location.search);

beforeEach(() => {
  window.localStorage.clear();
  forgetTickerNames();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('opens on the sectors: the cards, the map and the table say what v1 does, and no job is started (SR1, SR2, SR17, SH11)', async () => {
  const { calls } = open();
  await ready();
  const cards = part('rotation-cards').textContent;
  expect(cards).toContain('Leading2Improving3Weakening2Lagging2');
  for (const r of [...board.strongest, ...board.weakest]) expect(cards).toContain(r.ratio);
  expect(within(screen.getByRole('region', { name: 'Early turn' })).getAllByRole('button').map((b) => b.textContent)).toEqual(board.early.map((e) => e.ticker));
  expect(cards).toContain(board.early_note);
  expect(within(screen.getByRole('region', { name: 'Breakdown' })).getAllByRole('button').map((b) => b.textContent)).toEqual(board.breakdowns.map((e) => e.ticker));
  expect(document.body.textContent).toContain('As of 12 Mar 2027 · fetched 13 Mar 2027 12:34');
  expect(document.body.textContent).toContain(board.sub.replace(' | ', ' · '));
  expect(tickers()).toEqual(inGroup('sector'));
  expect([...dots()].sort()).toEqual(inGroup('sector').sort());
  for (const p of [...board.help, ...board.notes.slice(1)]) expect(part('rotation-help').textContent).toContain(p);
  expect(document.body.textContent).toContain(board.notes[0]);
  expect(part('panel-footer').textContent).toContain('Rotation Engine, stored prices');
  expect(reads(calls)).toEqual(['/api/rotation/v2', '/api/rotation/v2/extras', '/api/rotation/v2/heatmap']);
  expect(calls.filter((c) => c.method !== 'GET')).toEqual([]);
});

it('a group and a theme show their own funds on the map and in the table, the industry layer those of other groups too (SR3)', async () => {
  open();
  await ready();
  expect(within(screen.getByRole('group', { name: 'Group' })).getAllByRole('button').map((b) => b.textContent?.toLowerCase())).toEqual(board.groups);
  press('Theme');
  expect(tickers()).toEqual(inGroup('theme'));
  press('Industry');
  expect([...tickers()].sort()).toEqual([...board.industry].sort());
  fireEvent.change(screen.getByRole('combobox', { name: 'Theme' }), { target: { value: 'Machines & Robots' } });
  expect([...tickers()].sort()).toEqual([...board.themes['Machines & Robots']].sort());
  await waitFor(() => expect(query().get('theme')).toBe('Machines & Robots'));
  press('Sector');
  await waitFor(() => expect([query().get('theme'), query().get('group')]).toEqual([null, null]));
  press('Yield');
  expect(dots()).toEqual([]);
  expect(part('rotation-map').textContent).toContain('0 ETFs');
});

it('the map: the trail length, the count, the band ring, the four fields; a dot is followed and let go (SR4a, SR4d, SR4f, SR18)', async () => {
  open();
  await ready();
  const map = part('rotation-map');
  expect([...map.querySelectorAll('.rc-ro-field text')].map((t) => t.textContent)).toEqual(['Leading', 'Weakening', 'Lagging', 'Improving']);
  expect(map.textContent).toContain('9 ETFs');
  expect(map.querySelectorAll('.rc-ro-ring').length).toBe(board.rows.filter((f) => f.group === 'sector' && f.differs !== '').length);
  const drawn = () => map.querySelectorAll('.rc-ro-path line').length;
  const eight = drawn();
  press('4w');
  expect(drawn()).toBeLessThan(eight);
  press('13w');
  expect(drawn()).toBeGreaterThan(eight);
  await waitFor(() => expect(query().get('weeks')).toBe('13'));
  press('4w');
  fireEvent.click(dot('SEDD'));
  const weeks = board.rows.find((f) => f.ticker === 'SEDD')?.points?.slice(-4, -1).map((p) => plainDays(p?.[2] ?? '').slice(0, -5)) ?? [];
  const said = [...map.querySelectorAll('.rc-ro-week')].map((t) => t.textContent);
  expect(said[0]).toBe(weeks[0]);
  expect(weeks).toEqual(expect.arrayContaining(said));
  expect(dot('SEDD').getAttribute('aria-pressed')).toBe('true');
  fireEvent.keyDown(dot('SEDD'), { key: 'Enter' });
  expect(map.querySelectorAll('.rc-ro-week').length).toBe(0);
});

it('marks a week that is not stored: a dashed line and the note under the map (#3068)', async () => {
  const note = 'The board stores 12 of the last 13 weekly points; a longer trail draws only those.';
  const rows = sample.board.rows.map((f) => (f.ticker === 'SEDD' ? { ...f, points: f.points!.map((p, i) => (i === 9 ? null : p)) } : f));
  open('', [[/\/api\/rotation\/v2$/, { ...sample.board, rows, trail_note: note }]]);
  await ready();
  const map = part('rotation-map');
  expect(map.textContent).toContain(note);
  expect(map.querySelectorAll('line[stroke-dasharray]').length).toBe(1);
});

it('zooms by its buttons and by the wheel, is dragged, and a double click makes it whole again (SR4b, SR4c)', async () => {
  vi.stubGlobal('PointerEvent', MouseEvent);   // jsdom has none, and without it the pointer has no place
  open();
  await ready();
  const at = () => dot('SEDD').querySelectorAll('circle')[1].getAttribute('cx');
  const reset = () => screen.getByRole('button', { name: 'Reset' });
  const [svg, whole] = [part('rotation-map').querySelector('svg') as SVGSVGElement, at()];
  press('Zoom in');
  const near = at();
  expect(near).not.toBe(whole);
  expect(reset().getAttribute('aria-pressed')).toBe('true');
  fireEvent.pointerDown(svg, { clientX: 100, clientY: 100, pointerId: 1 });
  fireEvent.pointerMove(svg, { clientX: 140, clientY: 100, pointerId: 1 });
  expect(Number(at()) - Number(near)).toBeCloseTo(40, 5);
  fireEvent.pointerUp(svg, { pointerId: 1 });
  fireEvent.pointerMove(svg, { clientX: 300, clientY: 100, pointerId: 1 });
  expect(Number(at()) - Number(near)).toBeCloseTo(40, 5);
  fireEvent.doubleClick(svg);
  expect(at()).toBe(whole);
  fireEvent.wheel(svg, { deltaY: -1, clientX: 300, clientY: 300 });
  expect(at()).not.toBe(whole);
  fireEvent.click(reset());
  expect(at()).toBe(whole);
  press('Zoom out');
  expect(at()).toBe(whole);
});

it('the tooltip of a dot opens for the pointer and for the keyboard; a row lights its path (SR4e, SR19)', async () => {
  open();
  await ready();
  fireEvent.pointerMove(dot('SEBB'), { clientX: 5, clientY: 5 });
  expect(screen.getByRole('tooltip').textContent).toContain('held by the band');
  fireEvent.pointerLeave(dot('SEBB'));
  expect(screen.queryByRole('tooltip')).toBeNull();
  fireEvent.focus(dot('SEAA'));
  expect(screen.getByRole('tooltip').textContent).toMatch(/lagging for 5 wk · vs SPY 4w/);
  fireEvent.blur(dot('SEAA'));
  const lit = () => [...document.querySelectorAll('.rc-ro-path[data-on="true"] .rc-ro-dot text')].map((t) => t.textContent);
  const cell = row('SEHH').querySelector('.rc-ro-cell') as Element;
  fireEvent.pointerEnter(cell);
  expect(lit()).toEqual(['SEHH']);
  fireEvent.pointerLeave(cell);
  expect(lit()).toEqual([]);
});

it("the table: v1's thirteen columns in two views, each cell with its tooltip, the names under the tickers (SR5, SR15)", async () => {
  open();
  await ready();
  const heads = () => within(part('rotation-table')).getAllByRole('columnheader').map((h) => h.textContent).filter((t) => t !== '');
  expect(heads()).toHaveLength(7);
  expect(lines()[0].join('|')).toContain('Leading');
  expect(row('SECC').textContent).toContain('⚡');
  expect(within(row('SEAA')).getByText('Sample Energy').getAttribute('title')).toBe('Sample Energy, by holdings: US stocks');
  press('Price, flows, owners');
  expect(heads()).toHaveLength(6);
  await waitFor(() => expect(query().get('tab')).toBe('flows'));
  const seaa = board.rows.find((f) => f.ticker === 'SEAA') as Board['rows'][number];
  for (const [text, title] of [[seaa.price, 'Total-return close'], [seaa.flow_1w.text, seaa.flow_1w.title], [seaa.flow_4w.text, seaa.flow_4w.title], [seaa.holders.text, seaa.owners_title], [seaa.held.text, seaa.owners_title]])
    expect(within(row('SEAA')).getByText(text).getAttribute('title')).toContain(title);
  press('Theme');
  expect(screen.getAllByText('sparse')[0].getAttribute('title')).toContain('too sparse to read as flow');
});

it("stands in v1's order, and a head sorts it; the sort stays in the address (SR5)", async () => {
  open('&sort=rs_3m&dir=desc');
  expect(await screen.findByRole('button', { name: 'Sort by name' })).toBeTruthy();
  await ready();
  const by = board.rows.filter((f) => f.group === 'sector' && f.rs_3m !== null).sort((a, b) => (b.rs_3m as number) - (a.rs_3m as number));
  expect(tickers().slice(0, by.length)).toEqual(by.map((f) => f.ticker));
  expect(tickers().at(-1)).toBe('SEII');
});

it('a sector opens its industries, a theme fund its top holdings with their strength and source; the same press closes it (SR6, SR14, SR21)', async () => {
  const { calls } = open();
  await ready();
  fireEvent.click(row('SEAA'));
  await waitFor(() => expect(part('rotation-fund').textContent).toContain('Industry holdings — cap-weighted'));
  const fund = part('rotation-fund').textContent;
  for (const h of sample.holdings.SEAA.rows) expect(fund).toContain(h.ticker);
  expect(fund).toContain('Drilling');
  expect(fund).toContain('61.50%');
  expect(fund).toContain('13F, quarter ending 31 Dec 2026');
  expect(fund).toContain('by holdings: US stocks');
  expect(document.querySelectorAll('.rc-ro-week').length).toBeGreaterThan(0);
  fireEvent.click(row('SEAA'));
  expect(part('rotation-fund')).toBeNull();
  expect(document.querySelectorAll('.rc-ro-week').length).toBe(0);

  press('Theme');
  fireEvent.click(row('THAA'));
  await waitFor(() => expect(part('rotation-fund').textContent).toContain('Top holdings — RS vs SPY'));
  const top = part('rotation-fund').textContent;
  expect(top).toContain('Weight (16.9%)');
  expect(top).toContain('+1.2%-3.4%—$120.50');
  expect(top).toContain('Source: TickerInside, 10 Mar 2027');
  expect(top).toContain('(CC BY 4.0)');
  expect(screen.getByRole('link', { name: 'TickerInside' }).getAttribute('href')).toBe('https://tickerinside.com');
  fireEvent.click(row('THCC'));
  await waitFor(() => expect(part('rotation-fund').textContent).toContain(sample.holdings.THCC.empty));
  press('Style');
  const style = inGroup('style')[0];
  fireEvent.click(row(style));
  expect(part('detail-rail').getAttribute('aria-label')).toBe(style);
  expect(reads(calls).filter((u) => u.includes('holdings'))).toEqual(['SEAA', 'THAA', 'THCC'].map((t) => `/api/rotation/v2/holdings?ticker=${t}`));
});

it('says when the holdings could not be read (SR21)', async () => {
  open('', [[/\/holdings/, { ok: false, error: 'The store is locked.' }, 503]]);
  await ready();
  fireEvent.click(row('SEAA'));
  await waitFor(() => expect(part('rotation-fund').textContent).toContain('Failed to load holdings (The store is locked).'));
});

it('the watch lists open from every fund, every holding and every stock of the heatmap, never from a rate (SR12, SH12)', async () => {
  open();
  await ready();
  await waitFor(() => expect(row('SEAA').querySelector('.rc-symbol-count')?.textContent).toBe('1'));
  fireEvent.click(screen.getAllByRole('button', { name: 'SEAA — watch lists' })[0]);
  await waitFor(() => expect(document.querySelector('.rc-sheet-anchor')?.textContent).toContain('Core'));
  expect(part('rotation-fund')).toBeNull();
  fireEvent.click(row('SEAA'));
  await waitFor(() => expect(screen.getByRole('button', { name: 'DRAA — watch lists' })).toBeTruthy());
  press('Yield');
  const rate = board.rows.find((f) => !f.watch)?.ticker as string;
  expect(row(rate)).toBeTruthy();
  expect(screen.queryByRole('button', { name: `${rate} — watch lists` })).toBeNull();
});

it('the heatmap: universe, period, colour scale; a sector opens alone and a tile fills the bar (SR7, SR22)', async () => {
  open();
  await ready();
  const heat = part('rotation-heatmap');
  expect(heat.textContent).toContain('All sectors · 36 names');
  expect(heat.textContent).toContain('Colour scale fixed at ±3% for 1D (a move past it is full colour).');
  press('1M');
  expect(heat.textContent).toContain('±12% for 1M');
  press('By spread');
  expect(heat.textContent).toContain('90 % of the names shown moved less over 1M');
  await waitFor(() => expect([query().get('period'), query().get('scale')]).toEqual(['1M', 'by-spread']));
  fireEvent.click(within(heat).getByRole('button', { name: /^Energy ›/ }));
  expect(heat.textContent).toContain('‹ All sectors Energy · grouped by industry');
  const tile = heat.querySelector('.rc-ro-tile') as HTMLElement;
  fireEvent.pointerMove(tile, { clientX: 5, clientY: 5 });
  expect(screen.getByRole('tooltip').textContent).toContain('1M · $');
  fireEvent.click(tile);
  expect(part('heat-picked').textContent).toContain('Energy › ');
  expect(tile.getAttribute('aria-current')).toBe('true');
  press('‹ All sectors');
  fireEvent.change(within(heat).getByRole('combobox', { name: 'Universe' }), { target: { value: 'wl:sample' } });
  expect(heat.textContent).toContain('All sectors · 3 names');
  await waitFor(() => expect(query().get('universe')).toBe('wl:sample'));
});

it('the heatmap as a list: six names a sector, the rest behind "Show all" (SR7e, SR22)', async () => {
  open('&look=list');
  await ready();
  const list = part('heat-list');
  expect(list.querySelectorAll('p').length).toBe(18);
  fireEvent.click(within(list).getAllByRole('button', { name: 'Show all 12' })[0]);
  expect(part('heat-list').querySelectorAll('p').length).toBe(12);
});

it("the macro backdrop: v1's blocks, changes and line (SR8)", async () => {
  open();
  await ready();
  const macro = part('rotation-macro').textContent;
  expect(macro).toContain('Rates');
  expect(macro).toContain('4.25% 11 Mar 2027-6 bp+12 bp—41');
  expect(macro).toContain(board.macro?.note);
  expect(within(part('rotation-macro')).getByRole('img', { name: '10-year yield, the last 65 days' })).toBeTruthy();
});

it('the up-volume share, what its score means, and what is missing is said (SR9, SR20, SH10)', async () => {
  open();
  await ready();
  const up = part('rotation-up-volume').textContent;
  expect(up).toContain('SEAASample Energy+52.6');
  expect(up).toContain('SEDDSample Drugs-33.3');
  expect(up).toContain(board.up_volume.partial);
  expect(up).toContain('as of 13 Mar 2027 12:40');
  for (const p of board.up_volume.about) expect(up).toContain(p);
  cleanup();
  const none = { rows: [], empty: 'No data yet.' };
  open('', [[/\/api\/rotation\/v2$/, { ...board, macro: null, up_volume: { ...board.up_volume, asof: 'not fetched yet', partial: '', up: none, down: none } }], [/heatmap$/, { ok: false, error: 'No bars' }, 500]]);
  await ready();
  expect(part('rotation-up-volume').textContent).toContain('No data yet.');
  expect(part('rotation-macro')).toBeNull();
  expect(part('rotation-heatmap').textContent).toContain('The heatmap could not be read (No bars).');
});

it('the trail page: the weeks between two picks, a dot a week, tickers left out and brought back (SR10, SR23)', async () => {
  const { calls } = open('&page=trail');
  await waitFor(() => expect(dots().length).toBeGreaterThan(0));
  const names = sample.trail.etfs.filter((e) => e.group === 'sector').map((e) => e.name);
  expect([...dots()].sort()).toEqual([...names].sort());
  expect(document.querySelectorAll('.rc-ro-arrow').length).toBe(names.length);
  expect(part('rotation-map')).toBeNull();
  const old = document.querySelector('.rc-ro-path > circle') as Element;
  fireEvent.pointerMove(old, { clientX: 5, clientY: 5 });
  expect(screen.getByRole('tooltip').textContent).toMatch(/\(W\d\d 2027\) · .*RS-Ratio .*RS 1W /);
  fireEvent.click(screen.getByRole('checkbox', { name: 'SEAA — Sample Energy' }));
  expect(dots()).not.toContain('Sample Energy');
  press('None');
  expect(dots()).toEqual([]);
  press('All');
  expect(dots().length).toBe(names.length);
  const weeks = sample.trail.weeks.map((w) => w.week);
  fireEvent.change(screen.getByRole('combobox', { name: 'From' }), { target: { value: weeks[2] } });
  await waitFor(() => expect(reads(calls).at(-1)).toBe(`/api/rotation/v2/trail?start=${weeks[2]}&end=${sample.trail.end}`));
  fireEvent.change(screen.getByRole('combobox', { name: 'To' }), { target: { value: weeks[1] } });
  await waitFor(() => expect(reads(calls).at(-1)).toBe(`/api/rotation/v2/trail?start=${weeks[1]}&end=${weeks[1]}`));
  await waitFor(() => expect([query().get('start'), query().get('end')]).toEqual([weeks[1], weeks[1]]));
  press('Map');
  expect(part('rotation-map')).toBeTruthy();
});

it('the flows, the holders and the early-turn record come after the page; when they cannot be read it says so and the page stands (SR2, SR5)', async () => {
  open('&tab=flows', [[/\/v2\/extras$/, { ok: false, error: 'No bars' }, 500]]);
  await ready();
  await waitFor(() => expect(part('notice').textContent).toBe('The flows, the holders and the early-turn record could not be read (No bars).'));
  const cells = within(row('SEAA')).getAllByRole('cell').map((c) => c.textContent);
  expect(cells.slice(-5)).toEqual([board.rows.find((f) => f.ticker === 'SEAA')?.price, '—', '—', '—', '—']);
  expect(within(screen.getByRole('region', { name: 'Early turn' })).getAllByRole('button').map((b) => b.textContent)).toEqual(board.early.map((e) => e.ticker));
  // The next press reads them again, also when the board itself cannot be read at that moment.
  routes = [LOCKED, ...ROUTES];
  press('REFRESH');
  await waitFor(() => expect(part('rotation-cards').textContent).toContain(board.early_note));
  expect(document.body.textContent).not.toContain('The flows, the holders');
  expect(document.body.textContent).toContain('The board below was read before');
  const waiting = withExtras(sample.board as unknown as Main, null, false);
  expect([waiting.early_note, waiting.rows[0].held.text, waiting.rows[0].flow_1w.pct]).toEqual(['…', '…', null]);
});

it('says that no week is stored, or that the trail could not be read (SR23)', async () => {
  open('&page=trail', [[/trail/, { ok: true, weeks: [], start: null, end: null, etfs: [] }]]);
  await waitFor(() => expect(part('rotation-trail').textContent).toContain('No stored snapshots in range'));
  cleanup();
  open('&page=trail', [[/trail/, { ok: false, error: 'bad date' }, 400]]);
  await waitFor(() => expect(part('rotation-trail').textContent).toContain('The trail could not be read (bad date).'));
});

it('nothing stored: says what brings the first snapshot, and reads again (SR24, SH9b)', async () => {
  const message = 'No Sector Rotation data yet. The nightly run stores the first snapshot.';
  open('', [[/\/api\/rotation\/v2$/, { ok: true, as_of: null, message, help: board.help, up_volume: board.up_volume }]]);
  await waitFor(() => expect(part('next-step-card').textContent).toContain(message));
  routes = ROUTES;
  press('Read again');
  await waitFor(() => expect(part('rotation-cards')).toBeTruthy());
});

it('a locked store: says why and what to do; REFRESH reads again and the board stays while it cannot (SH9a)', async () => {
  open('', [LOCKED]);
  await waitFor(() => expect(part('notice').textContent).toBe('The board did not load (The store is locked by a job. Try again when it is done). Press Refresh to try again.'));
  routes = ROUTES;
  press('REFRESH');
  await ready();
  routes = [LOCKED, ...ROUTES];
  press('REFRESH');
  await waitFor(() => expect(part('notice').textContent).toContain('The board below was read before'));
  expect(part('rotation-cards')).toBeTruthy();
});

it('the address and a saved view keep every choice, never the open fund; an address of nothing known opens as usual', async () => {
  const { calls } = open('&group=theme&weeks=4&tab=flows&universe=wl%3Asample&period=1Y&scale=by-spread&look=list&sort=close&dir=desc');
  await ready();
  expect(tickers().length).toBe(inGroup('theme').length);
  fireEvent.click(row('THAA'));
  press('SAVE');
  fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'themes' } });
  fireEvent.click(screen.getAllByRole('button', { name: /^save$/i }).at(-1) as HTMLElement);
  await waitFor(() => expect(calls.some((c) => c.url.endsWith('/save'))).toBe(true));
  expect(JSON.parse(String(calls.find((c) => c.url.endsWith('/save'))?.body))).toEqual({
    name: 'themes',
    view: { v: 1, screen: { group: 'theme', weeks: 4, tab: 'flows', universe: 'wl:sample', period: '1Y', scale: 'by-spread', look: 'list', sort: { key: 'close', direction: 'desc' } } },
  });
  cleanup();
  open('&page=xx&group=nothing&weeks=99&universe=gone&period=9Y');
  await ready();
  expect(tickers()).toEqual(inGroup('sector'));
  expect(part('rotation-heatmap').textContent).toContain('All sectors · 36 names');
});
