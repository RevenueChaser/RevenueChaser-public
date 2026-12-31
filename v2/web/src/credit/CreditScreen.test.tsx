/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import raw from './credit.sample.json';
import CreditScreen from './CreditScreen';
import { barsOf, plain, weekFrom, type Bar } from './data';

/** What the screen writes for the answers of the sample. */
const sample = plain(raw);

/** The Credit Report screen against a door that answers from here, with the invented weeks of `credit.sample.json`. */
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
type Route = [when: RegExp, body: unknown, status?: number];
const ROUTES: Route[] = [
  [/\/api\/credit-report\/v2\/debts$/, raw.debts],
  [/\/api\/credit-report\/v2\?week=/, raw.older],
  [/\/api\/credit-report\/v2$/, raw.report],
];
const LOCKED = { ok: false, error: 'store_locked', message: 'The store is locked by the builder.', remedy: 'Try again in a minute.' };

function open(address = '', more: Route[] = []) {
  window.history.replaceState(null, '', `/?view=board&board=module_credit_report&now=2031-09-01T10:00:00Z${address}`);
  const routes = [...more, ...ROUTES];
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET', body: init?.body });
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  return { ...render(<CreditScreen />), calls };
}
const table = (name: string) => screen.getByRole('table', { name });
const body = (name: string) => [...table(name).querySelectorAll('tbody tr')].map((r) => [...r.children].map((c) => c.textContent ?? ''));
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const text = (at: string) => document.querySelector(`[data-rc="${at}"]`)?.textContent ?? '';
const ready = async () => {
  await screen.findByRole('table', { name: 'Companies' });
  await screen.findByRole('table', { name: sample.report.trend.title });
};
const reads = (calls: Array<{ url: string }>) => calls.map((c) => c.url).filter((u) => u.startsWith('/api/credit-report/'));

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('the head: how old the newest report is, and the help in a fold (CR1, SH11)', async () => {
  open();
  await ready();
  expect(text('credit-age')).toBe(sample.report.age);
  expect(document.querySelector('[data-rc="credit-age"]')?.getAttribute('data-tone')).toBeNull();
  expect(screen.getByText(sample.report.sub)).toBeTruthy();
  const help = document.querySelector('[data-rc="credit-help"]') as HTMLDetailsElement;
  expect(help.open).toBe(false);
  for (const words of sample.report.help) expect(help.textContent).toContain(words);
  cleanup();
  open('', [[/\/api\/credit-report\/v2$/, { ...sample.report, late: true, age: 'a weekly report is overdue' }]]);
  await ready();
  expect(document.querySelector('[data-rc="credit-age"]')?.getAttribute('data-tone')).toBe('amber');
});

it('week by week: every level of every week, the shown one marked, a missing and a rejected cell said (CR9)', async () => {
  open();
  await ready();
  const t = sample.report.trend;
  const lines = body(t.title);
  expect(lines).toEqual(t.rows.map((r) => [`${r.name} ${r.unit}`, ...r.cells.map((c) => c?.value ?? '—')]));
  expect(lines[2][5]).toBe('—');
  expect(lines[3][12]).toBe('not shown');
  const heads = within(table(t.title)).getAllByRole('columnheader');
  expect(heads.filter((h) => h.getAttribute('aria-current') === 'true').map((h) => h.textContent)).toEqual([t.weeks[11].label]);
  const cell = table(t.title).querySelectorAll('tbody tr')[3].children[12];
  expect(cell.getAttribute('data-bad')).toBe('true');
  expect(cell.getAttribute('title')).toBe('a cell of this row failed its check');
});

it('another week is read when picked, stands in the address, and does not read the debts again (CR10)', async () => {
  const { calls } = open();
  await ready();
  const pick = screen.getByRole('combobox', { name: 'Report week' }) as HTMLSelectElement;
  expect([...pick.options].map((o) => o.textContent)).toEqual(sample.report.weeks.map((w) => w.label));
  expect(window.location.search).not.toContain('week=');
  fireEvent.change(pick, { target: { value: sample.older.shown } });
  await waitFor(() => expect(body(sample.older.sections[0].title)).toHaveLength(1));
  expect(reads(calls)).toEqual(['/api/credit-report/v2', '/api/credit-report/v2/debts', `/api/credit-report/v2?week=${sample.older.shown}`]);
  await waitFor(() => expect(window.location.search).toContain(`week=${sample.older.shown}`));
  cleanup();
  const again = open(`&week=${sample.older.shown}`);
  await ready();
  expect(reads(again.calls)[0]).toBe(`/api/credit-report/v2?week=${sample.older.shown}`);
});

