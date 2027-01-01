/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState, type ReactNode } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { Automations } from './Automations';
import { Control } from './Control';
import { DatabaseMore } from './DatabaseMore';
import { FetchExtras } from './FetchExtras';
import { ServedFiles } from './ServedFiles';
import { ReadsProvider } from './part';
import { SettingsScreen } from './SettingsScreen';
import type { Automation, ControlPart, FilesPart } from './files';

const FILES: FilesPart = {
  read_at: null,
  builds: {
    live: '1 of 2 files built on a copy of the live one',
    owed: '3 key(s) owed a rebuild',
    rows: [
      { file: 'prices.duckdb', mode: 'on the live file', mode_note: null, built: '02:04', parquet: '3,130 files · not checked', audit: '50 keys', audit_found: '2 differ', audit_at: '03:00', differs: true, owed: '3' },
      { file: 'spine.duckdb', mode: 'built whole', mode_note: 'no mode on record', built: '—', parquet: 'no manifest yet', audit: 'no round yet', audit_found: null, audit_at: null, differs: false, owed: null },
    ],
  },
  files: [
    {
      name: 'prices.duckdb', words: '1.1 GB · 2 lines', path: '/s/prices.duckdb', roots: { raw: '/r', parquet: '/p', ssd: '/s' }, walked: 'walked 08:30, 2 h ago',
      steps: [
        { step: 8, label: 'Daily bars', dataset: 'alpaca/bars', state: 'built', role: 'test', role_words: 'compared, not served', cadence: 'daily', next: 'automation off', limits: null, checked: '29 Oct', source_as_of: '28 Oct', sources: ['Alpaca'], from: [], tables: ['price_bar_daily'], raw: '52 files · 29.6 MB', parquet: '52 files · 8.6 MB' },
      ],
      tables: [
        { name: 'price_bar_daily', columns: [['ticker', 'text'], ['close', 'double']] },
        { name: 'adj_factor', columns: [['factor', 'double']] },
      ],
      readers: { line: '1 of 18 boards read it', boards: [{ group: 'Screeners', board: 'Swing Potential', tables: ['price_bar_daily'], needs: ['prices.bars'], planned: true, writes: 'swing_potential.duckdb', also_reads: ['welcome.duckdb'] }] },
      samples: [{ table: 'price_bar_daily', built: true, notes: ['One row a session.'], columns: [{ name: 'ticker', type: 'text', from: 'Alpaca' }, { name: 'close', type: 'double', from: 'WRDS' }] }],
    },
  ],
  board_files: { line: '14 files, 1 on the disk', files: [{ name: 'welcome.duckdb', path: '.store/boards/welcome.duckdb', also: ['Watch lists'], words: 'written by Welcome · 1 table · 2 MB', tables: [{ name: 'welcome_breadth', columns: [['session_date', 'date']] }] }] },
};
const CONTROL: ControlPart = {
  read_at: null,
  errors: [{ table: 'ibkr', where: 'ibkr_login.collect', error: 'OSError: locked' }],
  gateway: { state: 'open', ok: true, words: 'logged in', login: true },
  filters: [
    { name: 'stock-filter-news', label: 'News', on: false, words: 'hides 7 today' },
    { name: 'stock-filter-comovement', label: 'Co-movement', on: null, words: 'hides 0 today · takes effect at the next run' },
  ],
  walked: 'walked 08:30, 2 h ago',
  files: [
    {
      name: 'prices.duckdb', open: 3,
      datasets: [
        { dataset: 'alpaca/bars', coverage: { share: 0.97, target: 0.99, text: '97.0% · target 99%', ok: false }, open: 3, issues: [{ kind: 'gap', detail: 'no bar for 2026-10-27', key: 'XYZW', since: '28 Oct' }], runs: [{ when: '2026-10-29', result: 'loaded', as_of: '2026-10-28', rows: '+5,600 / −2', calls: '12', note: null }, { when: '2026-10-28', result: 'failed', as_of: null, rows: '—', calls: '3', note: 'swap failed: SwapRefused: fewer rows' }] },
      ],
    },
  ],
};
const TASK: Automation = {
  name: 'RC-Fetch-Swing', label: 'Swing Fetch (nightly)', description: 'Fetches Swing.', command: 'python -m x', schedule: 'daily 12:31 (local), after RC-Build-Prices', settings: 'network needed',
  tables_written: ['swing_scores'], managed: 'system', unit: 'rc-fetch-swing', log_path: '/var/log/x.log', log_tail: ['=== start', 'done'], state: 'enabled', result_kind: 'ok', result_text: 'ok',
  last_run: '2026-12-23T12:31:00+01:00', next_run: '2026-12-24T12:31:00+01:00', missed_runs: 0, last_success_age: '21 h ago',
};

