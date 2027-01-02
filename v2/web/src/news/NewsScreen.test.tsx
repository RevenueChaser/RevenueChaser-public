/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { forgetTickerNames } from '../components/tickers';
import NewsScreen from './NewsScreen';
import type { Answer, Headline } from './data';
import sample from './news.sample.json';

/** The News screen against a door that answers from here, with the invented week of `news.sample.json` (written by
 * `module_news/tests/news_rows.py`): Wednesday 10 March 2027, 13:00 in Amsterdam. */
const board = sample.board as unknown as Answer;
const json = (body: unknown, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
type Route = [when: RegExp, body: unknown, status?: number];
const stock = Object.entries(sample.stock).flatMap(([t, d]): Route[] => [
  [new RegExp(`/api/news/ticker/${t}$`), { ok: true, ...d }],
  [new RegExp(`/api/news/call/${t}$`), { ok: true, ticker: t, card: sample.call[t as keyof typeof sample.call] }],
]);
const ROUTES: Route[] = [
  [/\/api\/news\/v2$/, board],
  [/\/api\/news\/v2\/picker$/, { ok: true, names: [{ ticker: 'AAAA', name: 'Example Corp' }, { ticker: 'BBBB', name: 'Sample Industries' }, { ticker: 'CCCC', name: '' }, { ticker: 'DDDD', name: '' }] }],
  [/\/api\/news\/headlines\?since=/, { ok: true, rows: [] }],
  ...stock,
  [/\/api\/watchlists$/, { ok: true, lists: [{ id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['AAAA'] }] }],
  [/\/api\/settings\/tickers$/, { tickers: [] }],
];

let routes: Route[];
function open(address = '', more: Route[] = [], pinned = true) {
  window.history.replaceState(null, '', `/?view=board&board=module_news${pinned ? '&now=2027-03-10T12:00:00Z' : ''}${address}`);
  routes = [...more, ...ROUTES];
  const calls: Array<{ url: string; method: string; headers: unknown; body: unknown }> = [];
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url: url.replace(/^.*\/api\/v1\/(proxy)?/, ''), method: init?.method ?? 'GET', headers: init?.headers, body: init?.body });
    const hit = routes.find(([when]) => when.test(url));
    return hit === undefined ? json({ ok: true, views: {} }) : json(hit[1], hit[2]);
  }));
  return { ...render(<NewsScreen />), calls };
}
const part = (name: string) => document.querySelector(`[data-rc="${name}"]`) as HTMLElement;
const settled = () => waitFor(() => expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('10 March 2027'));
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const notices = () => [...document.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent).join(' | ');
const lines = (within_: Element) => [...within_.querySelectorAll('li:not(.rc-legend-row)')].map((li) => li.textContent);
const posts = (calls: Array<{ url: string; method: string }>) => calls.filter((c) => c.method !== 'GET').map((c) => c.url);
const headline = (id: string, lane: Headline['lane'], minutes: number, more: Partial<Headline> = {}): Headline => ({
  ...board.lanes[lane].rows[0], headline_id: id, headline: `New ${id}`, published_at: board.now + minutes * 60, run_at: board.now + 500 + minutes, ...more,
});
function choose(text: string) {
  const box = screen.getByRole('combobox', { name: 'Ticker or company name' });
  fireEvent.focus(box);
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: 'Enter' });
}

