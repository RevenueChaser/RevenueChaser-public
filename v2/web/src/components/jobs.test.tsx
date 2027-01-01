/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { ownJobs, runJob } from '../screener/refresh';
import { V2_BOARDS } from './boards';
import { badgeOf, JobLane, JobsProvider, runLine, useJobEnds, type Job } from './jobs';
import { Rail } from './rail';

const NOW = Date.parse('2026-12-24T09:00:00Z');
const swing: Job = { id: 'a', module: 'swing', status: 'running', produces: ['module_swing_potential'], phase: 'scoring', started_at: '2026-12-24T08:59:15Z', cancellable: true };
const news: Job = { id: 'b', module: 'module_news', status: 'queued', produces: ['module_news'] };

let jobs: Job[];
let facts: object;
let refuse: string | null;
let calls: Array<[method: string, path: string]>;
const reread = vi.fn();

function Page({ board }: { board: string }) {
  useJobEnds(board, reread);
  return (
    <>
      <Rail boards={V2_BOARDS} active={board} onSelect={() => undefined} />
      <JobLane board={board} />
    </>
  );
}
const open = (board = 'module_swing_potential') => render(<JobsProvider><Page board={board} /></JobsProvider>);
const lane = () => document.querySelector('[data-rc="job-lane"]') as HTMLElement;
const badges = () => [...document.querySelectorAll('[data-rc="job-badge"]')].map((b) => [b.previousElementSibling?.querySelector('.rc-sidebar-name')?.textContent, b.textContent]);
const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  vi.useFakeTimers({ now: NOW });
  jobs = [];
  facts = { data_as_of: '2026-12-23', last_run: null, timer: null };
  refuse = null;
  calls = [];
  reread.mockClear();
  ownJobs.clear();
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const path = url.replace('/api/v1/proxy', '');
    calls.push([init?.method ?? 'GET', path]);
    const body = path === '/api/jobs' ? { jobs } : path === '/api/universe' ? { count: 11234 } : path.endsWith('/cancel') ? { ok: refuse === null, error: refuse } : path.startsWith('/run/') ? { ok: true, job_id: 'own' } : path.startsWith('/api/job/') ? { ok: true, job: { status: 'done' } } : facts;
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(structuredClone(body)) } as Response);
  }));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("the run line says v1's words: the running job, its phase, how long, what waits behind it (SH4, SH21)", () => {
  expect(runLine([news, swing], NOW)).toBe('Running swing · scoring · 45s · +1 more');
  expect(runLine([{ ...swing, phase: 'swing', cancel_requested: true, started_at: '2026-12-24T08:57:50Z' }], NOW)).toBe('Running swing · 2m 10s · stopping at the next safe point');
  expect(runLine([news], NOW)).toBe('Queued behind another job…');
  expect(runLine([], NOW)).toBe('');
});

it("a badge has v1's word and its reason, and offers a cancel only where the job can stop (SH3)", () => {
  expect(badgeOf(news)).toEqual({ text: 'queued ✕', title: 'Queued: press to cancel', cancel: true });
  expect(badgeOf(swing)).toEqual({ text: 'running… ✕', title: 'Running: press to cancel (it stops at the next safe point)', cancel: true });
  expect(badgeOf({ ...swing, cancel_requested: true })).toEqual({ text: 'stopping…', title: 'Stopping at the next safe point', cancel: false });
  expect(badgeOf({ ...swing, cancellable: false })).toEqual({ text: 'running…', title: 'Running: this job cannot stop early', cancel: false });
});

it('the badge stands on the board the job writes, and the board is read again once at its end (SH3, SH4, SH20)', async () => {
  jobs = [swing, news];
  open();
  await tick(0);
  expect(badges()).toEqual([['News', 'queued ✕'], ['Swing Potential', 'running… ✕']]);
  expect(lane().textContent).toContain('Running swing · scoring · 45s · +1 more');
  jobs = [{ ...swing, status: 'done', message: 'No name passed.' }];
  await tick(2_000);
  expect(badges()).toEqual([]);
  expect(reread).toHaveBeenCalledTimes(1);
  expect(lane().textContent).toContain('No name passed.');
  await tick(60_000);
  expect(reread).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: 'Close' }));
  expect(lane().textContent).not.toContain('No name passed.');
});

it("a job that failed says so and the board stays; another board's end, a cancelled one and an old one change nothing (SH20)", async () => {
  jobs = [{ ...swing, id: 'old', status: 'error', error: 'yesterday' }, swing, news];
  open();
  await tick(0);
  jobs = [jobs[0], { ...swing, status: 'error', error: 'no prices' }, { ...news, status: 'done' }, { ...swing, id: 'stopped', status: 'cancelled', message: 'stopped early' }];
  await tick(2_000);
  expect(lane().textContent).toContain('swing: run failed: no prices');
  expect(lane().textContent).not.toContain('yesterday');
  expect(lane().textContent).not.toContain('stopped early');
  expect(reread).not.toHaveBeenCalled();
});

it('a cancel is asked first, posted once, and a refusal is said (SH3d, SH20)', async () => {
  jobs = [swing];
  open();
  await tick(0);
  fireEvent.click(screen.getByRole('button', { name: 'running… ✕' }));
  expect(screen.getByRole('dialog', { name: 'Cancel this running job?' }).textContent).toContain('it stops at the next safe point; work already written stays.');
  fireEvent.click(screen.getByRole('button', { name: 'Keep it' }));
  expect(calls.filter(([method]) => method === 'POST')).toEqual([]);
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  refuse = 'job already finished';
  fireEvent.click(screen.getByRole('button', { name: 'Cancel the job' }));
  await tick(0);
  expect(calls.filter(([method]) => method === 'POST')).toEqual([['POST', '/api/job/a/cancel']]);
  expect(lane().textContent).toContain('Cannot cancel: job already finished');
});