it('the sections: item, column, value, day and page; a refused cell shows its reason and no value (CR2)', async () => {
  open();
  await ready();
  for (const s of sample.report.sections) {
    if (s.rows.length === 0) continue;
    expect(body(s.title)).toEqual(s.rows.map((r) => [r.item, r.col, r.bad || r.unit === '' ? r.value : `${r.value} ${r.unit}`, r.asof, r.page]));
  }
  const refused = screen.getByText('not shown: snippet not on page 2');
  expect(refused.className).toBe('rc-cr-bad');
  expect(document.body.textContent).not.toContain('999');
  const last = sample.report.sections.at(-1);
  expect(screen.getByText(last?.title ?? '').closest('section')?.textContent).toContain(last?.empty);
});

it('the report files in a fold, one line each with its state (CR3)', async () => {
  open();
  await ready();
  const files = document.querySelector('[data-rc="credit-files"]') as HTMLDetailsElement;
  expect(files.querySelector('summary')?.textContent).toBe(`${sample.report.files.length} report files`);
  expect([...files.querySelectorAll('li')].map((l) => l.textContent)).toEqual(sample.report.files);
});

it('a skipped report says in view why and when it is tried again, and nothing is said when all are read (CR3)', async () => {
  open();
  await ready();
  const box = document.querySelector('[data-rc="credit-skipped"]') as HTMLElement;
  expect(box.closest('details')).toBeNull();
  expect(box.querySelector('p')?.textContent).toBe(sample.report.skipped.head);
  expect([...box.querySelectorAll('li')].map((l) => l.textContent)).toEqual(sample.report.skipped.lines);
  cleanup();
  open('', [[/\/api\/credit-report\/v2$/, { ...sample.report, skipped: { head: '', lines: [] } }]]);
  await ready();
  expect(document.querySelector('[data-rc="credit-skipped"]')).toBeNull();
});

it('the AI debt: tiles, the bars of its kinds, a card a kind, every borrower and the source (CR4, CR6, CR8)', async () => {
  open();
  await ready();
  const d = sample.debts.ai;
  const part = screen.getByText(d.title).closest('section') as HTMLElement;
  for (const words of [...d.tiles, ...d.kinds]) for (const word of words) expect(part.textContent).toContain(word);
  expect(part.textContent).toContain(d.line);
  expect(body('Borrowers')).toEqual(d.rows.map((r) => [`${r.name}${r.of}`, r.kind, `${r.held}${r.change}`, r.straight, r.convertible, r.funds, r.rate]));
  expect(text('credit-source')).toBe(`${d.source[0]}TickerInside${d.source[2]}`);
  expect(within(part).getByRole('link', { name: 'TickerInside' }).getAttribute('href')).toBe(d.source[1]);
});

it('the bars stand on each other in billions, and only the first and the last carry their total (CR4)', () => {
  const bars: Bar[] = [
    { label: 'a', values: [1e9, 2e9], total: '$3B' },
    { label: 'b', values: [0, 2e9], total: '$2B' },
    { label: 'c', values: [4e9, 1e9], total: '$5B' },
  ];
  const chart = barsOf(bars, ['one', 'two']);
  expect(chart.series).toEqual([{ name: 'one', c: [1, 0, 4] }, { name: 'two', c: [2, 2, 1] }]);
  expect([chart.stacked, chart.mark, chart.categories, chart.tops]).toEqual([true, 'bars', ['a', 'b', 'c'], ['$3B', '', '$5B']]);
});

