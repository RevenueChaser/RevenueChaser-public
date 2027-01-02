/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { forgetTickerNames } from '../components/tickers';
import { defaults } from '../screener/filters';
import { SHARED_KEY } from '../screener/filterState';
import { plain, statementChart, type Answer, type Block, type Names } from './data';
import file from './financials.sample.json';
import FinancialsScreen from './FinancialsScreen';

/** The Financials screen against a door that answers from here, with the invented companies of `financials.sample.json`
 * (`module_financials/tests/financials_rows.py`): AAPL stands for the name v1 opens on, with NORD's numbers. */
const raw = file as unknown as Record<'nord' | 'bnkx' | 'loss' | 'thnq' | 'nosc', Answer> & { names: Names };
/** What the screen writes for the answers of the sample. */
const sample = { nord: plain(raw.nord), bnkx: plain(raw.bnkx), loss: plain(raw.loss), thnq: plain(raw.thnq), nosc: plain(raw.nosc), names: raw.names };
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
type Route = [when: RegExp, body: unknown, status?: number];
const AAPL: Answer = { ...sample.nord, ticker: 'AAPL', company: 'First Sample' };
const NAMES: Names = { ...sample.names, rows: [{ ...sample.names.rows[0], ticker: 'AAPL', name: 'First Sample' }, ...sample.names.rows] };
const read = (ticker: string, body: Answer): Route => [new RegExp(`/api/financials/v2\\?ticker=${ticker}(&refresh=1)?$`), body];
const ROUTES: Route[] = [
  [/\/api\/financials\/v2\/names$/, NAMES],
  read('AAPL', { ...raw.nord, ticker: 'AAPL', company: 'First Sample' }), read('NORD', raw.nord), read('BNKX', raw.bnkx), read('LOSS', raw.loss), read('THNQ', raw.thnq), read('NOSC', raw.nosc),
  [/\/api\/watchlists$/, { ok: true, lists: [{ id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['NORD', 'BRIK'] }] }],
  [/\/api\/settings\/tickers$/, { tickers: [] }],
];
const LOCKED = { ok: false, error: 'store_locked', message: 'The store is locked by the builder.', remedy: 'Try again in a minute.' };

let routes: Route[];
function open(address = '', more: Route[] = []) {
  window.history.replaceState(null, '', `/?view=board&board=module_financials&now=2026-09-29T13:00:00Z${address}`);
  routes = [...more, ...ROUTES];
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET', body: init?.body });
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  return { ...render(<FinancialsScreen />), calls };
}
const reads = (calls: Array<{ url: string }>) => calls.map((c) => c.url).filter((u) => u.startsWith('/api/financials/v2?'));
const picker = () => screen.getByRole('combobox', { name: 'Company: ticker or name' }) as HTMLInputElement;
const part = (name: string) => document.querySelector(`[data-rc="${name}"]`);
const settled = (ticker: string) =>
  waitFor(() => {
    expect(part('financials-sub')?.textContent).toContain(` ${ticker} · Fin Research`);
    expect(picker().value).toMatch(new RegExp(`^${ticker} — `));
  });
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const notices = () => [...document.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent).join(' | ');
const lines = (table: Element) => [...table.querySelectorAll('tr')].map((r) => [...r.children].map((c) => c.textContent));
const blocks = <K extends Block['kind']>(a: Answer, section: string, kind: K) =>
  a.sections.find((s) => s.key === section)!.blocks.filter((b): b is Extract<Block, { kind: K }> => b.kind === kind);
function choose(text: string) {
  fireEvent.focus(picker());
  fireEvent.change(picker(), { target: { value: text } });
  fireEvent.keyDown(picker(), { key: 'Enter' });
}
/** Every pair, sentence and table row of one model, as the panel draws them. */
function holds(a: Answer, section: string) {
  const panel = part(`financials-${section}`) as Element;
  const drawn = [...panel.querySelectorAll('.rc-pairs > div')].map((r) => [...r.children].map((c) => c.textContent));
  expect(drawn).toEqual(blocks(a, section, 'pairs').flatMap((b) => b.rows.map((r) => [r.label, `${r.value}${r.grade ?? ''}`])));
  for (const b of blocks(a, section, 'pairs')) expect(panel.textContent).toContain(`${b.title}`);
  expect([...panel.querySelectorAll('table.rc-fin-table:not(.rc-steps)')].map(lines)).toEqual(blocks(a, section, 'table').map((b) => [b.head, ...b.rows]));
  for (const b of [...blocks(a, section, 'text').map((x) => x.text), ...blocks(a, section, 'pairs').flatMap((x) => x.foot ?? [])]) expect(panel.textContent).toContain(b);
}

