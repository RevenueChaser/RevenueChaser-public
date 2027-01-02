/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { SHARED_KEY } from '../screener/filterState';
import { defaults } from '../screener/filters';
import type { Answer, Name, Page } from './data';
import around from './around.sample.json';
import file from './earnings.sample.json';
import EarningsScreen from './EarningsScreen';
import { tipsOf } from './Rail';
import { leadOf, plainPage, told, underLead } from './words';

/** The Earnings Radar screen against a door that answers from here, with the invented page of `earnings.sample.json`
 * (`module_earnings_radar/tests/radar_rows.py`): six companies, one to a section. The door answers v1's own page; `plain` is what the
 * screen makes of it (`words.ts`). */
const sample = file as unknown as { page: Page } & Record<'empty' | 'bare' | 'none' | 'old', Answer>;
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
const plain = plainPage(sample.page);
type Route = [when: RegExp, body: unknown, status?: number];

const WATCH: Route[] = [
  [/\/tick\/ZQAA$/, { ok: false, error: 'the job owns this list' }, 409],
  [/\/api\/watchlists$/, { ok: true, lists: [{ id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['ZQAA'] }] }],
];

let routes: Route[];
function open(address = '', answer: unknown = sample.page, status = 200) {
  window.history.replaceState(null, '', `/?view=board&board=module_earnings_radar&now=2026-12-24T12:30:00Z${address}`);
  routes = [[/\/api\/earnings\/v2(\?refresh=1)?$/, answer, status], [/\/earnings\/v2\/around\?/, { ok: true, ...around.none }], ...WATCH];
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET', body: init?.body });
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  return { ...render(<EarningsScreen />), calls };
}
const part = (name: string) => document.querySelector(`[data-rc="${name}"]`) as HTMLElement;
const settled = () => waitFor(() => expect(screen.getByRole('table', { name: 'Companies that report, by tier' })).toBeTruthy());
const rowOf = (ticker: string) => [...document.querySelectorAll<HTMLElement>('.rc-tr')].find((r) => r.querySelector('.rc-td-figure')?.textContent?.startsWith(ticker)) as HTMLElement;
const shown = () => names.map((n) => n.ticker).filter((t) => rowOf(t) !== undefined);
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const key = (k: string, on: Element = document.body) => fireEvent.keyDown(on, { key: k });
const tight = (text: string | null | undefined) => (text ?? '').replace(/\s/g, '');
const names: Name[] = (plain.sections ?? []).flatMap((s) => s.rows);
const notices = () => [...document.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent).join(' | ');
const rail = () => part('earnings-rail');

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("opens on v1's page: its counts, notices, help, folds and last sync, the clock, and starts nothing (ER1, ER12c, SH11)", async () => {
  const { calls } = open();
  await settled();
  const d = plain;
  expect(part('earnings-lead').querySelector('h2')?.textContent).toBe(leadOf(names));
  expect(part('earnings-lead').querySelector('p')?.textContent).toBe(underLead(d));
  for (const n of d.notices ?? []) expect(notices()).toContain(n);
  expect(part('earnings-help').textContent).toContain(d.help);
  for (const c of (d.columns ?? []).filter((x) => x.tip !== '')) expect(part('earnings-help').textContent).toContain(c.tip);
  const folds = [...document.querySelectorAll('[data-rc="earnings-fold"]')];
  expect(part('app-bar')?.textContent).toContain('13:30 Amsterdam');
  expect(folds.map((f) => f.querySelector('summary')?.textContent)).toEqual(d.folds?.map((f) => f.title));
  d.folds?.forEach((f, i) => {
    for (const b of f.blocks) for (const text of b.kind === 'head' ? [b.text] : b.kind === 'note' ? b.lines : [...b.head, ...b.rows.flat()]) expect(tight(folds[i].textContent)).toContain(tight(text));
  });
  expect(part('panel-footer').textContent).toContain(d.last_sync);
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

it("the gates box holds v1's lines: what went in, what was scored, and who was not and why (ER2)", async () => {
  open();
  await settled();
  const lines = [...part('earnings-gates').querySelectorAll('p')];
  expect(lines.map((l) => l.textContent)).toEqual(plain.gates?.map((line) => line.map((p) => p.t).join('')));
  expect(lines[1].textContent).toContain('ZQXX');
});

it.each(['scan', 'earnings', 'gex', 'full&page=decision', 'full&page=earnings', 'full&page=gex'])("%s: every cell holds v1's figures in plain words (ER3, ER6, ER13, #3266)", async (tab) => {
  open(`&tab=${tab}`);
  await settled();
  const heads = [...document.querySelectorAll('[data-rc="header-cell"], .rc-th-cell, .rc-th')].map((h) => tight(h.textContent)).join('|');
  for (const n of names) {
    const drawn = tight(rowOf(n.ticker).textContent);
    expect(drawn).toContain(tight(n.name));
    for (const c of plain.columns ?? []) {
      if (!heads.split('|').some((h) => h.startsWith(tight(c.label)))) continue;
      const cell = n.cells[c.id];
      for (const part of [cell, ...(cell.marks ?? []), ...(cell.bars ?? []), ...(cell.chips ?? [])]) expect(drawn, `${n.ticker} ${c.id}`).toContain(tight(part.t));
      for (const text of [cell.sub, cell.tag, cell.line?.at, cell.line?.now, ...(cell.levels ?? []).filter((l) => ['put', 'magnet', 'call'].includes(l.kind)).map((l) => l.strike)]) if (text) expect(drawn, `${n.ticker} ${c.id}`).toContain(tight(text));
    }
  }
});

it('a line stands in Beat/miss where the EPS numbers change basis, and nowhere else (#2777)', async () => {
  open('&tab=full&page=earnings');
  await settled();
  const cuts = (ticker: string) => [...rowOf(ticker).querySelectorAll('.rc-er-beats > i')].map((i) => i.hasAttribute('data-cut'));
  expect(cuts('ZQAA')).toEqual([false, false, false, false, false, false, true, false]);
  expect(cuts('ZQDD')).toEqual([false, false]);
});

it.each(['scan', 'earnings', 'gex', 'full&page=gex'])("%s: the report's day stands under the ticker, the last day to trade before it in the tip and the open name (#2383)", async (tab) => {
  open(`&tab=${tab}`);
  await settled();
  for (const n of names) {
    const cell = rowOf(n.ticker).querySelector('.rc-er-company') as HTMLElement;
    expect(cell.querySelector('small')?.textContent, n.ticker).toBe(n.cells.datetime.t);
    expect(cell.title, n.ticker).toBe(`trade by ${n.cells.tradeBy.t}. ${n.cells.tradeBy.tip}`);
  }
  fireEvent.click(rowOf('ZQFF'));
  expect(rail().querySelector('header')?.textContent).toContain('28 Dec, time unknown · trade by —');
});

it('a card that stands on the filing day says why, in every view without the day column (#2830)', async () => {
  const why = 'The 10-K was filed on 2026-12-09, so this report is out. The calendar still waits for it on 2026-12-18.';
  const moved = (n: Name): Name => (n.ticker === 'ZQAA' ? { ...n, cells: { ...n.cells, datetime: { ...n.cells.datetime, t: '12/09 —', tip: why } } } : n);
  open('&tab=scan', { ...sample.page, sections: (sample.page.sections ?? []).map((s) => ({ ...s, rows: s.rows.map(moved) })) });
  await settled();
  const cell = rowOf('ZQAA').querySelector('.rc-er-company') as HTMLElement;
  expect(cell.querySelector('small')?.textContent).toBe('9 Dec, time unknown');
  expect(cell.title).toContain('The 10-K was filed on 9 Dec 2026, so this report is out. The calendar still waits for it on 18 Dec 2026. trade by ');
});

it('a day that nothing confirms says so under the ticker (#2990)', async () => {
  const moved = (n: Name): Name => (n.ticker === 'ZQAA' ? { ...n, cells: { ...n.cells, datetime: { t: '12/24 AM unconfirmed' } } } : n);
  open('&tab=scan', { ...sample.page, sections: (sample.page.sections ?? []).map((s) => ({ ...s, rows: s.rows.map(moved) })) });
  await settled();
  const marked = [...document.querySelectorAll('.rc-er-company > small')].filter((e) => e.textContent?.includes('unconfirmed'));
  expect(marked.map((e) => e.textContent)).toEqual(['24 Dec, before open, unconfirmed']);
});

it('the set of Full that has the day as a column does not say it twice (#2383)', async () => {
  open('&tab=full&page=decision');
  await settled();
  for (const n of names) expect(rowOf(n.ticker).textContent?.split(n.cells.datetime.t)).toHaveLength(2);
});

it('the four views and the three sets of Full are picked by a press and stand in the address (ER3, SH14)', async () => {
  open();
  await settled();
  const head = (label: string) => screen.queryAllByRole('columnheader').some((h) => tight(h.textContent).startsWith(tight(label)));
  expect([head('Gamma levels'), head('Edge')]).toEqual([true, false]);
  press('Earnings');
  expect([head('Gamma levels'), head('Edge')]).toEqual([false, true]);
  press('Full');
  press('GEX & Liquidity');
  expect([head('Gamma levels'), head('Share volume'), head('Edge')]).toEqual([true, true, false]);
  await waitFor(() => {
    expect(window.location.search).toContain('tab=full');
    expect(window.location.search).toContain('page=gex');
  });
});

it('Scan shows the implied move and the last four reactions, which a header press sorts by their size (#2382)', async () => {
  open();
  await settled();
  const heads = screen.getAllByRole('columnheader').map((h) => h.textContent);
  const at = heads.indexOf('Implied move'); // the folds under the board have tables of their own
  expect(heads.slice(at, at + 3)).toEqual(['Implied move', 'Last 4 reactions', 'Gamma levels']);
  const cell = rowOf('ZQAA').querySelectorAll('[role="cell"]')[heads.indexOf('Last 4 reactions')];
  expect(cell?.textContent).toBe('-2%+11%+6%-13%');
  const drawn = () => [...document.querySelectorAll('.rc-tr')].flatMap((r) => r.querySelector('.rc-td-figure')?.textContent?.slice(0, 4) ?? []);
  const before = drawn();
  press('Sort by Last 4 reactions');
  const bySize = ['ZQAA', 'ZQDD', 'ZQEE', 'ZQFF', 'ZQCC', 'ZQBB']; // within each section
  expect(before).not.toEqual(bySize);
  expect(drawn()).toEqual(bySize);
  press('Full');
  press('GEX & Liquidity');
  expect(screen.getAllByRole('columnheader').map((h) => h.textContent)).toContain('Liquidity');
});

it("the column picker takes a column out of the table and puts it back; it is kept (ER3f)", async () => {
  open();
  await settled();
  const box = () => screen.getByRole('menuitemcheckbox', { name: /Implied move$/, hidden: true });
  const head = () => screen.queryAllByRole('columnheader').some((h) => h.textContent === 'Implied move');
  expect(head()).toBe(true);
  fireEvent.click(box());
  expect(head()).toBe(false);
  fireEvent.click(box());
  expect(head()).toBe(true);
});

it('a chip narrows the rows and the counts, stands in the filter line, and Reset all takes it off (ER4)', async () => {
  open();
  await settled();
  press('Score ≥ 6');
  expect(shown()).toEqual(['ZQAA', 'ZQDD']);
  expect(screen.getByRole('button', { name: 'Score ≥ 6' }).getAttribute('aria-pressed')).toBe('true');
  expect(part('filter-context').textContent).toContain('2 of 6 names; 1 filter is on:');
  const group = [...document.querySelectorAll('[data-rc="table-group"]')].map((g) => g.textContent);
  expect(group.map((g) => /\d+\/\d+/.exec(g ?? '')?.[0])).toEqual(['2/2', '0/3', '0/1']);
  fireEvent.click(rowOf('ZQDD'));
  expect(rail()).not.toBeNull();
  press('Watchlist');
  expect(shown()).toEqual(['ZQAA']);
  await waitFor(() => expect(rail()).toBeNull());
  press('Reset all');
  expect(shown()).toHaveLength(6);
  expect(rail()).toBeNull();
});

it('the search and a shared filter narrow the rows (ER4)', async () => {
  open();
  await settled();
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search ticker / name' }), { target: { value: 'forge' } });
  expect(shown()).toEqual(['ZQAA']);
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search ticker / name' }), { target: { value: '' } });
  expect(shown()).toHaveLength(6);
  for (const label of ['Index', 'Market cap', 'Sector', 'Theme (10-K)']) expect(screen.getAllByText(label).length).toBeGreaterThan(0);
  expect(screen.queryByText('Next earnings')).toBeNull();
});

const MENUS = [
  ['Index', 'they are names on this board that pass your other filters', 'S&P 500', '2'],
  ['Market cap', 'Latest market value', 'Small $300M – 2B', '1'],
  ['Sector', 'Up to four GICS levels', 'Financialssector', '1'],
  ['Theme (10-K)', '10-K business description', 'Machinescoarse', '1'],
];
it.each(MENUS)('%s: a count on each choice, its (i) text, and the table follows (ER4, SH13)', async (label, about, choice, count) => {
  const { container } = open();
  await settled();
  fireEvent.click(screen.getByRole('button', { name: `About ${label}` }));
  expect(container.querySelector('.rc-filter-about')?.textContent).toContain(about);
  fireEvent.click(container.querySelector(`.rc-filter[aria-label^="${label}:"]`) as Element);
  const menu = () => part('filter-menu');
  const row = () => [...menu().querySelectorAll('button, label')].find((el) => el.textContent?.trim() === `${choice}${count}`) as HTMLElement;
  if (row() === undefined) for (const f of menu().querySelectorAll('[data-key^="family:"]')) if (row() === undefined) fireEvent.click(f);
  fireEvent.click(row().querySelector('input') ?? row());
  if (label === 'Market cap') fireEvent.click(within(menu()).getByRole('button', { name: 'Apply' }));
  await waitFor(() => expect(part('filter-context').textContent).toContain(`${count} of 6 names; 1 filter is on`));
  expect(shown()).toHaveLength(Number(count));
});

it('the filters are kept from the other boards and in the address, a dropped one is said, the earnings week of the others stays, and they can be this board alone (SH14, SH15)', async () => {
  window.localStorage.setItem(SHARED_KEY, JSON.stringify({ v: 1, ...defaults(), earn: '0', gics: { key: 'Utilities', label: 'Utilities', level: 1 } }));
  open();
  await settled();
  await waitFor(() => expect(document.querySelector('.rc-filter-notes')?.textContent).toBe('Saved sector “Utilities” has no names on this board, so it was cleared.'));
  act(() => void window.dispatchEvent(new StorageEvent('storage', { key: SHARED_KEY, newValue: JSON.stringify({ index: 'SP500', earn: '0' }) })));
  await waitFor(() => expect(part('filter-context').textContent).toContain('2 of 6 names; 1 filter is on'));
  press('Reset all');
  await waitFor(() => expect(part('filter-context').textContent).toContain('6 of 6 names; no filter is on'));
  await waitFor(() => expect(decodeURIComponent(window.location.hash)).toContain('"index":"all"'));
  expect(JSON.parse(window.localStorage.getItem(SHARED_KEY) ?? '{}').earn).toBe('0');
  fireEvent.click(screen.getByRole('checkbox', { name: 'Same filters on every board' }));
  expect(window.localStorage.getItem(`${SHARED_KEY}.module_earnings_radar`)).not.toBeNull();
});

it('the watch lists open from the tile left of the ticker and in the open name: its count, the groups, a refusal in words, Escape closes (ER12a, SH12)', async () => {
  open();
  await settled();
  await waitFor(() => expect(rowOf('ZQAA').querySelector('.rc-symbol-count')?.textContent).toBe('1'));
  fireEvent.click(rowOf('ZQAA'));
  expect(rail().querySelector('.rc-symbol-count')?.textContent).toBe('1');
  fireEvent.click(within(rowOf('ZQAA')).getByRole('button', { name: 'ZQAA — watch lists' }));
  expect([...document.querySelectorAll('.rc-sheet-group')].map((g) => g.textContent)).toEqual(['Your lists']);
  const core = screen.getByRole('menuitemcheckbox', { name: /Core/ });
  expect(core.getAttribute('aria-checked')).toBe('true');
  expect(screen.getByRole('menuitem', { name: 'Open Watch lists' })).toBeTruthy();
  await act(async () => fireEvent.click(core));
  await waitFor(() => expect(part('watch-refused')?.textContent).toBe('Not changed: the job owns this list'));
  fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
  await waitFor(() => expect(part('watchlist-sheet')).toBeNull());
});

it("the tiers stand in v1's order, one heading a tier, with the session on each row (ER5, ER11b, #3266)", async () => {
  open();
  await settled();
  const titles = [...document.querySelectorAll('[data-rc="table-group"] .rc-group-cap')].map((g) => g.textContent ?? '');
  expect(titles).toHaveLength(plain.sections?.length ?? 0);
  plain.sections?.forEach((s, i) => expect(titles[i]).toContain(s.title));
  expect(shown()).toEqual((sample.page.sections ?? []).flatMap((s) => s.rows).map((n) => n.ticker));
});

it('the names without options are folded under the list: a press or a search shows them, and the keys pass them by (#2822)', async () => {
  const sections = (sample.page.sections ?? []).map((s, i, all) => (i === all.length - 1 ? { ...s, title: "No options in the evening's chain", closed: true } : s));
  open('', { ...sample.page, sections });
  await settled();
  const last = sections.at(-1)?.rows[0] as Name;
  const before = sections.at(-2)?.rows[0] as Name;
  expect(shown()).toEqual(names.map((n) => n.ticker).filter((t) => t !== last.ticker));
  const group = () => screen.getByRole('button', { name: /No options in the evening/ });
  expect(group().getAttribute('aria-expanded')).toBe('false');
  for (let i = 0; i < sections.length + 1; i++) key('j');
  await waitFor(() => expect(rail().textContent).toContain(before.ticker));
  key('Escape');
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search ticker / name' }), { target: { value: last.ticker } });
  await waitFor(() => expect(shown()).toEqual([last.ticker]));
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search ticker / name' }), { target: { value: '' } });
  await waitFor(() => expect(rowOf(last.ticker)).toBeUndefined());
  fireEvent.click(group());
  expect(rowOf(last.ticker)).toBeDefined();
});

it("an open name holds v1's drawer: tiles, rules, radar, structure and every column with its words (ER7, ER6)", async () => {
  open();
  await settled();
  for (const n of names) {
    fireEvent.click(rowOf(n.ticker));
    const drawn = tight(rail().textContent);
    for (const t of n.card.tiles) expect(drawn).toContain(tight(t.label + t.value + t.note));
    for (const r of n.card.rules) expect(drawn).toContain(tight(r.why + r.role));
    for (const a of n.card.radar) expect(drawn).toContain(tight(a.label));
    for (const s of n.card.structure) expect(drawn).toContain(tight(s.k + s.v));
    for (const c of plain.columns ?? []) for (const tip of tipsOf(n, c.id)) expect(drawn, `${n.ticker} ${c.id}`).toContain(tight(tip));
    for (const title of Object.values(sample.page.groups ?? {})) expect(drawn).toContain(tight(title));
    fireEvent.click(rowOf(n.ticker));
    expect(rail()).toBeNull();
  }
});

it('an opened name asks for its own moves around earnings once, and a REFRESH asks again (C47)', async () => {
  const { calls } = open();
  await settled();
  const asked = () => calls.filter((c) => c.url.includes('earnings/v2/around')).map((c) => c.url);
  expect(asked()).toEqual([]);
  fireEvent.click(rowOf('ZQAA'));
  await waitFor(() => expect(part('earnings-around').textContent).toContain('No past report is stored for this company.'));
  expect(asked()).toEqual(['/api/earnings/v2/around?ticker=ZQAA']);
  press('4Q');
  expect(asked()).toHaveLength(1);
  press(/REFRESH/i);
  await waitFor(() => expect(asked()).toHaveLength(2));
});

it('an old close stands with its day in the panel too (#2819)', async () => {
  open();
  await settled();
  fireEvent.click(rowOf('ZQBB'));
  expect(rail().textContent).toContain('$41.20 close 4 Dec · 24 Dec, before open');
});

it('a name without quarters lists its averages in the words of v1, and draws no empty chart (ER8)', async () => {
  open();
  await settled();
  const n = names.find((x) => x.ticker === 'ZQCC') as Name;
  expect(n.card.quarters).toEqual([]);
  fireEvent.click(rowOf('ZQCC'));
  const drawn = tight(rail().textContent);
  for (const said of ['Avg actual move: —', 'Avg implied move: not stored', 'Over-implied rate: Insufficient history', 'EPS beat rate: —', 'Avg EPS surprise: —', 'Latest consensus: —']) expect(drawn).toContain(tight(said));
  expect(rail().textContent?.match(/No completed earnings history\./g)).toHaveLength(2);
  expect(rail().querySelector('canvas, .rc-er-move')).toBeNull();
});

it('the gamma levels name the put wall, the magnet and the call wall beside their strikes (ER6)', async () => {
  open('&tab=gex');
  await settled();
  const levels = names.flatMap((n) => n.cells.gex?.levels ?? []).filter((l) => ['put', 'magnet', 'call'].includes(l.kind));
  expect(levels.length).toBeGreaterThan(0);
  expect([...document.querySelectorAll('.rc-er-levels > *')].map((e) => tight(e.textContent)).sort()).toEqual(levels.map((l) => tight(`${l.kind} ${l.strike}`)).sort());
});

it("the charts' figures and quarters for 8 and for 4 quarters, the move on its implied band (ER8)", async () => {
  open();
  await settled();
  const n = names.find((x) => x.ticker === 'ZQAA') as Name;
  fireEvent.click(rowOf('ZQAA'));
  for (const w of ['8', '4'] as const) {
    fireEvent.click(within(rail()).getByRole('button', { name: `${w}Q` }));
    const drawn = tight(rail().textContent);
    const quarters = n.card.quarters.slice(-Number(w));
    for (const [k, v] of Object.values(n.card.figures[w] ?? {}).flat()) expect(drawn).toContain(tight(`${k}:${v}`));
    expect(rail().querySelectorAll('tbody tr')).toHaveLength(quarters.length);
    for (const q of quarters) expect(drawn).toContain(tight(told(q.date) + q.words.eps + q.words.est + q.words.surprise + q.words.actual + q.words.implied + q.words.revenue));
    const svg = rail().querySelector('.rc-er-move svg') as SVGElement;
    expect(svg.querySelectorAll('rect')).toHaveLength(quarters.filter((q) => q.implied !== null).length);
    const over = quarters.filter((q) => q.actual !== null && q.implied !== null && Math.abs(q.actual) > q.implied);
    expect(svg.querySelectorAll('circle[data-ring]')).toHaveLength(over.length);
  }
  await waitFor(() => expect(window.location.search).toContain('window=4'));
});

it("v1's keys: j, k, Enter, Esc, 1 to 4 and the slash, and none of them inside a field (ER10d)", async () => {
  open();
  await settled();
  const on = () => rail()?.querySelector('header')?.textContent ?? null;
  key('Enter');
  expect(on()).toContain('Aster Forge');
  key('j');
  expect(on()).toContain('Dunmore Foods');
  key('k');
  key('k');
  expect(on()).toContain('Aster Forge');
  key('Escape');
  expect(rail()).toBeNull();
  key('2');
  await waitFor(() => expect(window.location.search).toContain('tab=earnings'));
  key('/');
  const field = screen.getByRole('searchbox', { name: 'Search ticker / name' });
  expect(document.activeElement).toBe(field);
  key('j', field);
  key('3', field);
  expect(rail()).toBeNull();
  expect(window.location.search).toContain('tab=earnings');
});

it("v1's own notices stand over the page (SH10)", async () => {
  open('', { ...sample.page, notices: ['Data incomplete. The calendar did not answer for 1 day.'] });
  await settled();
  expect(notices()).toContain('Data incomplete. The calendar did not answer for 1 day.');
});

it.each(['empty', 'bare', 'none', 'old'] as const)('%s: says what there is and what comes next, with no table (ER10a, ER10b, ER10c, SH9b, SH9c)', async (state) => {
  const answer = sample[state];
  open('', answer);
  await waitFor(() => expect(notices()).toContain(answer.message));
  expect(notices()).toContain(answer.hint);
  if (state === 'empty') expect(part('panel-footer').textContent).toMatch(/Generated .*2026,? 11:35 UTC|Generated 2026-12-24 11:35 UTC/);
  expect(screen.queryByRole('table', { name: 'Companies that report, by tier' })).toBeNull();
  if (state === 'bare') expect(part('earnings-gates')).toBeTruthy();
});

it('REFRESH reads the page again and starts no run; a failed read keeps the board and says so (ER9a, SH9a)', async () => {
  const { calls } = open();
  await settled();
  routes = [[/\/api\/earnings\/v2/, { ok: false, message: 'The dashboard is restarting.' }, 503]];
  press('REFRESH');
  await waitFor(() => expect(notices()).toContain('could not be read now (The dashboard is restarting)'));
  expect(shown()).toHaveLength(6);
  expect(calls.filter((c) => c.url.startsWith('/api/earnings/')).map((c) => `${c.method} ${c.url}`)).toEqual(['GET /api/earnings/v2', 'GET /api/earnings/v2?refresh=1']);
});

const started: Route[] = [[/\/run\/earnings$/, { ok: true, job_id: 'j1' }, 202], [/\/api\/job\/j1$/, { ok: true, job: { status: 'done', message: 'No earnings events on these days.' } }]];
const presses = (calls: Array<{ url: string; method: string; body: unknown }>) => calls.filter((c) => c.method === 'POST' && c.url.includes('/run/')).map((c) => [c.url, c.body]);

it('Fetch: today, or the days picked one by one or a month at a time; the board is read again and the run is heard (ER9a, ER9b, SH6m)', async () => {
  const { calls } = open();
  await settled();
  routes = [...started, ...routes];
  press('Fetch…');
  const days = part('earnings-days');
  expect(days.querySelectorAll('table')).toHaveLength(6);
  expect(days.querySelector('[aria-current="date"]')?.getAttribute('aria-label')).toBe('2026-12-24');
  const pick = (name: string) => fireEvent.click(within(days).getByRole('button', { name }));
  expect((screen.getByRole('button', { name: 'Fetch selected (0)' }) as HTMLButtonElement).disabled).toBe(true);
  pick('2026-12 · all weekdays');
  expect(screen.getByRole('button', { name: 'Fetch selected (23)' })).toBeTruthy();
  pick('2026-12 · all weekdays');
  pick('2026-12-29');
  pick('2026-12-28');
  pick('2026-12-30');
  pick('2026-12-30');
  expect(presses(calls)).toEqual([]);
  press('Fetch selected (2)');
  expect(part('earnings-days')).toBeNull();
  expect((screen.getByRole('button', { name: 'Fetching…' }) as HTMLButtonElement).disabled).toBe(true);
  await waitFor(() => expect(notices()).toContain('No earnings events on these days.'), { timeout: 6000 });
  expect(presses(calls)).toEqual([['/run/earnings', 'dates=2026-12-28%2C2026-12-29']]);
  await waitFor(() => expect(calls.filter((c) => c.url === '/api/earnings/v2?refresh=1')).toHaveLength(1));
  press('Fetch…');
  press('Fetch today');
  await waitFor(() => expect(calls.filter((c) => c.url === '/api/earnings/v2?refresh=1')).toHaveLength(2), { timeout: 6000 });
  expect(presses(calls).map((p) => p[1])).toEqual(['dates=2026-12-28%2C2026-12-29', 'dates=2026-12-24']);
}, 15_000);

const SYNC = 'Thursday, December 24, 2026 06:35 ET';
const KEPT = { id: '20261224T140205123456Z', names: 83, last_sync: SYNC };
const counts = (names: number, picked: number, kept: typeof KEPT | null = null, uncovered = 0): Route => [
  /\/api\/earnings\/v2\/before-fetch/,
  { ok: true, board: { names, last_sync: names === 0 ? '' : SYNC }, kept, picked: { days: 1, names: picked, days_not_covered: uncovered } },
];
const before = () => part('earnings-before');

it('the Fetch window says what the board holds and what the picked days would leave, and warns when that is less (KER1)', async () => {
  const { calls } = open();
  await settled();
  routes = [counts(83, 1), ...routes];
  press('Fetch…');
  await waitFor(() => expect(before().textContent).toBe(`On the board now: 83 companies, last sync ${SYNC}.A Fetch for today replaces them with at most 1 company.`));
  expect(before().querySelector('[data-rc="notice"]')?.textContent).toContain('at most 1 company');
  const pick = (name: string) => fireEvent.click(within(part('earnings-days')).getByRole('button', { name }));
  routes = [counts(83, 90), ...routes];
  pick('2026-12-28');
  pick('2026-12-29');
  await waitFor(() => expect(before().textContent).toContain('A Fetch for the 2 picked days replaces them with at most 90 companies.'));
  expect(before().querySelector('[data-rc="notice"]')).toBeNull();
  routes = [counts(83, 0, null, 1), ...routes];
  pick('2026-12-28');
  await waitFor(() => expect(before().textContent).toContain('The stored calendar has no report for 2026-12-29. A Fetch leaves the board as it is. The stored calendar does not reach 1 of these days.'));
  expect(part('earnings-kept')).toBeNull();
  routes = [[/before-fetch/, { ok: false, error: 'the store is locked' }, 500], ...routes];
  pick('2026-12-30');
  await waitFor(() => expect(before().textContent).toBe('The companies could not be counted (the store is locked). A Fetch still works.'));
  expect((screen.getByRole('button', { name: 'Fetch selected (2)' }) as HTMLButtonElement).disabled).toBe(false);
  expect(calls.filter((c) => c.url.includes('before-fetch')).map((c) => decodeURIComponent(c.url.split('dates=')[1]))).toEqual(['2026-12-24', '2026-12-28,2026-12-29', '2026-12-29', '2026-12-29,2026-12-30']);
  expect(presses(calls)).toEqual([]);
});

it('the page before this one is put back at one press; a page that moved since is refused and said (KER2)', async () => {
  const { calls } = open();
  await settled();
  routes = [counts(1, 0, KEPT), [/\/run\/earnings\/put-back$/, { ok: false, error: 'The kept pages changed since this screen was read, so nothing was put back. Open Fetch again.' }, 409], ...routes];
  press('Fetch…');
  await waitFor(() => expect(part('earnings-kept').textContent).toContain(`The page before this one: 83 companies, last sync ${SYNC}.`));
  press('Put it back');
  await waitFor(() => expect(notices()).toContain('Put back refused: The kept pages changed since this screen was read'));
  expect(part('earnings-days')).toBeNull();
  expect(calls.some((c) => c.url === '/api/earnings/v2?refresh=1')).toBe(false);
  routes = [[/\/run\/earnings\/put-back$/, { ok: true, job_id: 'j1' }, 202], [/\/api\/job\/j1$/, { ok: true, job: { status: 'done', message: 'The page is back.' } }], ...routes];
  press('Fetch…');
  await waitFor(() => expect(part('earnings-kept')).toBeTruthy());
  press('Put it back');
  await waitFor(() => expect(notices()).toContain('The page is back.'), { timeout: 6000 });
  expect(presses(calls)).toEqual(Array(2).fill(['/run/earnings/put-back', `page=${KEPT.id}`]));
  await waitFor(() => expect(calls.filter((c) => c.url === '/api/earnings/v2?refresh=1')).toHaveLength(1));
}, 15_000);

it('a board with no name on it can be fetched too; a refused press says why and the board stays (ER9a)', async () => {
  const { calls } = open('', sample.none);
  await waitFor(() => expect(notices()).toContain(sample.none.message));
  routes = [[/\/run\/earnings$/, { ok: false, error: 'Another job or a store build is running. Press Fetch again when it has ended.' }, 409], ...routes];
  press('Fetch…');
  press('Fetch today');
  await waitFor(() => expect(notices()).toContain('Fetch refused: Another job or a store build is running. Press Fetch again when it has ended.'));
  expect(notices()).toContain(sample.none.message);
  expect(calls.filter((c) => c.url.includes('refresh=1'))).toHaveLength(0);
});

it('a board that never loaded says why and how to try again (SH9a)', async () => {
  open('', { ok: false, message: 'The dashboard is down.' }, 502);
  await waitFor(() => expect(notices()).toContain('The board did not load (The dashboard is down). Press REFRESH to try again.'));
});

it('opens on the company of the address; one the filters hide, or that is not here, is said (#1238)', async () => {
  const one = open('&open=ZQDD');
  await settled();
  expect(part('detail-rail').getAttribute('aria-label')).toBe('ZQDD');
  one.unmount();
  window.localStorage.setItem(SHARED_KEY, JSON.stringify({ ...defaults(), mc: { b: [], min: 9e15, max: null } }));
  const hidden = open('&open=ZQDD');
  await waitFor(() => expect(document.body.textContent).toContain('ZQDD is hidden by your filters.'));
  expect(document.querySelector('[data-rc="detail-rail"]')).toBeNull();
  hidden.unmount();
  open('&open=ZZZZ');
  await waitFor(() => expect(document.body.textContent).toContain('ZZZZ is not on this board.'));
});

it('one stored revenue draws no chart of one bar and says why; its figure stays', async () => {
  const lone = (n: Name): Name => (n.ticker === 'ZQAA' ? { ...n, card: { ...n.card, quarters: n.card.quarters.map((q, i) => (i === 6 ? q : { ...q, revenue_actual: null })) } } : n);
  open('', { ...sample.page, sections: (sample.page.sections ?? []).map((s) => ({ ...s, rows: s.rows.map(lone) })) });
  await settled();
  fireEvent.click(rowOf('ZQAA'));
  expect(rowOf('ZQAA').dataset.open).toBe('true');
  expect(rail().textContent).toContain('Revenue is stored for one quarter only: no chart.');
  expect(tight(rail().textContent)).toContain('Latestrevenue:');
});