it("funds' debt by company: the first 25, the others on a press, and why a total is short (CR5, CR7)", async () => {
  open();
  await ready();
  const d = sample.debts.own;
  const line = (r: (typeof d.rows)[number]) => [r.ticker, `${r.held}${r.change}`, `${r.debt}${r.debt_note}`, `${r.share}${r.share_note}`, r.convertible, r.via, r.funds];
  expect(body('Companies')).toEqual(d.rows.slice(0, d.open).map(line));
  press(`Show ${d.rows.length - d.open} more, by value held`);
  expect(body('Companies')).toEqual(d.rows.map(line));
  press(`Show the first ${d.open}`);
  expect(body('Companies')).toHaveLength(d.open);
  const partial = d.rows.find((r) => r.partial && r.why !== '');
  expect(partial).toBeDefined();
  expect([...table('Companies').querySelectorAll('[title]')].map((c) => c.getAttribute('title'))).toContain(partial?.why);
  const part = screen.getByText(d.title).closest('section') as HTMLElement;
  for (const words of d.tiles) for (const word of words) expect(part.textContent).toContain(word);
  expect(part.textContent).toContain(d.more);
  expect(part.textContent).toContain(d.note);
});

it('nothing stored: each part says so in v1s words', async () => {
  const told = (title: string, message: string) => ({ title, message });
  open('', [
    [/\/v2\/debts$/, { ok: true, whole: true, ai: told('AI debt', 'No AI debt yet.'), own: told('Company debt', 'No company debt yet.') }],
    [/\/credit-report\/v2$/, sample.none],
  ]);
  await screen.findByText('No AI debt yet.');
  await screen.findByText(sample.none.age);
  expect(screen.getByText('No company debt yet.')).toBeTruthy();
  expect(screen.queryAllByRole('table')).toHaveLength(0);
  expect(screen.queryByRole('combobox', { name: 'Report week' })).toBeNull();
});

it('a locked store keeps what was read, says so, and REFRESH reads both again (SH9a)', async () => {
  const { calls } = open();
  await ready();
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET', body: undefined });
    return json(LOCKED, 503);
  }));
  press('REFRESH');
  await screen.findByText(/The report below was read before/);
  await screen.findByText(/The debt sections below were read before/);
  expect(body('Companies').length).toBe(sample.debts.own.open);
  expect(reads(calls)).toHaveLength(4);
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

it('a week that could not be read is read again when it is picked again (CR10)', async () => {
  const { calls } = open('', [[/\?week=/, LOCKED, 503]]);
  await ready();
  const pick = () => fireEvent.change(screen.getByRole('combobox', { name: 'Report week' }), { target: { value: sample.older.shown } });
  pick();
  await screen.findByText(/The report below was read before/);
  await waitFor(() => expect((screen.getByRole('combobox', { name: 'Report week' }) as HTMLSelectElement).disabled).toBe(false));
  pick();
  await waitFor(() => expect(reads(calls).filter((u) => u.includes('week='))).toHaveLength(2));
  expect(reads(calls).filter((u) => u.endsWith('/debts'))).toHaveLength(1);
});

it('a debt section whose store could not be read is not called ready', async () => {
  open('', [[/\/v2\/debts$/, { ...sample.debts, whole: false, own: { title: 'Company debt', message: 'The stored rows could not be drawn (KeyError).' } }]]);
  await screen.findByText('The stored rows could not be drawn (KeyError).');
  await waitFor(() => expect(screen.getAllByText('down').length).toBeGreaterThan(0));
});

it('a saved view keeps the open folds and not the week', async () => {
  const { calls } = open(`&week=${sample.older.shown}`);
  await ready();
  press(/^Show \d+ more/);
  press('SAVE');
  fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'all' } });
  fireEvent.click(screen.getAllByRole('button', { name: /^save$/i }).at(-1) as HTMLElement);
  await waitFor(() => expect(calls.some((c) => c.url.endsWith('/save'))).toBe(true));
  const { view } = JSON.parse(String(calls.find((c) => c.url.endsWith('/save'))?.body)) as { view: { screen: unknown } };
  expect(view.screen).toEqual({ folds: ['companies'] });
});

it('days, quarters and trillions are written out; a file name and the ids stay', () => {
  const answer = { age: 'Last report: 2031-08-29', line: 'data set 2031q2, 30q1', debt: '$9000.00B of $900.00B', file: 'weekly-2031-05-23.pdf: read', shown: '2031-08-29', n: [1, 2] };
  expect(plain(answer)).toEqual({ ...answer, age: 'Last report: 29 Aug 2031', line: 'data set Q2 2031, Q1 2030', debt: '$9.00T of $900.00B' });
});

it('only a day is taken from the address', () => {
  expect([weekFrom('?week=2031-08-15'), weekFrom('?week=x'), weekFrom('')]).toEqual(['2031-08-15', null, null]);
});
