/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { plainDays } from '../format/format';
import { TODAY_PANELS, type Answer } from './data';
import sample from './today.sample.json';
import { READ_MS, TodayFooter, TodayHeader, TodayPanel, useToday } from './today';

/** Welcome's panels of the day against a door that answers with `today.sample.json`: an invented Tuesday morning, and the
 * same page over an empty store, both written by v1's own readers (`module_welcome/tests/welcome_rows.py`). */
const day = sample.day as unknown as Answer;
const none = sample.none as unknown as Answer;

function Page() {
  const today = useToday();
  return (
    <>
      <TodayHeader today={today} nowMs={day.now * 1000} />
      {TODAY_PANELS.map(({ id }) => <div key={id} data-widget={id}><TodayPanel id={id} today={today} nowMs={day.now * 1000} /></div>)}
      <TodayFooter answer={today.answer} />
    </>
  );
}
function open(first: unknown, status = 200) {
  let body = first;
  const asked: string[] = [];
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    asked.push(url);
    return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(structuredClone(body)) } as Response);
  }));
  render(<Page />);
  return { asked, next: (answer: unknown) => { body = answer; } };
}
const panel = (id: string) => document.querySelector(`[data-widget="${id}"]`) as HTMLElement;
const lines = (id: string) => [...panel(id).querySelectorAll('li')].map((li) => li.textContent);
const there = () => waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toBeTruthy());

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("opens with v1's header: the day, when the page was built, the US session (WE1, WE2)", async () => {
  open(day);
  await there();
  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(day.title);
  expect(screen.getByText(day.sub)).toBeTruthy();
  expect(screen.getByRole('status').textContent).toMatch(/^US market closed · opens Tuesday \d\d:\d\d$/);
});

it('draws every tile of the market with its change, its line and its day (WE6)', async () => {
  open(day);
  await there();
  const tiles = [...panel('today-market').querySelectorAll('[data-rc="tile"]')];
  expect(tiles.map((t) => t.textContent)).toEqual(day.market.tiles.map((t) => `${t.label}${t.value}${t.delta}${t.day}`));
  expect(tiles.map((t) => t.querySelector('.rc-day-delta')?.getAttribute('data-dir'))).toEqual(['good', 'bad', 'neutral', 'good']);
  expect(tiles[0].querySelector('.rc-day-spark')?.getAttribute('title')).toBe(day.market.tiles[0].spark_label);
});

it("draws today's calendar: the highlight, the next two, the IPO line (WE3)", async () => {
  open(day);
  await there();
  const text = panel('today-calendar').textContent;
  for (const part of ['5 releases today', 'CPI, Y/Y%', 'Forecast 3.6% · Previous 3.7%', day.calendar.ipo]) expect(text).toContain(part);
  expect(lines('today-calendar')).toEqual(day.calendar.next.map((e) => `${e.t}${e.event}${e.dots}`));
  expect(within(panel('today-calendar')).getByRole('img', { name: 'high importance' })).toBeTruthy();
});

it('draws three headlines with their time and names, and links only a web address (WE4)', async () => {
  const bad = structuredClone(day);
  bad.headlines.rows[2].url = 'javascript:alert(1)';
  open(bad);
  await there();
  expect(lines('today-headlines')).toHaveLength(3);
  expect(lines('today-headlines')[2]).toBe('08:18 · Invented Wire · ZQBB · ZQCQBoreal Quarry and Cinder Quay agree on a supply deal <update>');
  const links = within(panel('today-headlines')).getAllByRole('link');
  expect(links.map((a) => [a.getAttribute('href'), a.getAttribute('rel')])).toEqual([['https://example.com/a', 'noopener noreferrer'], ['https://x.com/invented/status/1', 'noopener noreferrer']]);
  // An X post wears its check, as on v1's page.
  expect(lines('today-headlines')[1]).toBe('08:30 · @invented · level✓ X idAn invented level holds before the inflation report');
  expect(document.querySelector('.rc-day-badge')?.getAttribute('title')).toBe(day.headlines.rows[1].badge?.[3]);
});

it('draws both days of earnings, the names on his lists marked, and how many more (WE5)', async () => {
  open(day);
  await there();
  const days = [...panel('today-earnings').querySelectorAll('section section')];
  expect(days.map((d) => d.querySelector('h3')?.textContent)).toEqual(day.earnings.days.map((d) => d.title));
  expect([...days[0].querySelectorAll('li')].map((li) => li.textContent)).toEqual(
    day.earnings.days[0].rows.map((r) => `${r.ticker}${r.mine ? 'on my list' : ''}${r.name}${r.session}${r.move}`));
  expect(days[0].textContent).toContain('and 2 more companies');
  expect(panel('today-earnings').textContent).toContain(plainDays(day.earnings.note));
});