beforeEach(() => {
  window.localStorage.clear();
  forgetTickerNames();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('opens on today: the counts, the week, the clock and the highlight, and starts nothing (NE1, NE2, NE3)', async () => {
  const { calls } = open();
  await settled();
  expect(part('news').textContent).toContain('US · Calendar10 March 2027');
  expect(part('news').textContent).toContain('Wednesday · 2 releases and 0 FDA catalysts today');
  expect(part('news').textContent).toContain('Data updated at 12:57');
  const week = within(screen.getByRole('group', { name: 'This week' })).getAllByRole('button');
  expect(week.map((b) => b.textContent)).toEqual(['Mon81', 'Tue91', 'Wed102', 'Thu111', 'Fri121', 'Sat13·', 'Sun14·']);
  expect(week.map((b) => b.getAttribute('aria-pressed'))).toEqual(['false', 'false', 'true', 'false', 'false', 'false', 'false']);
  expect(part('news-countdown').textContent).toBe('1:30:00');
  expect(part('news-calendar').textContent).toContain('Coming in 1:30:00 · Made-up price index, Y/Y% 14:30');
  expect(lines(part('news-calendar'))).toEqual(['09:00Fed ●○○Sample governor speaksForecast –Previous –', '14:30Data ●●●Made-up price index, Y/Y%Forecast 3.6%Previous 3.7%']);
  expect(part('news-calendar').querySelectorAll('li[data-past]')).toHaveLength(1);
  expect(part('news-calendar').querySelectorAll('li[data-highlight]')).toHaveLength(1);
  expect(part('news-highlight').textContent).toContain('Made-up price index, Y/Y%14:30 Amsterdam · ●●●Forecast 3.6%Previous 3.7%Prices of invented goods.');
  expect(posts(calls)).toEqual([]);
});

it('a day of the strip filters Economic and FDA and their counts, not Earnings and IPO (NE1, NE2)', async () => {
  open();
  await settled();
  press(/^Tuesday 9 March/);
  expect(part('news-calendar').textContent).toContain('Nothing on this day’s economic calendar.');
  press('FDA 1');
  expect(lines(part('news-calendar'))[0]).toBe('9 MarFDA ●●○ AAAA Samplimab: PDUFA dateOutcome: ApprovedIndication Invented rashStatus BLA');
  expect(part('news-calendar').textContent).toContain('Coming in 1 day · BBBB Examplinib: PDUFA date Thursday 11 March');
  press(/^Monday 8 March/);
  expect(part('news-calendar').textContent).toContain('No FDA catalyst on this day.');
  expect(part('news-calendar').textContent).toContain('Later, no day yet');
  expect(lines(part('news-calendar'))).toEqual(['Q2 2027FDA ●●○ no day yetCCCC Placebix: PDUFA dateThe source gives this one as 2027-Q2, not a dayIndication Sample feverStatus NDA']);
  for (const name of ['Economic 1', 'FDA 0', 'Earnings 3', 'IPO 11']) expect(screen.getByRole('button', { name })).toBeTruthy();
});

it('the earnings of the week by day with their note, and the IPOs by group with a fold (NE2, NE10)', async () => {
  open('&tab=earn');
  await settled();
  const text = () => part('news-calendar').textContent;
  expect(text()).toContain('This week · 8–12 March3 names from your watch lists');
  expect(text()).toContain('last refresh Wednesday 10 March 12:30');
  expect(text()).toContain('Monday 8 March—No watch-list name reports on this day.');
  expect(lines(part('news-calendar'))).toEqual(['AAAAExample CorpBefore open', 'BBBBSample IndustriesAfter close', 'CCCCCCCCTime not published']);
  press('IPO 11');
  expect(text()).toContain('Expected · 10');
  const more = part('news-calendar').querySelector('details') as HTMLDetailsElement;
  expect([more.open, more.querySelector('summary')?.textContent, lines(more).length]).toEqual([false, '+ 2 more', 2]);
  expect(lines(part('news-calendar'))[0]).toBe('2 MarIPOLate Listing LtdLATE · NYSE · date passed, not priced yetPrice 9.00Deal $45M');
  fireEvent.click(within(more).getByText('+ 2 more'));
  expect(more.open).toBe(true);
  expect(lines(part('news-calendar'))).toHaveLength(12);
  expect(text()).toContain('Priced, last 30 days · 1');
  expect(text()).toContain('Deal $81.3B');
  expect(text()).toContain('1 withdrawn not shown · as of 10 Mar');
  await waitFor(() => expect(window.location.search).toContain('tab=ipo'));
});

it('says each empty part in v1 words (NE2, NE3, NE11, SH9b)', async () => {
  const lane = (key: 'market' | 'stocks' | 'x') => ({ ...board.lanes[key], rows: [], fresh_at: null });
  const c = board.calendar;
  const empty = {
    ...board, health: [], highlight: null, updated: 'No data built yet', stamp: null, lanes: { market: lane('market'), stocks: lane('stocks'), x: lane('x') },
    calendar: {
      ...c, econ: { ...c.econ, rows: [], next: null }, fda: { ...c.fda, rows: [], undated: [], next: null },
      earnings: { ...c.earnings, days: [], names: 0, empty: 'No watch-list name reports this week.' }, ipo: { ...c.ipo, count: 0, groups: [], note: '', empty: 'No IPO calendar yet.' },
    },
  };
  open('', [[/\/api\/news\/v2$/, empty]]);
  await settled();
  const text = () => part('news').textContent;
  for (const line of ['No data built yet', 'No highlight today.', 'No release left this week.', 'Nothing on this day’s economic calendar.']) expect(text()).toContain(line);
  press('FDA 0');
  expect(text()).toContain('No FDA catalyst with a day of its own left this week.');
  // The help text explains the group by its name, so only the tab itself is read.
  expect(part('news-calendar').textContent).not.toContain('Later, no day yet');
  press('Earnings 0');
  expect(text()).toContain('No watch-list name reports this week.');
  press('IPO 0');
  expect(text()).toContain('No IPO calendar yet.');
  press('Headlines 0');
  expect(part('news-market').textContent).toBe('Market · last 24 hno data in this lane yetNo headline from the market tape yet.');
  expect(part('news-stocks').textContent).toContain('No headline yet.');
  press('X 0');
  expect(part('news-x').textContent).toContain('No post from the X summaries yet.');
});

it('Market and Stocks: the dot, time and source, the names, a link only to a web address, and how old each is (NE4, NE9)', async () => {
  open('&page=heads');
  await settled();
  expect(lines(part('news-market'))).toEqual(['12:57 · Dow JonesInvented index rises', '11:30 · BriefingSample bank keeps its rate']);
  expect(lines(part('news-stocks'))).toEqual(['12:52 · Dow JonesAAAABBBBExample Corp opens a second plant', '09:40 · Dow JonesCCCCPlaceholder Mining cuts its forecast']);
  expect(within(part('news-market')).getByRole('img').getAttribute('aria-label')).toBe('Sentiment: positive');
  expect(within(part('news-stocks')).getAllByRole('img').map((e) => e.getAttribute('data-word'))).toEqual(['neutral', 'negative']);
  expect([...part('news-stocks').querySelectorAll('a')].map((a) => [a.href, a.rel])).toEqual([['https://example.com/s1', 'noopener noreferrer']]);
  expect(part('news-market').textContent).toContain('last data 12:57 · 2m ago');
  expect(part('news-stocks').textContent).toContain('last data 12:52 · 7m ago');
});

it('the X posts stand by stock, General last, with their kind, check and contract (NE5)', async () => {
  open('&page=x');
  await settled();
  const all = [...part('news-x').querySelectorAll('section')];
  expect(all.map((g) => g.querySelector('header')?.textContent)).toEqual(['AAAA2 posts · news, option', 'BBBB1 post · level', 'General1 post · macro']);
  expect(lines(all[0])[0]).toBe('12:30 · @sample_onenews✓ X id$AAAA first sample post');
  expect(lines(all[0])[1]).toContain('11:40 · @sample_two, @sample_oneoptionAAAA 100C 19.03✓ UW confirmed');
  expect(part('news-x').querySelector('[data-word]')).toBeNull();
  const badge = all[0].querySelectorAll('.rc-nw-badge')[1];
  expect([badge.getAttribute('data-of'), badge.getAttribute('title')]).toEqual(['ok', 'Unusual Whales has a trade on this contract at the time of the tweet']);
});

it('asks every two seconds for what is newer, puts it in place once, and says when the door stops (NE4)', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
  const every = vi.spyOn(globalThis, 'setInterval');
  const { calls } = open('&page=heads');
  await settled();
  // React starts the asking after the paint, so the heading can stand before it: a clock moved now would miss the first ask.
  while (!every.mock.calls.some(([, ms]) => ms === 2000)) await new Promise((done) => setTimeout(done, 0));
  const polls = () => calls.filter((c) => c.url.startsWith('/api/news/headlines')).map((c) => c.url);
  const tick = () => act(async () => {
    vi.advanceTimersByTime(2000);
    await new Promise((done) => setTimeout(done, 0));
  });
  expect(polls()).toEqual([]);
  routes = [[/\/headlines\?since=/, { ok: true, rows: [headline('n1', 'market', -10), headline('n2', 'x', -1, { group: 'ZZZZ' })] }], ...routes];
  await tick();
  expect(polls()).toEqual([`/api/news/headlines?since=${board.since}`]);
  await waitFor(() => expect([...part('news-market').querySelectorAll('li')].map((li) => li.dataset.id)).toEqual(['m1', 'n1', 'm2']));
  expect(screen.getByRole('button', { name: 'Headlines 5' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'X 5' })).toBeTruthy();
  await tick();
  expect(polls()[1]).toBe(`/api/news/headlines?since=${board.now + 499}`);
  expect(part('news-market').querySelectorAll('li')).toHaveLength(3);
  routes = [[/\/headlines\?since=/, { detail: 'the dashboard did not answer' }, 504], ...routes];
  await tick();
  await waitFor(() => expect(notices()).toContain('New headlines do not come in now (the dashboard did not answer). The page keeps asking.'));
  routes = routes.slice(1);
  await tick();
  await waitFor(() => expect(notices()).not.toContain('New headlines do not come in now'));
  Object.defineProperty(document, 'hidden', { configurable: true, value: true });
  const before = polls().length;
  await tick();
  Reflect.deleteProperty(document, 'hidden');
  expect(polls()).toHaveLength(before);
  every.mockRestore();
});

it('the clock runs by the second, and past the release the board is read again by itself (NE1, NE2)', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'setTimeout', 'clearTimeout', 'Date'], now: board.now * 1000 });
  const soon = { ...board, turns_at: board.now + 30 };
  const { calls } = open('', [[/\/api\/news\/v2$/, soon]], false);
  const on = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  await on(0);
  expect(part('news-countdown').textContent).toBe('1:30:00');
  await on(1000);
  expect(part('news-countdown').textContent).toBe('1:29:59');
  const reads = () => calls.filter((c) => c.url === '/api/news/v2').length;
  expect(reads()).toBe(1);
  press(/^Tuesday 9 March/);
  const after = { ...board, now: board.now + 31, turns_at: board.now + 9000, calendar: { ...board.calendar, week: board.calendar.week.slice(2), econ: { ...board.calendar.econ, next: null } } };
  routes = [[/\/api\/news\/v2$/, after], ...routes];
  await on(30_000);
  expect(reads()).toBe(2);
  expect(part('news-calendar').textContent).toContain('No release left this week.');
  expect(screen.getByRole('button', { name: /^Wednesday 10 March/ }).getAttribute('aria-pressed')).toBe('true');
});

