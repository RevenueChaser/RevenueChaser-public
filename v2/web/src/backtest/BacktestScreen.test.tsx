/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import sample from './backtest.sample.json';
import BacktestScreen from './BacktestScreen';

/** The Backtest screen against a door that answers from here, with the invented runs of `backtest.sample.json`. */
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
type Route = [when: RegExp, body: unknown, status?: number];
const { board, held, few } = sample;
const ROUTES: Route[] = [
  [new RegExp(`backtest/v2\\?run=${held.key}$`), held],
  [new RegExp(`backtest/v2\\?run=${few.key}$`), few],
  [/backtest\/v2$/, board],
];

function open(address = '', more: Route[] = []) {
  window.history.replaceState(null, '', `/?view=board&board=module_backtest&now=2032-01-05T10:00:00Z${address}`);
  const routes = [...more, ...ROUTES];
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body });
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  render(<BacktestScreen />);
  return calls;
}
const at = (name: string) => document.querySelector<HTMLElement>(`[data-rc="${name}"]`);
const button = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>('button', { name });
const pick = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const ready = () => screen.findByRole('table', { name: 'Rules run' });
const rows = (table: HTMLElement) => [...table.querySelectorAll('tbody tr')].map((r) => [...r.children].map((c) => c.textContent ?? ''));

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('every try is listed with its word, a missing number is a dash, newest first (BT03)', async () => {
  open();
  const table = await ready();
  expect(rows(table).map((r) => r[0])).toEqual(board.tries.map((t) => t.sentence));
  expect(rows(table).find((r) => r[0] === few.sentence)?.slice(2, 4)).toEqual(['—', '—']);
  expect(at('backtest-result')).toBeNull();
});

it('a column sorts, and the sort stands in the address (contract §11)', async () => {
  open();
  const table = await ready();
  fireEvent.click(within(table).getByRole('button', { name: /Gap a month/ }));
  expect(window.location.search).toContain('sort=gap_n');
  expect(rows(table)[0][0]).toBe(held.sentence);
  expect(rows(table).at(-1)?.[0]).toBe(few.sentence);
});

it('a click on a try opens its result, puts its rule in the pickers and its key in the address (BT02)', async () => {
  open();
  const table = await ready();
  fireEvent.click(within(table).getByRole('button', { name: held.sentence }));
  await waitFor(() => expect(at('backtest-result')?.textContent).toContain(held.word));
  expect(at('backtest-result')?.textContent).toContain(held.why);
  expect(at('backtest-summary')?.textContent).toBe(held.summary);
  expect(window.location.search).toContain(`run=${held.key}`);
  expect(screen.getByLabelText<HTMLSelectElement>('Days held').value).toBe(String(held.rule.hold));
  expect(screen.getAllByLabelText(/^Condition \d$/)).toHaveLength(held.rule.buy.length);
});

it('a rule with too few trades shows the word and the counts, and no number of a gap (BT02)', async () => {
  open(`&run=${few.key}`);
  await ready();
  await waitFor(() => expect(at('backtest-result')?.textContent).toContain('Not testable'));
  expect(screen.queryByRole('table', { name: 'The gap' })).toBeNull();
  expect(screen.getByRole('table', { name: 'What was counted' })).toBeTruthy();
  expect(at('backtest-summary')).toBeNull();
});

it('RUN sends the picked rule once, and a refusal is said on the screen', async () => {
  const calls = open('', [[/run\/backtest$/, { ok: false, error: 'store_building', message: 'The store is being built.' }, 409]]);
  await ready();
  pick('Days held', '60');
  fireEvent.click(button('RUN'));
  await waitFor(() => expect(document.querySelector('.rc-notice')).not.toBeNull());
  const sent = calls.filter((c) => c.method === 'POST');
  expect(sent).toHaveLength(1);
  const rule = JSON.parse(new URLSearchParams(String(sent[0].body)).get('rule') ?? '{}');
  expect(rule).toEqual({ buy: [{ kind: 'average', side: 'above', days: 200 }], hold: 60 });
  expect(button('RUN').disabled).toBe(false);
});

it('RUN to its end: the job is followed, the list is read again and the new result opens', async () => {
  const rule = { buy: [{ kind: 'average', side: 'above', days: 200 }], hold: 20 };
  const row = { ...board.tries[0], key: 'abcdefabcdef', rule, sentence: 'The new rule.', current: true };
  let ran = false;
  const calls = open('', [[/v2\?run=abcdefabcdef$/, { ...held, ...row }], [/run\/backtest$/, { ok: true, job_id: 'j1' }, 202], [/api\/job\/j1$/, { ok: true, job: { status: 'done' } }]]);
  const door = fetch;
  vi.stubGlobal('fetch', (url: string, init?: RequestInit) => {
    if (url.includes('/api/job/')) ran = true;
    return ran && /backtest\/v2$/.test(url) ? json({ ...board, tries: [row, ...board.tries] }) : door(url, init);
  });
  await ready();
  fireEvent.click(button('RUN'));
  await waitFor(() => expect(at('backtest-result')?.textContent).toContain('The new rule.'), { timeout: 4500 });
  expect(rows(screen.getByRole('table', { name: 'Rules run' }))).toHaveLength(board.tries.length + 1);
  expect(button('Open its result')).toBeTruthy();
  expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
}, 10_000);

it('a try whose rule can no longer be picked still opens, and the pickers stay', async () => {
  open('', [[/backtest\/v2$/, { ...board, tries: board.tries.map((t) => ({ ...t, rule: null })) }], [/v2\?run=/, { ...held, rule: null }]]);
  const table = await ready();
  fireEvent.click(within(table).getByRole('button', { name: held.sentence }));
  await waitFor(() => expect(at('backtest-result')?.textContent).toContain(held.word));
  expect(screen.getAllByLabelText(/^Condition \d$/)).toHaveLength(1);
});

it('conditions are added up to the most, removed, and the same one twice cannot be run', async () => {
  open();
  await ready();
  while (screen.queryByRole('button', { name: 'Add a condition' }) !== null) fireEvent.click(button('Add a condition'));
  expect(screen.getAllByLabelText(/^Condition \d$/)).toHaveLength(board.most);
  fireEvent.click(button(`Remove condition ${board.most}`));
  expect(screen.getAllByLabelText(/^Condition \d$/)).toHaveLength(board.most - 1);
  pick('Condition 2', board.kinds[0].name);
  pick('Condition 2, days', '200');
  expect(button('RUN').disabled).toBe(true);
  expect(at('backtest-next')?.textContent).toContain('twice');
});

it('without its price file the board says why and runs nothing', async () => {
  open('', [[/backtest\/v2$/, { ...board, ready: false, why: 'the price file is not built' }]]);
  await ready();
  expect(button('RUN').disabled).toBe(true);
  expect(at('backtest-next')?.textContent).toContain('the price file is not built');
});

it('a rule already run on this price file opens its result instead of a second run', async () => {
  const calls = open('', [[/backtest\/v2$/, { ...board, tries: board.tries.map((t) => ({ ...t, current: true })) }]]);
  const table = await ready();
  fireEvent.click(within(table).getByRole('button', { name: held.sentence }));
  fireEvent.click(await screen.findByRole('button', { name: 'Open its result' }));
  expect(calls.some((c) => c.method === 'POST')).toBe(false);
});

it('a board that cannot be read says so', async () => {
  open('', [[/backtest\/v2$/, { ok: false, error: 'store_locked', message: 'The store is locked.' }, 503]]);
  expect(await screen.findByText(/The board could not be read/)).toBeTruthy();
});