it("draws the builder's files with their state, the fault's words and its age (WE7)", async () => {
  open(day);
  await there();
  expect(panel('today-files').textContent).toContain('3 files with a problem');
  expect(lines('today-files')).toEqual(day.files.rows.map((r) => `${r.name}${r.error === '' ? '' : `The last build did not finish${r.error}`}${r.state}${r.ago}`));
  expect((panel('today-files').querySelector('[data-rc="raw-error"]') as HTMLDetailsElement).open).toBe(false);
  expect([...panel('today-files').querySelectorAll('.rc-day-state')].map((e) => e.getAttribute('data-tone'))).toEqual(['warn', 'warn', 'bad', 'ok']);
});

it("keeps v1's sources line and its help under it (WE8, SH11)", async () => {
  open(day);
  await there();
  const foot = document.querySelector('.rc-day-foot') as HTMLElement;
  expect(foot.querySelector('summary')?.textContent).toBe(day.foot);
  expect(foot.textContent).toContain(day.help);
});

it('opens the board a card is about (WE10)', async () => {
  window.history.replaceState(null, '', '/?view=dashboard');
  open(day);
  await there();
  for (const [id, name, board] of [
    ['today-calendar', 'News board →', 'module_news'],
    ['today-earnings', 'Earnings Radar →', 'module_earnings_radar'], ['today-files', 'Settings →', 'module_settings'],
  ]) {
    fireEvent.click(within(panel(id)).getByRole('button', { name }));
    await waitFor(() => expect(window.location.search).toContain(board === 'module_settings' ? 'settings' : board));
  }
});

it('says each empty card in words over an empty store, and draws no row (SH9b)', async () => {
  open(none);
  await there();
  for (const [id, words] of [
    ['today-market', none.market.empty], ['today-calendar', none.calendar.empty], ['today-headlines', none.headlines.empty],
    ['today-earnings', none.earnings.empty], ['today-files', none.files.empty],
  ]) {
    expect(words).not.toBe('');
    expect(panel(id).textContent).toContain(words);
  }
  expect(document.querySelectorAll('li')).toHaveLength(0);
  // v1 has no press to a board that is not built, and names the week when the day holds nothing.
  expect(within(panel('today-calendar')).queryByRole('button')).toBeNull();
});

it('reads again every minute, keeps the page while the dashboard is away, and says so when it never answered', async () => {
  vi.useFakeTimers();
  const { asked, next } = open(day);
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(asked).toHaveLength(1);
  expect(asked[0]).toMatch(/\/api\/welcome\/v2$/);
  next({ ...day, headlines: { rows: [{ ...day.headlines.rows[0], headline: 'A new one' }], empty: '' } });
  await act(() => vi.advanceTimersByTimeAsync(READ_MS));
  expect(asked).toHaveLength(2);
  expect(lines('today-headlines')).toEqual([expect.stringContaining('A new one')]);
  vi.stubGlobal('fetch', () => Promise.reject(new Error('away')));
  await act(() => vi.advanceTimersByTimeAsync(READ_MS));
  expect(lines('today-headlines')).toHaveLength(1);
  expect(document.querySelector('[data-rc="today"]')?.textContent).toContain('The last read failed; the day below is the one read before it.away');
  cleanup();
  render(<Page />);
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect([...document.querySelectorAll('[data-rc="notice"]')].map((n) => n.textContent)).toEqual(Array(5).fill(expect.stringContaining('The dashboard did not answer.')));
});

it("says who holds a locked store and what to do (SH9a)", async () => {
  open({ ok: false, message: 'The store is locked.', remedy: 'Wait for the build.' }, 503);
  await waitFor(() => expect(panel('today-market').querySelector('[data-rc="notice"]')).toBeTruthy());
  expect(panel('today-market').textContent).toContain('The store is locked. Wait for the build');
});

it('names the week when the day holds no release (WE3)', async () => {
  open({ ...day, calendar: { ...none.calendar, empty: "Nothing on today's calendar.", ipo: day.calendar.ipo, open: 'See the week' } });
  await there();
  expect(panel('today-calendar').textContent).toContain(day.calendar.ipo);
  expect(within(panel('today-calendar')).getByRole('button', { name: 'See the week →' })).toBeTruthy();
});

it('reads again when the page is seen again, and a slow answer never lands over a newer one', async () => {
  const waiting: Array<(title: string) => void> = [];
  vi.stubGlobal('fetch', () => new Promise((done) => waiting.push((title) => done({ ok: true, status: 200, json: () => Promise.resolve({ ...day, title }) }))));
  render(<Page />);
  await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
  expect(waiting).toHaveLength(2);
  await act(async () => waiting[1]('The newer day'));
  await act(async () => waiting[0]('The older day'));
  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('The newer day');
});