it('the names come best match first, a hundred at a time, and the rest is counted (NE6, SH16)', async () => {
  const names = [{ ticker: 'ZZ', name: 'Aa in the name' }, ...Array.from({ length: 120 }, (_, i) => ({ ticker: `AA${i}`, name: '' })), { ticker: 'AA', name: '' }];
  const { calls } = open('&page=heads', [[/\/v2\/picker$/, { ok: true, names }]]);
  await settled();
  await waitFor(() => expect(calls.some((c) => c.url === '/api/news/v2/picker')).toBe(true));
  const box = screen.getByRole('combobox', { name: 'Ticker or company name' });
  fireEvent.focus(box);
  fireEvent.change(box, { target: { value: 'aa' } });
  await waitFor(() => expect(screen.getAllByRole('option')).toHaveLength(100));
  expect(screen.getAllByRole('option')[0].textContent).toBe('AA');
  expect(part('news-stock').textContent).toContain('Showing 100 of 122 — keep typing to narrow');
});

it('a pick reads the stored headlines of one stock and asks IBKR for nothing (NE6, SH16)', async () => {
  const { calls } = open('&page=heads');
  await settled();
  expect((screen.getByRole('button', { name: 'Get headlines' }) as HTMLButtonElement).disabled).toBe(true);
  await waitFor(() => expect(calls.some((c) => c.url === '/api/news/v2/picker')).toBe(true));
  choose('example');
  await waitFor(() => expect(part('news-stock').textContent).toContain('last 7 days · 3 headlines · asked at 11:00'));
  expect((screen.getByRole('combobox', { name: 'Ticker or company name' }) as HTMLInputElement).value).toBe('AAAA — Example Corp');
  const stored = part('news-stock').querySelector('.rc-nw-stored') as Element;
  expect(stored.textContent).toBe('Today12:52 · Dow JonesBBBBExample Corp opens a second plantYesterday12:00 · BriefingExample Corp names a sample chief6 March13:00 · Dow JonesExample Corp sets its report day');
  press('Briefing 1');
  expect(lines(stored)).toEqual(['12:00 · BriefingExample Corp names a sample chief']);
  await waitFor(() => expect(window.location.search).toContain('ticker=AAAA'));
  expect(posts(calls)).toEqual([]);
  choose('cccc');
  await waitFor(() => expect(notices()).toContain("IBKR's historical news server is down, so no headline came back. The last stored headlines are below."));
  expect(part('news-stock').querySelector('a')).toBeNull();
  choose('dddd');
  await waitFor(() => expect(notices()).toContain('IBKR does not know this symbol.'));
});

