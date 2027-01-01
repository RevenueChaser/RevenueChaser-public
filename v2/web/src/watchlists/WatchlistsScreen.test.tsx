/** @vitest-environment jsdom */
import { cleanup, createEvent, fireEvent, render, screen, waitFor } from '@testing-library/react';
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

afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, '', '/');
});

/** The screen over a door that answers by the end of the address; anything else is an empty answer. */
function open(address: string, routes: Record<string, () => Promise<Response>>) {
  window.history.replaceState(null, '', address);
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body === undefined ? null : JSON.parse(String(init.body)) });
      const path = Object.keys(routes).find((end) => url.endsWith(end));
      return path === undefined ? answer({ ok: true, lists: [], views: {} }) : routes[path]();
    }),
  );
  render(<WatchlistsScreen />);
  return calls;
}
const boardOf = (data: object, columns: object = COLUMNS) => () => answer({ ok: true, payload: data, columns });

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
    expect(screen.getByText('from holdings: Semiconductors')).toBeTruthy();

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

  it('writes the unit of a yield beside its last value, and none beside a price', async () => {
    const data = payload(['NASDAQ:NVDA', 'TVC:US10Y']);
    Object.assign(data.sections[0].rows[1], { cov: 'market_series', last: 4.12, unit: '%' });
    open('/?view=watchlists', { '/first/board': boardOf(data) });
    await waitFor(() => expect(screen.getByText('US10Y')).toBeTruthy());
    const cells = screen.getAllByRole('cell').map((cell) => cell.textContent);
    expect(cells).toContain('4.12%');
    expect(cells).toContain('1.00');
  });

  it('asks again for a tab that could not be read when the tab is pressed again', async () => {
    let asked = 0;
    const data = { ...payload(['NASDAQ:NVDA']), tabs: [{ key: 'price', label: 'Price' }, { key: 'risk', label: 'Risk' }] };
    open('/?view=watchlists', {
      '/first/board': boardOf(data, { ...COLUMNS, risk: [['t', 'Symbol', null, 'sym'], ['b1Y', 'Beta 1Y', null, 'num']] }),
      '/columns/risk': () => (++asked === 1 ? answer({ ok: false, error: 'held' }, 503) : answer({ ok: true, values: { 'NASDAQ:NVDA': { b1Y: 1.7 } } })),
    });
    await waitFor(() => expect(screen.getByText('NVDA')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Risk' }));
    await waitFor(() => expect(screen.getByText('held. The numbers could not be read. Press the tab to try again.')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Risk' }));
    await waitFor(() => expect(screen.getByText('1.70')).toBeTruthy());
    expect(screen.queryByText(/could not be read/)).toBeNull();
    expect(asked).toBe(2);
  });

  it('keeps the headings of an empty list, and says how to fill one without headings', async () => {
    const { unmount } = (() => {
      window.history.replaceState(null, '', '/?view=watchlists');
      vi.stubGlobal('fetch', vi.fn((url: string) => (url.endsWith('/first/board') ? boardOf(payload([]))() : answer({ ok: true, lists: [] }))));
      return render(<WatchlistsScreen />);
    })();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Rename Chips' })).toBeTruthy());
    unmount();

    const bare = payload([]);
    bare.sections = [{ id: '_', name: '', rows: [] }];
    open('/?view=watchlists', { '/first/board': boardOf(bare) });
    await waitFor(() => expect(screen.getByText('This list is empty. Type a ticker above to add one.')).toBeTruthy());
  });

  it('no list yet: says how to get one and offers a new list', async () => {
    open('/?view=watchlists', { '/first/board': () => answer({ ok: false, error: 'no watch list yet' }, 404) });
    await waitFor(() => expect(screen.getByText('No watch list yet.')).toBeTruthy());
    expect(screen.getByText(/Import your TradingView exports with/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'New list' })).toBeTruthy();
  });

  it('a locked store: says who holds it, what to do, and that the lists are kept', async () => {
    const locked = { ok: false, error: 'store_locked', message: 'The database is currently locked by another process: python.', remedy: 'Stop that process.' };
    open('/?view=watchlists', { '/first/board': () => answer(locked, 503) });
    await waitFor(() =>
      expect(screen.getByText('The watch list could not be read: The database is currently locked by another process: python. Stop that process')).toBeTruthy(),
    );
    expect(screen.getByText('Your lists are kept. Press Refresh to try again.')).toBeTruthy();
  });

  it('an unreadable option list: says so on its view and leads back to the other lists', async () => {
    open('/?view=watchlists&list=jobs.option-earnings', {
      '/jobs.option-earnings/board': () => answer({ ok: false, error: 'watch list option: no file' }, 503),
      '/first/board': boardOf(payload(['NASDAQ:NVDA'])),
    });
    await waitFor(() => expect(screen.getByText('The option list could not be read right now.')).toBeTruthy());
    expect(screen.getByText('watch list option: no file. Press Refresh to try again; the other lists open as usual.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Open the first list' }));
    await waitFor(() => expect(screen.getByText('NVDA')).toBeTruthy());
  });

  it('names an unknown list, and RESET opens the first one without that notice', async () => {
    const calls = open('/?view=watchlists&list=gone', {
      '/gone/board': boardOf({ ...payload(['NASDAQ:NVDA']), asked: 'gone' }),
      '/first/board': boardOf({ ...payload(['NASDAQ:NVDA']), asked: 'first' }),
    });
    await waitFor(() => expect(screen.getByText('No watch list "gone": showing Core.')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'RESET' }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/first/board'))).toBe(true));
    await waitFor(() => expect(screen.getByText('NVDA')).toBeTruthy());
    expect(screen.queryByText(/No watch list/)).toBeNull();
    expect(window.location.search).toBe('?view=watchlists');
  });

  it("carries the list's picker, stamp, export and menu, and v1's help", async () => {
    const calls = open('/?view=watchlists', { '/first/board': boardOf(payload(['NASDAQ:NVDA'])), '/watchlists/core': () => answer({ ok: true, payload: payload(['NASDAQ:NVDA']) }) });
    await waitFor(() => expect(screen.getByText('Mine · 1 symbol · 2 sections')).toBeTruthy());
    expect(screen.getByText('Read by the jobs')).toBeTruthy();
    expect(screen.getByText('Prices as of 11 Dec 2026')).toBeTruthy();
    expect(screen.getByText('Export').getAttribute('href')).toBe('/api/v1/proxy/api/watchlists/core/export.txt');
    for (const name of ['Rename list', 'Edit description', 'New list', 'Delete list']) expect(screen.getByText(name)).toBeTruthy();
    expect(screen.getByText('What am I looking at?')).toBeTruthy();
    expect(screen.getByText(/fifteen moving averages and eleven oscillators vote/)).toBeTruthy();

    fireEvent.click(screen.getByText('Rename list'));
    fireEvent.change(screen.getByRole('textbox', { name: 'List name' }), { target: { value: 'Core names' } });
    fireEvent.click(screen.getByRole('button', { name: 'OK' }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith('/watchlists/core'))?.body).toEqual({ name: 'Core names' }));
  });

  it('sends a dragged row by its stored symbol, and a section dropped last as the last one', async () => {
    const same = () => answer({ ok: true, payload: payload(['NASDAQ:NVDA', 'NYSE:TSM']) });
    const calls = open('/?view=watchlists', {
      '/first/board': boardOf(payload(['NASDAQ:NVDA', 'NYSE:TSM'])),
      '/symbol/move': same,
      '/sections/order': same,
    });
    await waitFor(() => expect(screen.getByText('TSM')).toBeTruthy());
    const drop = (grip: HTMLElement, on: string, clientY: number) => {
      const dataTransfer = { setData: () => undefined, effectAllowed: '' };
      const target = screen.getAllByRole('row').find((r) => r.textContent?.includes(on))!;
      fireEvent.dragStart(grip, { dataTransfer });
      const event = createEvent.drop(target, { dataTransfer });
      Object.defineProperty(event, 'clientY', { value: clientY });
      fireEvent(target, event);
    };
    drop(screen.getByRole('button', { name: 'Move TSM' }), 'NVDA', 0);
    await waitFor(() => expect(screen.queryByText('Saving…')).toBeNull());
    drop(screen.getByRole('button', { name: 'Move Chips' }), 'Later', 1);
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/sections/order'))).toBe(true));
    expect(calls.find((c) => c.url.endsWith('/symbol/move'))?.body).toEqual({ symbol: 'NYSE:TSM', section_id: 's1', order: ['NYSE:TSM', 'NASDAQ:NVDA'] });
    expect(calls.find((c) => c.url.endsWith('/sections/order'))?.body).toEqual({ order: ['s2', 's1'] });
  });

  it('opens the list and the column set of a saved view', async () => {
    const data = { ...payload(['NASDAQ:NVDA']), tabs: [{ key: 'price', label: 'Price' }, { key: 'risk', label: 'Risk' }] };
    const calls = open('/?view=watchlists', {
      '/first/board': boardOf(data),
      '/other/board': boardOf({ ...data, list: { ...data.list, id: 'other', name: 'Other' } }),
      '/views/module_watchlists': () => answer({ ok: true, views: { Mine: { v: 1, screen: { list: 'other', tab: 'risk' } } } }),
    });
    await waitFor(() => expect(screen.getByRole('menuitemradio', { name: 'Mine', hidden: true })).toBeTruthy());
    await waitFor(() => expect(screen.getByText('NVDA')).toBeTruthy());
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'Mine', hidden: true }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/other/columns/risk'))).toBe(true));
    expect(window.location.search).toBe('?view=watchlists&list=other');
  });

  it('draws the next first list after the open first one is deleted', async () => {
    let gone = false;
    open('/?view=watchlists', {
      '/first/board': () => boardOf(payload([gone ? 'NYSE:TSM' : 'NASDAQ:NVDA']))(),
      '/core/delete': () => {
        gone = true;
        return answer({ ok: true });
      },
    });
    await waitFor(() => expect(screen.getByText('NVDA')).toBeTruthy());
    fireEvent.click(screen.getByText('Delete list'));
    fireEvent.click(screen.getByRole('button', { name: 'OK' }));
    await waitFor(() => expect(screen.getByText('TSM')).toBeTruthy());
    expect(screen.queryByText('NVDA')).toBeNull();
  });

  it('keeps a symbol typed while another press is being saved', async () => {
    let saved: (r: Response) => void = () => undefined;
    const calls = open('/?view=watchlists', {
      '/first/board': boardOf(payload(['NASDAQ:NVDA'])),
      '/core/symbol/add': () => new Promise<Response>((done) => (saved = done)),
    });
    const box = (await screen.findByRole('combobox', { name: 'Add a symbol' })) as HTMLInputElement;
    const type = (text: string) => {
      fireEvent.change(box, { target: { value: text } });
      fireEvent.keyDown(box, { key: 'Enter' });
    };
    type('NYSE:TSM');
    expect(box.value).toBe('');
    type('NYSE:IBM');
    expect(box.value).toBe('NYSE:IBM');
    expect(calls.filter((c) => c.url.endsWith('/symbol/add'))).toHaveLength(1);
    saved(await answer({ ok: true, payload: payload(['NASDAQ:NVDA', 'NYSE:TSM']) }));
    await waitFor(() => expect(screen.getByText('TSM')).toBeTruthy());
  });

  it('a press while a save runs is refused in words, and another list starts free of that save (#2690)', async () => {
    const saved: ((r: Response) => void)[] = [];
    const slow = () => new Promise<Response>((done) => void saved.push(done));
    const other = { ...payload(['NYSE:TSM', 'NYSE:IBM']), list: { ...payload([]).list, id: 'other', name: 'Other' } };
    const calls = open('/?view=watchlists&list=core', {
      '/core/board': boardOf(payload(['NASDAQ:NVDA', 'NASDAQ:AMD'])),
      '/other/board': boardOf(other),
      '/core/symbol/move': slow,
      '/other/symbol/move': slow,
    });
    const press = (name: string) => fireEvent.keyDown(screen.getByRole('button', { name: `Move ${name}` }), { key: 'ArrowDown' });
    await screen.findByText('AMD');
    press('NVDA');
    const refused = 'Not saved: the change before it was still being saved. Make this one again';
    expect(screen.queryByText(refused)).toBeNull();
    press('AMD');
    expect(screen.getByText(refused)).toBeTruthy();
    for (const [menu, sent] of [['Delete list', '/core/delete'], ['New list', '/new']]) {
      fireEvent.click(screen.getByText(menu));
      if (menu === 'New list') fireEvent.change(screen.getByRole('textbox', { name: 'New list name' }), { target: { value: 'Ideas' } });
      fireEvent.click(screen.getByRole('button', { name: 'OK' }));
      expect(calls.some((c) => c.url.endsWith(sent)), menu).toBe(false);
    }

    window.history.pushState(null, '', '/?view=watchlists&list=other');
    fireEvent.popState(window);
    await screen.findByText('IBM');
    expect(screen.queryByText('Saving…')).toBeNull();
    press('TSM');
    expect(calls.filter((c) => c.url.endsWith('/symbol/move')).map((c) => c.body)).toEqual([
      { symbol: 'NASDAQ:NVDA', section_id: 's1', order: ['NASDAQ:AMD', 'NASDAQ:NVDA'] },
      { symbol: 'NYSE:TSM', section_id: 's1', order: ['NYSE:IBM', 'NYSE:TSM'] },
    ]);
    // The first list's answer neither draws over this one nor ends its save; a refusal names the list it is about.
    saved[0](await answer({ ok: false, error: 'held' }, 503));
    await screen.findByText('Not saved: Core: held');
    expect(screen.getByText('Saving…')).toBeTruthy();
    saved[1](await answer({ ok: true, payload: other }));
    await waitFor(() => expect(screen.queryByText('Saving…')).toBeNull());
  });

  it('a list deleted late does not read the list opened since again while that one is being saved (#2690)', async () => {
    const answers: Record<string, (r: Response) => void> = {};
    const slow = (name: string) => () => new Promise<Response>((done) => (answers[name] = done));
    const other = { ...payload(['NYSE:TSM', 'NYSE:IBM']), list: { ...payload([]).list, id: 'other', name: 'Other' } };
    const calls = open('/?view=watchlists&list=core', {
      '/core/board': boardOf(payload(['NASDAQ:NVDA'])),
      '/other/board': boardOf(other),
      '/core/delete': slow('delete'),
      '/other/symbol/move': slow('move'),
    });
    await screen.findByText('NVDA');
    fireEvent.click(screen.getByText('Delete list'));
    fireEvent.click(screen.getByRole('button', { name: 'OK' }));
    window.history.pushState(null, '', '/?view=watchlists&list=other');
    fireEvent.popState(window);
    await screen.findByText('IBM');
    fireEvent.keyDown(screen.getByRole('button', { name: 'Move TSM' }), { key: 'ArrowDown' });
    answers.delete(await answer({ ok: true, payload: payload([]) }));
    await new Promise((r) => setTimeout(r, 20));
    expect(calls.filter((c) => c.url.endsWith('/other/board'))).toHaveLength(1);
    expect(screen.getByText('Saving…')).toBeTruthy();
    answers.move(await answer({ ok: true, payload: { ...other, sections: payload(['NYSE:IBM', 'NYSE:TSM']).sections } }));
    await waitFor(() => expect(screen.queryByText('Saving…')).toBeNull());
    const text = document.body.textContent ?? '';
    expect(text.indexOf('IBM')).toBeLessThan(text.indexOf('TSM'));
  });

  it('a question answered after the save it was opened during is sent (#2690)', async () => {
    let saved: (r: Response) => void = () => undefined;
    const data = payload(['NASDAQ:NVDA', 'NASDAQ:AMD']);
    const calls = open('/?view=watchlists', {
      '/first/board': boardOf(data),
      '/symbol/move': () => new Promise<Response>((done) => (saved = done)),
      '/section/add': () => answer({ ok: true, payload: data }),
    });
    await screen.findByText('AMD');
    fireEvent.keyDown(screen.getByRole('button', { name: 'Move NVDA' }), { key: 'ArrowDown' });
    fireEvent.click(screen.getByRole('button', { name: '+ Section' }));
    saved(await answer({ ok: true, payload: data }));
    await waitFor(() => expect(screen.queryByText('Saving…')).toBeNull());
    fireEvent.change(screen.getByRole('textbox', { name: 'New section name' }), { target: { value: 'Ideas' } });
    fireEvent.click(screen.getByRole('button', { name: 'OK' }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/section/add'))).toBe(true));
  });

  it('a press refused by a locked store says who holds it and what to do (#2690)', async () => {
    const locked = { ok: false, error: 'store_locked', message: 'The database is currently locked by another process: python.', remedy: 'Stop that process.' };
    open('/?view=watchlists', { '/first/board': boardOf(payload(['NASDAQ:NVDA', 'NASDAQ:AMD'])), '/symbol/move': () => answer(locked, 503) });
    await screen.findByText('AMD');
    fireEvent.keyDown(screen.getByRole('button', { name: 'Move NVDA' }), { key: 'ArrowDown' });
    await screen.findByText('Not saved: The database is currently locked by another process: python. Stop that process');
  });

  it('closes an open question when another list opens', async () => {
    open('/?view=watchlists&list=core', { '/board': boardOf(payload(['NASDAQ:NVDA'])) });
    fireEvent.click(await screen.findByRole('button', { name: 'Remove NASDAQ:NVDA' }));
    expect(screen.getByText('Take NASDAQ:NVDA off this list?')).toBeTruthy();
    window.history.pushState(null, '', '/?view=watchlists&list=jobs.option');
    fireEvent.popState(window);
    await waitFor(() => expect(screen.queryByText('Take NASDAQ:NVDA off this list?')).toBeNull());
  });

  it("draws the Price tab's 3M line after the prices, and says when it could not be read (#2392)", async () => {
    const columns = { price: [...COLUMNS.price, ['chg', 'Chg', '$', 'signed'], ['vol', 'Volume', null, 'big']] };
    let asked = 0;
    open('/?view=watchlists&list=core', {
      '/board': boardOf(payload(['NASDAQ:NVDA', 'NYSE:NEW']), columns),
      '/columns/trend': () => {
        asked += 1;
        if (asked === 1) return answer({ ok: false, error: 'held' }, 503);
        if (asked === 2) return answer({ ok: true, values: { 'NASDAQ:NVDA': { p3M: 12.5, line: [1, 2, 3] } } });
        return new Promise<Response>(() => undefined); // the read after an edit, still on its way
      },
      '/core/symbol/add': () => answer({ ok: true, payload: payload(['NASDAQ:NVDA', 'NYSE:NEW', 'NASDAQ:MSFT']) }),
    });
    await screen.findByText('The 3M lines could not be read: held. Press the Price tab to try again.');
    fireEvent.click([...document.querySelectorAll('.rc-segment')].find((b) => b.textContent === 'Price')!); // the header is named Price too
    expect((await screen.findByRole('img', { name: '3M 12.50%' })).getAttribute('data-tone')).toBe('pos');
    expect(document.querySelectorAll('[data-rc="sparkline"]')).toHaveLength(1);
    expect(screen.queryByText(/could not be read/)).toBeNull();
    // An edit reads the lines again and keeps the old ones up meanwhile.
    const box = screen.getByRole('combobox', { name: 'Add a symbol' });
    fireEvent.change(box, { target: { value: 'MSFT' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(asked).toBe(3));
    expect(screen.getByRole('img', { name: '3M 12.50%' })).toBeTruthy();
  });

  it("draws only the rows on screen of a long list the jobs read, and every row of avo's own and of a map list (#1791)", async () => {
    const symbols = Array.from({ length: 300 }, (_, i) => `NASDAQ:T${i}`);
    const rowsOn = async (list: object) => {
      const data = payload(symbols);
      data.sections = [{ ...data.sections[0], name: '' }];
      data.list = { ...data.list, ...list };
      open('/?view=watchlists', { '/first/board': boardOf(data) });
      await screen.findByText('NASDAQ:T0'); // the name; the tile and the ticker both read T0
      const rows = document.querySelectorAll('.rc-table-grid > .rc-tr:not(.rc-tr-head)').length;
      cleanup();
      return rows;
    };
    expect(await rowsOn({ job: 'view' })).toBeLessThan(100);
    expect(await rowsOn({})).toBe(300);
    expect(await rowsOn({ job: 'option', map: true })).toBe(300);
  });

  it('Enter adds what is typed, never a suggestion found for earlier letters', async () => {
    const found = (ticker: string) => answer({ rows: [{ symbol: `NASDAQ:${ticker}`, ticker, name: '', exchange: 'NASDAQ' }] });
    let late: (r: Response) => void = () => undefined;
    const calls = open('/?view=watchlists', {
      '/first/board': boardOf(payload(['NASDAQ:NVDA'])),
      '/search?q=MSF': () => found('MSFC'),
      '/search?q=MSFT': () => new Promise<Response>((done) => (late = done)),
      '/core/symbol/add': () => answer({ ok: true, payload: payload(['NASDAQ:NVDA', 'NASDAQ:MSFT']) }),
    });
    const box = await screen.findByRole('combobox', { name: 'Add a symbol' });
    fireEvent.change(box, { target: { value: 'MSF' } });
    await waitFor(() => expect(screen.getByText('MSFC')).toBeTruthy());
    fireEvent.change(box, { target: { value: 'MSFT' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(screen.getByText('MSFT')).toBeTruthy());
    expect(calls.filter((c) => c.url.endsWith('/symbol/add')).map((c) => c.body)).toEqual([{ symbol: 'MSFT', section_id: 's1' }]);
    // The answer that comes after the press is dropped too: the emptied box offers nothing.
    late(await found('MSFX'));
    await new Promise((done) => setTimeout(done, 0));
    fireEvent.keyDown(box, { key: 'ArrowDown' });
    expect(screen.queryByText('MSFX')).toBeNull();
  });

  it("a tick in the tile's menu reads the open table and the picker again, and REFRESH reads the menu's lists (#3379)", async () => {
    const mine = (tickers: string[]) => () => answer({ lists: [{ id: 'core', name: 'Core', group: 'Your lists', tickers }] });
    const routes: Record<string, () => Promise<Response>> = {
      '/api/watchlists': mine(['NVDA', 'AMD']),
      '/first/board': boardOf(payload(['NASDAQ:NVDA', 'NASDAQ:AMD'])),
      '/core/board': boardOf(payload(['NASDAQ:AMD'])),
      '/core/tick/NVDA': () => answer({ ok: true, on: false }),
    };
    const calls = open('/?view=watchlists', routes);
    fireEvent.click(await screen.findByRole('button', { name: 'NVDA — watch lists' }));
    fireEvent.click(await screen.findByRole('menuitemcheckbox', { name: /Core/ }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'NVDA — watch lists' })).toBeNull());
    expect(screen.getByRole('button', { name: 'AMD — watch lists' })).toBeTruthy();
    expect(screen.getByRole('menuitemcheckbox', { name: /Core/ }).getAttribute('aria-checked')).toBe('false'); // the menu stays open

    const reads = () => calls.filter((c) => c.url.endsWith('/api/watchlists')).length;
    const before = reads();
    fireEvent.click(screen.getByRole('button', { name: /^refresh$/i }));
    await waitFor(() => expect(reads()).toBe(before + 1));
  });

  it('a tick whose table cannot be read again is not called unsaved (#3379)', async () => {
    open('/?view=watchlists', {
      '/api/watchlists': () => answer({ lists: [{ id: 'core', name: 'Core', group: 'Your lists', tickers: ['NVDA'] }] }),
      '/first/board': boardOf(payload(['NASDAQ:NVDA'])),
      '/core/board': () => answer({ ok: false, error: 'store locked' }, 503),
      '/core/tick/NVDA': () => answer({ ok: true, on: false }),
    });
    fireEvent.click(await screen.findByRole('button', { name: 'NVDA — watch lists' }));
    fireEvent.click(await screen.findByRole('menuitemcheckbox', { name: /Core/ }));
    expect(await screen.findByText(/The change is stored, but this table could not be read again: store locked/)).toBeTruthy();
    expect(screen.queryByText(/Not saved/)).toBeNull();
  });
});
