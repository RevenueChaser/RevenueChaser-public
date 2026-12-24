/** @vitest-environment jsdom */
import { act, fireEvent, render, renderHook, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';

import type { ColumnSpec, Row } from '../board/envelope';
import { DataTable } from '../components';
import { panelName, useWatchLists, WatchSheet } from './watch';

/** Fundamentals plan step 5b (W11): the symbol tile is the watch-list control, its mark and ticks from the lists. */
const COLUMNS: ColumnSpec[] = [{ key: 'name', label: 'Ticker', kind: 'text' }];
const ROWS: Row[] = [
  { id: 'AAPL', symbol: 'AAPL', cells: { name: 'Apple' } },
  { id: 'MSFT', symbol: 'MSFT', cells: { name: 'Microsoft' } },
];
const LISTS = {
  lists: [
    { id: 'core', name: 'Core', group: 'Your lists', count: 3, tickers: ['AAPL'] },
    { id: 'later', name: 'Later', group: 'Read by the jobs', count: 0, tickers: [] },
  ],
};

function answer(body: unknown) {
  return Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response);
}

function Harness({ fetchFn, onRow }: { fetchFn: typeof fetch; onRow: (id: string) => void }) {
  const watch = useWatchLists('fundamentals', fetchFn);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <>
      <DataTable
        columns={COLUMNS}
        rows={ROWS}
        caption="Quality-growth"
        onRowClick={onRow}
        listCount={watch.count}
        onOpenWatchLists={setOpen}
      />
      {open !== null && (
        <WatchSheet key={open} ticker={open} watch={watch} onClose={() => setOpen(null)} />
      )}
    </>
  );
}

function tile(container: HTMLElement, ticker: string) {
  return container.querySelector(`[aria-label="${ticker} — watch lists"]`) as HTMLElement;
}

