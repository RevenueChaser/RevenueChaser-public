/** @vitest-environment jsdom */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { defaults } from '../screener/filters';
import { SHARED_KEY } from '../screener/filterState';
import ComovementScreen from './ComovementScreen';
import sample from './comovement.sample.json';

/** The Co-movement board against a door that answers from here: the invented runs of the sample file, whose `v1` half is
 * what v1's own page printed for them. */
type Head = Record<string, unknown> & { controls: Array<{ key: string; label: string; info: string; now: string | null; options?: Array<{ label: string; hint: string | null }> }> };
type Data = { head: Head } & Record<string, unknown>;
type Card = { label: string; n: string; tight: boolean; stats: Array<[string, string]>; chips: string[]; quiet?: boolean };
const RUNS = sample.runs as unknown as Record<string, Data>;
const V1 = sample.v1 as unknown as { residual: { states: Array<{ cut: string; filter: string; only: boolean; count: string; oos: string; cards: number[] }>; cards: Card[] } };
const RESIDUAL = RUNS.residual;

const envelope = (data: unknown, run = 'testrun00000') => ({ run_id: run, data_asof: '2026-12-22T23:10:00Z', data });
const answer = (body: unknown, status = 200) => () => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) } as Response);
const LISTS = {
  ok: true,
  lists: [
    { id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['NWND'] },
    { id: 'jobs', name: 'Job list', group: 'Read by the jobs', count: 0, tickers: [] },
  ],
};
type Routes = Record<string, () => Promise<Response>>;

