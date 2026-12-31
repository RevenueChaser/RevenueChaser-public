/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import AlertsScreen from './AlertsScreen';
import sample from './alerts.sample.json';

type Call = { url: string; body: Record<string, unknown> | null; panel: string | null };
let calls: Call[];
let refuse: ((url: string, body: Record<string, unknown> | null) => { status: number; body: object } | undefined) | null;

const answer = (body: unknown, status = 200) => ({ ok: status < 300, status, json: () => Promise.resolve(body) }) as Response;

beforeEach(() => {
  calls = [];
  refuse = null;
  window.history.replaceState(null, '', '/?view=alerts&now=2030-01-02T15:40:00Z');
  vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init?: RequestInit) => {
    const url = String(input);
    const body = typeof init?.body === 'string' ? (JSON.parse(init.body) as Record<string, unknown>) : null;
    calls.push({ url, body, panel: new Headers(init?.headers).get('X-RC-Panel') });
    const no = refuse?.(url, body);
    if (no !== undefined) return answer(no.body, no.status);
    if (url.includes('/settings/alerts')) return answer(sample.kept);
    if (url.endsWith('/api/v1/alerts')) return answer(sample.watch);
    if (url.includes('/watchlists')) return answer({ lists: [] });
    return answer({}, 404);
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const presses = () => calls.filter((c) => c.body !== null);
const fill = (ticker: string, price: string) => {
  fireEvent.change(screen.getByRole('combobox', { name: 'Ticker' }), { target: { value: ticker } });
  fireEvent.change(screen.getByRole('textbox', { name: 'Price' }), { target: { value: price } });
  fireEvent.click(within(screen.getByRole('form', { name: 'New price alert' })).getByRole('button', { name: 'Set alert' }));
};

describe('the Alerts screen', () => {
  it('shows what is armed with its price, what is not watched and why, and what fired', async () => {
    render(<AlertsScreen />);
    const armed = within(await screen.findByRole('region', { name: 'Armed' }));
    await waitFor(() => expect(armed.getByText('1.2%')).toBeTruthy());
    expect(armed.getByText('at or above 150.00')).toBeTruthy();
    expect(armed.getAllByText(/^last quote /).length).toBeGreaterThan(0); // the quote's time, not the last trade's
    expect(armed.getByText(/not watched: 200 No security/)).toBeTruthy();
    expect(screen.getByText('2 of 3 alerts watched live until 22:00, 1 not.')).toBeTruthy();
    const fired = within(screen.getByRole('region', { name: 'Messages' }));
    expect(fired.getByText('at or above 20.00')).toBeTruthy();
    expect(fired.getAllByRole('button', { name: /^Arm / })).toHaveLength(1);
  });

  it('sets an alert with one press and empties the row', async () => {
    render(<AlertsScreen />);
    await screen.findByRole('region', { name: 'Armed' });
    fireEvent.click(screen.getByRole('button', { name: 'at or below' }));
    fill('nvda', '12,50');
    await waitFor(() => expect(presses()).toHaveLength(1));
    expect(presses()[0]).toEqual({ url: '/api/v1/proxy/api/settings/alerts/save', body: { ticker: 'NVDA', op: 'below', price: 12.5, note: '' }, panel: 'v2' });
    await waitFor(() => expect((screen.getByRole('textbox', { name: 'Price' }) as HTMLInputElement).value).toBe(''));
  });

  it('sends nothing without a ticker or a price, and shows a refusal in its own words', async () => {
    refuse = (url) => (url.endsWith('/save') ? { status: 400, body: { ok: false, errors: ['NOPE is not a ticker we hold prices for'] } } : undefined);
    render(<AlertsScreen />);
    await screen.findByRole('region', { name: 'Armed' });
    fill('NVDA', 'abc');
    expect(screen.getByText(/Type a price/)).toBeTruthy();
    expect(presses()).toHaveLength(0);
    fill('NOPE', '5');
    expect(await screen.findByText('Not done: NOPE is not a ticker we hold prices for')).toBeTruthy();
    expect((screen.getByRole('textbox', { name: 'Price' }) as HTMLInputElement).value).toBe('5');
  });

  it('asks before an alert that is already true, and sends it again only on a yes', async () => {
    refuse = (url, body) => (url.endsWith('/save') && body?.sure !== true ? { status: 409, body: { ok: false, ask: 'NVDA closed at 140.00' } } : undefined);
    render(<AlertsScreen />);
    await screen.findByRole('region', { name: 'Armed' });
    fill('NVDA', '100');
    expect(await screen.findByText('NVDA closed at 140.00.')).toBeTruthy();
    expect(presses()).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Set it' }));
    await waitFor(() => expect(presses()).toHaveLength(2));
    expect(presses()[1].body).toMatchObject({ ticker: 'NVDA', price: 100, sure: true });
  });

  it('arms a fired alert again and deletes one by its id', async () => {
    render(<AlertsScreen />);
    fireEvent.click(await screen.findByRole('button', { name: 'Arm DDD at or above 20.00 again' }));
    await waitFor(() => expect(presses()[0]).toMatchObject({ url: '/api/v1/proxy/api/settings/alerts/arm', body: { id: 'a4' } }));
    await waitFor(() => expect((screen.getByRole('button', { name: 'Delete AAA at or above 150.00' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: 'Delete AAA at or above 150.00' }));
    await waitFor(() => expect(presses()[1]).toMatchObject({ url: '/api/v1/proxy/api/settings/alerts/delete', body: { id: 'a1' } }));
  });

  it('sets a board alert with its points, asks when it is already true, and deletes one', async () => {
    refuse = (url, body) => (url.endsWith('/save') && body?.sure !== true ? { status: 409, body: { ok: false, ask: 'EEE has 7 points or more already' } } : undefined);
    render(<AlertsScreen />);
    const part = within(await screen.findByRole('region', { name: 'On a board' }));
    expect(part.getByText('12 tickers, data of 31 Dec 2029')).toBeTruthy();
    fireEvent.change(part.getByRole('combobox', { name: 'Board' }), { target: { value: 'module_asymmetric_growth' } });
    fireEvent.change(part.getByRole('combobox', { name: 'Board condition' }), { target: { value: 'points' } });
    fireEvent.change(part.getByRole('combobox', { name: 'Board alert ticker' }), { target: { value: 'eee' } });
    fireEvent.click(part.getByRole('button', { name: 'Set alert' }));
    expect(screen.getByText('Type the points, a whole number from 1 to 8.')).toBeTruthy();
    expect(presses()).toHaveLength(0);
    fireEvent.change(part.getByRole('textbox', { name: 'Points' }), { target: { value: '7' } });
    fireEvent.click(part.getByRole('button', { name: 'Set alert' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Set it' }));
    await waitFor(() => expect(presses()).toHaveLength(2));
    expect(presses()[1].body).toEqual({ board: 'module_asymmetric_growth', cond: 'points', ticker: 'EEE', level: 7, note: '', sure: true });
    await waitFor(() => expect((part.getByRole('textbox', { name: 'Points' }) as HTMLInputElement).value).toBe(''));
    fireEvent.click(part.getByRole('button', { name: 'Delete Fundamentals: any ticker passes all three rules' }));
    await waitFor(() => expect(presses()[2]).toMatchObject({ url: '/api/v1/proxy/api/settings/alerts/delete', body: { id: 'b1' } }));
  });

  it('leaves the board part out while the dashboard does not know it yet', async () => {
    const { boards: _boards, board_options: _options, ...older } = sample.kept;
    refuse = (url) => (url.includes('/settings/alerts') ? { status: 200, body: older } : undefined);
    render(<AlertsScreen />);
    expect(await screen.findByRole('region', { name: 'Armed' })).toBeTruthy();
    expect(screen.queryByRole('region', { name: 'On a board' })).toBeNull();
  });

  it('keeps what a press answered when a read that began before it comes later', async () => {
    let late: ((r: Response) => void) | null = null;
    render(<AlertsScreen />);
    await screen.findByRole('region', { name: 'Armed' });
    const plain = globalThis.fetch;
    const without = { ...sample.kept, alerts: sample.kept.alerts.slice(1) };
    vi.stubGlobal('fetch', (input: string | URL, init?: RequestInit) => {
      if (!String(input).includes('/settings/alerts')) return plain(input, init);
      return init?.method === 'POST' ? Promise.resolve(answer(without)) : new Promise<Response>((done) => (late = done));
    });
    fireEvent.click(screen.getByRole('button', { name: 'REFRESH' }));
    expect(late).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Delete AAA at or above 150.00' }));
    await waitFor(() => expect(screen.queryByText('at or above 150.00')).toBeNull());
    await act(async () => late!(answer(sample.kept)));
    expect(screen.queryByText('at or above 150.00')).toBeNull();
  });

  it('says so when nothing watches the alerts, and keeps the list', async () => {
    refuse = (url) => (url.endsWith('/api/v1/alerts') ? { status: 503, body: { detail: 'no live lane' } } : undefined);
    render(<AlertsScreen />);
    expect(await screen.findByText('3 alerts armed, but nothing watches them now: no live lane.')).toBeTruthy();
    expect(screen.getByText('at or above 150.00')).toBeTruthy();
  });
});
