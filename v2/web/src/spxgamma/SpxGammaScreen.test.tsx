/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { plainDays } from '../format/format';
import { plain, tagText, type Block, type Day, type MapChart, type Page } from './data';
import file from './spxgamma.sample.json';
import SpxGammaScreen from './SpxGammaScreen';

/** The SPX Gamma screen against a door that answers from here, with the invented days of `spxgamma.sample.json`
 * (`module_spx_gamma/tests/spx_rows.py`): one of the Unusual Whales days, the session before it fetched too late, and
 * one of the ThetaData chain. The door sends `raw`; `sample` is the same days in the screen's words (`plain`). */
const raw = file as unknown as Record<'uw' | 'later' | 'chain', Page> & { days: { ok: boolean; days: Day[] } };
const sample = plain(raw);
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
type Route = [when: RegExp, body: unknown, status?: number];
const ROUTES: Route[] = [
  [/\/api\/spxgamma\/v2(\?rebuild=1)?$/, raw.uw],
  ...(['uw', 'later', 'chain'] as const).map((k): Route => [new RegExp(`/api/spxgamma/v2\\?day=${sample[k].day}(&rebuild=1)?$`), raw[k]]),
  [/\/api\/spxgamma\/v2\/days$/, raw.days],
];
const LOCKED = { ok: false, error: 'store_locked', message: 'The store is locked by the builder.', remedy: 'Try again in a minute.' };

let routes: Route[];
function open(address = '', more: Route[] = []) {
  window.history.replaceState(null, '', `/?view=board&board=module_spx_gamma&now=2026-08-15T13:00:00Z${address}`);
  routes = [...more, ...ROUTES];
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET', body: init?.body });
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  return { ...render(<SpxGammaScreen />), calls };
}
const reads = (calls: Array<{ url: string }>) => calls.map((c) => c.url).filter((u) => /^\/api\/spxgamma\/v2(\?|$)/.test(u));
const part = (name: string) => document.querySelector(`[data-rc="${name}"]`) as HTMLElement;
const settled = (page: Page) => waitFor(() => expect(screen.getByRole('button', { name: `Day ${plainDays(page.day)} ▾` })).toBeTruthy());
const notices = () => [...document.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent).join(' | ');
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const tight = (text: string | null) => (text ?? '').replace(/\s/g, '');
const blocks = <K extends Block['kind']>(page: Page, kind: K): Extract<Block, { kind: K }>[] => {
  const walk = (list: Block[]): Block[] => list.flatMap((b) => [b, ...(b.kind === 'fold' ? walk(b.blocks) : b.kind === 'cards' ? b.cards.flatMap((c) => walk(c.blocks)) : [])]);
  return page.groups.flatMap((g) => walk(g.blocks)).filter((b): b is Extract<Block, { kind: K }> => b.kind === kind);
};