function open(more: Routes = {}, search = '') {
  window.history.replaceState(null, '', `/?view=board&board=module_comovement&now=${sample.now}${search}`);
  const routes: Routes = { '/boards/module_comovement': answer(envelope(RESIDUAL)), '/api/watchlists': answer(LISTS), ...more };
  const calls: string[] = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? 'GET'} ${url.replace(/^.*\/api\/v1/, '')}`);
    const path = Object.keys(routes).find((end) => url.endsWith(end));
    if (path !== undefined) return routes[path]();
    return url.includes('/part/') ? answer({}, 404)() : answer({ ok: true, views: {} })();
  }));
  return { ...render(<ComovementScreen />), calls };
}
/** What the four settings asked the door for. */
const asked = (calls: string[]) => calls.filter((c) => /\/part\/|\/run\/|\/job\//.test(c));
const loaded = () => screen.findByRole('table');
const rows = (c: HTMLElement) => [...c.querySelectorAll<HTMLElement>('.rc-tr:not(.rc-tr-head)')];
const labels = (c: HTMLElement) => rows(c).map((r) => r.querySelector('.rc-co-open')?.textContent);
const rail = (c: HTMLElement) => c.querySelector<HTMLElement>('[data-rc="co-rail"]');
const count = (c: HTMLElement) => c.querySelector('[data-rc="filter-context"]')?.textContent;
const notices = (c: HTMLElement) => [...c.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent).join(' | ');
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const keep = (state: object) => window.localStorage.setItem(SHARED_KEY, JSON.stringify({ ...defaults(), ...state }));
const SEMIS = { gics: { key: 'Technology›Semiconductors', label: 'Semiconductors', level: 2 } };
const finder = () => screen.getByRole('combobox', { name: 'Find ticker or company' }) as HTMLInputElement;
function choose(text: string) {
  fireEvent.focus(finder());
  fireEvent.change(finder(), { target: { value: text } });
  fireEvent.keyDown(finder(), { key: 'Enter' });
}

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('the frame', () => {
  it('writes the header line, every alert, and the five blocks under "why N?" (CO1, CO11)', async () => {
    const { container } = open();
    await loaded();
    const head = container.querySelector('[data-rc="co-head"]')?.textContent ?? '';
    for (const part of ['Prices through Tuesday, December 22, 2026 EOD', 'Scanned universe 7,000 · all market caps', 'stocks 5,100', 'clustered 14', 'Groups, not pairs · 12 common moves above noise'])
      expect(head).toContain(part);
    expect(notices(container)).toContain('verdicts are from the Fetch on prices through 19 Dec 2026');
    const fold = container.querySelector('[data-rc="co-about"]') as HTMLDetailsElement;
    expect(fold.open).toBe(false);
    press('Why 14?');
    expect(fold.open).toBe(true);
    expect([...fold.querySelectorAll('section')].map((s) => s.dataset.rc)).toEqual(['source', 'dates', 'horizon', 'funnel', 'group'].map((k) => `co-about-${k}`));
    expect([...fold.querySelectorAll('li')].map((li) => li.textContent)).toEqual([
      'Scanned universe 7,000', 'Listed recently (by design) −9', 'Missing price bars — Fetch can fix this −4', '⚠ Names a source lost — see Settings 3', 'Clustered 14',
    ]);
    expect(within(fold).getByRole('link', { name: 'Settings' }).getAttribute('href')).toBe('?view=settings');
  });

  it('carries the help of v1 in the fold (SH11)', async () => {
    const { container } = open();
    await loaded();
    expect(container.querySelector('[data-rc="co-about"]')?.textContent).toContain('Remove market takes out the move of SPY, DIA or QQQ first');
  });

  it('says what the run missed, and nothing after a clean one (SH10)', async () => {
    const health = { provider: 'alpaca', calls: 10, failed: 2, auth_error: null, failures: [{ endpoint: 'bars', error: 'timeout' }] };
    const missed = open({ '/boards/module_comovement': answer(envelope({ ...RESIDUAL, head: { ...RESIDUAL.head, provider_health: health } })) });
    await loaded();
    expect(notices(missed.container)).toContain('Data incomplete. 2 of 10 alpaca calls failed (e.g. bars: timeout).');
    missed.unmount();
    const clean = open();
    await loaded();
    expect(notices(clean.container)).not.toContain('Data incomplete');
  });

  it('no run, an empty run, a run before this screen and a door that is down each say so (CO9, SH9b)', async () => {
    const say = async (route: () => Promise<Response>, words: string) => {
      const { container, unmount } = open({ '/boards/module_comovement': route });
      await waitFor(() => expect(notices(container)).toContain(words));
      expect(container.querySelector('[role="table"]')).toBeNull();
      unmount();
    };
    await say(answer({}, 404), 'No clusters yet. Press Refresh to cluster the stored prices.');
    await say(answer(envelope(RUNS.empty)), 'No clusters yet. The prices build fills the daily prices after each close; the next Fetch clusters them.');
    await say(answer(envelope({ ...RESIDUAL, head: undefined })), 'The stored run is older than this screen. Press Refresh to build it again.');
    await say(answer({}, 502), 'Could not load the groups (HTTP 502). Reload the page.');
  });

  it('has no Fetch press, and no sentence asks for one: the timer runs it (CO10, SH6h)', async () => {
    const { container } = open();
    await loaded();
    expect(screen.queryByRole('button', { name: /fetch/i })).toBeNull();
    expect(notices(container)).toContain('The next Fetch recomputes them.');
    expect(JSON.stringify(sample)).not.toMatch(/\b[Rr]un Fetch\b/);
  });

  it('REFRESH asks only for the re-cluster of stored prices, then reads the board again', async () => {
    const { calls } = open({
      '/run/module_comovement/refresh': answer({ ok: true, job_id: 'j1' }, 202),
      '/api/job/j1': answer({ ok: true, job: { status: 'done' } }),
    });
    await loaded();
    press('REFRESH');
    await waitFor(() => expect(calls.filter((c) => c === 'GET /boards/module_comovement')).toHaveLength(2), { timeout: 10_000 });
    expect(asked(calls)).toEqual(['POST /proxy/run/module_comovement/refresh', 'GET /proxy/api/job/j1']);
  }, 15_000);

  it('a locked store: REFRESH says who holds it, and the board stays (SH9a)', async () => {
    const error = 'The database is currently locked by another process: python (PID 7). Close it and retry.';
    const { container } = open({
      '/run/module_comovement/refresh': answer({ ok: true, job_id: 'j1' }, 202),
      '/api/job/j1': answer({ ok: true, job: { status: 'error', error } }),
    });
    await loaded();
    press('REFRESH');
    await screen.findByText(`Refresh failed: ${error}`, {}, { timeout: 10_000 });
    expect(rows(container)).toHaveLength(3);
  }, 15_000);
});

describe('the four settings', () => {
  const OFF = '/part/co-v-stock-off-1-252';

  it.each(['Universe', 'Remove market', 'Horizon', 'Window'])('%s offers every choice of v1, with its (i) text (CO2)', async (label) => {
    const { container } = open();
    await loaded();
    const control = RESIDUAL.head.controls.find((c) => c.label === label);
    const group = screen.getByRole('group', { name: label });
    expect([...group.querySelectorAll('button')].map((b) => b.textContent)).toEqual(control?.options?.map((o) => (o.hint ? `${o.label} ${o.hint}` : o.label)));
    press(`About ${label}`);
    expect(container.querySelector('.rc-filter-about')?.textContent).toBe([control?.info, control?.now].filter(Boolean).join(' '));
  });

  it('the horizon is locked under six months, and says why (CO2c)', async () => {
    const { calls } = open({ '/boards/module_comovement': answer(envelope({ ...RUNS.short, head: { ...RUNS.short.head, filters: RESIDUAL.head.filters } })) });
    await loaded();
    const five = within(screen.getByRole('group', { name: 'Horizon' })).getByRole('button', { name: '5d' });
    expect([five.getAttribute('aria-disabled'), five.title]).toEqual(['true', 'Short windows use 1-day returns only (too few independent observations)']);
    fireEvent.click(five);
    expect(asked(calls)).toEqual([]);
  });

  it('a press takes the part this run has, and keeps it in the address', async () => {
    const { container, calls } = open({ [OFF]: answer(envelope(RUNS.raw)) });
    await loaded();
    press('Off');
    await waitFor(() => expect(labels(container)[0]).toBe('Technology 67%, ×2.0'));
    expect(asked(calls)).toEqual([`GET /boards/module_comovement${OFF}`]);
    expect(window.location.search).toContain('u=stock&m=off&h=1&w=252');
    expect(notices(container)).toContain('Remove market is off.');
  });

  it('without a part, the press starts the job, says its state, and reads what it wrote', async () => {
    let written = false;
    const { container, calls } = open({
      [OFF]: () => (written ? answer(envelope(RUNS.raw)) : answer({}, 404))(),
      '/run/module_comovement/variant/stock/off/1/252': answer({ ok: true, job_id: 'j2' }, 202),
      '/api/job/j2': () => ((written = true), answer({ ok: true, job: { status: 'done' } })()),
    });
    await loaded();
    press('Off');
    await waitFor(() => expect(container.querySelector('[data-rc="co-computing"]')?.textContent).toContain('Stocks · Off · 1d · 1y · queued'));
    expect(container.querySelector('.rc-co-table')?.getAttribute('data-busy')).toBe('true');
    press('Medium 5 groups'); // Detail is free meanwhile, and what is chosen stays
    expect(screen.getByRole('button', { name: 'ETFs' }).getAttribute('aria-disabled')).toBe('true');
    await waitFor(() => expect(labels(container)).toEqual(['Cluster 1', 'Cluster 2', 'Cluster 3']), { timeout: 10_000 });
    expect(window.location.search).toContain('level=1&u=stock&m=off&h=1&w=252');
    expect(asked(calls)).toEqual([
      `GET /boards/module_comovement${OFF}`, 'POST /proxy/run/module_comovement/variant/stock/off/1/252', 'GET /proxy/api/job/j2', `GET /boards/module_comovement${OFF}`,
    ]);
    expect(container.querySelector('[data-rc="co-computing"]')).toBeNull();
  }, 15_000);

  it('a refusal is said in the words of the dashboard, and the setting stays', async () => {
    const { container } = open({ '/run/module_comovement/variant/etf/spy/1/252': answer({ ok: false, error: 'a Co-movement run is already queued or running' }, 409) });
    await loaded();
    press('ETFs');
    await screen.findByText('Compute refused: a Co-movement run is already queued or running');
    expect(screen.getByRole('button', { name: 'Stocks' }).getAttribute('aria-pressed')).toBe('true');
    expect(labels(container)).toHaveLength(3);
    expect(window.location.search).not.toContain('u=etf');
  });

  it('an address whose setting is not there shows the default and a button; it starts nothing by itself', async () => {
    const { container, calls } = open({}, '&u=stock&m=qqq&h=5&w=126');
    await waitFor(() => expect(notices(container)).toContain("Stocks · Nasdaq-100 QQQ · 5d · 6m is not computed for this run; the board's own setting is shown."));
    expect(labels(container)[0]).toBe('Semiconductors 75%, ×4.1');
    expect(asked(calls)).toEqual(['GET /boards/module_comovement/part/co-v-stock-qqq-5-126']);
    press('Compute this setting');
    await screen.findByText(/^Compute refused/);
    expect(asked(calls)).toContain('POST /proxy/run/module_comovement/variant/stock/qqq/5/126');
    expect(screen.getByRole('button', { name: 'Compute this setting' })).toBeTruthy(); // it can be asked again
    press("Stay on the board's own setting");
    await waitFor(() => expect(notices(container)).not.toContain('is not computed for this run'));
    expect(window.location.search).not.toContain('m=qqq');
  });

  it('a part that cannot be read is said so, not called missing', async () => {
    const { container, calls } = open({ [OFF]: answer({}, 502) }, '&u=stock&m=off&h=1&w=252');
    await waitFor(() => expect(notices(container)).toContain("Could not read Stocks · Off · 1d · 1y (HTTP 502); the board's own setting is shown."));
    expect(notices(container)).not.toContain('is not computed for this run');
    expect(asked(calls)).toEqual([`GET /boards/module_comovement${OFF}`]);
  });

  it('a part of a newer run brings that run in, and starts no job', async () => {
    let run = 'testrun00000';
    const { container, calls } = open({ '/boards/module_comovement': () => answer(envelope(RESIDUAL, run))(), [OFF]: answer(envelope(RUNS.raw, 'newerrun0000')) });
    await loaded();
    run = 'newerrun0000';
    press('Off');
    await waitFor(() => expect(labels(container)[0]).toBe('Technology 67%, ×2.0'));
    expect(calls.filter((c) => c === 'GET /boards/module_comovement')).toHaveLength(2);
    expect(calls.filter((c) => c.startsWith('POST'))).toEqual([]);
    expect(notices(container)).not.toContain('is not computed for this run');
  });

  it('REFRESH drops the setting on screen with its run: the default stands, and the open group is closed', async () => {
    let run = 'testrun00000';
    const { container, calls } = open({
      '/boards/module_comovement': () => answer(envelope(RESIDUAL, run))(),
      [OFF]: () => (run === 'testrun00000' ? answer(envelope(RUNS.raw)) : answer({}, 404))(),
      '/run/module_comovement/refresh': answer({ ok: true, job_id: 'j1' }, 202),
      '/api/job/j1': () => ((run = 'newerrun0000'), answer({ ok: true, job: { status: 'done' } })()),
    }, '&u=stock&m=off&h=1&w=252');
    await waitFor(() => expect(labels(container)[0]).toBe('Technology 67%, ×2.0'));
    fireEvent.click(rows(container)[0]);
    expect(rail(container)).not.toBeNull();
    press('REFRESH');
    await waitFor(() => expect(notices(container)).toContain('Stocks · Off · 1d · 1y is not computed for this run'), { timeout: 10_000 });
    expect(labels(container)[0]).toBe('Semiconductors 75%, ×4.1');
    expect(rail(container)).toBeNull();
    expect(calls.filter((c) => c.startsWith('POST'))).toEqual(['POST /proxy/run/module_comovement/refresh']);
  }, 15_000);

  it('a part of an older run is not drawn: it was clustered on other prices', async () => {
    const { container, calls } = open({
      '/boards/module_comovement': () => answer(envelope(RESIDUAL))(), // a new object each time, as a read gives
      '/part/co-v-stock-off-5-252': answer(envelope(RUNS.raw, 'olderrun')),
    }, '&u=stock&m=off&h=5&w=252');
    await waitFor(() => expect(notices(container)).toContain('is not computed for this run'));
    expect(calls.filter((c) => c === 'GET /boards/module_comovement')).toHaveLength(2); // looked for its run once, not for ever
    expect(labels(container)[0]).toBe('Semiconductors 75%, ×4.1');
  });
});

describe('the groups', () => {
  it('Detail shows the count of each level and stays in the address (CO2e)', async () => {
    const { container } = open();
    await loaded();
    expect([...screen.getByRole('group', { name: 'Detail' }).querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Coarse 3 groups', 'Medium 5 groups', 'Fine 4 groups']);
    press('Medium 5 groups');
    expect(labels(container)).toHaveLength(5); // the button and the list agree (#3074)
    expect(window.location.search).toContain('level=1');
  });

  it('says how many groups held a quarter later, with its (i) (CO5)', async () => {
    const { container } = open();
    await loaded();
    expect(container.querySelector('[data-rc="co-oos"]')?.textContent).toContain(V1.residual.states[0].oos);
    press('About the out-of-sample test');
    expect(container.querySelector('.rc-filter-about')?.textContent).toBe(RESIDUAL.head.oos_info);
  });

  it('warns on the raw board when one group is the market (CO5)', async () => {
    const { container } = open({ '/boards/module_comovement': answer(envelope({ ...RUNS.raw, head: { ...RUNS.raw.head, filters: RESIDUAL.head.filters } })) });
    await loaded();
    expect(notices(container)).toContain('⚠ Technology 67%, ×2.0 holds 6 of 14 names (43%)');
    expect(container.querySelector('[data-rc="co-oos"]')).toBeNull();
  });

  it('a row says the figures of the card, and the rail says the card itself (CO6)', async () => {
    const { container } = open({}, '&level=1');
    await loaded();
    const state = V1.residual.states.find((s) => s.cut === '15' && s.filter === 'none') as (typeof V1.residual.states)[number];
    const cards = state.cards.map((i) => V1.residual.cards[i]).filter((c) => !c.quiet);
    expect(labels(container).slice(0, cards.length)).toEqual(cards.map((c) => c.label));
    for (const [i, card] of cards.entries()) {
      const row = rows(container)[i];
      expect(row.querySelector('.rc-co-open')?.getAttribute('data-tight')).toBe(String(card.tight));
      fireEvent.click(row);
      const text = rail(container)?.textContent ?? '';
      expect(text).toContain(card.n);
      const stats = Object.fromEntries(card.stats);
      expect(text).toContain(stats.Tightness.split(' | ')[0]);
      expect(text).toContain(stats.Tightness.split(' | ')[1]);
      if (stats['Last 1d'] !== undefined) expect(text).toContain(stats['Last 1d']);
      expect([...(rail(container) as HTMLElement).querySelectorAll('.rc-co-chip')].map((c) => c.textContent)).toEqual(card.chips.map((c) => c.split(' ')[0]));
    }
    expect(rail(container)?.textContent).toContain('no group a quarter ago shared half its names');
  });

  it('the names with no shared move are the last row under every sort, with their own rail (CO9)', async () => {
    const { container } = open({}, '&level=1');
    await loaded();
    const last = () => labels(container).at(-1);
    expect(last()).toBe('No shared move beyond SPY · 3 names');
    const header = (name: string) => within(screen.getAllByRole('columnheader').find((h) => h.textContent?.startsWith(name)) as HTMLElement).getByRole('button');
    for (const column of ['Names', 'Names', 'Tightness', 'Last 1d', 'Group']) {
      fireEvent.click(header(column));
      expect(last()).toBe('No shared move beyond SPY · 3 names');
    }
    expect(window.location.search).toContain('sort=label');
    fireEvent.click(rows(container).at(-1) as HTMLElement);
    expect(rail(container)?.textContent).toContain('These names did not move together more than the groups');
    expect(rail(container)?.querySelectorAll('.rc-co-chip')).toHaveLength(3);
  });

  it('the composition opens its names, and "Filter to this industry" sets the sector filter (CO7)', async () => {
    const { container } = open();
    await loaded();
    fireEvent.click(rows(container)[0]);
    press('3 Semiconductors');
    expect(container.querySelector('[data-rc="co-names"]')?.textContent).toContain('NWND Northwind SemiconductorFBKM Fabrikam ChipsLTWR Litware Devices');
    press('Filter to this industry');
    await waitFor(() => expect(count(container)).toContain('3 names in 1 group; 1 filter is on'));
    expect(rail(container)?.textContent).toContain('3 of 4 match filters');
    expect(rail(container)?.textContent).toContain('Numbers are for the whole group');
  });

  it('a name says who it is, on hover and on focus, and wears its marks (CO8)', async () => {
    keep({ ...SEMIS, earn: '0' });
    const { container } = open();
    await loaded();
    fireEvent.click(rows(container)[0]);
    const chip = (t: string) => screen.getByRole('button', { name: new RegExp(`^${t}, `) });
    expect(chip('NWND').title).toBe('NWND — Northwind Semiconductor\nSemiconductors · $412.5B\nS&P 500 · Nasdaq 100\nTheme: Advanced Chips\nEarnings: this week');
    fireEvent.focus(chip('LTWR'));
    expect(container.querySelector('[data-rc="co-name"]')?.textContent).toContain('Joined this group since a quarter ago');
    expect(['NWND', 'LTWR', 'CNTS'].map((t) => [chip(t).dataset.joined, chip(t).dataset.dim, chip(t).querySelector('.rc-co-dot') !== null])).toEqual([
      ['false', 'false', true], ['true', 'false', false], ['false', 'true', false],
    ]);
    expect(rail(container)?.textContent).toContain('Dashed = joined since a quarter ago · amber dot = earnings in the chosen week');
  });

  it('shows eighteen names, then all of them on a press (CO8, CO11)', async () => {
    const members = RESIDUAL.members as Array<[string, number, boolean]>;
    const names = RESIDUAL.names as unknown[][];
    const at = (RESIDUAL.name_keys as string[]).indexOf('ticker');
    const more = Array.from({ length: 20 }, (_, i) => names[0].map((v, k) => (k === at ? `EXT${i}` : v)));
    const data = { ...RESIDUAL, names: [...names, ...more], members: [...members, ...more.map((_, i) => [members[0][0], names.length + i, true])] };
    const { container } = open({ '/boards/module_comovement': answer(envelope(data)) });
    await loaded();
    fireEvent.click(rows(container)[0]);
    expect(container.querySelectorAll('.rc-co-chip')).toHaveLength(18);
    press('show all 24 names');
    expect(container.querySelectorAll('.rc-co-chip')).toHaveLength(24);
  });
});

describe('Find', () => {
  it('names the group of a ticker, opens it, rings the name, and says what it moves with (CO3, SH16)', async () => {
    const { container } = open();
    await loaded();
    fireEvent.focus(finder());
    fireEvent.change(finder(), { target: { value: 'nw' } });
    expect(within(container.querySelector('[data-rc="co-find"]') as HTMLElement).getAllByRole('option')[0].textContent).toContain('NWNDNorthwind Semiconductor · Semiconductors 75%, ×4.1');
    fireEvent.keyDown(finder(), { key: 'Enter' });
    const said = () => container.querySelector('[data-rc="co-found"]')?.textContent;
    expect(said()).toContain('NWND (Northwind Semiconductor) is in Semiconductors 75%, ×4.1 at the Coarse level, with 3 other names.');
    expect(said()).toContain('Moves with (r ≥ 0.35, up to 10): FBKM 0.61 · LTWR 0.45 · CNTS 0.35');
    expect(rail(container)?.querySelector('[data-found="true"]')?.textContent).toBe('NWND');
    choose('CNTS');
    expect(said()).toContain('No reliable co-movers (fewer than 3 names at r ≥ 0.35).');
    fireEvent.change(finder(), { target: { value: '' } });
    expect(said()).toBeUndefined();
  });

  it('finds the company of the address, also under a filter; one in no group is said (#1238)', async () => {
    const said = (c: HTMLElement) => c.querySelector('[data-rc="co-found"]')?.textContent;
    const one = open({}, '&open=NWND');
    await waitFor(() => expect(said(one.container)).toContain('NWND (Northwind Semiconductor) is in Semiconductors 75%'));
    expect(rail(one.container)?.querySelector('[data-found="true"]')?.textContent).toBe('NWND');
    one.unmount();
    keep({ mc: { b: [], min: 9e14, max: null } });
    const two = open({}, '&open=NWND');
    await waitFor(() => expect(said(two.container)).toContain('NWND (Northwind Semiconductor) is in Semiconductors 75%'));
    two.unmount();
    const { container } = open({}, '&open=ZZZZ');
    await waitFor(() => expect(notices(container)).toContain('ZZZZ is in no group of this run.'));
  });

  it('says when this setting has no lists of what moves together (CO3)', async () => {
    const { container } = open({ '/boards/module_comovement': answer(envelope({ ...RUNS.raw, head: { ...RUNS.raw.head, filters: RESIDUAL.head.filters } })) });
    await loaded();
    choose('NWND');
    expect(container.querySelector('[data-rc="co-found"]')?.textContent).toContain(RUNS.raw.head.co_none as string);
  });

  it('the found name wears its watch lists: a count, two groups, a refusal in words, Escape closes (SH12)', async () => {
    const { container } = open({ '/tick/NWND': answer({ ok: false, error: 'the job owns this list' }, 409) });
    await loaded();
    choose('NWND');
    await waitFor(() => expect(container.querySelector('[data-rc="co-found"] .rc-symbol-count')?.textContent).toBe('1'));
    press('NWND — watch lists');
    expect([...container.querySelectorAll('.rc-sheet-group')].map((g) => g.textContent)).toEqual(['Your lists', 'Read by the jobs']);
    expect(screen.getByRole('menuitem', { name: 'Open Watch lists' })).toBeTruthy();
    await act(async () => fireEvent.click(screen.getAllByRole('menuitemcheckbox')[1]));
    await waitFor(() => expect(container.querySelector('[data-rc="watch-refused"]')?.textContent).toBe('Not changed: the job owns this list'));
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    await waitFor(() => expect(container.querySelector('[data-rc="watchlist-sheet"]')).toBeNull());
  });
});

describe('the shared filters', () => {
  it('keep a group for any of its names and dim the others; "Only matching names" leaves them out (CO4)', async () => {
    keep(SEMIS);
    const { container } = open();
    await loaded();
    expect(count(container)).toContain(V1.residual.states.find((s) => s.cut === '5' && s.filter === 'semis')?.count);
    expect(container.querySelector('[data-rc="co-showing"]')?.textContent).toBe('showing 3');
    expect(rows(container)[0].textContent).toContain('3 of 4 match');
    fireEvent.click(rows(container)[0]);
    const chips = () => [...container.querySelectorAll('.rc-co-chip')].map((c) => c.textContent);
    expect(chips()).toEqual(['NWND', 'FBKM', 'LTWR', 'CNTS']);
    const colours = () => [...container.querySelectorAll<HTMLElement>('.rc-co-chip')].map((c) => c.dataset.seg);
    const before = colours();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Only matching names' }));
    expect(chips()).toEqual(['NWND', 'FBKM', 'LTWR']);
    expect(colours()).toEqual(before.slice(0, 3)); // the composition bar is of the whole group
    expect(window.location.search).toContain('only=1');
  });

  it('that no name passes say so (CO9)', async () => {
    keep({ mc: { b: [], min: 9e14, max: null } });
    const { container } = open();
    await waitFor(() => expect(notices(container)).toContain('No group has a name that passes these filters.'));
    expect(rows(container)).toHaveLength(0);
  });

  const MENUS = [
    ['Index', 'they are names on this board that pass your other filters', 'All14'],
    ['Market cap', 'Latest market value', 'Mid $2B – 10B3'],
    ['Sector', 'Up to four GICS levels', 'Technologysector4'],
    ['Theme (10-K)', '10-K business description', 'AI Infrastructurecoarse4'],
    ['Earnings', 'by calendar week', 'Date unknown6'],
  ];
  it.each(MENUS)('%s: its (i) text and a count on its choices (SH13)', async (label, about, counted) => {
    const { container } = open();
    await loaded();
    press(`About ${label}`);
    expect(container.querySelector('.rc-filter-about')?.textContent).toContain(about);
    fireEvent.click(container.querySelector(`.rc-filter[aria-label^="${label}:"]`) as Element);
    expect(container.querySelector('[data-rc="filter-menu"]')?.textContent).toContain(counted);
  });

  it('are kept from the other boards and in the address, and Reset all takes them off (SH14, SH15)', async () => {
    keep(SEMIS);
    const { container } = open();
    await loaded();
    expect(count(container)).toContain('1 filter is on');
    fireEvent.click(screen.getByRole('button', { name: /^Remove Sector/ }));
    await waitFor(() => expect(count(container)).toContain('14 names in 3 groups; no filter is on'));
    expect(decodeURIComponent(window.location.hash)).toContain('"gics":null');
    act(() => void window.dispatchEvent(new StorageEvent('storage', { key: SHARED_KEY, newValue: JSON.stringify(SEMIS) })));
    await waitFor(() => expect(count(container)).toContain('1 filter is on'));
    press('Reset all');
    await waitFor(() => expect(count(container)).toContain('no filter is on'));
  });

  it('say when a kept sector has no names here, and can be this board alone (SH14)', async () => {
    keep({ gics: { key: 'Utilities', label: 'Utilities', level: 1 } });
    const { container } = open();
    await loaded();
    expect(container.querySelector('.rc-filter-notes')?.textContent).toBe('Saved sector “Utilities” has no names on this board, so it was cleared.');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Same filters on every board' }));
    expect(window.localStorage.getItem(`${SHARED_KEY}.module_comovement`)).not.toBeNull();
  });
});

it('a saved view brings back the level, the sort, the filters and "Only matching names"', async () => {
  const view = { filters: SEMIS, setting: null, level: 1, only: true, sort: { key: 'n', direction: 'asc' } };
  const { container } = open({ '/views/module_comovement': answer({ ok: true, views: { Mine: { v: 1, screen: view } } }) });
  await loaded();
  fireEvent.click(await screen.findByRole('menuitemradio', { name: 'Mine', hidden: true }));
  await waitFor(() => expect(labels(container)).toEqual(['Semiconductors 100%, ×4.6']));
  expect((screen.getByRole('checkbox', { name: 'Only matching names' }) as HTMLInputElement).checked).toBe(true);
  expect(window.location.search).toContain('level=1&only=1&sort=n&dir=asc');
});
