/** @vitest-environment jsdom */
import { act, fireEvent, render, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';

import type { ColumnSpec, Row } from '../board/envelope';
import { DataTable } from '../components';
import { LISTS_IN_V1, useWatchLists, WatchSheet } from './watch';

/** Fundamentals plan step 5b (W11): the symbol tile is the watch-list control, its mark and ticks from the lists. */
const COLUMNS: ColumnSpec[] = [{ key: 'name', label: 'Ticker', kind: 'text' }];
const ROWS: Row[] = [
  { id: 'AAPL', symbol: 'AAPL', cells: { name: 'Apple' } },
  { id: 'MSFT', symbol: 'MSFT', cells: { name: 'Microsoft' } },
];
const LISTS = {
  lists: [
    { id: 'core', name: 'Core', tickers: ['AAPL'] },
    { id: 'later', name: 'Later', tickers: [] },
  ],
};

function answer(body: unknown) {
  return Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response);
}

function Harness({ fetchFn, onRow }: { fetchFn: typeof fetch; onRow: (id: string) => void }) {
  const watch = useWatchLists(fetchFn);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <>
      <DataTable
        columns={COLUMNS}
        rows={ROWS}
        caption="Quality-growth"
        onRowClick={onRow}
        onList={(t) => watch.held.has(t)}
        onOpenWatchLists={setOpen}
      />
      {open !== null && (
        <WatchSheet ticker={open} lists={watch.lists} onToggle={watch.toggle} refused={watch.refused} onClose={() => setOpen(null)} />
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
      ['Core', 'true'],
      ['Later', 'false'],
    ]);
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
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ on: true }) }),
    );
    await waitFor(() => expect(later.getAttribute('aria-checked')).toBe('true'));
    expect(tile(container, 'MSFT').getAttribute('aria-pressed')).toBe('true');
  });

  it('leaves the ticks alone when the press is refused, and says so in the menu (contract §8)', async () => {
    const fetchFn = vi.fn((url: string) =>
      url.includes('/tick/') ? Promise.resolve({ ok: false } as Response) : answer(LISTS),
    ) as unknown as typeof fetch;
    const { container } = render(<Harness fetchFn={fetchFn} onRow={() => undefined} />);
    await waitFor(() => expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true'));
    fireEvent.click(tile(container, 'AAPL'));
    const core = container.querySelector('[role="menuitemcheckbox"]') as HTMLElement;
    await act(async () => fireEvent.click(core));
    expect(core.getAttribute('aria-checked')).toBe('true');
    expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true');
    await waitFor(() => expect(container.querySelector('[data-rc="watch-refused"]')?.textContent).toBe(LISTS_IN_V1));
  });

  it('says where lists are edited on + New list, instead of closing silently', async () => {
    const fetchFn = vi.fn(() => answer(LISTS)) as unknown as typeof fetch;
    const { container } = render(<Harness fetchFn={fetchFn} onRow={() => undefined} />);
    await waitFor(() => expect(tile(container, 'AAPL').getAttribute('aria-pressed')).toBe('true'));
    fireEvent.click(tile(container, 'AAPL'));
    expect(container.querySelector('[data-rc="watch-refused"]')).toBeNull();
    fireEvent.click(container.querySelector('[data-new="true"]') as HTMLElement);
    expect(container.querySelector('[data-rc="watchlist-sheet"]')).toBeTruthy();
    expect(container.querySelector('[data-rc="watch-refused"]')?.textContent).toBe(LISTS_IN_V1);
  });
});