let answers: Record<string, [number, unknown]>;
let calls: Array<{ method: string; path: string; body: unknown }>;

beforeEach(() => {
  calls = [];
  answers = {
    'settings/files': [200, { ok: true, ...FILES }],
    'settings/control': [200, { ok: true, ...CONTROL }],
    automations: [200, { ok: true, available: true, rows: [TASK] }],
    'settings/sample/price_bar_daily': [200, { ok: true, columns: [{ name: 'ticker' }, { name: 'close' }], rows: [['AAPL', 273.5], ['MSFT', null]] }],
    'build/switch/stock-filter-news': [200, { ok: true, name: 'stock-filter-news' }],
  };
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    const path = String(input).replace('/api/v1/proxy/api/', '').replace('/api/v1/proxy/', '');
    calls.push({ method: init?.method ?? 'GET', path, body: init?.body });
    const [status, body] = answers[path.split('?')[0]] ?? [503, { ok: false, error: 'not in this test' }];
    return new Response(JSON.stringify(body), { status });
  }));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const part = (rc: string) => document.querySelector(`[data-rc="${rc}"]`) as HTMLElement;
/** jsdom opens a `details` on a press of its summary and says so a moment later, as a browser does. */
const unfold = async (box: Element | null) => {
  await act(async () => {
    fireEvent.click(box?.querySelector('summary') as HTMLElement);
    await new Promise((r) => setTimeout(r, 0));
  });
};
const quiet = () => undefined;
/** A page whose parts are read again on request, as the Settings screen's. */
function Reads({ children }: { children: ReactNode }) {
  const [turn, setTurn] = useState(0);
  return <ReadsProvider value={{ turn, reread: () => setTurn((n) => n + 1), said: quiet }}>{children}</ReadsProvider>;
}
const posts = () => calls.filter((c) => c.method === 'POST');
const row = (box: HTMLElement, id: string) => [...(box.querySelector(`[data-row="${id}"]`) as HTMLElement).children].map((c) => c.textContent);

it('draws the serving builds with the mode, the audit and the keys owed', async () => {
  render(<ServedFiles />);
  await waitFor(() => expect(part('settings-builds').textContent).toContain('1 of 2 files built on a copy of the live one · 3 key(s) owed a rebuild'));
  expect(row(part('settings-builds'), 'prices.duckdb')).toEqual(['prices.duckdb', 'on the live file', '02:04', '3,130 files · not checked', '50 keys · 2 differ · 03:00', '3']);
  expect(row(part('settings-builds'), 'spine.duckdb')).toEqual(['spine.duckdb', 'built whole · no mode on record', '—', 'no manifest yet', 'no round yet', '—']);
});