/** Every text of a block in its order; a chart is proved by its own case. */
const SILENT = new Set(['kind', 'tone', 'on', 'title']);
function words(x: unknown): string[] {
  if (typeof x === 'string' || typeof x === 'number') return [String(x)];
  if (Array.isArray(x)) return x.flatMap(words);
  if (x === null || typeof x !== 'object') return [];
  const b = x as Record<string, unknown> & { kind?: string };
  if (['levels', 'week', 'map', 'tornado', 'cumulative'].includes(b.kind ?? '')) return [];
  // The words every zone's line ends in stand once, in the head of the zones.
  if (b.kind === 'zones') return (b.rows as Extract<Block, { kind: 'zones' }>['rows']).flatMap((z) => [z.name, z.range, z.gamma, z.note.split(' ')[0]]);
  // A bar's value is drawn; its words are beside it.
  if (b.kind === 'expiries') return [...(b.rows as Extract<Block, { kind: 'expiries' }>['rows']).flatMap((r) => [r.name, r.mark, r.text]), String(b.total)];
  if (b.kind === 'grid') {
    const g = x as Extract<Block, { kind: 'grid' }>;
    const rows = g.rows.map((r) => [r.strike, ...r.cells.flatMap((c) => (c.lead ? ['★', c.t] : [c.t]))]);
    return [...g.columns.flatMap((c) => [c.name, c.note]), ...rows.slice(0, g.spot_at).flat(), g.spot, ...rows.slice(g.spot_at).flat(), ...g.totals];
  }
  const named = typeof b.title === 'string' && !('t' in b) ? [b.title] : [];
  // A card writes its badges beside its head.
  if ('legs' in b) return [...named, ...words([tagText(String(b.tag)), b.badges ?? [], b.legs, b.blocks])];
  return [...named, ...Object.entries(b).filter(([k]) => !SILENT.has(k)).flatMap(([, v]) => words(v))];
}

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("opens on the newest day: v1's title, chips, line and source, its help, and the last line (SP2b, SP2c, SP12, SH11)", async () => {
  const { calls } = open();
  await settled(sample.uw);
  expect(reads(calls)).toEqual(['/api/spxgamma/v2']);
  const top = part('spxgamma-top');
  for (const text of [sample.uw.title, ...sample.uw.chips.map((c) => c.t), sample.uw.line]) expect(top.textContent).toContain(text);
  const help = part('spxgamma-help') as HTMLDetailsElement;
  expect(help.open).toBe(false);
  expect([...help.querySelectorAll('p')].map((p) => p.textContent)).toEqual(sample.uw.help);
  expect(part('spxgamma-footer').textContent).toBe(sample.uw.footer);
  expect(part('panel-footer').textContent).toContain('stored snapshot');
});

it('says over the page which inputs are missing, and nothing on a whole day (SP2a, SH10)', async () => {
  open(`&day=${sample.chain.day}`);
  await settled(sample.chain);
  expect(sample.chain.banners).toHaveLength(1);
  expect(screen.getByText(sample.chain.banners[0])).toBeTruthy();
  cleanup();
  open();
  await settled(sample.uw);
  expect(sample.uw.banners).toEqual([]);
  expect(document.querySelector('.rc-banner')).toBeNull();
});

it.each(['uw', 'later', 'chain'] as const)("%s: every panel holds v1's sentences and figures in v1's order", async (name) => {
  const page = sample[name];
  open(`&day=${page.day}`);
  await settled(page);
  for (const g of page.groups) {
    const drawn = tight(part(`spxgamma-${g.id}`).textContent);
    expect(drawn.startsWith(tight(g.title))).toBe(true);
    let at = 0;
    for (const text of words(g.blocks).map(tight).filter(Boolean)) {
      const found = drawn.indexOf(text, at);
      expect(found, `${g.id}: ${text}`).toBeGreaterThanOrEqual(0);
      at = found + text.length;
    }
  }
});

it('the close check marks the step to read next and colours each state; the hero has its levels and four cells (SP3)', async () => {
  open(`&day=${sample.chain.day}`);
  await settled(sample.chain);
  const steps = blocks(sample.chain, 'steps')[0].rows;
  const drawn = [...part('spxgamma-g1').querySelectorAll('li')];
  expect(drawn.map((li) => li.hasAttribute('data-on'))).toEqual(steps.map((s) => s.on));
  expect(steps.filter((s) => s.on)).toHaveLength(1);
  expect(drawn.map((li) => li.querySelector('.rc-badge')?.getAttribute('data-tone'))).toEqual(steps.map((s) => s.tone || 'neutral'));
  expect(part('spxgamma-g2').querySelectorAll('.rc-spx-tile')).toHaveLength(4);
  for (const r of blocks(sample.chain, 'levels')[0].rows) for (const text of [r.label, r.value, r.note]) expect(part('spxgamma-line').textContent).toContain(text);
});