it('"Get headlines" asks once, follows the job and reads again; a busy one is followed first, then asked once more (NE6)', async () => {
  const { calls } = open('&page=heads&ticker=BBBB', [
    [/\/run\/news_ticker$/, { ok: true, job_id: 'j1' }],
    [/\/api\/job\/j1$/, { ok: true, job: { status: 'done' } }],
  ]);
  await settled();
  await waitFor(() => expect(part('news-stock').textContent).toContain('not asked yet'));
  routes = [[/\/api\/news\/ticker\/BBBB$/, { ok: true, ...sample.stock.BBBB, ask: { at: board.now, error: null } }], ...routes];
  press('Get headlines');
  expect(notices()).toContain('Asking IBKR for BBBB, this takes a few seconds.');
  await waitFor(() => expect(part('news-stock').textContent).toContain('asked at 13:00'));
  expect(posts(calls)).toEqual(['/run/news_ticker']);
  expect(calls.find((c) => c.method === 'POST')).toMatchObject({ headers: { 'X-RC-Panel': 'news' }, body: '{"ticker":"BBBB"}' });
  expect(notices()).not.toContain('Asking IBKR');
  routes = [[/\/run\/news_ticker$/, { ok: false, error: 'A News ticker ask is already running.', job_id: 'j1' }, 409], ...routes];
  press('Get headlines');
  await waitFor(() => expect(notices()).toContain("IBKR was busy with another stock: press 'Get headlines' again."));
  expect(posts(calls)).toHaveLength(3);
});

