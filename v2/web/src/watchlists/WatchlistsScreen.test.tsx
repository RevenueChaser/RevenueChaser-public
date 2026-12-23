/** @vitest-environment jsdom */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import WatchlistsScreen from './WatchlistsScreen';

/** The Watch lists board in v2 (avo 12 Dec 2026): v1's board read through the door, and v1's presses made from it. */
const COLUMNS = { price: [['t', 'Symbol', null, 'sym'], ['last', 'Last', '$', 'num']] };
function payload(rows: string[]) {
  return {
    lists: [
      { id: 'core', name: 'Core', symbols: rows.length, job: false, fed: '' },
      { id: 'jobs.option', name: 'Option watch', symbols: 1, job: true, fed: 'option' },
    ],
    list: { id: 'core', name: 'Core', description: 'Mine', job: '', served: null },
    sections: [
      { id: 's1', name: 'Chips', rows: rows.map((sym) => ({ sym, t: sym.split(':')[1], cov: 'us_equity', nm: null, last: 1 })) },
      { id: 's2', name: 'Later', rows: [] },
    ],
    counts: { symbols: rows.length, sections: 2, unsupported: 0 },
    session: '2026-12-11',
    tabs: [{ key: 'price', label: 'Price' }],
    tab: 'price',
    asked: null,
  };
}

function answer(body: unknown, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) } as Response);
}

afterEach(() => vi.unstubAllGlobals());

describe('the Watch lists screen', () => {
  it('draws the list in its sections, then adds a typed symbol into the chosen section and redraws from the answer', async () => {
    const calls: [string, RequestInit | undefined][] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string, init?: RequestInit) => {
        calls.push([url, init]);
        if (url.includes('/core/symbol/add')) return answer({ ok: true, payload: payload(['NASDAQ:NVDA', 'NYSE:TSM']) });
        if (url.endsWith('/first/board')) return answer({ ok: true, payload: payload(['NASDAQ:NVDA']), columns: COLUMNS });
        return answer({ ok: true, lists: [] });
      }),
    );
    render(<WatchlistsScreen />);
    await waitFor(() => expect(screen.getByText('NASDAQ:NVDA')).toBeTruthy());
    expect(screen.getByRole('button', { name: 'Rename Chips' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Rename Later' })).toBeTruthy(); // an empty section keeps its header, so a row can be dropped in it

    fireEvent.change(screen.getByRole('combobox', { name: 'Add a symbol' }), { target: { value: 'NYSE:TSM' } });
    fireEvent.keyDown(screen.getByRole('combobox', { name: 'Add a symbol' }), { key: 'Enter' });
    await waitFor(() => expect(screen.getByText('NYSE:TSM')).toBeTruthy());

    // The tile menu's lists are read again, so its counts follow the press.
    await waitFor(() => expect(calls.filter(([u]) => u === '/api/v1/proxy/api/watchlists')).toHaveLength(2));
    const [url, init] = calls.find(([u]) => u.includes('/symbol/add'))!;
    expect(url).toContain('/api/v1/proxy/api/watchlists/core/symbol/add');
    expect(init?.method).toBe('POST');
    expect(JSON.parse(String(init?.body))).toEqual({ symbol: 'NYSE:TSM', section_id: 's1' });
    expect(calls.some(([u]) => u.includes('/remove') || u.includes('/delete'))).toBe(false);
  });

  it('says a refused press above the table and keeps the board as it was', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => {
        if (url.includes('/section/add')) return answer({ ok: false, error: 'login required' }, 403);
        if (url.endsWith('/first/board')) return answer({ ok: true, payload: payload(['NASDAQ:NVDA']), columns: COLUMNS });
        return answer({ ok: true, lists: [] });
      }),
    );
    render(<WatchlistsScreen />);
    await waitFor(() => expect(screen.getByText('NASDAQ:NVDA')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: '+ Section' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'New section name' }), { target: { value: 'Ideas' } });
    fireEvent.click(screen.getByRole('button', { name: 'OK' }));
    await waitFor(() => expect(screen.getByText('Not saved: login required')).toBeTruthy());
    expect(screen.getByText('NASDAQ:NVDA')).toBeTruthy();
  });

  it("points the add box with a section's +, and edits a map list's short name, clearing it too (plan v6 step 22)", async () => {
    const map = payload(['NASDAQ:NVDA']);
    map.list = { ...map.list, map: true } as typeof map.list;
    Object.assign(map.sections[0].rows[0], { note: 'Semis', lab: 'Semiconductors' });
    const calls: [string, RequestInit | undefined][] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string, init?: RequestInit) => {
        calls.push([url, init]);
        if (url.includes('/core/symbol/note')) return answer({ ok: true, payload: map });
        if (url.endsWith('/first/board')) return answer({ ok: true, payload: map, columns: COLUMNS });
        return answer({ ok: true, lists: [] });
      }),
    );
    render(<WatchlistsScreen />);
    await waitFor(() => expect(screen.getByText('NASDAQ:NVDA')).toBeTruthy());
    expect(screen.getByText('Semiconductors')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Add into Later' }));
    expect((screen.getByRole('combobox', { name: /into/ }) as HTMLSelectElement).value).toBe('s2');

    fireEvent.click(screen.getByRole('button', { name: '✎ Semis' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Short name of NASDAQ:NVDA' }), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'OK' }));
    await waitFor(() => expect(calls.some(([u]) => u.includes('/symbol/note'))).toBe(true));
    const [, init] = calls.find(([u]) => u.includes('/symbol/note'))!;
    expect(JSON.parse(String(init?.body))).toEqual({ symbol: 'NASDAQ:NVDA', note: '' });
  });

  it('removes a symbol and deletes a section only after the confirm, now that v1 is frozen (avo, 13 Dec 2026)', async () => {
    const calls: [string, RequestInit | undefined][] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string, init?: RequestInit) => {
        calls.push([url, init]);
        if (url.includes('/core/symbol/remove') || url.includes('/core/section/delete')) return answer({ ok: true, payload: payload(['NASDAQ:NVDA']) });
        if (url.endsWith('/first/board')) return answer({ ok: true, payload: payload(['NASDAQ:NVDA']), columns: COLUMNS });
        return answer({ ok: true, lists: [] });
      }),
    );
    render(<WatchlistsScreen />);
    await waitFor(() => expect(screen.getByText('NASDAQ:NVDA')).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: 'Remove NASDAQ:NVDA' }));
    expect(screen.getByText('Take NASDAQ:NVDA off this list?')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(calls.some(([u]) => u.includes('/symbol/remove'))).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: 'Remove NASDAQ:NVDA' }));
    fireEvent.click(screen.getByRole('button', { name: 'OK' }));
    await waitFor(() => expect(calls.some(([u]) => u.includes('/symbol/remove'))).toBe(true));
    expect(JSON.parse(String(calls.find(([u]) => u.includes('/symbol/remove'))![1]?.body))).toEqual({ symbol: 'NASDAQ:NVDA' });
    await waitFor(() => expect(screen.queryByText('Saving…')).toBeNull());

    fireEvent.click(screen.getByRole('button', { name: 'Delete Later' }));
    fireEvent.click(screen.getByRole('button', { name: 'OK' }));
    await waitFor(() => expect(calls.some(([u]) => u.includes('/section/delete'))).toBe(true));
    expect(JSON.parse(String(calls.find(([u]) => u.includes('/section/delete'))![1]?.body))).toEqual({ section_id: 's2' });
  });
});