it('the levels stand on one line in price order with spot among them, two at one price as one (SP3, #3265)', async () => {
  const [{ rows }] = blocks(sample.uw, 'levels');
  expect(rows.map((r) => r.at)).toEqual([7820.63, 7900, 7500, 7900]);
  open();
  await settled(sample.uw);
  const line = () => part('spxgamma-line');
  const drawn = () => [...line().querySelectorAll('g[data-at]')].map((g) => [...g.querySelectorAll('text')].map((t) => t.textContent));
  expect(drawn()).toEqual([['Put wall', '7,500', '−284.0'], ['HVL (flip)', '7,821', 'UW OI · vol 7,692'], ['Call wall · Magnet', '7,900', '+116.0 · largest |GEX|']]);
  expect(line().querySelector('svg')?.getAttribute('aria-label')).toBe('From the lowest price up: Put wall 7,500, spot 7,784, HVL (flip) 7,821, Call wall · Magnet 7,900');
  // A level the day has not is said, not drawn at a made-up place.
  cleanup();
  const none = structuredClone(raw.uw);
  const sent = blocks(none, 'levels')[0];
  sent.rows[2] = { ...sent.rows[2], value: 'N/A', at: null };
  open('', [[/\/api\/spxgamma\/v2$/, none]]);
  await settled(sample.uw);
  expect(drawn().map((d) => d[0])).toEqual(['HVL (flip)', 'Call wall · Magnet']);
  expect(line().querySelector('p')?.textContent).toBe('Put wall N/A');
});

it('gamma by expiry: a bar for each on one scale with zero in it, the next one marked, and the sum (#3261)', async () => {
  const sent = structuredClone(raw.uw);
  const [bars] = blocks(sent, 'expiries');
  bars.rows = [{ name: '2026-08-14', value: -100, text: '-100', mark: 'gone tonight' }, { name: 'Later (4)', value: 300, text: '+300', mark: '' }];
  open('', [[/\/api\/spxgamma\/v2$/, sent]]);
  await settled(sample.uw);
  const box = part('spxgamma-g5b');
  expect([...box.querySelectorAll('.rc-spx-expiries li')].map((li) => li.textContent)).toEqual(['14 Aug 2026gone tonight-100', 'Later (4)+300', 'All expiries+64.5K']);
  const drawn = [...box.querySelectorAll<HTMLElement>('.rc-spx-diverge > i')];
  expect(drawn.map((i) => [i.style.left, i.style.width, i.dataset.tone, 'gone' in i.dataset])).toEqual([['0%', '25%', 'neg', true], ['25%', '75%', 'pos', false]]);
  expect(box.textContent).toContain('dealers are long the calls and short the puts');
});

it('gamma by strike and expiry: tinted figures, the largest of a column marked, spot between its strikes, the sums below (#3546)', async () => {
  open('', [[/\/api\/spxgamma\/v2$/, raw.chain]]);
  await settled(sample.chain);
  const box = part('spxgamma-g5c');
  const [grid] = blocks(sample.chain, 'grid');
  expect([...box.querySelectorAll('thead th')].map((th) => tight(th.textContent))).toEqual(['Strike', '11Dec20261d', '15Jan202736d', 'Allexpiries']);
  const rows = [...box.querySelectorAll('tbody tr')];
  const at = rows.findIndex((r) => r.className === 'rc-spx-spot');
  expect([at, rows[at].textContent]).toEqual([grid.spot_at, 'Spot 6,800']);
  const row = (strike: string) => rows.find((r) => r.querySelector('th')?.textContent === strike) as HTMLElement;
  expect([...row('6,700').querySelectorAll('td')].map((td) => [td.textContent, td.dataset.step])).toEqual([['★ -900.0K', '-4'], ['★ -900.0K', '-4'], ['★ -1.8M', undefined]]);
  expect(within(row('6,700')).getAllByLabelText('largest of its column')).toHaveLength(3);
  expect([...row('Over 7,000').querySelectorAll<HTMLElement>('td')].map((td) => td.dataset.step)).toEqual([undefined, undefined, undefined]);
  expect([...box.querySelectorAll('tfoot td')].map((td) => td.textContent)).toEqual(grid.totals);
});