it("asks every 2 seconds while a job runs, every 15 when none does, and not at all while the page is hidden (SH4)", async () => {
  const asked = () => calls.filter(([, path]) => path === '/api/jobs').length;
  jobs = [swing];
  open();
  await tick(0);
  await tick(6_000);
  expect(asked()).toBe(4);
  jobs = [];
  await tick(2_000);
  await tick(14_000);
  expect(asked()).toBe(5);
  await tick(1_000);
  expect(asked()).toBe(6);
  const hidden = vi.spyOn(Document.prototype, 'hidden', 'get').mockReturnValue(true);
  await tick(60_000);
  expect(asked()).toBe(6);
  hidden.mockReturnValue(false);
  document.dispatchEvent(new Event('visibilitychange'));
  await tick(0);
  expect(asked()).toBe(7);
  hidden.mockRestore();
});

it('a job no board shows still says its failure, and one that fell off the list has ended (SH20)', async () => {
  jobs = [swing, { ...news, id: 'pdf', module: 'credit_report', produces: [] }];
  open();
  await tick(0);
  jobs = [{ ...jobs[1], status: 'error', error: 'no reader' }];
  await tick(2_000);
  expect(lane().textContent).toContain('credit_report: run failed: no reader');
  expect(reread).toHaveBeenCalledTimes(1);
  expect(badges()).toEqual([]);
});

it('a press of this page is seen at once, and its end is left to its own screen; the data date is read again (SH4)', async () => {
  open();
  await tick(0);
  const before = calls.filter(([, path]) => path === '/api/jobs').length;
  const ended = runJob('swing', 'no_fetch=1', 'Refresh');
  jobs = [{ ...swing, id: 'own' }];
  await tick(0);
  expect(calls.filter(([, path]) => path === '/api/jobs').length).toBe(before + 1);
  expect(badges()).toEqual([['Swing Potential', 'running… ✕']]);
  jobs = [{ ...swing, id: 'own', status: 'done', message: 'done' }];
  await tick(2_000);
  expect(await ended).toEqual({ ok: true, said: null });
  expect(reread).not.toHaveBeenCalled();
  expect(lane().textContent).not.toContain('done');
  expect(calls.filter(([, path]) => path.startsWith('/api/data_asof/'))).toHaveLength(2);
});

it('a press whose screen was left is told by the next one (SH20)', async () => {
  const { rerender } = open();
  await tick(0);
  void runJob('swing', 'no_fetch=1', 'Refresh');
  jobs = [{ ...swing, id: 'own' }];
  await tick(0);
  rerender(<JobsProvider><Page key="next" board="module_news" /></JobsProvider>);
  jobs = [{ ...swing, id: 'own', status: 'error', error: 'no prices' }];
  await tick(2_000);
  expect(lane().textContent).toContain('swing: run failed: no prices');
});

it("prints v1's header facts: the universe, US-listed only, the data date with its tooltip and the last run (SH8c, SH8d, SH8e, SH19)", async () => {
  facts = { data_as_of: '2026-12-23', last_run: '2026-12-24T08:05:00+00:00', timer: null };
  open('settings');
  await tick(0);
  expect(calls).toContainEqual(['GET', '/api/data_asof/module_settings?timer=1']);
  for (const said of ['US-listed only', 'Universe: 11,234 tickers cached', 'Data: 23 Dec 2026', 'Last run: 24 Dec 09:05']) expect(lane().textContent).toContain(said);
  expect(document.querySelector('[data-rc="data-date"]')?.getAttribute('title')).toBe('Newest data this board is computed against');
  cleanup();
  facts = { data_as_of: null };
  open('module_financials');
  await tick(0);
  expect(document.querySelector('[data-rc="data-date"]')?.textContent).toBe('Data: n/a');
  expect(document.querySelector('[data-rc="data-date"]')?.getAttribute('title')).toBe('This board reads the store and has no single data date');
});

it('a page of no board asks for no data date and still shows the universe (#3367)', async () => {
  open('');
  await tick(0);
  expect(lane().textContent).toContain('Universe: 11,234 tickers cached');
  expect(calls.filter(([, path]) => path.startsWith('/api/data_asof/'))).toEqual([]);
  expect(document.querySelector('[data-rc="data-date"]')).toBeNull();
});

it('a timed run that found no data says that it did not run (#2827)', async () => {
  facts = { data_as_of: '2026-12-22', timer: { last_run: '2026-12-23T11:33:00+00:00', kind: 'neutral', text: 'did not run: the prices store has no complete SPY bar for 2026-12-22', on: true } };
  open('module_comovement');
  await tick(0);
  const run = document.querySelector('[data-rc="timed-run"]') as HTMLElement;
  expect(run.textContent).toBe('Last timed run: 23 Dec 12:33 · did not run: the prices store has no complete SPY bar for 2026-12-22');
  expect(run.dataset.tone).toBe('amber');
});

it('a screen drawn without the provider asks nothing and shows nothing of it', async () => {
  render(<Page board="module_news" />);
  await tick(20_000);
  expect(calls).toEqual([]);
  expect(lane()).toBeNull();
});