it('opens a served file on its journey, its readers and its tables, and reads the example rows only then', async () => {
  render(<ServedFiles />);
  await waitFor(() => expect(part('served-file')).not.toBeNull());
  expect(part('served-file').textContent).not.toContain('alpaca/bars');
  await unfold(part('served-file'));
  expect(row(part('served-file'), 'alpaca/bars')).toEqual([
    '8. Daily barsalpaca/barsbuilt · compared, not served', 'Alpaca', '52 files · 29.6 MB', '52 files · 8.6 MB', 'dailyautomation offchecked 29 Oct · source as of 28 Oct', 'price_bar_daily']);
  expect(row(part('served-file'), 'Swing Potential')).toEqual(['Swing Potential (planned)Screeners', 'price_bar_daily', 'prices.bars', 'swing_potential.duckdb', 'welcome.duckdb']);
  const sample = () => calls.filter((c) => c.path.startsWith('settings/sample/')).map((c) => c.path);
  expect(sample()).toEqual([]);
  const table = document.querySelector('[data-table="price_bar_daily"]') as HTMLElement;
  await unfold(table);
  await waitFor(() => expect(within(table).getByText('AAPL')).toBeTruthy());
  expect(sample()).toEqual(['settings/sample/price_bar_daily?cached=1']);
  expect(within(table).getAllByRole('row').map((r) => [...r.children].map((c) => c.textContent))).toEqual([
    ['Column', 'Type', 'From', 'Row 1', 'Row 2'], ['ticker', 'text', 'Alpaca', 'AAPL', 'MSFT'], ['close', 'double', 'WRDS', '273.5', '—']]);
  expect(table.textContent).toContain('One row a session.');
  // a table without an example block shows its columns and offers no read
  expect(within(document.querySelector('[data-table="adj_factor"]') as HTMLElement).queryByRole('button')).toBeNull();
});

it('refreshes the example rows from the file, and says why when it cannot', async () => {
  render(<ServedFiles />);
  await waitFor(() => expect(part('served-file')).not.toBeNull());
  await unfold(part('served-file'));
  const table = document.querySelector('[data-table="price_bar_daily"]') as HTMLElement;
  await unfold(table);
  const press = () => within(table).getByRole('button', { name: 'Refresh the example rows' }) as HTMLButtonElement;
  await waitFor(() => expect(press().disabled).toBe(false));
  fireEvent.click(press());
  await waitFor(() => expect(within(table).getByRole('status').textContent).toMatch(/^read again at \d\d:\d\d · 2 rows · no provider call$/));
  expect(calls.at(-1)?.path).toBe('settings/sample/price_bar_daily');
  answers['settings/sample/price_bar_daily'] = [503, { ok: false, error: 'the file could not be read right now: locked' }];
  fireEvent.click(press());
  await waitFor(() => expect(within(table).getByRole('status').textContent).toBe('the file could not be read right now: locked'));
  expect(within(table).getByText('AAPL')).toBeTruthy();
});

it('lists the board files with their path, their columns and who else reads them', async () => {
  render(<ServedFiles />);
  await waitFor(() => expect(part('board-file')).not.toBeNull());
  expect(part('settings-board-files').textContent).toContain('14 files, 1 on the disk');
  for (const words of ['written by Welcome · 1 table · 2 MB', 'path .store/boards/welcome.duckdb', 'Also read by Watch lists', 'welcome_breadthsession_date date']) expect(part('board-file').textContent).toContain(words);
});

it('shows a failed read in its own place, once a part', async () => {
  answers['settings/files'] = [503, { ok: false, error: 'OSError: locked' }];
  render(<ServedFiles />);
  await waitFor(() => expect(part('settings-files').textContent).toContain('Served files could not be read.OSError: locked'));
});

it('names the queries that failed', async () => {
  render(<Control />);
  await waitFor(() => expect(part('settings-errors').textContent).toBe('Some queries failedibkr could not be readibkr_login.collect: OSError: locked'));
});

it('shows the gateway and asks its address only at the press, in a new tab', async () => {
  const tab = { opener: 'x' as unknown, location: { href: '' }, close: vi.fn() };
  vi.stubGlobal('open', vi.fn(() => tab));
  render(<Control />);
  await waitFor(() => expect(part('gateway').textContent).toContain('IBKR gatewayopenlogged in'));
  expect(calls.map((c) => c.path)).not.toContain('settings/ibkr-login');
  answers['settings/ibkr-login'] = [200, { ok: true, url: 'https://gateway.invalid/login' }];
  fireEvent.click(screen.getByRole('button', { name: 'Log in' }));
  await waitFor(() => expect(tab.location.href).toBe('https://gateway.invalid/login'));
  expect(tab.opener).toBeNull();
  expect(posts().map((c) => c.path)).toEqual(['settings/ibkr-login']);
  answers['settings/ibkr-login'] = [404, { ok: false, error: 'RC_IBKR_LOGIN_URL is not set' }];
  fireEvent.click(screen.getByRole('button', { name: 'Log in' }));
  await waitFor(() => expect(within(part('gateway')).getByRole('status').textContent).toBe('RC_IBKR_LOGIN_URL is not set'));
  expect(tab.close).toHaveBeenCalledOnce();
  // a tab the browser would not open: the address is not asked at all
  vi.stubGlobal('open', vi.fn(() => null));
  fireEvent.click(screen.getByRole('button', { name: 'Log in' }));
  await waitFor(() => expect(within(part('gateway')).getByRole('status').textContent).toBe('the browser blocked the new tab'));
  expect(posts()).toHaveLength(2);
});