it('the week map: a bar and a sentence for every strike, the spot and the flip, and its colours named (SP5)', async () => {
  open();
  await settled(sample.uw);
  const chart = blocks(sample.uw, 'week')[0];
  const svg = part('spxgamma-week').querySelector('svg') as SVGElement;
  expect([...svg.querySelectorAll('rect')].map((r) => r.textContent)).toEqual(chart.bars.map((b) => b.title));
  expect([...svg.querySelectorAll('rect')].map((r) => r.getAttribute('fill'))).toEqual(chart.bars.map((b) => `var(--${b.tone})`));
  for (const text of [chart.spot!.label, chart.flip!.label, ...chart.ticks.map((t) => t.label), ...chart.grid.map((g) => g.label)]) expect(svg.textContent).toContain(text);
  expect(part('spxgamma-g5').querySelector('.rc-legend')?.textContent).toContain('positive gamma (brakes)');
});

it("the position map: v1's closes, every level by name on a line of its own, the zones named with their ends (SP7)", async () => {
  open();
  await settled(sample.uw);
  const chart: MapChart = blocks(sample.uw, 'map')[0];
  const box = part('spxgamma-map');
  expect([...box.querySelectorAll('circle')].map((p) => p.textContent?.split(':')[0])).toEqual(chart.dates.map(plainDays));
  const names = [...box.querySelectorAll('tspan')];
  expect(names.map((t) => t.textContent)).toEqual(chart.levels.map((l) => l.label));
  const at = names.map((t) => Number(t.closest('text')?.getAttribute('y'))).sort((a, b) => a - b);
  at.slice(1).forEach((y, i) => expect(y - at[i]).toBeGreaterThanOrEqual(14.9));
  for (const z of chart.zones) expect(box.textContent).toContain(z.name);
  expect(box.textContent).toContain(chart.title);
  for (const line of chart.lines) expect(box.textContent).toContain(line);
});

it("the strike profile: v1's value of every bar in a table that sorts, a bar past the scale marked (SP7)", async () => {
  open();
  await settled(sample.uw);
  const t = blocks(sample.uw, 'tornado')[0];
  const table = screen.getByRole('table', { name: 'Net GEX by strike', hidden: true });
  const cells = () => within(table).getAllByRole('row', { hidden: true }).slice(1).map((r) => r.textContent);
  expect(cells()).toEqual(t.strikes.map((s, i) => `${s.toLocaleString('en-US')}${t.texts[i]}`));
  expect(t.texts.filter((x) => /[▸◂]/.test(x)).length).toBeGreaterThan(0);
  fireEvent.click(within(table).getByRole('button', { name: /Net GEX/, hidden: true }));
  const order = t.values.map((v, i) => [v, t.texts[i]] as const).sort((a, b) => a[0] - b[0]).map(([, x]) => x);
  const first = cells()[0] ?? '';
  expect(first.endsWith(order[0]) || first.endsWith(order[order.length - 1])).toBe(true);
});