it('says why an ask did not start or failed (NE6)', async () => {
  open('&page=heads&ticker=BBBB', [[/\/run\/news_ticker$/, { detail: 'a press needs a login', klass: 'write' }, 403]]);
  await settled();
  press('Get headlines');
  await waitFor(() => expect(notices()).toContain('a press needs a login'));
  routes = [[/\/run\/news_ticker$/, { ok: true, job_id: 'j2' }], [/\/api\/job\/j2$/, { ok: true, job: { status: 'error', error: 'store is locked' } }], ...routes];
  press('Get headlines');
  await waitFor(() => expect(notices()).toContain('The request failed: store is locked'));
});

it('an ask stops when the board is left: no second one goes to IBKR (NE6)', async () => {
  const { calls, unmount } = open('&page=heads&ticker=BBBB', [
    [/\/run\/news_ticker$/, { ok: false, error: 'A News ticker ask is already running.', job_id: 'j1' }, 409],
    [/\/api\/job\/j1$/, { ok: true, job: { status: 'done' } }],
  ]);
  await settled();
  press('Get headlines');
  unmount();
  await new Promise((done) => setTimeout(done, 50));
  expect(posts(calls)).toEqual(['/run/news_ticker']);
});

it('the earnings call: each line with its tags and the quote behind its source; one that waits for its audit says so (NE7, NE12)', async () => {
  open('&page=heads&ticker=AAAA');
  await settled();
  await waitFor(() => expect(part('news-call')).not.toBeNull());
  const card = sample.call.AAAA;
  expect([...part('news-call').querySelectorAll('h3')].map((h) => h.textContent)).toEqual(card.sections.map((s) => s.title));
  expect(part('news-call').querySelector('header')?.textContent).toBe('Earnings call Q4 2026RaisedR1we now expect more');
  expect(lines(part('news-call'))[0]).toBe('Revenue FY2027 4.1–4.3 USD billion GAAPR2revenue of $4.1 billion to $4.3 billion');
  expect(lines(part('news-call'))[1]).toBe('Margin Q1 “mid twenties” call onlyrelease says otherwiseT3margin in the mid twenties');
  const quote = within(part('news-call')).getByText('R2').closest('details') as HTMLDetailsElement;
  expect(quote.open).toBe(false);
  fireEvent.click(within(part('news-call')).getByText('R2'));
  expect(quote.open).toBe(true);
  expect(part('news-call').textContent).toContain(card.peer.replace('2026Q4', 'Q4 2026'));
  expect(part('news-call').textContent).toContain(card.foot);
  await waitFor(() => expect((screen.getByRole('combobox', { name: 'Ticker or company name' }) as HTMLInputElement).value).toBe('AAAA — Example Corp'));
  choose('cccc');
  await waitFor(() => expect(part('news-call')?.textContent).toContain('which is waiting for its audit, so nothing is shown yet.'));
  choose('bbbb');
  await waitFor(() => expect(part('news-stock').textContent).toContain('last 7 days · 1 headlines'));
  expect(part('news-call')).toBeNull();
});