it('turns a board stock filter on, reads the page again, and stays as it was when a press is refused', async () => {
  render(<Reads><Control /></Reads>);
  const news = () => document.querySelector('[data-name="stock-filter-news"]') as HTMLButtonElement;
  await waitFor(() => expect(news().textContent).toBe('News: offhides 7 today'));
  expect((document.querySelector('[data-name="stock-filter-comovement"]') as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(news());
  await waitFor(() => expect(news().getAttribute('aria-pressed')).toBe('true'));
  expect(posts()).toEqual([{ method: 'POST', path: 'build/switch/stock-filter-news', body: '{"on":true}' }]);
  await waitFor(() => expect(calls.filter((c) => c.path === 'settings/control')).toHaveLength(2));
  // the answer is still the model from before the press: the switch shows the press
  expect(news().getAttribute('aria-pressed')).toBe('true');
  answers['build/switch/stock-filter-news'] = [400, { ok: false, error: 'unknown switch' }];
  fireEvent.click(news());
  await waitFor(() => expect(news().textContent).toBe('News: onunknown switch'));
});

it('recounts the folders as a job, reads the new age, and follows a count that already runs', async () => {
  answers['run/storage-picture'] = [202, { ok: true, job_id: 'j1' }];
  answers['job/j1'] = [200, { ok: true, job: { status: 'done' } }];
  answers['job/j2'] = [200, { ok: true, job: { status: 'error', error: 'the disk is away' } }];
  render(<Reads><Control /></Reads>);
  await waitFor(() => expect(part('folders').textContent).toContain('last count: walked 08:30, 2 h ago'));
  fireEvent.click(screen.getByRole('button', { name: 'Recount folders' }));
  await waitFor(() => expect(within(part('folders')).getByRole('status').textContent).toBe('Queued…'));
  answers['settings/control'] = [200, { ok: true, ...CONTROL, walked: 'walked 11:02, 0 h ago' }];
  await waitFor(() => expect(part('folders').textContent).toContain('last count: walked 11:02, 0 h ago'), { timeout: 6000 });
  expect(within(part('folders')).getByRole('status').textContent).toBe('Counted.');
  expect(posts().map((c) => c.path)).toEqual(['run/storage-picture']);
  answers['run/storage-picture'] = [409, { ok: false, error: 'The disk picture is already queued or running.', job_id: 'j2' }];
  fireEvent.click(screen.getByRole('button', { name: 'Recount folders' }));
  await waitFor(() => expect(within(part('folders')).getByRole('status').textContent).toBe('Recount failed: the disk is away'), { timeout: 6000 });
}, 15_000);

it('gives each dataset its coverage, its open problems and its last runs', async () => {
  render(<Control />);
  await waitFor(() => expect(part('settings-health').textContent).toContain('3 open problems in 1 files'));
  const line = part('dataset-health').textContent;
  for (const words of ['97.0% · target 99%', 'Open problems 3', 'gap no bar for 27 Oct 2026 XYZW · since 28 Oct', '… 2 more in build_issues']) expect(line).toContain(words);
  expect(screen.getByRole('img', { name: 'coverage 97 percent', hidden: true })).toBeTruthy();
  expect(row(part('settings-health'), 'alpaca/bars-0')).toEqual(['alpaca/bars', '29 Oct 2026', 'loaded', '28 Oct 2026', '+5,600 / −2', '12', '—']);
  expect(row(part('settings-health'), 'alpaca/bars-1').at(-1)).toBe('The build did not finishswap failed: SwapRefused: fewer rows');
});

it('lists the scheduled tasks with their state, their times and their log, and no press', async () => {
  render(<Automations />);
  await waitFor(() => expect(part('automation')).not.toBeNull());
  expect(part('automation').querySelector('summary')?.textContent).toBe('Swing Fetch (nightly) RC-Fetch-Swing daily 12:31 (local)Enabledlast resultoknext run 24 Dec 2026 12:31');
  for (const words of ['the server timer rc-fetch-swing.timer; switch it on the Grafana Jobs board', 'missed runs 0 · last success 21 h ago', '=== start\ndone', 'swing_scores']) expect(part('automation').textContent).toContain(words);
  expect(part('settings-automations').querySelector('button')).toBeNull();
});

it('gives the catalog its link, the other routes their example, and a funnel its link and its signs', async () => {
  answers['settings/needs'] = [200, { ok: true, catalog: [], counts: {}, readers_error: null, read_at: null, routes: [{ method: 'GET', path: '/needs', what: 'The catalog as JSON.', example: '/needs' }, { method: 'GET', path: '/needs/<need>', what: 'One need.', example: '/needs/prices.bars?tickers=AAPL' }] }];
  answers['settings/board-inputs'] = [200, { ok: true, boards: [{ key: 'module_comovement', label: 'Co-movement', state: 'ok', error: null, as_of: null, price_basis: null, params: [], window: {}, reads: [],
    funnel_steps: [{ label: 'Scanned universe', count: 5600, kind: 'start' }, { label: 'Below the floor', count: 40, kind: 'drop', by_design: true }, { label: 'No type', count: 2, kind: 'note', link: { tab: 'module_settings', label: 'Settings → Identity' } }] }] }];
  render(<DatabaseMore />);
  await waitFor(() => expect(part('settings-routes').querySelector('a')?.getAttribute('href')).toBe('/api/v1/proxy/needs'));
  expect(part('settings-routes').querySelectorAll('a')).toHaveLength(1);
  expect(part('settings-routes').textContent).toContain('Try: /needs/prices.bars?tickers=AAPL');
  await waitFor(() => expect(part('board-input')).not.toBeNull());
  expect(part('board-input').textContent).toContain('−40');
  expect(part('board-input').querySelector('a')?.getAttribute('href')).toBe('?view=settings&page=health');
});

it('shows the scan thresholds of Swing with their value, their range and a saved one as custom (SW9)', async () => {
  const field = (key: string, label: string, value: number, range: string, more = {}) => ({ key, label, kind: 'number', value, default: value, overridden: false, range, ...more });
  answers['settings/board-inputs'] = [200, { ok: true, boards: [{ key: 'module_swing_potential', label: 'Swing', state: 'ok', error: null, as_of: null, price_basis: null, params: ['Minimum price $10'], window: {}, reads: [], funnel_steps: [],
    settings: { inputs: [field('MIN_PRICE', 'Minimum price', 10, '1–100')], fine: [field('ADR_MIN', 'Average daily range', 5, '1–20', { overridden: true, default: 4 })] } }] }];
  render(<DatabaseMore />);
  await waitFor(() => expect(part('board-input')).not.toBeNull());
  expect(part('board-input').textContent).toContain('Minimum price $10');
  const set = (key: string) => [...(part('board-input').querySelector(`[data-setting="${key}"]`)?.children ?? [])].map((c) => c.textContent);
  expect(set('MIN_PRICE')).toEqual(['Minimum price', '10', '1–100']);
  expect(set('ADR_MIN')).toEqual(['Average daily range', '5custom (default 4)', '1–20']);
});

it('looks at a running task again, and leaves an idle list alone', async () => {
  vi.useFakeTimers();
  answers.automations = [200, { ok: true, available: true, rows: [{ ...TASK, state: 'running' }] }];
  render(<Automations />);
  await settle();
  expect(part('automation').textContent).toContain('Running');
  answers.automations = [200, { ok: true, available: true, rows: [TASK] }];
  await act(() => vi.advanceTimersByTimeAsync(5_000));
  await settle();
  expect(part('automation').textContent).toContain('Enabled');
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(calls).toHaveLength(2);
});

it('says when a part could not be read in every place it leaves empty', async () => {
  answers['settings/control'] = [503, { ok: false, error: 'OSError: locked' }];
  render(<Control />);
  await waitFor(() => expect(part('settings-control').textContent).toContain('Gateway, folders and stock filter could not be read.OSError: locked'));
  expect(part('settings-health').textContent).toContain('OSError: locked');
});

/** Lets the answers in hand arrive under the pinned clock. */
const settle = async () => {
  for (let i = 0; i < 5; i++) await act(() => vi.advanceTimersByTimeAsync(1));
};
const HOUR = 60 * 60_000;
const openData = async () => {
  window.history.replaceState(null, '', '/?view=settings&page=data');
  render(<SettingsScreen />);
  await settle();
};
const reads = () => calls.filter((c) => c.path === 'settings/files').length;

it('says what time its numbers are from, and offers Refresh once that is an hour ago', async () => {
  vi.useFakeTimers({ now: Date.parse('2026-12-24T09:05:00Z') });
  answers['settings/files'] = [200, { ok: true, ...FILES, built_at: '2026-12-24T09:05:00+00:00', rebuilding: false }];
  await openData();
  await act(() => vi.advanceTimersByTimeAsync(HOUR - 60_000));
  expect(part('settings-read').textContent).toContain('Read 10:05 (Amsterdam) · What am I looking at?');
  expect(part('settings-stale')).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(part('settings-stale').textContent).toContain('these numbers are from 10:05');
  expect(reads()).toBe(1);
  answers['settings/files'] = [200, { ok: true, ...FILES, built_at: '2026-12-24T10:05:00+00:00', rebuilding: false }];
  fireEvent.click(within(part('settings-stale')).getByRole('button', { name: 'Refresh' }));
  await settle();
  expect(reads()).toBe(2);
  expect(part('settings-stale')).toBeNull();
  expect(part('settings-read').textContent).toContain('Read 11:05');
});

it('reads again while the dashboard builds a newer model, and names a rebuild that failed', async () => {
  vi.useFakeTimers({ now: Date.parse('2026-12-24T14:00:00Z') });
  answers['settings/files'] = [200, { ok: true, ...FILES, built_at: '2026-12-24T08:00:00+00:00', rebuilding: true }];
  await openData();
  expect(part('settings-read').textContent).toContain('Read 09:00');
  expect(part('settings-stale')).toBeNull();
  answers['settings/files'] = [200, { ok: true, ...FILES, built_at: '2026-12-24T14:00:02+00:00', rebuilding: false }];
  await act(() => vi.advanceTimersByTimeAsync(3_000));
  await settle();
  expect(part('settings-read').textContent).toContain('Read 15:00');
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(reads()).toBe(2);
  cleanup();
  answers['settings/files'] = [200, { ok: true, ...FILES, built_at: '2026-12-24T08:00:00+00:00', rebuilding: false, stale: true, error: 'OSError: locked' }];
  await openData();
  expect(part('settings-read').textContent).toContain('The last rebuild failedOSError: locked');
  expect(part('settings-stale')).not.toBeNull();
});

it('writes every day of the universe box as day and month, with the year in another year', async () => {
  vi.setSystemTime(Date.parse('2026-12-28T12:00:00Z'));
  answers['settings/fetch-extras'] = [200, {
    ok: true, read_at: null, today: '2026-12-28', fill_enabled: false, fill_off_why: 'off', files: [], calendars: {}, my_universe: null,
    universe: { sets: [], include: [], size: 5600, total: 9000, as_of: '2026-12-24', filled: 5500, filled_session: '2026-12-23', tickers: {} },
    spine: { cadence: 'daily', checked_on: '2026-12-27' }, identity: { as_of: '2025-12-31', steps: [] },
  }];
  render(<FetchExtras />);
  await waitFor(() => expect(part('fx-universe')).not.toBeNull());
  const text = part('settings-fetch-extras').textContent;
  expect(text).toContain('tickers on the spine of 24 Dec.');
  expect(text).toContain('on the newest session, 23 Dec.');
  expect(text).toContain('last check 27 Dec');
  expect(text).toContain('Spine as of 31 Dec 2025.');
  expect(text).not.toMatch(/20\d\d-\d\d-\d\d/);
});