it('the calendar: coloured by the sign of the net gamma, a day that is not stored is marked, and a picked day is read and stands in the address (SP1a)', async () => {
  const { calls } = open();
  await settled(sample.uw);
  await waitFor(() => expect((screen.getByRole('button', { name: `Day ${plainDays(sample.uw.day)} ▾` }) as HTMLButtonElement).disabled).toBe(false));
  expect(window.location.search).not.toContain('day=');
  press(`Day ${plainDays(sample.uw.day)} ▾`);
  const days = part('spxgamma-days');
  const buttons = [...days.querySelectorAll('button')];
  expect(buttons.map((b) => [b.title, b.dataset.stored, b.dataset.tone ?? ''])).toEqual(sample.days.days.map((d) => [plainDays(d.title || d.day), String(d.stored), d.tone]));
  expect(days.querySelector('[aria-current="date"]')?.textContent).toBe('14');
  fireEvent.click(within(days).getByRole('button', { name: plainDays(sample.days.days.find((d) => d.day === sample.later.day)!.title) }));
  await settled(sample.later);
  expect(part('spxgamma-days')).toBeNull();
  await waitFor(() => expect(window.location.search).toContain(`day=${sample.later.day}`));
  expect(reads(calls)).toEqual(['/api/spxgamma/v2', `/api/spxgamma/v2?day=${sample.later.day}`]);
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

const missing = sample.days.days.find((d) => !d.stored)!.day;
const fetched = (day: string): Route[] => [
  [/\/run\/spxgamma$/, { ok: true, job_id: 'j1' }, 202],
  [/\/api\/job\/j1$/, { ok: true, job: { status: 'done' } }],
  [new RegExp(`/api/spxgamma/v2\\?day=${day}$`), { ...sample.later, day }],
];
const presses = (calls: Array<{ url: string; method: string; body: unknown }>) => calls.filter((c) => c.method === 'POST' && c.url.includes('/run/')).map((c) => [c.url, c.body]);

it('Fetch for a day that is not stored: asked first, started once, then the day is open (SP1b, SH6c)', async () => {
  const { calls } = open('', fetched(missing));
  await settled(sample.uw);
  await waitFor(() => expect((screen.getByRole('button', { name: `Day ${plainDays(sample.uw.day)} ▾` }) as HTMLButtonElement).disabled).toBe(false));
  press(`Day ${plainDays(sample.uw.day)} ▾`);
  expect(part('spxgamma-fetch')).toBeNull();
  fireEvent.click(within(part('spxgamma-days')).getByRole('button', { name: plainDays(sample.days.days.find((d) => d.day === missing)!.title || missing) }));
  expect(part('spxgamma-fetch').textContent).toContain(`${plainDays(missing)} is not stored; a Fetch builds and stores it`);
  expect(presses(calls)).toEqual([]);
  routes = [[/\/v2\/days$/, { ok: true, days: sample.days.days.map((d) => (d.day === missing ? { ...d, stored: true } : d)) }], ...routes];
  press(`Fetch ${plainDays(missing)}`);
  expect((screen.getByRole('button', { name: 'Fetching…' }) as HTMLButtonElement).disabled).toBe(true);
  expect(part('status-bar').textContent).toContain(`Fetch of ${plainDays(missing)}: queued…`);
  await waitFor(() => expect(screen.getByRole('button', { name: `Day ${plainDays(missing)} ▾` })).toBeTruthy(), { timeout: 6000 });
  expect(presses(calls)).toEqual([['/run/spxgamma', `date=${missing}`]]);
  expect(screen.getByRole('button', { name: 'Fetch…' })).toBeTruthy();
  expect(notices()).toBe('');
}, 15_000);

it('Fetch… starts on the newest day; a day the chain does not hold is said, a refusal too (SP1b, SH6c)', async () => {
  const newest = sample.days.days.at(-1)!.day;
  const { calls } = open('', fetched(missing));
  await settled(sample.uw);
  await waitFor(() => expect((screen.getByRole('button', { name: 'Fetch…' }) as HTMLButtonElement).disabled).toBe(false));
  press('Fetch…');
  expect(screen.getByRole('button', { name: `Fetch ${plainDays(newest)}` })).toBeTruthy();
  fireEvent.click(within(part('spxgamma-days')).getByRole('button', { name: plainDays(sample.days.days.find((d) => d.day === missing)!.title || missing) }));
  press(`Fetch ${plainDays(missing)}`);
  await waitFor(() => expect(notices()).toContain(`The stored option chain has no session of ${plainDays(missing)}, so the Fetch built the last one before it.`), { timeout: 6000 });
  await settled(sample.uw);
  routes = [[/\/run\/spxgamma$/, { ok: false, error: 'The prices build starts at 12:25. Press Fetch again when it has ended.' }, 409], ...routes];
  press('Fetch…');
  press(`Fetch ${plainDays(newest)}`);
  await waitFor(() => expect(notices()).toContain('Fetch refused: The prices build starts at 12:25. Press Fetch again when it has ended.'));
  expect(presses(calls)).toHaveLength(2);
}, 15_000);

it('the newest day leaves the address, and a day of no shape is not asked for', async () => {
  const { calls } = open(`&day=${sample.uw.day}`);
  await settled(sample.uw);
  await waitFor(() => expect(window.location.search).not.toContain('day='));
  cleanup();
  expect(reads(calls)).toEqual([`/api/spxgamma/v2?day=${sample.uw.day}`]);
  const second = open('&day=../x');
  await settled(sample.uw);
  expect(reads(second.calls)).toEqual(['/api/spxgamma/v2']);
});

it('REFRESH builds the open day again and starts no job; a failed one says why and keeps the page (SH9a)', async () => {
  const { calls } = open(`&day=${sample.later.day}`);
  await settled(sample.later);
  await waitFor(() => expect((screen.getByRole('button', { name: 'REFRESH' }) as HTMLButtonElement).disabled).toBe(false));
  routes = [[/rebuild=1$/, LOCKED, 503], ...routes];
  press('REFRESH');
  await waitFor(() => expect(notices()).toContain(`${plainDays(sample.later.day)} could not be read (The store is locked by the builder. Try again in a minute). ${plainDays(sample.later.day)} stays open.`));
  expect(part('spxgamma-g1')).toBeTruthy();
  expect(reads(calls)).toEqual([`/api/spxgamma/v2?day=${sample.later.day}`, `/api/spxgamma/v2?day=${sample.later.day}&rebuild=1`]);
  expect(calls.filter((c) => c.url.endsWith('/days'))).toHaveLength(2);
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

it('nothing stored yet is not a failure: it says how the first day comes; a door that is down says so (SH9b)', async () => {
  open('', [[/\/api\/spxgamma\/v2$/, { ok: true, day: null, message: 'No SPX Gamma day is stored yet. The nightly run stores the first one.' }]]);
  await waitFor(() => expect(part('next-step-card')?.textContent).toContain('The nightly run stores the first one.'));
  cleanup();
  open('', [[/\/api\/spxgamma\/v2$/, LOCKED, 503]]);
  await waitFor(() => expect(notices()).toContain('The board did not load (The store is locked by the builder. Try again in a minute). Press Refresh to try again.'));
});

it('the panels v1 closes start closed, a print opens them all and closes them again (SP12)', async () => {
  open();
  await settled(sample.uw);
  const folds = () => sample.uw.groups.filter((g) => g.fold).map((g) => (part(`spxgamma-${g.id}`) as HTMLDetailsElement).open);
  expect(folds()).toEqual([false, false, false, false, false, false]);
  await act(async () => void window.dispatchEvent(new Event('beforeprint')));
  await waitFor(() => expect(document.querySelectorAll('.rc-spx details:not([open])')).toHaveLength(0));
  await act(async () => void window.dispatchEvent(new Event('afterprint')));
  await waitFor(() => expect(folds()).toEqual([false, false, false, false, false, false]));
});

it('a saved view keeps the open panels and not the day', async () => {
  const { calls } = open(`&day=${sample.later.day}`);
  await settled(sample.later);
  const flow = part('spxgamma-g9') as HTMLDetailsElement;
  flow.open = true;
  fireEvent(flow, new Event('toggle'));
  press('SAVE');
  fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'flow' } });
  fireEvent.click(screen.getAllByRole('button', { name: /^save$/i }).at(-1) as HTMLElement);
  await waitFor(() => expect(calls.some((c) => c.url.endsWith('/save'))).toBe(true));
  const { view } = JSON.parse(String(calls.find((c) => c.url.endsWith('/save'))?.body)) as { view: { screen: unknown } };
  expect(view.screen).toEqual({ folds: ['g9'] });
});

const NAMES = [{ t: 'AAPL', day: '2026-08-14' }, { t: 'MRK', day: null }, { t: 'TSLA', day: '2026-08-14' }];
const tsla = {
  ok: true, names: NAMES, day: '2026-08-14', newest: '2026-08-14', built_from: 'live read', banners: ['Untested. Not a forecast.'], builder: '', title: 'TSLA',
  chips: [{ t: 'Untested', tone: 'amber' }], line: 'TSLA · Close of 2026-08-14', help: ['Call wall: a rule.'], footer: 'Stored levels.', source: 'ThetaData chain',
  groups: [{ id: 'levels', title: 'Levels, $', label: '', fold: false, blocks: [{ kind: 'tiles', tiles: [{ label: 'Call wall', value: '400.00', note: '+1.6% from the close', tone: '' }] }] }],
};
const STOCKS: Route[] = [
  [/\/v2\/stock$/, { ok: true, names: NAMES, day: null, message: 'Type a ticker.' }],
  [/\/v2\/stock\?ticker=TSLA$/, tsla],
  [/\/v2\/stock\?ticker=MRK$/, { ok: true, names: NAMES, day: null, message: 'No option chain is stored for MRK yet.' }],
];
const stockReads = (calls: Array<{ url: string }>) => calls.map((c) => c.url).filter((u) => u.includes('/v2/stock'));

it('?stock= opens the single-stock view: the untested line, the levels, no Day and no Fetch, no SPX read (#62)', async () => {
  const { calls } = open('&stock=TSLA', STOCKS);
  await waitFor(() => expect(part('spxgamma-levels').textContent).toContain('400.00'));
  expect(document.querySelector('.rc-spx')!.textContent).toContain('Untested. Not a forecast.');
  expect(screen.queryByRole('button', { name: /^(Day|Fetch)/ })).toBeNull();
  expect(reads(calls)).toEqual([]);
  press('REFRESH');
  await waitFor(() => expect(stockReads(calls)).toHaveLength(2));
  expect(window.location.search).toContain('stock=TSLA');
});

it('the switch turns to the stocks and back; a name without a chain can be picked and says so (#62)', async () => {
  open('', STOCKS);
  await settled(sample.uw);
  press('Single stock');
  await waitFor(() => expect(screen.getByText('Type a ticker.')).toBeTruthy());
  expect(screen.queryByText(sample.uw.line)).toBeNull();
  const box = screen.getByRole('combobox', { name: 'Stock' });
  fireEvent.change(box, { target: { value: 'mr' } });
  expect(screen.getByRole('option').textContent).toContain('no recent chain');
  fireEvent.keyDown(box, { key: 'Enter' });
  await waitFor(() => expect(screen.getByText('No option chain is stored for MRK yet.')).toBeTruthy());
  press('SPX');
  await settled(sample.uw);
  expect(window.location.search).not.toContain('stock');
});

it('back on SPX without a page to draw, the address no longer names the stock (#62)', async () => {
  open('&stock=TSLA', [...STOCKS, [/\/api\/spxgamma\/v2$/, { ok: true, day: null, message: 'No SPX day.' }]]);
  await waitFor(() => expect(part('spxgamma-levels').textContent).toContain('400.00'));
  press('SPX');
  await waitFor(() => expect(screen.getByText('No SPX day.')).toBeTruthy());
  expect(window.location.search).not.toContain('stock');
});

it("a stock's sentence is not shown under another name that could not be read (#62)", async () => {
  open('&stock=MRK', [[/\/v2\/stock\?ticker=AAPL$/, LOCKED, 503], ...STOCKS]);
  await waitFor(() => expect(screen.getByText('No option chain is stored for MRK yet.')).toBeTruthy());
  const box = screen.getByRole('combobox', { name: 'Stock' });
  fireEvent.change(box, { target: { value: 'aapl' } });
  fireEvent.keyDown(box, { key: 'Enter' });
  await waitFor(() => expect(notices()).toContain('The board did not load'));
  expect(window.location.search).toContain('stock=AAPL');
  expect(screen.queryByText('No option chain is stored for MRK yet.')).toBeNull();
});