describe('the watch-list tile (W11)', () => {
  it('wears the on-a-list mark only for a ticker on some list', async () => {
    const fetchFn = vi.fn(() => answer(LISTS)) as unknown as typeof fetch;
    const { container } = render(<Harness fetchFn={fetchFn} onRow={() => undefined} />);
    await waitFor(() => expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true'));
    expect(tile(container, 'MSFT').getAttribute('aria-pressed')).toBe('false');
    expect(fetchFn).toHaveBeenCalledWith('/api/v1/proxy/api/watchlists', { cache: 'no-store' });
  });

  it('opens the menu on a tap, ticked from the lists, and does not open the row', async () => {
    const onRow = vi.fn();
    const fetchFn = vi.fn(() => answer(LISTS)) as unknown as typeof fetch;
    const { container } = render(<Harness fetchFn={fetchFn} onRow={onRow} />);
    await waitFor(() => expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true'));
    expect(container.querySelector('[data-rc="watchlist-sheet"]')).toBeNull();
    fireEvent.click(tile(container, 'AAPL'));
    const items = [...container.querySelectorAll('[role="menuitemcheckbox"]')];
    expect(items.map((i) => [i.textContent?.replace('✓', ''), i.getAttribute('aria-checked')])).toEqual([
      ['Core3', 'true'],
      ['Later0', 'false'],
    ]);
    expect([...container.querySelectorAll('.rc-sheet-group')].map((g) => g.textContent)).toEqual(['Your lists', 'Read by the jobs']);
    expect(onRow).not.toHaveBeenCalled();
  });

  it('ticks a list only when the dashboard answers, and the mark follows', async () => {
    const fetchFn = vi.fn((url: string) =>
      answer(url.endsWith('/tick/MSFT') ? { ok: true, on: true } : LISTS),
    ) as unknown as typeof fetch;
    const { container } = render(<Harness fetchFn={fetchFn} onRow={() => undefined} />);
    await waitFor(() => expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true'));
    fireEvent.click(tile(container, 'MSFT'));
    const later = [...container.querySelectorAll('[role="menuitemcheckbox"]')][1] as HTMLElement;
    expect(later.getAttribute('aria-checked')).toBe('false');
    await act(async () => fireEvent.click(later));
    expect(fetchFn).toHaveBeenCalledWith(
      '/api/v1/proxy/api/watchlists/later/tick/MSFT',
      expect.objectContaining({
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-RC-Panel': 'fundamentals' },
        body: JSON.stringify({ on: true }),
      }),
    );
    await waitFor(() => expect(later.getAttribute('aria-checked')).toBe('true'));
    expect(later.textContent).toBe('✓Later1');
    expect(tile(container, 'MSFT').getAttribute('aria-pressed')).toBe('true');
  });

  it('leaves the ticks alone when the press is refused, and says so in the menu (contract §8)', async () => {
    const fetchFn = vi.fn((url: string) =>
      url.includes('/tick/')
        ? Promise.resolve({ ok: false, status: 409, json: () => Promise.resolve({ ok: false, error: 'the job owns this list' }) } as Response)
        : answer(LISTS),
    ) as unknown as typeof fetch;
    const { container } = render(<Harness fetchFn={fetchFn} onRow={() => undefined} />);
    await waitFor(() => expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true'));
    fireEvent.click(tile(container, 'AAPL'));
    const core = container.querySelector('[role="menuitemcheckbox"]') as HTMLElement;
    await act(async () => fireEvent.click(core));
    expect(core.getAttribute('aria-checked')).toBe('true');
    expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true');
    await waitFor(() => expect(container.querySelector('[data-rc="watch-refused"]')?.textContent).toBe('Not changed: the job owns this list'));
    expect(core.textContent).toBe('✓Corenot changed');
  });

  it('makes a new list with the name on it', async () => {
    let made = false;
    const fetchFn = vi.fn((url: string) => {
      if (url.endsWith('/new')) {
        made = true;
        return answer({ ok: true, list_id: 'fresh' });
      }
      if (url.includes('/tick/')) return answer({ ok: true, on: true });
      return answer({ lists: [...LISTS.lists, ...(made ? [{ id: 'fresh', name: 'Fresh', group: 'Your lists', count: 0, tickers: [] }] : [])] });
    }) as unknown as typeof fetch;
    const { container, getByRole } = render(<Harness fetchFn={fetchFn} onRow={() => undefined} />);
    await waitFor(() => expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true'));
    fireEvent.click(tile(container, 'MSFT'));
    fireEvent.click(getByRole('menuitem', { name: 'New list' }));
    fireEvent.change(getByRole('textbox', { name: 'New list name' }), { target: { value: ' Fresh ' } });
    await act(async () => fireEvent.click(getByRole('button', { name: 'Create' })));
    expect(fetchFn).toHaveBeenCalledWith('/api/v1/proxy/api/watchlists/new', expect.objectContaining({ body: JSON.stringify({ name: 'Fresh' }) }));
    await waitFor(() => expect(tile(container, 'MSFT').getAttribute('aria-pressed')).toBe('true'));
  });

  it('keeps a refused name in its box; a list made without the name on it says so, and the focus stays in the menu', async () => {
    let taken = true;
    const refuse = (error: string) => Promise.resolve({ ok: false, status: 409, json: () => Promise.resolve({ ok: false, error }) } as Response);
    const fetchFn = vi.fn((url: string) => {
      if (url.endsWith('/new')) return taken ? refuse('the name is taken') : answer({ ok: true, list_id: 'fresh' });
      return url.includes('/tick/') ? refuse('the list is full') : answer(LISTS);
    }) as unknown as typeof fetch;
    const { container, getByRole } = render(<Harness fetchFn={fetchFn} onRow={() => undefined} />);
    await waitFor(() => expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true'));
    fireEvent.click(tile(container, 'MSFT'));
    fireEvent.click(getByRole('menuitem', { name: 'New list' }));
    const box = getByRole('textbox', { name: 'New list name' }) as HTMLInputElement;
    const said = () => container.querySelector('[data-rc="watch-refused"]')?.textContent;
    fireEvent.change(box, { target: { value: 'Fresh' } });
    await act(async () => fireEvent.click(getByRole('button', { name: 'Create' })));
    await waitFor(() => expect(said()).toBe('Not made: the name is taken'));
    expect(box.isConnected && box.value).toBe('Fresh');
    taken = false;
    await act(async () => fireEvent.click(getByRole('button', { name: 'Create' })));
    await waitFor(() => expect(said()).toBe('“Fresh” was made, but MSFT could not be put on it: the list is full'));
    await waitFor(() => expect(document.activeElement).toBe(getByRole('menuitem', { name: 'New list' })));
  });

  it('drops the answer of an older read that arrives after a newer one', async () => {
    const waiting: ((r: Response) => void)[] = [];
    const fetchFn = (() => new Promise<Response>((done) => waiting.push(done))) as unknown as typeof fetch;
    const { result } = renderHook(() => useWatchLists('fundamentals', fetchFn));
    act(() => void result.current.reload());
    const send = (at: number, lists: unknown[]) => act(async () => waiting[at](await answer({ lists })));
    await send(1, LISTS.lists);
    await send(0, []);
    expect(result.current.count('AAPL')).toBe(1);
  });

  it("a row's list sheet leads to the company's page, and on that page has no such row (#1238)", async () => {
    window.history.replaceState(null, '', '/?view=board&board=module_leaps');
    const { container } = render(<Harness fetchFn={vi.fn(() => answer(LISTS)) as unknown as typeof fetch} onRow={() => undefined} />);
    await waitFor(() => expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true'));
    fireEvent.click(tile(container, 'AAPL'));
    const row = () => [...container.querySelectorAll('.rc-sheet-row')].find((e) => e.textContent?.includes('Ticker page')) as HTMLElement | undefined;
    fireEvent.click(row()!);
    expect(window.location.search).toBe('?view=ticker&ticker=AAPL');
    fireEvent.click(tile(container, 'AAPL'));
    if (container.querySelector('.rc-sheet-row') === null) fireEvent.click(tile(container, 'AAPL'));
    expect(container.querySelector('.rc-sheet-row')).not.toBeNull();
    expect(row()).toBeUndefined();
    window.history.replaceState(null, '', '/');
  });

  it("keeps v1's keys: opens on the first list, arrows walk, Escape closes and gives the focus back, a click outside closes", async () => {
    const fetchFn = vi.fn(() => answer(LISTS)) as unknown as typeof fetch;
    const { container } = render(<Harness fetchFn={fetchFn} onRow={() => undefined} />);
    await waitFor(() => expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true'));
    const open = () => {
      tile(container, 'AAPL').focus();
      fireEvent.click(tile(container, 'AAPL'));
    };
    const press = (key: string) => fireEvent.keyDown(document.activeElement as Element, { key });
    const sheet = () => container.querySelector('[data-rc="watchlist-sheet"]');
    open();
    expect(document.activeElement?.textContent).toContain('Core');
    press('ArrowDown');
    expect(document.activeElement?.textContent).toContain('Later');
    press('End');
    expect(document.activeElement?.textContent).toContain('Open Watch lists');
    press('ArrowDown');
    expect(document.activeElement?.textContent).toContain('Core');
    press('Escape');
    expect(sheet()).toBeNull();
    expect(document.activeElement).toBe(tile(container, 'AAPL'));
    open();
    fireEvent.mouseDown(document.body);
    expect(sheet()).toBeNull();
  });

  it('says a failed read in the menu, and reads again when it opens (v1 #2130)', async () => {
    let up = false;
    const fetchFn = vi.fn(() => (up ? answer(LISTS) : Promise.reject(new Error('down')))) as unknown as typeof fetch;
    const { container } = render(<Harness fetchFn={fetchFn} onRow={() => undefined} />);
    await act(async () => undefined);
    await act(async () => fireEvent.click(tile(container, 'AAPL')));
    expect(container.querySelector('.rc-sheet-empty')?.textContent).toBe('The lists could not be read. Close and open this menu to try again.');
    fireEvent.mouseDown(document.body);
    up = true;
    await act(async () => fireEvent.click(tile(container, 'AAPL')));
    await waitFor(() => expect(container.querySelectorAll('[role="menuitemcheckbox"]')).toHaveLength(2));
  });

  it("names the board as v1 does", () => {
    expect(panelName('module_value_chain')).toBe('value_chain');
  });
});