it('any symbol can be typed when the names could not be read (NE6)', async () => {
  const { calls } = open('&page=heads', [[/\/v2\/picker$/, { ok: true, names: [] }]]);
  await settled();
  await waitFor(() => expect(calls.some((c) => c.url === '/api/news/v2/picker')).toBe(true));
  await waitFor(() => {
    choose('dddd');
    expect(calls.some((c) => c.url === '/api/news/ticker/DDDD')).toBe(true);
  });
});

it('the watch lists open from the tile of the stock: its count, the groups, a refusal in words, Escape closes (SH12)', async () => {
  open('&page=heads&ticker=AAAA', [[/\/tick\/AAAA$/, { ok: false, error: 'the job owns this list' }, 409], [/\/api\/watchlists$/, { ok: true, lists: [
    { id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['AAAA'] }, { id: 'jobs.news', name: 'News', group: 'Job lists', count: 212, tickers: [] },
  ] }]]);
  await settled();
  await waitFor(() => expect(part('news-stock').querySelector('.rc-symbol-count')?.textContent).toBe('1'));
  press('AAAA — watch lists');
  expect([...document.querySelectorAll('.rc-sheet-group')].map((g) => g.textContent)).toEqual(['Your lists', 'Job lists']);
  expect(part('watchlist-sheet').textContent).toMatch(/Core\s*1.*News\s*212/);
  const core = screen.getByRole('menuitemcheckbox', { name: /Core/ });
  expect(core.getAttribute('aria-checked')).toBe('true');
  expect(screen.getByRole('menuitem', { name: 'Open Watch lists' })).toBeTruthy();
  await act(async () => fireEvent.click(core));
  await waitFor(() => expect(part('watch-refused')?.textContent).toBe('Not changed: the job owns this list'));
  fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
  await waitFor(() => expect(part('watchlist-sheet')).toBeNull());
});

