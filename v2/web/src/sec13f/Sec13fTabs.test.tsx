/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { forgetTickerNames } from '../components/tickers';
import Sec13fScreen from './Sec13fScreen';
import sample from './sec13f.sample.json';
import tabs from './tabs.sample.json';

/** The Investors, ETFs, Congress and Insiders tabs against a door that answers from here, with the invented lists of
 * `tabs.sample.json`. */
const RUN = 'testrun00000';
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
type Route = [when: RegExp, body: unknown, status?: number];
const ROUTES: Route[] = [
  [/\/boards\/module_sec_13f$/, { run_id: RUN, data_asof: '2026-12-23T08:20:05Z', data: sample.data }],
  [/\/part\/type-value_investor$/, { run_id: RUN, data: tabs.type }],
  [/\/part\//, {}, 404],
  [/\/v2\/state$/, { ok: true, stamp: sample.data.head.stamp, drawing: false }],
  [/\/v2\/filers\/(1067983|901)\?/, tabs.filer],
  [/\/filers\?q=/, tabs.filers],
  [/\/etfs\/(VTI|DUNE)\?quarter=2019q4$/, tabs.etf_first],
  [/\/etfs\/(VTI|DUNE)$/, tabs.etf],
  [/\/(etfs|v2\/filers)\//, {}, 404],
  [/\/etfs\?q=/, tabs.etfs],
  [/\/congress$/, tabs.congress],
  [/\/insiders$/, { ...tabs.insiders, total: 58, rows: tabs.insiders.rows.filter((r) => r.side !== null) }],
  [/\/insiders\?trades=all$/, { ...tabs.insiders, total: 9000 }],
  [/\/reported_by\?q=zz$/, { ok: true, total: 0, filers: [] }],
  [/\/reported_by/, tabs.reported_by],
  [/\/reveals$/, tabs.reveals],
  [/\/api\/settings\/tickers$/, { tickers: [{ ticker: 'BRIO', name: 'Brio Foods Holding' }] }],
  [/\/api\/watchlists$/, { ok: true, lists: [{ id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['BRIO'] }] }],
];

function open(address = '', more: Route[] = []) {
  window.history.replaceState(null, '', `/?board=module_sec_13f&now=${sample.now}${address}`);
  const calls: string[] = [];
  const routes = [...more, ...ROUTES];
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    calls.push(url.replace(/^.*\/api\/sec_13f\//, ''));
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  return { ...render(<Sec13fScreen />), calls };
}
const card = (name: string | RegExp) => screen.findByRole('region', { name });
const cells = (at: HTMLElement) => [...at.querySelectorAll('.rc-tr:not(.rc-tr-head)')].map((r) => r.textContent);
/** The finder's list: a `select` has options of its own. */
const found = async () => within(await screen.findByRole('listbox')).findAllByRole('option');
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const type = (box: HTMLElement, value: string) => fireEvent.change(box, { target: { value } });

beforeEach(() => {
  window.localStorage.clear();
  forgetTickerNames();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('the tabs (OF13)', () => {
  it('open and close in place; each keeps its picks, and only the Tickers tab has the filters', async () => {
    const { container, calls } = open();
    const names = () => container.querySelectorAll('.rc-13f-open').length;
    await waitFor(() => expect(names()).toBeGreaterThan(0));
    const shown = names();
    expect(calls.some((u) => /filers|etfs|congress|reveals/.test(u))).toBe(false);
    press('Congress');
    expect(await card('Trades by members of Congress')).toBeTruthy();
    expect(container.querySelector('.rc-filter-bar')).toBeNull();
    await waitFor(() => expect(window.location.search).toContain('tab=congress'));
    press('Tickers');
    await waitFor(() => expect(names()).toBe(shown));
    expect(container.querySelector('.rc-filter-bar')).toBeTruthy();
    press('Congress');
    await card('Trades by members of Congress');
    expect(calls.filter((u) => u === 'congress')).toHaveLength(1);
  });

  it("v1's #etfs opens the ETFs tab and leaves the address once it is said there", async () => {
    open('#etfs');
    expect(await card('Holdings, 2026q3')).toBeTruthy();
    await waitFor(() => expect(window.location.search).toContain('tab=etfs'));
    expect(window.location.hash).toBe('');
  });

  it('every tab ends in the source and the build (OF15)', async () => {
    const { container } = open();
    const foot = () => container.querySelector('[data-rc="panel-footer"]')?.textContent ?? '';
    await waitFor(() => expect(foot()).toMatch(/build testrun0/));
    expect(foot()).toContain(sample.data.head.source);
    for (const tab of ['Investors', 'ETFs', 'Congress', 'Insiders']) {
      press(tab);
      expect(foot()).toMatch(/build testrun0/);
    }
  });

  it("with the board's draw away a filer and an ETF are still read, on v1's defaults", async () => {
    const { calls } = open('&tab=investors', [[/\/boards\/module_sec_13f$/, {}, 404]]);
    expect(await card('Holdings, 2026 Q3')).toBeTruthy();
    press('ETFs');
    expect(await card('Holdings, 2026q3')).toBeTruthy();
    expect(calls).toEqual(expect.arrayContaining(['v2/filers/1067983?quarters=20', 'etfs/VTI']));
    press('Investors');
    press('Group');
    await screen.findByText(/No SEC 13F data stored yet/);
  });
});

describe('Investors, one filer (OF8)', () => {
  it("opens on v1's default filer with tiles, chart, style, tags and the ten largest holdings", async () => {
    const { container, calls } = open('&tab=investors');
    const list = await card('Holdings, 2026 Q3');
    expect(calls).toContain('v2/filers/1067983?quarters=20');
    expect([...container.querySelectorAll('[data-rc="13f-tiles"] dd')].map((d) => d.textContent)).toEqual(['$81.4B', '34', '87.3%', '4.2% / q']);
    expect((await card('Top holdings over time')).textContent).toContain('Other is not drawn');
    expect((await card('Style profile')).textContent).toContain('Unusual Whales tags: value_investoractivist');
    expect(cells(list)).toHaveLength(10);
    await waitFor(() => expect(cells(list)[0]).toContain('Brio Foods Holding'));
    expect(list.querySelector('.rc-tr:not(.rc-tr-head) [data-rc="symbol-tile"]')).toBeTruthy();
    fireEvent.click(within(list).getByRole('button', { name: 'Show all 12' }));
    expect(cells(list)).toHaveLength(12);
    fireEvent.click(within(list).getByRole('button', { name: 'Show top 10' }));
    // A sort ranks all twelve, not the ten that are drawn: LARK and MOTH, the smallest, are the last two.
    fireEvent.click(within(list).getByRole('button', { name: /Weight/ }));
    fireEvent.click(within(list).getByRole('button', { name: /Weight/ }));
    expect(cells(list)[0]).toContain('LARK');
  });

  it('finds from two letters, takes a pick, keeps it for the next visit, and asks again for another window (OF8a, OF8b)', async () => {
    const { calls } = open('&tab=investors');
    await card('Holdings, 2026 Q3');
    const box = screen.getByRole('combobox', { name: '13F filer' });
    expect((box as HTMLInputElement).value).toBe('Harbor Lane Capital');
    type(box, 'h');
    await new Promise((r) => setTimeout(r, 350));
    expect(calls.some((u) => u.startsWith('filers?'))).toBe(false);
    type(box, 'ha');
    const hits = await found();
    expect(hits.map((h) => h.textContent)).toEqual(['Harbor Lane Capital$81.4B', 'CIK 902$1.2B']);
    fireEvent.mouseDown(hits[0]);
    await waitFor(() => expect(calls).toContain('v2/filers/901?quarters=20'));
    expect(window.localStorage.getItem('rc.sec13f.filer')).toBe('901');
    fireEvent.change(screen.getByRole('combobox', { name: 'Window' }), { target: { value: 'all' } });
    await waitFor(() => expect(calls).toContain('v2/filers/901?quarters=all'));
    await waitFor(() => expect(window.location.search).toContain('tab=investors&filer=901&window=all'));
  });

  it('the holdings on the screen stay until another window is read, as in v1', async () => {
    const { container } = open('&tab=investors');
    await card('Holdings, 2026 Q3');
    fireEvent.change(screen.getByRole('combobox', { name: 'Window' }), { target: { value: '12' } });
    expect(screen.getByText('Loading the filer…')).toBeTruthy();
    expect(container.querySelectorAll('[data-rc="13f-tiles"] dd')).toHaveLength(4);
    await waitFor(() => expect(screen.queryByText('Loading the filer…')).toBeNull());
  });

  it('says when nothing is found, when a filer is not stored, and when the answer fails', async () => {
    open('&tab=investors&filer=5', [[/\/filers\?q=/, { ok: true, filers: [] }]]);
    await screen.findByText('No 13F holdings stored for this filer.');
    type(screen.getByRole('combobox', { name: '13F filer' }), 'nobody');
    await screen.findByText('No filer found.');
    cleanup();
    const down: Route = [/\/v2\/filers\//, {}, 500];
    const { calls } = open('&tab=investors', [down]);
    await screen.findByText(/The filer could not be loaded \(HTTP 500\)/);
    const before = calls.filter((u) => u.startsWith('v2/filers/')).length;
    press('Try again');
    await waitFor(() => expect(calls.filter((u) => u.startsWith('v2/filers/')).length).toBe(before + 1));
  });

  it('a filer with no style row, no tag and no settled quarter says so', async () => {
    open('&tab=investors', [[/\/v2\/filers\//, { ...tabs.filer, style: null, tags: [], period: null, holdings: [], series: null, note: 'No 13F holdings of X in the store yet.' }]]);
    expect((await card('Style profile')).textContent).toMatch(/No style row: .*Unusual Whales tags: none/);
    expect((await card('Top holdings over time')).textContent).toContain('No 13F holdings of X in the store yet.');
    expect((await card('Holdings')).textContent).toContain('No named holding in a settled quarter.');
  });
});

describe('Investors, a group (OF9)', () => {
  it('opens on the default type, a type without filers is off, and its three charts stand under each other (OF9a-d)', async () => {
    open('&tab=investors&mode=group');
    expect(await card('Top holdings: Value')).toBeTruthy();
    const pick = screen.getByRole('combobox', { name: 'Investor type' }) as HTMLSelectElement;
    expect(pick.value).toBe('value_investor');
    expect([...pick.options].find((o) => o.value === 'esg')).toMatchObject({ disabled: true, text: 'ESG (0)' });
    expect((await card('Value: share of the 13F portfolio by sector')).querySelectorAll('figure')).toHaveLength(8);
    expect(await card('Value: bought and sold ($)')).toBeTruthy();
    expect(await card('Net ($)')).toBeTruthy();
  });

  it('a type that the last draw could not read says so', async () => {
    const note = 'The investor types could not be read at the last draw. Press REFRESH to draw the board again.';
    open('&tab=investors&mode=group', [[/\/part\/type-/, { run_id: RUN, data: { label: 'Value', note, holdings: null, sectors: null, flow: null } }]]);
    await screen.findByText(note);
  });

  it('under both: who else reports a filer, searched after a pause, and the late reveals (OF9e, OF9f)', async () => {
    const { calls } = open('&tab=investors');
    const by = await card('Reported by another manager');
    await waitFor(() => expect(by.textContent).toContain('2 filers in 2026 Q3 file a combination report or name other managers.'));
    expect(by.textContent).toContain('Harbor Lane CapitalpartialQuill Advisors, Moss & Vale LLC, Alder Bank +1 more');
    type(within(by).getByRole('searchbox'), 'zz');
    await waitFor(() => expect(by.textContent).toContain('No filer or manager matches.'));
    expect(calls).toContain('reported_by?q=zz');
    const late = await card(/Late reveals/);
    expect(late.textContent).toContain('Harbor Lane CapitalBiggest: ALDER INSTRUMENTS2026 Q22026-11-20 · 98 days late$2.4B1 name');
  });
});

describe('ETFs (OF10)', () => {
  it('forty holdings and the rest on a press, what was sold out, and the N-PORT note (OF14)', async () => {
    const { container, calls } = open('&tab=etfs');
    const list = await card('Holdings, 2026q3');
    expect(calls).toContain('etfs/VTI');
    expect(list.textContent).toContain('44 stock positions; 2 with no US ticker.');
    expect(cells(list)).toHaveLength(40);
    fireEvent.click(within(list).getByRole('button', { name: 'Show all 44' }));
    expect(cells(list)).toHaveLength(44);
    expect(container.querySelector('[data-rc="13f-nport"]')?.textContent).toContain('SPY, QQQ, DIA and MDY are unit trusts and file no N-PORT.');
    expect(cells(await card('Sold out this quarter'))).toHaveLength(2);
  });

  it('Enter takes the first hit, another quarter is read, and the first one has nothing to compare', async () => {
    const { calls } = open('&tab=etfs');
    await card('Holdings, 2026q3');
    const box = screen.getByRole('combobox', { name: 'ETF' });
    type(box, 'd');
    await found();
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(calls).toContain('etfs/DUNE'));
    expect(window.localStorage.getItem('rc.sec13f.etf')).toBe('DUNE');
    await card('Holdings, 2026q3');
    fireEvent.change(screen.getByRole('combobox', { name: 'Quarter' }), { target: { value: '2019q4' } });
    await card('Holdings, 2019q4');
    expect((await card('Sold out this quarter')).textContent).toContain('The first quarter held: nothing to compare.');
  });

  it('an ETF with no report says so', async () => {
    open('&tab=etfs&etf=SPY');
    await screen.findByText('No N-PORT holdings stored for SPY.');
    cleanup();
    open('&tab=etfs&etf=TOOLONGNAME', [[/\/etfs\/TOOLONGNAME$/, { ok: false, error: 'bad ticker' }, 400]]);
    await screen.findByText('No N-PORT holdings stored for TOOLONGNAME.');
  });
});

describe('Congress (OF16)', () => {
  it('fifty a step, a search in the browser, the paper reports and the legal note', async () => {
    const { container, calls } = open('&tab=congress');
    const list = await card('Trades by members of Congress');
    await waitFor(() => expect(cells(list)).toHaveLength(50));
    expect(cells(list)[1]).toContain('BRIOoption');
    fireEvent.click(within(list).getByRole('button', { name: 'Show 10 more of 60' }));
    expect(cells(list)).toHaveLength(60);
    expect(container.querySelector('[data-rc="13f-paper"]')?.textContent).toContain('Paper or scanned reports, not read (1)Unnamed (House · TX-05), filed Nov 2');
    expect(container.querySelector('[data-rc="13f-law"]')?.textContent).toContain('The law forbids commercial use of these reports (5 U.S.C. § 13107(c)).');
    const link = list.querySelector('.rc-table a');
    expect([link?.getAttribute('target'), link?.getAttribute('rel')]).toEqual(['_blank', 'noopener noreferrer']);
    type(within(list).getByRole('searchbox'), 'hale');
    await waitFor(() => expect(list.textContent).toContain('20 of 60 trades reported'));
    expect(cells(list)).toHaveLength(20);
    type(within(list).getByRole('searchbox'), 'zzz');
    await waitFor(() => expect(list.textContent).toContain('No trade matches.'));
    expect(calls.filter((u) => u === 'congress')).toHaveLength(1);
  });

  it('a store that cannot be read says so and can be asked again', async () => {
    const { calls } = open('&tab=congress', [[/\/congress$/, { ok: false, error: 'store unreadable' }, 503]]);
    await screen.findByText(/The Congress trades could not be read \(HTTP 503\)/);
    press('Try again');
    await waitFor(() => expect(calls.filter((u) => u === 'congress')).toHaveLength(2));
  });
});

describe('Insiders (#3259)', () => {
  it('opens on the buys and sales; All reads the other trades once, and each list is kept', async () => {
    const { calls } = open('&tab=insiders');
    const list = await card('Trades by insiders');
    await waitFor(() => expect(cells(list)).toHaveLength(50));
    expect(list.textContent).toContain('14 buys and 44 sales on the open market.');
    expect(list.textContent).not.toContain('Grant');
    fireEvent.click(within(list).getByRole('button', { name: 'All' }));
    await waitFor(() => expect(list.textContent).toContain('4 other trades. Listed: the newest 62 of 9,000 trades.'));
    await waitFor(() => expect(window.location.search).toContain('insiderTrades=all'));
    type(within(list).getByRole('searchbox'), 'marsh');
    await waitFor(() => expect(cells(list)).toHaveLength(1));
    expect(cells(list)[0]).toContain('Grant');
    fireEvent.click(within(list).getByRole('button', { name: 'Buys and sales' }));
    await waitFor(() => expect(list.textContent).toContain('No trade matches.'));
    expect(calls.filter((u) => u.startsWith('insiders'))).toEqual(['insiders', 'insiders?trades=all']);
  });

  it('a store that cannot be read says so', async () => {
    open('&tab=insiders', [[/\/insiders$/, { ok: false, error: 'store unreadable' }, 503]]);
    expect(await screen.findByText(/The insiders' trades could not be read \(HTTP 503\)/)).toBeTruthy();
  });
});