beforeEach(() => {
  window.localStorage.clear();
  forgetTickerNames();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("opens on v1's first company: header, Source, warnings, help and the last line in v1's words; starts nothing (FI1, FI3, FI18, SH11)", async () => {
  const { calls } = open();
  await settled('AAPL');
  expect(part('financials-sub')?.textContent).toBe('First Sample AAPL · Fin Research — Quick Remarks + Financial ModelStatements filed 30 Jul 2026');
  const facts = part('financials-facts')?.textContent;
  for (const f of AAPL.facts) expect(facts).toContain(`${f.label}${f.value}${f.note}`);
  expect(part('financials-source')?.textContent).toBe(`Source: ${AAPL.source}`);
  const banner = part('banner')?.textContent;
  for (const w of AAPL.warnings) expect(banner).toContain(w);
  expect(part('financials-help')?.textContent).toContain(AAPL.help);
  expect(part('financials-disclaimer')?.textContent).toBe(AAPL.disclaimer);
  expect(part('panel-footer')?.textContent).toMatch(new RegExp('^SEC company facts .*as of 28 Sep.*live read$'));
  await waitFor(() => expect(calls.some((c) => c.url === '/api/settings/tickers')).toBe(true));
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
  expect(reads(calls)).toEqual(['/api/financials/v2?ticker=AAPL']);
});

it('days, share counts and the store are written in words', () => {
  expect(plain({ filed: '2026-07-30', as_of: '2026-09-28', rows: ['140,000,000.00', '1,234.50', '$-354.34', "2021: missing ['ebitda', 'capex']", 'Source: ticker_scores'] })).toEqual(
    { filed: '30 Jul 2026', as_of: '2026-09-28', rows: ['140,000,000', '1,234.50', '-$354.34', '2021: missing ebitda, capex', "Source: Asymmetric Growth's stored scores"] },
  );
});

it('Quick Remarks: the score, the tags and three signal cards, an unknown line said as unknown; a name without a score says so (FI2, FI21)', async () => {
  open('&ticker=NORD');
  await settled('NORD');
  const card = part('financials-remarks') as HTMLElement;
  const { remarks } = sample.nord;
  expect(card.textContent).toContain('6 / 9');
  expect(card.querySelector('progress')?.value).toBeCloseTo(remarks.share);
  for (const words of [remarks.name, ...remarks.facts, ...remarks.tags.map((t) => t.text)]) expect(card.textContent).toContain(words);
  expect([...card.querySelectorAll('[data-rc="chip"]')].map((c) => c.getAttribute('data-tone'))).toEqual(['neg', 'pos', 'neutral']);
  expect([...card.querySelectorAll('h3')].map((h) => h.textContent)).toEqual(remarks.signals.map((s) => `${s.name} ${s.score}`));
  const marks = { true: ['✓', 'met', 'pos'], false: ['✗', 'not met', 'neg'], null: ['?', 'unknown', null] };
  expect([...card.querySelectorAll('li')].map((li) => {
    const [mark, label, value] = [...li.children];
    return [mark.textContent, mark.getAttribute('aria-label'), mark.getAttribute('data-tone'), label.textContent, value.textContent];
  })).toEqual(remarks.signals.flatMap((s) => s.lines.map((l) => [...marks[`${l.passed}`], l.label, `${l.value} ${l.threshold}`])));
  choose('LOSS');
  await settled('LOSS');
  expect(part('financials-remarks')?.textContent).toContain('— / 9');
  expect(part('financials-remarks')?.textContent).toContain('This name was not scored by an Asymmetric Growth Fetch yet.');
});

it("the DCF, the three statements and the credit lines hold the server's words, with where a value came from (FI4, FI5, FI7, FI12, FI14)", async () => {
  open('&ticker=NORD');
  await settled('NORD');
  for (const section of ['dcf', 'three_statement', 'credit']) holds(sample.nord, section);
  expect([...document.querySelectorAll('.rc-fin-panel > h2, .rc-fin-panel > header > h2')].map((h) => h.textContent)).toEqual(['Quick Remarks', 'Statements', ...sample.nord.sections.map((s) => s.title)]);
  expect(part('financials-dcf')?.textContent).toContain('default 5.0%');
  expect(part('financials-dcf')?.querySelectorAll('[data-strong]')).toHaveLength(3);
  expect(part('financials-three_statement')?.querySelector('[data-rc="badge"]')?.outerHTML).toMatch(/data-tone="pos".*>Balanced</);
  for (const item of blocks(sample.nord, 'three_statement', 'check')[0].items) expect(part('financials-three_statement')?.textContent).toContain(item);
  expect([...part('financials-credit')!.querySelectorAll('[data-rc="badge"]')].map((b) => [b.textContent, b.getAttribute('data-tone')])).toEqual(Array(3).fill(['healthy', 'pos']));
});

it('an unbalanced sheet and the other grades have their own colours (FI5, FI7)', async () => {
  const odd = structuredClone(sample.nord);
  Object.assign(blocks(odd, 'three_statement', 'check')[0], { ok: false, word: 'UNBALANCED' });
  (['moderate', 'stressed', 'unknown'] as const).forEach((grade, i) => (blocks(odd, 'credit', 'pairs')[1].rows[i].grade = grade));
  open('&ticker=NORD', [read('NORD', odd)]);
  await settled('NORD');
  expect(part('financials-three_statement')?.querySelector('[data-rc="badge"]')?.outerHTML).toMatch(/data-tone="neg".*>UNBALANCED</);
  expect([...part('financials-credit')!.querySelectorAll('[data-rc="badge"]')].map((b) => [b.textContent, b.getAttribute('data-tone')])).toEqual([['moderate', 'amber'], ['stressed', 'neg'], ['unknown', 'neutral']]);
});

it("the comps: v1's order until a head is pressed, NM and a missing figure last; a peer's mark has its tooltip and its tile the watch lists (FI6, FI14, FI15)", async () => {
  open('&ticker=NORD');
  await settled('NORD');
  holds(sample.nord, 'comps');
  const comps = part('financials-comps') as HTMLElement;
  const peers = blocks(sample.nord, 'comps', 'peers')[0];
  const rows = () => [...comps.querySelectorAll('.rc-fin-peer')].map((p) => p.firstChild?.textContent);
  expect(rows()).toEqual(peers.rows.map((p) => p.ticker));
  for (const p of peers.rows) for (const cell of p.cells) expect(comps.textContent).toContain(cell);
  expect([...comps.querySelectorAll('.rc-fin-peer [title]')].map((c) => [c.textContent, c.getAttribute('title')])).toEqual(peers.rows.flatMap((p) => p.marks.map((m) => [m.text, m.title])));
  const head = () => within(comps).getByRole('button', { name: /P\/E/ });
  fireEvent.click(head());
  const once = rows();
  fireEvent.click(head());
  const sorted = peers.rows.filter((p) => p.values[3] !== null).sort((a, b) => a.values[3]! - b.values[3]!).map((p) => p.ticker);
  expect([once.slice(0, 3), rows().slice(0, 3)]).toEqual(expect.arrayContaining([sorted, [...sorted].reverse()]));
  expect([once.slice(3).sort(), rows().slice(3).sort()]).toEqual([['DUNE', 'ELMS'], ['DUNE', 'ELMS']]);
  fireEvent.click(within(comps).getByRole('button', { name: 'BRIK — watch lists' }));
  expect(part('watchlist-sheet')?.textContent).toContain('Core');
});

it('the sensitivity grid: every cell with its tint, the base marked and the rule printed; no value, no colour (FI8)', async () => {
  open('&ticker=NORD');
  await settled('NORD');
  const wanted = (a: Answer) => blocks(a, 'sensitivity', 'grid')[0];
  const drawn = () => [...part('financials-sensitivity')!.querySelectorAll('td')].map((c) => [c.lastChild?.textContent, Number(c.getAttribute('data-step') ?? 0)]);
  const g = wanted(sample.nord);
  expect(lines(part('financials-sensitivity')!.querySelector('thead')!)).toEqual([['g \\ WACC', ...g.wacc]]);
  expect([...part('financials-sensitivity')!.querySelectorAll('tbody th')].map((c) => c.textContent)).toEqual(g.growth);
  expect(drawn()).toEqual(g.cells.flat().map((c) => [c.text, c.step]));
  expect([...part('financials-sensitivity')!.querySelectorAll('[data-base]')].map((c) => c.textContent)).toEqual([`base ${g.cells[1][2].text}`]);
  expect(part('financials-sensitivity')?.textContent).toContain(g.rule);
  choose('LOSS');
  await settled('LOSS');
  expect(drawn()).toEqual(wanted(sample.loss).cells.flat().map((c) => [c.text, 0]));
  expect(part('financials-sensitivity')?.textContent).toContain('No base value, so no colours.');
});

it('losses: "n/m", "NM" and the Gordon mark with its tooltip (FI6, FI7, FI13)', async () => {
  open('&ticker=LOSS');
  await settled('LOSS');
  for (const section of ['dcf', 'three_statement', 'comps', 'credit']) holds(sample.loss, section);
  expect(screen.getByTitle('Gordon value not defined: terminal growth 2.50% is not below WACC 2.10%').textContent).toBe('— (g ≥ WACC)');
  expect(part('financials-credit')?.textContent).toContain('n/m (negative EBITDA)stressed');
});

it('a bank is valued on P/E only, and the models that do not describe it say so in their place (FI3, FI6)', async () => {
  open('&ticker=BNKX');
  await settled('BNKX');
  for (const s of sample.bnkx.sections) {
    const panel = part(`financials-${s.key}`);
    expect(panel?.textContent).toContain(s.title);
    if (s.note !== null) expect(panel?.querySelector('[data-rc="notice"]')?.textContent).toBe(s.note);
  }
  expect(sample.bnkx.sections.filter((s) => s.note !== null).map((s) => s.key)).toEqual(['dcf', 'credit', 'sensitivity']);
  holds(sample.bnkx, 'comps');
  expect(part('financials-comps')?.textContent).not.toMatch(/EV\/EBITDA\s*\(/);
});

it('a thin filer: a model that could not run keeps its place and says why; no peers and no price are said (FI11, FI20)', async () => {
  open('&ticker=THNQ');
  await settled('THNQ');
  expect(part('financials-three_statement')?.textContent).toBe(`Three Statement Model${sample.thnq.sections[1].note}`);
  expect(part('financials-comps')?.textContent).toContain('No peers.');
  expect(part('financials-source')?.textContent).toContain('not stored (price, market cap, shares, beta)');
  expect(part('financials-facts')?.textContent).toBe('SectorIndustrialsPrice—Market Cap—EV—');
});

it('a company without SEC statements has no model; the one in the address opens though the list leaves it out, as in v1 (FI1, FI11)', async () => {
  const { calls } = open('&ticker=nosc');
  await settled('NOSC');
  expect(part('banner')?.textContent).toBe(sample.nosc.warnings[0]);
  expect(part('financials-remarks')).toBeTruthy();
  expect(document.querySelectorAll('.rc-fin-panel')).toHaveLength(1);
  expect(part('filter-context')?.textContent).toContain('6 of 6 names match');
  expect(reads(calls)).toEqual(['/api/financials/v2?ticker=NOSC']);
});

it('another company is computed when it is picked, and only its own numbers are drawn (FI9)', async () => {
  let give: () => void = () => undefined;
  const { calls } = open();
  await settled('AAPL');
  const answer = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url, init) => {
    const got = answer(url, init);
    return String(url).endsWith('ticker=NORD') ? new Promise((done) => (give = () => void got.then(done))) : got;
  });
  choose('NORD');
  await waitFor(() => expect(document.body.textContent).toContain('Computing the models of NORD…'));
  expect(part('financials-sub')).toBeNull();
  expect(part('financials-dcf')).toBeNull();
  // The company picked meanwhile is the one that stays.
  choose('BNKX');
  await settled('BNKX');
  await act(async () => give());
  await settled('BNKX');
  await waitFor(() => expect(window.location.search).toContain('ticker=BNKX'));
  expect(reads(calls)).toEqual(['AAPL', 'NORD', 'BNKX'].map((t) => `/api/financials/v2?ticker=${t}`));
});

it('REFRESH computes the open company again, and the pick after it takes what the dashboard kept (FI22)', async () => {
  const { calls } = open('&ticker=NORD');
  await settled('NORD');
  press('REFRESH');
  await waitFor(() => expect(reads(calls)).toEqual(['/api/financials/v2?ticker=NORD', '/api/financials/v2?ticker=NORD&refresh=1']));
  await waitFor(() => expect(screen.getByRole('button', { name: 'REFRESH' }).hasAttribute('disabled')).toBe(false));
  choose('LOSS');
  await settled('LOSS');
  expect(reads(calls).at(-1)).toBe('/api/financials/v2?ticker=LOSS');
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

it('a job of the dashboard that wrote the board has it read again, without the work of a REFRESH (SH20)', async () => {
  const { calls } = open('&ticker=NORD');
  await settled('NORD');
  act(() => void window.dispatchEvent(new CustomEvent('rc-job-ended', { detail: { id: 'x', module: 'x', status: 'done', produces: ['module_financials'] } })));
  await waitFor(() => expect(reads(calls)).toEqual(['/api/financials/v2?ticker=NORD', '/api/financials/v2?ticker=NORD']));
});

it('an address that holds no ticker opens the first company (FI19)', async () => {
  const { calls } = open('&ticker=NOT%2FA%20TICKER');
  await settled('AAPL');
  expect(reads(calls)).toEqual(['/api/financials/v2?ticker=AAPL']);
});

it('a locked store: says why and what to do, and REFRESH reads again while the numbers stay (SH9a, SH9b)', async () => {
  open('', [[/\/api\/financials\/v2/, LOCKED, 503]]);
  await waitFor(() => expect(notices()).toContain('The board did not load (The store is locked by the builder. Try again in a minute). Press Refresh to try again.'));
  expect(notices()).toContain('The list of names could not be read (The store is locked by the builder. Try again in a minute).');
  routes = ROUTES;
  press('REFRESH');
  await settled('AAPL');
  await waitFor(() => expect(notices()).toBe(''));
  routes = [[/\/api\/financials\/v2/, LOCKED, 503], ...ROUTES];
  press('REFRESH');
  await waitFor(() => expect(notices()).toContain('The numbers below were read before'));
  expect(part('financials-dcf')).toBeTruthy();
  expect(picker().value).toBe('AAPL — First Sample');
});

it('the filters and the search narrow the names to pick from; the statements stay and nothing is computed again (FI1, FI10, SH13, SH14)', async () => {
  window.localStorage.setItem(SHARED_KEY, JSON.stringify({ v: 1, ...defaults(), index: 'Russell 2000' }));
  const { calls } = open('&ticker=NORD');
  await settled('NORD');
  await waitFor(() => expect(part('filter-context')?.textContent).toContain('2 of 5 names match'));
  expect(picker().value).toBe('NORD — Nordlicht Systems Inc');
  fireEvent.focus(picker());
  fireEvent.keyDown(picker(), { key: 'ArrowDown' });
  expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['NORDNordlicht Systems Inc', 'LOSSLossing Biologics Inc', 'THNQThinquist Works Ltd']);
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search ticker or name' }), { target: { value: 'thinq' } });
  await waitFor(() => expect(part('filter-context')?.textContent).toContain('1 of 5 names match'));
  expect(part('financials-sub')?.textContent).toContain('Nordlicht');
  expect(reads(calls)).toEqual(['/api/financials/v2?ticker=NORD']);
});

const MENUS = [
  ['Index', 'they are names on this board that pass your other filters', 'Russell 2000', '2'],
  ['Market cap', 'Latest market value', 'Small $300M – 2B', '2'],
  ['Sector', 'Up to four GICS levels', 'Healthcaresector', '1'],
  ['Theme (10-K)', '10-K business description', 'Chipscoarse', '1'],
  ['Earnings', 'by calendar week', 'This week · W40 (from Sep 28)', '1'],
];
it.each(MENUS)('%s: a count on each choice, its (i) text, and the names to pick follow (FI1, SH13)', async (label, about, choice, count) => {
  const { container } = open('&ticker=NORD');
  await settled('NORD');
  fireEvent.click(screen.getByRole('button', { name: `About ${label}` }));
  expect(container.querySelector('.rc-filter-about')?.textContent).toContain(about);
  fireEvent.click(container.querySelector(`.rc-filter[aria-label^="${label}:"]`) as Element);
  const menu = () => part('filter-menu') as HTMLElement;
  const row = () => [...menu().querySelectorAll('button, label')].find((el) => el.textContent?.trim() === `${choice}${count}`) as HTMLElement | undefined;
  if (row() === undefined) for (const f of menu().querySelectorAll('[data-key^="family:"]')) if (row() === undefined) fireEvent.click(f);
  fireEvent.click(row()?.querySelector('input') ?? (row() as HTMLElement));
  if (label === 'Market cap') fireEvent.click(within(menu()).getByRole('button', { name: 'Apply' }));
  await waitFor(() => expect(part('filter-context')?.textContent).toContain(`${count} of 5 names match; 1 filter is on`));
  expect(picker().value).toBe('NORD — Nordlicht Systems Inc');
});

it('the filters are kept from the other boards and in the address, a dropped one is said, and they can be this board alone (SH14, SH15)', async () => {
  window.localStorage.setItem(SHARED_KEY, JSON.stringify({ v: 1, ...defaults(), gics: { key: 'Utilities', label: 'Utilities', level: 1 } }));
  open('&ticker=NORD');
  await settled('NORD');
  await waitFor(() => expect(document.querySelector('.rc-filter-notes')?.textContent).toBe('Saved sector “Utilities” has no names on this board, so it was cleared.'));
  act(() => void window.dispatchEvent(new StorageEvent('storage', { key: SHARED_KEY, newValue: JSON.stringify({ index: 'S&P 500' }) })));
  await waitFor(() => expect(part('filter-context')?.textContent).toContain('3 of 5 names match; 1 filter is on'));
  press('Reset all');
  await waitFor(() => expect(part('filter-context')?.textContent).toContain('5 of 5 names match; no filter is on'));
  expect(decodeURIComponent(window.location.hash)).toContain('"index":"all"');
  fireEvent.click(screen.getByRole('checkbox', { name: 'Same filters on every board' }));
  expect(window.localStorage.getItem(`${SHARED_KEY}.module_financials`)).not.toBeNull();
});

it('Enter takes the exact ticker, never a name that only holds its letters (SH16)', async () => {
  open('&ticker=NORD', [[/\/api\/settings\/tickers$/, { tickers: [{ ticker: 'NOR', name: 'Another' }] }]]);
  await settled('NORD');
  fireEvent.focus(picker());
  fireEvent.change(picker(), { target: { value: 'nor' } });
  await waitFor(() => expect(screen.getAllByRole('option')[0].textContent).toBe('NORAnother · not on this board'));
  fireEvent.keyDown(picker(), { key: 'Enter' });
  await waitFor(() => expect(notices()).toContain("NOR is not among this board's names.NORD stays open."));
  await settled('NORD');
});

it('the watch lists open from the tile beside the box: its count, the groups, a refusal in words, Escape closes (SH12)', async () => {
  open('&ticker=NORD', [[/\/tick\/NORD$/, { ok: false, error: 'the job owns this list' }, 409]]);
  await settled('NORD');
  await waitFor(() => expect(document.querySelector('[data-rc="financials-pick"] .rc-symbol-count')?.textContent).toBe('1'));
  press('NORD — watch lists');
  expect([...document.querySelectorAll('.rc-sheet-group')].map((g) => g.textContent)).toEqual(['Your lists']);
  const core = screen.getByRole('menuitemcheckbox', { name: /Core/ });
  expect(core.getAttribute('aria-checked')).toBe('true');
  expect(screen.getByRole('menuitem', { name: 'Open Watch lists' })).toBeTruthy();
  await act(async () => fireEvent.click(core));
  await waitFor(() => expect(part('watch-refused')?.textContent).toBe('Not changed: the job owns this list'));
  fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
  await waitFor(() => expect(part('watchlist-sheet')).toBeNull());
});

it('keeps the company and the filters in a saved view', async () => {
  const { calls } = open('&ticker=NORD');
  await settled('NORD');
  press('SAVE');
  fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'nordic' } });
  fireEvent.click(screen.getAllByRole('button', { name: /^save$/i }).at(-1) as HTMLElement);
  await waitFor(() => expect(calls.some((c) => c.url.endsWith('/save'))).toBe(true));
  const { view } = JSON.parse(String(calls.find((c) => c.url.endsWith('/save'))?.body)) as { view: { screen: Record<string, unknown> } };
  expect(view.screen).toEqual({ filters: defaults(), query: '', focal: 'NORD' });
});