it('says what the last passes missed; the help and the sources stand below; there is no Fetch (SH6k, SH10, SH11, NE8)', async () => {
  open();
  await settled();
  expect(document.querySelector('[data-rc="banner"]')?.textContent).toBe('Data incomplete. 2 of 10 Interactive Brokers calls failed. This board may be missing rows — the timer asks again within the hour.Error texthistoricalNews: timeout');
  expect((document.querySelector('[data-rc="banner"] [data-rc="raw-error"]') as HTMLDetailsElement).open).toBe(false);
  expect((part('news-help') as HTMLDetailsElement).open).toBe(false);
  for (const p of board.help) expect(part('news-help').textContent).toContain(p);
  expect(part('panel-footer').textContent).toBe(board.foot);
  expect(screen.queryByRole('button', { name: /fetch/i })).toBeNull();
});

it('a locked store: says why and what to do, and REFRESH reads again while the board stays (SH9a)', async () => {
  const LOCKED = { ok: false, error: 'store_locked', message: 'The store is locked by the builder.', remedy: 'Try again in a minute.' };
  open('', [[/\/api\/news\/v2$/, LOCKED, 503]]);
  await waitFor(() => expect(notices()).toContain('The board did not load (The store is locked by the builder. Try again in a minute). Press Refresh to try again.'));
  routes = routes.slice(1);
  press('REFRESH');
  await settled();
  expect(notices()).toBe('');
  routes = [[/\/api\/news\/v2$/, LOCKED, 503], ...routes];
  press('REFRESH');
  await waitFor(() => expect(notices()).toContain('The board below was read before; it could not be read now'));
  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('10 March 2027');
});

it('the page and the tab stand in the address and in a saved view, never the day or the stock (NE9)', async () => {
  const { calls } = open('&page=heads&tab=fda', [
    [/\/api\/settings\/views\/module_news$/, { ok: true, views: { Posts: { v: 1, screen: { page: 'x', tab: 'ipo' } } } }],
    [/\/api\/settings\/views\/module_news\/save$/, { ok: true, views: {} }],
  ]);
  await settled();
  press('Calendar');
  expect(screen.getByRole('button', { name: /^FDA/ }).getAttribute('aria-pressed')).toBe('true');
  fireEvent.click(screen.getByText('LAYOUTS'));
  fireEvent.click(await screen.findByRole('menuitemradio', { name: /Posts/ }));
  expect(part('news-x')).not.toBeNull();
  const at = (key: string) => new URLSearchParams(window.location.search).get(key);
  await waitFor(() => expect([at('page'), at('tab')]).toEqual(['x', 'ipo']));
  press('SAVE');
  fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'Again' } });
  fireEvent.click(screen.getAllByRole('button', { name: /^save$/i }).at(-1) as HTMLElement);
  await waitFor(() => expect(JSON.parse(String(calls.find((c) => c.url.endsWith('/save'))?.body))).toEqual({ name: 'Again', view: { v: 1, screen: { page: 'x', tab: 'ipo' } } }));
});