it('the stored statements stand over the models as four charts and a bridge, by year and by quarter, with every figure in a table (#3543)', async () => {
  open('&ticker=NORD');
  await settled('NORD');
  const card = () => part('financials-history') as HTMLElement;
  const year = sample.nord.history!.annual!;
  const quarter = sample.nord.history!.quarterly!;
  expect(card().compareDocumentPosition(part('financials-dcf') as Element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(card().querySelector('.rc-fin-lead')?.textContent).toBe('FY2025: revenue $4.05B, up 11.0% on the year before; net income $523.00M.');
  expect([...card().querySelectorAll('h3')].map((h) => h.textContent)).toEqual([
    'Revenue and net income US dollars', 'Margins % of revenue', 'Cash made US dollars', 'Cash spent US dollars', 'From revenue to net income, FY2025',
  ]);
  const [bridge, table] = [...card().querySelectorAll('table')];
  expect(lines(bridge).slice(1).map(([name, , ...rest]) => [name, ...rest])).toEqual(year.bridge!.rows.map((r) => [r.label, r.text, r.share]));
  expect(lines(table)[1]).toEqual(['FY2025', '4,049', '523', '62.0%', '17.9%', '12.9%', '810', '607', '202', '324']);
  expect(table.querySelectorAll('tbody tr')).toHaveLength(5);
  press('Quarterly');
  expect(card().querySelector('.rc-fin-lead')?.textContent).toBe(quarter.lead);
  expect(card().textContent).toContain('Sep 2026: from the earnings release, ahead of the 10-Q.');
  const rows = lines(card().querySelectorAll('table')[1]);
  expect(rows[1].slice(0, 5)).toEqual(['Sep 2026', '1,340', '189', '—', '—']);
  expect(rows.map((r) => r[0])).not.toContain('Jun 2025');
});

it('a company with one kind of statement has no switch, one without any has no card, and neither has an older answer', async () => {
  open('&ticker=THNQ');
  await settled('THNQ');
  const card = part('financials-history') as HTMLElement;
  expect([...card.querySelectorAll('.rc-segment')].map((b) => b.textContent)).toEqual(['Annual']);
  expect(card.textContent).toContain('Not in the stored filings: gross margin');
  cleanup();
  open('&ticker=NOSC');
  await settled('NOSC');
  expect(part('financials-history')).toBeNull();
  cleanup();
  const { history: _, ...older } = raw.nord;
  open('&ticker=NORD', [read('NORD', older)]);
  await settled('NORD');
  expect(part('financials-history')).toBeNull();
  expect(part('financials-dcf')).not.toBeNull();
});

it('a statement chart draws dollars as bars from zero and margins as lines on an axis that holds zero; a gap stays a gap', () => {
  const [annual, loss] = [sample.nord.history!.quarterly!, sample.loss.history!.annual!];
  const [income, margins] = annual.charts.map((c) => statementChart(annual, c));
  expect([income.mark, income.compactTicks, margins.mark]).toEqual(['bars', true, undefined]);
  expect(income.categories?.slice(0, 2)).toEqual(["Mar '23", "Jun '23"]);
  expect((income.series[0] as { c: unknown[] }).c[annual.labels.indexOf('—')]).toBeNull();
  const low = statementChart(loss, loss.charts[1]).fixedRange!;
  expect(low[1]).toBe(0);
  expect(low[0]).toBeLessThan(-57.8);
});
