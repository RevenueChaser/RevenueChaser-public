/** @vitest-environment jsdom */
import { act, createEvent, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { ColumnSpec, Row } from '../board/envelope';
import { ROW_PX } from '../theme/density';
import { DataTable, RowCard } from './index';

/** Contract §11 is the section a dense board breaks first. These are its rules, over rendered output. */
const COLUMNS: ColumnSpec[] = [
  { key: 'name', label: 'Name', kind: 'text', detailKey: 'exchange' },
  { key: 'quote', label: 'Price', kind: 'price', symbol: '$' },
  { key: 'mcap', label: 'Market cap', kind: 'currency', symbol: '$' },
  { key: 'volume', label: 'Volume', kind: 'number' },
];

const ROWS: Row[] = [
  {
    id: 'aapl',
    symbol: 'AAPL',
    cells: { name: 'Apple', exchange: 'NASDAQ', quote: { price: 184.23, d1: 0.84, w1: -1.21 }, mcap: 2.87e12, volume: 54_120_000 },
  },
  {
    id: 'spy',
    symbol: 'SPY',
    etf: true,
    cells: { name: 'SPDR S&P 500', exchange: 'NYSE ARCA', quote: { price: 551.4, d1: 0.21, w1: 0.96 }, mcap: 5.4e11, volume: 72_400_000 },
  },
  {
    id: 'isrg',
    symbol: 'ISRG',
    partial: ['volume'],
    cells: { name: 'Intuitive Surgical', exchange: 'NASDAQ', quote: { price: 398.11, d1: 1.42, w1: null }, mcap: 1.4e11, volume: null },
  },
];

function rowOrder(container: HTMLElement): string[] {
  return [...container.querySelectorAll('.rc-tr:not(.rc-tr-head)')].map(
    (row) => row.querySelector('.rc-td-figure')?.textContent?.trim() ?? '',
  );
}

describe('the data table', () => {
  it('draws one grid on the parent, so a row never sizes its own cells', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    const grid = container.querySelector('.rc-table-grid') as HTMLElement;
    // The symbol column plus one track per column: the tracks live on the grid, not on each row.
    expect(grid.style.gridTemplateColumns.split(' ').length).toBe(COLUMNS.length + 1);
    // Only the price column gives up no width when the pane is narrow.
    expect(grid.style.gridTemplateColumns).toBe('max-content minmax(0,max-content) minmax(max-content,max-content) minmax(0,max-content) minmax(0,max-content)');
    // No row carries tracks of its own: the stylesheet gives every row `grid-template-columns: subgrid`.
    for (const row of container.querySelectorAll('.rc-tr')) {
      expect((row as HTMLElement).style.gridTemplateColumns).toBe('');
    }
  });

  it('leaves a missing value as "—" in its own place rather than dropping the row', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    expect(container.querySelectorAll('.rc-tr:not(.rc-tr-head)')).toHaveLength(3);
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
  });

  it('aligns a cell by its place: first left, middle centred, last right', () => {
    // CONTRACT §11 wins over the visual spec's right-aligned numbers (plan W9): place, not kind, sets alignment.
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    const cells = [...(container.querySelector('.rc-tr:not(.rc-tr-head)') as HTMLElement).querySelectorAll('.rc-td')];
    // The symbol tile's own cell first, then one per column.
    expect(cells.slice(1).map((cell) => cell.getAttribute('data-align'))).toEqual(['left', 'center', 'center', 'right']);
  });

  it('marks a stale or partial cell where the number is, not only in a note elsewhere', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    expect(container.querySelectorAll('.rc-td[data-partial="true"]')).toHaveLength(1);
  });

  it('stacks the price with 1D and 1W under it, split by one muted divider', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    const cell = container.querySelector('[data-rc="price-cell"]') as HTMLElement;
    expect(cell.querySelector('.rc-price-value')?.textContent).toBe('$184.23');
    expect(cell.querySelector('.rc-price-d1')?.textContent).toBe('+0.84%');
    expect(cell.querySelector('.rc-price-w1')?.textContent).toBe('-1.21%');
    expect(cell.querySelectorAll('.rc-price-split')).toHaveLength(1);
    // The 1D / 1W pair carries no label on the row; the header says the names once.
    expect(cell.textContent).not.toContain('1D');
  });

  it('gives the price header its two lines and a sort target per figure', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    expect(screen.getByRole('button', { name: 'Sort by 1D' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Sort by 1W' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Sort by Price' })).toBeTruthy();
    expect(container.querySelectorAll('[data-rc="column-sort"] .rc-th-split')).toHaveLength(1);
  });

  it('sorts descending on the first tap, reverses on the second, and sinks the missing value both ways', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    const header = screen.getByRole('button', { name: 'Sort by Volume' });

    fireEvent.click(header);
    expect(rowOrder(container)).toEqual(['SPDR S&P 500', 'Apple', 'Intuitive Surg…']);
    expect(header.querySelector('.rc-th-caret')?.textContent).toBe('▾');

    fireEvent.click(header);
    expect(rowOrder(container)).toEqual(['Apple', 'SPDR S&P 500', 'Intuitive Surg…']);
    expect(header.querySelector('.rc-th-caret')?.textContent).toBe('▴');
  });

  it('keeps the whole text of a cut cell as its title, and gives an uncut cell none (#1851)', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    const figures = [...container.querySelectorAll('.rc-td-figure')] as HTMLElement[];
    const cut = figures.find((figure) => figure.textContent?.trim().startsWith('Intuitive Surg…'));
    expect(cut?.getAttribute('title')).toBe('Intuitive Surgical');
    const whole = figures.find((figure) => figure.textContent?.trim().startsWith('Apple'));
    expect(whole?.hasAttribute('title')).toBe(false);
  });

  it('prints a name whole where its column says so, and keeps it as the title for a narrow pane (VD2)', () => {
    const columns = COLUMNS.map((column) => (column.key === 'name' ? { ...column, whole: true } : column));
    const { container } = render(<DataTable columns={columns} rows={ROWS} caption="Quotes" />);
    const name = ([...container.querySelectorAll('.rc-td-figure')] as HTMLElement[]).find((figure) => figure.textContent?.trim() === 'Intuitive Surgical');
    expect(name?.getAttribute('title')).toBe('Intuitive Surgical');
  });

  it('gives a caret to the active column only', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sort by Volume' }));
    const carets = [...container.querySelectorAll('.rc-th-caret')].map((caret) => caret.textContent);
    expect(carets.filter((caret) => caret !== '')).toHaveLength(1);
  });

  it('sorts on a stacked figure of its own', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sort by 1D' }));
    expect(rowOrder(container)).toEqual(['Intuitive Surg…', 'Apple', 'SPDR S&P 500']);
  });

  it('keeps every cell in its column when the rows reorder', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    const before = [...container.querySelectorAll('.rc-tr:not(.rc-tr-head)')][0].querySelectorAll('.rc-td').length;
    fireEvent.click(screen.getByRole('button', { name: 'Sort by Volume' }));
    const after = [...container.querySelectorAll('.rc-tr:not(.rc-tr-head)')][0].querySelectorAll('.rc-td').length;
    expect(after).toBe(before);
  });

  it('puts the watch-list control left of the ticker, as the symbol tile', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    const first = container.querySelector('.rc-tr:not(.rc-tr-head)') as HTMLElement;
    expect(first.firstElementChild?.querySelector('[data-rc="symbol-tile"]')).toBeTruthy();
    // No separate bookmark box exists in v2 (contract §9.1).
    expect(container.querySelector('[data-rc="bookmark"]')).toBeNull();
  });

  it('draws an ETF as a pill and a share as a square', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    expect(container.querySelectorAll('.rc-symbol-tile[data-etf="true"]')).toHaveLength(1);
    expect(container.querySelectorAll('.rc-symbol-tile[data-etf="false"]')).toHaveLength(2);
  });

  it('writes a long value as figure · detail, the detail on its own muted line', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" />);
    expect(container.querySelector('.rc-td-detail')?.textContent).toBe('NASDAQ');
  });

  it('names the period in the caption, because one table is one period', () => {
    render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes — 2026Q3" />);
    expect(screen.getByText('Quotes — 2026Q3')).toBeTruthy();
  });
});

describe('the row card, which is what a table becomes instead of scrolling sideways', () => {
  it('carries the first column as its title and the rest as lines', () => {
    const { container } = render(<RowCard columns={COLUMNS} row={ROWS[0]} />);
    expect(container.querySelector('.rc-row-card-title')?.textContent).toBe('Apple');
    expect(container.querySelectorAll('.rc-row-card-line')).toHaveLength(COLUMNS.length - 1);
    expect(container.querySelector('[data-rc="symbol-tile"]')).toBeTruthy();
  });
});

describe('the price cell keeps a missing value empty (contract §11)', () => {
  const cols: ColumnSpec[] = [
    { key: 'name', label: 'Name', kind: 'text' },
    { key: 'quote', label: 'Price', kind: 'price', symbol: '$', precision: 2 },
  ];
  const cell = (quote: Row['cells'][string]) =>
    render(<DataTable columns={cols} rows={[{ id: 'x', cells: { name: 'X', quote } }]} caption="Q" />).container;

  it('draws nothing when price, 1D and 1W are all missing', () => {
    const c = cell({ price: null, d1: null, w1: null });
    expect(c.querySelector('[data-rc="price-cell"]')).toBeNull();
    expect(c.textContent).not.toContain('—');
  });

  it('leaves out the 1D | 1W line when neither horizon is known', () => {
    const c = cell({ price: 56, d1: null, w1: null });
    expect(c.querySelector('.rc-price-value')?.textContent).toBe('$56.00');
    expect(c.querySelector('.rc-price-changes')).toBeNull();
  });

  it('shows — for a missing price beside a known move (FU12)', () => {
    expect(cell({ price: null, d1: 1, w1: null }).querySelector('.rc-price')?.textContent).toBe('—+1.00%|—');
  });

  it("uses the column's precision under $1, as the APK does", () => {
    expect(cell({ price: 0.8765, d1: -0.4, w1: 2.1 }).querySelector('.rc-price-value')?.textContent).toBe('$0.88');
  });
});

describe("the row card keeps what the table row says (the web's 412 px list and the detail rail)", () => {
  it('draws each second line, the partial mark and the muted pool row', () => {
    const columns: ColumnSpec[] = [
      { key: 'ticker', label: 'Ticker', kind: 'text', detailKey: 'name' },
      { key: 'mcap', label: 'Mkt cap', kind: 'currency', symbol: '$', detailKey: '_adr' },
      { key: 'status', label: 'Status', kind: 'text', detailKey: '_reasons' },
    ];
    const row: Row = {
      id: 'TSM', symbol: 'TSM', muted: true, partial: ['mcap'],
      cells: { ticker: 'TSM', name: 'Taiwan Semiconductor', mcap: 1e12, _adr: '⚠ ADR', status: 'Pool', _reasons: 'one-off' },
    };
    const { container } = render(<RowCard columns={columns} row={row} />);
    expect([...container.querySelectorAll('.rc-td-detail')].map((d) => d.textContent)).toEqual(['Taiwan Semiconductor', '⚠ ADR', 'one-off']);
    expect(container.querySelector('[data-rc="row-card"]')?.getAttribute('data-muted')).toBe('true');
    expect(container.querySelector('.rc-row-card-line[data-partial="true"] dt')?.textContent).toBe('Mkt cap');
  });
});

describe('the windowed list (plan rule R4: over 200 rows only the rows on screen are drawn)', () => {
  function many(count: number): Row[] {
    return Array.from({ length: count }, (_, i) => ({ id: `r${i}`, symbol: `T${i}`, cells: { name: `Name ${i}`, quote: null, mcap: i, volume: i } }));
  }
  function bodyRows(container: HTMLElement) {
    return container.querySelectorAll('.rc-tr:not(.rc-tr-head)');
  }

  it('draws every row at 200', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={many(200)} caption="Quotes" />);
    expect(bodyRows(container)).toHaveLength(200);
    expect(container.querySelector('.rc-tr-spacer')).toBeNull();
  });

  it('draws a slice above 200, and the spacers stand for every row left out at the Normal step (36 px, #2187)', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={many(500)} caption="Quotes" />);
    const drawn = bodyRows(container).length;
    expect(drawn).toBeGreaterThan(0);
    expect(drawn).toBeLessThan(100);
    const spacers = [...container.querySelectorAll<HTMLElement>('.rc-tr-spacer')].map((s) => parseFloat(s.style.height));
    expect(spacers).toHaveLength(2);
    expect(drawn + (spacers[0] + spacers[1]) / ROW_PX.normal).toBe(500);
    expect(container.querySelector('[data-rc="table"]')?.getAttribute('data-windowed')).toBe('true');
  });

  it('sizes the tracks from the widest cell of the whole list, not only the rows drawn', () => {
    const rows = many(500);
    rows[499] = { ...rows[499], cells: { ...rows[499].cells, name: 'A long name far below the slice' } };
    const { container } = render(<DataTable columns={COLUMNS} rows={rows} caption="Quotes" />);
    const sizer = container.querySelector('[data-rc="table-sizer"]') as HTMLElement;
    expect(sizer.getAttribute('aria-hidden')).toBe('true');
    expect(sizer.textContent).toContain('A long name fa…');   // drawn as every cell is: clamped to 15 (CONTRACT §11)
    expect(bodyRows(container)[0].textContent).not.toContain('A long name');
  });

  it('sizes the price column by its widest moves, not by its longest price: "+17.7…" (Dell measure, 23 Dec 2026)', () => {
    const rows = many(500).map((row) => ({ ...row, cells: { ...row.cells, quote: { price: 1912.59, d1: 0.1, w1: 0.2 } } }));
    rows[400].cells.quote = { price: 11.25, d1: 9.2, w1: -119.6 };
    rows[401].cells.quote = { price: 11.25, d1: 9.2, w1: 119.6 };
    const { container } = render(<DataTable columns={COLUMNS} rows={rows} caption="Quotes" />);
    expect(container.querySelector('[data-rc="table-sizer"] .rc-price-w1')?.textContent).toBe('+119.60%');
  });

  it('sizes a chip column by the words on the chip, not by the number it sorts by', () => {
    const chip = (row: Row) => (row.id === many(500)[400].id ? 'Q 6/7 of 7 known' : 'Q 7/7');
    const { container } = render(
      <DataTable
        columns={COLUMNS}
        rows={many(500)}
        caption="Quotes"
        renderCell={(column, row) => (column.key === 'volume' ? <b>{chip(row)}</b> : undefined)}
        drawnText={(column, row) => (column.key === 'volume' ? chip(row) : undefined)}
      />,
    );
    expect(container.querySelector('[data-rc="table-sizer"] b')?.textContent).toBe('Q 6/7 of 7 known');
  });

  it('keeps the head and its sort on a windowed list', () => {
    const { container } = render(<DataTable columns={COLUMNS} rows={many(500)} caption="Quotes" />);
    expect(container.querySelectorAll('.rc-tr-head [role="columnheader"]')).toHaveLength(COLUMNS.length + 1);
  });

  it('on a phone, a list above 200 mounts its first cards only, and the rest as its end nears the screen', () => {
    const phone = { matches: true, addEventListener: () => undefined, removeEventListener: () => undefined } as unknown as MediaQueryList;
    const media = vi.spyOn(window, 'matchMedia').mockReturnValue(phone);
    const far = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ top: 100_000 } as DOMRect);
    try {
      const { container, unmount } = render(<DataTable columns={COLUMNS} rows={many(500)} caption="Quotes" />);
      expect(container.querySelectorAll('[data-rc="row-card"]')).toHaveLength(60);
      unmount();
      far.mockReturnValue({ top: 0 } as DOMRect); // the end on screen: cards mount until the list is whole
      const near = render(<DataTable columns={COLUMNS} rows={many(500)} caption="Quotes" />).container;
      expect(near.querySelectorAll('[data-rc="row-card"]')).toHaveLength(500);
      expect(near.querySelector('[data-rc="cards-end"]')).toBeNull();
    } finally {
      far.mockRestore();
      media.mockRestore();
    }
  });

  it('scrolled past the end of the list, the spacers still stand for exactly the list, never more', () => {
    // The top spacer 50,000 px above the viewport: far below the 500 rows' 22,000 px.
    const spy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ top: -50_000 } as DOMRect);
    try {
      const { container } = render(<DataTable columns={COLUMNS} rows={many(500)} caption="Quotes" />);
      const spacers = [...container.querySelectorAll<HTMLElement>('.rc-tr-spacer')].map((s) => parseFloat(s.style.height));
      expect(spacers[0]).toBeLessThanOrEqual(500 * 44);
      expect(spacers[1]).toBeGreaterThanOrEqual(0);
      expect(bodyRows(container).length + (spacers[0] + spacers[1]) / ROW_PX.normal).toBe(500);
    } finally {
      spy.mockRestore();
    }
  });

  it('draws only the rows that come on screen as the page scrolls, and all of them again when the table changes (#1791)', async () => {
    const spy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ top: 0 } as DOMRect);
    try {
      const drawn: string[] = [];
      const rows = many(500);
      const table = (word: string) => (
        <DataTable
          columns={COLUMNS}
          rows={rows}
          caption="Quotes"
          renderCell={(column, row) => {
            if (column.key !== 'volume') return undefined;
            drawn.push(row.id);
            return <b>{word}</b>;
          }}
        />
      );
      const { container, rerender } = render(table('old'));
      const scrollTo = (row: number) =>
        act(async () => {
          spy.mockReturnValue({ top: -row * ROW_PX.normal } as DOMRect);
          fireEvent.scroll(window);
          await new Promise((done) => requestAnimationFrame(done));
        });
      await scrollTo(100); // past the 60 rows of the first drawing
      const shown = [...bodyRows(container)].map((row) => row.textContent ?? '');
      expect(shown[0]).toContain('Name 92'); // 8 rows are kept above the screen
      drawn.length = 0;
      await scrollTo(101);
      expect(drawn).toEqual([`r${92 + shown.length}`]);
      expect(bodyRows(container)[0].textContent).toContain('Name 93');
      rerender(table('new'));
      expect([...container.querySelectorAll('.rc-tr b')].map((b) => b.textContent)).toEqual(Array(bodyRows(container).length).fill('new'));
    } finally {
      spy.mockRestore();
    }
  });

  it('cuts a long grouped table to the screen only when its rows are even, with no header and nothing to drag (#1791)', () => {
    const rows = many(500).map((row, i) => ({ ...row, group: i % 2 ? 'b' : 'a' }));
    const bare = [{ key: 'a', label: '' }, { key: 'b', label: '' }];
    const count = (more: object) => {
      const { container, unmount } = render(<DataTable columns={COLUMNS} rows={rows} groups={bare} caption="Watch list" {...more} />);
      const texts = [...bodyRows(container)].map((row) => row.textContent ?? '');
      unmount();
      return texts;
    };
    const cut = count({ evenRows: true });
    expect(cut.length).toBeLessThan(100);
    expect(cut[1]).toContain('Name 2'); // the first group's rows first, as in the whole table
    expect(count({})).toHaveLength(500);
    expect(count({ evenRows: true, groups: [{ key: 'a', label: 'Chips' }, bare[1]] })).toHaveLength(501);
    expect(count({ evenRows: true, onMove: () => undefined })).toHaveLength(500);
    expect(count({ evenRows: true, onMoveGroup: () => undefined })).toHaveLength(500);
  });
});

describe('a grouped table (the Watch lists board, avo 12 Dec 2026)', () => {
  const cols: ColumnSpec[] = [
    { key: 'sym', label: 'Symbol', kind: 'text' },
    { key: 'chg', label: 'Chg', kind: 'number' },
  ];
  const rows: Row[] = [
    { id: 'a', group: 'Core', cells: { sym: 'AAA', chg: 1 } },
    { id: 'b', group: 'Core', cells: { sym: 'BBB', chg: 3 } },
    { id: 'c', group: 'Later', cells: { sym: 'CCC', chg: 9 } },
  ];
  const order = () => screen.getAllByRole('row').map((r) => r.textContent ?? '');

  it('draws each group under its header, an empty one too, sorts within a group only, and folds a group by its header', () => {
    const groups = [
      { key: 'Core', label: 'Core' },
      { key: 'Later', label: 'Later' },
      { key: 'Empty', label: 'Empty' },
    ];
    render(<DataTable columns={cols} rows={rows} groups={groups} caption="Watch list" sort={{ key: 'chg', direction: 'desc' }} />);
    expect(order().slice(1)).toEqual(['▾Core2', 'BBB3', 'AAA1', '▾Later1', 'CCC9', '▾Empty0']);
    fireEvent.click(screen.getByRole('button', { name: /Core/ }));
    expect(order().slice(1)).toEqual(['▸Core2', '▾Later1', 'CCC9', '▾Empty0']);
  });

  it('a table in its own hand order: a third press gives that order back with the grips, and Shift sorts by a second column', () => {
    const tied: Row[] = [
      { id: 'a', group: 'Core', cells: { sym: 'BBB', chg: 1 } },
      { id: 'b', group: 'Core', cells: { sym: 'AAA', chg: 3 } },
      { id: 'c', group: 'Core', cells: { sym: 'CCC', chg: 3 } },
    ];
    const names = () => order().slice(2).map((text) => /[A-Z]{3}/.exec(text)?.[0]);
    const grips = () => screen.queryAllByRole('button', { name: /^Move / }).length;
    render(<DataTable columns={cols} rows={tied} groups={[{ key: 'Core', label: 'Core' }]} caption="Watch list" onMove={() => undefined} />);
    expect([names(), grips()]).toEqual([['BBB', 'AAA', 'CCC'], 3]);
    const symbol = screen.getByRole('button', { name: 'Sort by Symbol' });
    fireEvent.click(symbol);
    expect([names(), grips()]).toEqual([['AAA', 'BBB', 'CCC'], 0]); // the names run A to Z first
    fireEvent.click(symbol);
    expect(names()).toEqual(['CCC', 'BBB', 'AAA']);
    fireEvent.click(symbol);
    expect([names(), grips()]).toEqual([['BBB', 'AAA', 'CCC'], 3]);

    fireEvent.click(screen.getByRole('button', { name: 'Sort by Chg' }));
    expect(names()).toEqual(['AAA', 'CCC', 'BBB']);
    fireEvent.click(symbol, { shiftKey: true });
    fireEvent.click(symbol, { shiftKey: true });
    expect(names()).toEqual(['CCC', 'AAA', 'BBB']);
    expect(screen.getAllByRole('columnheader').map((h) => h.getAttribute('aria-sort'))).toEqual([null, 'descending', 'descending']);
    expect(symbol.textContent).toContain('2');
    // A screen reader hears which column comes first, not only which way each one runs (#2690).
    expect(screen.getByRole('button', { name: 'Sort by Chg, sorts first' })).toBeTruthy();
    expect(symbol.getAttribute('aria-label')).toBe('Sort by Symbol, sorts second');
  });

  it('starts another column set unsorted and keeps the folds', () => {
    const groups = [{ key: 'Core', label: 'Core' }, { key: 'Later', label: 'Later' }];
    const table = (columns: ColumnSpec[]) => <DataTable columns={columns} rows={rows} groups={groups} caption="Watch list" />;
    const { rerender } = render(table(cols));
    fireEvent.click(screen.getByRole('button', { name: /Later/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Sort by Chg' }));
    expect(order().slice(1)).toEqual(['▾Core2', 'BBB3', 'AAA1', '▸Later1']);
    rerender(table([cols[0], { key: 'rsi', label: 'RSI', kind: 'number' }]));
    expect(order().slice(1)).toEqual(['▾Core2', 'AAA—', 'BBB—', '▸Later1']);
  });

  it('moves by the grip only: above or below the row or the header it is dropped on, and a group last', () => {
    const groups = [{ key: 'Core', label: 'Core' }, { key: 'Later', label: 'Later' }, { key: 'Empty', label: 'Empty' }];
    const moved: unknown[][] = [];
    render(
      <DataTable
        columns={cols}
        rows={rows}
        groups={groups}
        caption="Watch list"
        onMove={(...to) => moved.push(['row', ...to])}
        onMoveGroup={(...to) => moved.push(['group', ...to])}
      />,
    );
    // jsdom lays nothing out: every box is 0 px high at 0, so a pointer at 1 is in the lower half and at 0 in the upper.
    const drop = (grip: HTMLElement, on: string, half: 'upper' | 'lower') => {
      const dataTransfer = { setData: () => undefined, effectAllowed: '' };
      const target = screen.getAllByRole('row').find((r) => r.textContent?.includes(on))!;
      fireEvent.dragStart(grip, { dataTransfer });
      const line = [];
      for (const event of [createEvent.dragOver(target, { dataTransfer }), createEvent.drop(target, { dataTransfer })]) {
        Object.defineProperty(event, 'clientY', { value: half === 'lower' ? 1 : 0 });
        fireEvent(target, event);
        line.push(target.getAttribute('data-drop'));
      }
      fireEvent.dragEnd(grip);
      return line[0];
    };
    const row = (index: number) => screen.getByRole('button', { name: `Move ${['AAA', 'BBB', 'CCC'][index]}` });
    const group = (name: string) => screen.getByRole('button', { name: `Move ${name}` });
    expect(screen.getAllByRole('row').some((r) => r.getAttribute('draggable') === 'true')).toBe(false);

    expect(drop(row(2), 'AAA', 'upper')).toBe('above');
    expect(drop(row(2), 'AAA', 'lower')).toBe('below');
    drop(row(0), 'BBB', 'lower');
    drop(row(0), 'Later', 'upper');
    drop(row(0), 'Later', 'lower');
    drop(row(0), 'Empty', 'lower');
    drop(row(0), 'AAA', 'lower');
    expect(moved.splice(0)).toEqual([
      ['row', 'c', 'Core', 'a'],
      ['row', 'c', 'Core', 'b'],
      ['row', 'a', 'Core', null],
      ['row', 'a', 'Core', null],
      ['row', 'a', 'Later', 'c'],
      ['row', 'a', 'Empty', null],
    ]); // a row dropped on itself goes nowhere

    drop(group('Core'), 'Empty', 'lower');
    drop(group('Core'), 'CCC', 'upper');
    drop(group('Empty'), 'Core', 'upper');
    drop(group('Core'), 'BBB', 'lower');
    expect(moved).toEqual([
      ['group', 'Core', null],
      ['group', 'Core', 'Empty'],
      ['group', 'Empty', 'Core'],
    ]);
  });

  it('a group dropped on the rows of a group without a header stands before the header drawn next (#2690)', () => {
    const groups = [{ key: 'Core', label: 'Core' }, { key: 'none', label: '' }, { key: 'Later', label: 'Later' }, { key: 'Last', label: 'Last' }];
    const moved: unknown[][] = [];
    render(<DataTable columns={cols} rows={[rows[0], { ...rows[1], group: 'none' }, rows[2]]} groups={groups} caption="Watch list" onMoveGroup={(...to) => moved.push(to)} />);
    const dataTransfer = { setData: () => undefined, effectAllowed: '' };
    fireEvent.dragStart(screen.getByRole('button', { name: 'Move Last' }), { dataTransfer });
    fireEvent.drop(screen.getAllByRole('row').find((r) => r.textContent?.includes('BBB'))!, { dataTransfer });
    expect(moved).toEqual([['Last', 'Later']]);
  });

  it('the arrow keys on a grip move a row or a group one place, on into the next group, and never past the ends (#2690)', () => {
    const groups = [{ key: 'Core', label: 'Core' }, { key: 'Later', label: 'Later' }, { key: 'Empty', label: 'Empty' }];
    const moved: unknown[][] = [];
    render(
      <DataTable
        columns={cols} rows={rows} groups={groups} caption="Watch list"
        onMove={(...to) => moved.push(['row', ...to])} onMoveGroup={(...to) => moved.push(['group', ...to])}
      />,
    );
    const press = (name: string, key: string) => fireEvent.keyDown(screen.getByRole('button', { name: `Move ${name}` }), { key });
    press('AAA', 'ArrowUp');
    press('AAA', 'ArrowDown');
    press('BBB', 'ArrowUp');
    press('BBB', 'ArrowDown');
    press('CCC', 'ArrowUp');
    press('CCC', 'ArrowDown');
    press('CCC', 'Enter');
    expect(moved.splice(0)).toEqual([
      ['row', 'a', 'Core', null],
      ['row', 'b', 'Core', 'a'],
      ['row', 'b', 'Later', 'c'],
      ['row', 'c', 'Core', null],
      ['row', 'c', 'Empty', null],
    ]);
    press('Core', 'ArrowUp');
    press('Core', 'ArrowDown');
    press('Later', 'ArrowDown');
    press('Empty', 'ArrowUp');
    press('Empty', 'ArrowDown');
    expect(moved).toEqual([['group', 'Core', 'Empty'], ['group', 'Later', null], ['group', 'Empty', 'Later']]);
  });

  it('keeps the focus on the grip of a row that a move drew again under another id (#2690)', () => {
    const groups = [{ key: 'Core', label: 'Core' }, { key: 'Later', label: 'Later' }];
    const table = (now: Row[]) => <DataTable columns={cols} rows={now} groups={groups} caption="Watch list" onMove={() => undefined} />;
    const { rerender } = render(table(rows));
    const grip = (name: string) => screen.getByRole('button', { name: `Move ${name}` });
    grip('BBB').focus();
    fireEvent.keyDown(grip('BBB'), { key: 'ArrowDown' });
    rerender(table([...rows])); // drawn once more while the move is being saved
    expect(document.activeElement).toBe(grip('BBB'));
    rerender(table([rows[0], { ...rows[1], id: 'b2', group: 'Later' }, rows[2]]));
    expect(document.activeElement).toBe(grip('BBB'));
    // A press elsewhere lets go of it.
    fireEvent.pointerDown(document.body);
    grip('BBB').blur();
    rerender(table(rows));
    expect(document.activeElement).toBe(document.body);
  });
});

describe('a second figure under a column (contract §11)', () => {
  it('has its own sort target, named in full, and leaves the column its own', () => {
    const sorted = vi.fn();
    const columns: ColumnSpec[] = [COLUMNS[0], { ...COLUMNS[3], subSort: { key: 'change', label: 'Δ%', about: 'Volume Δ%' } }];
    render(<DataTable columns={columns} rows={ROWS} caption="Quotes" sort={null} onSortChange={sorted} />);
    expect(screen.getByRole('button', { name: 'Sort by Volume Δ%' }).textContent).toContain('Δ%');
    fireEvent.click(screen.getByRole('button', { name: 'Sort by Volume Δ%' }));
    fireEvent.click(screen.getByRole('button', { name: 'Sort by Volume' }));
    expect(sorted.mock.calls.map(([to]) => to)).toEqual([{ key: 'change', direction: 'desc' }, { key: 'volume', direction: 'desc' }]);
  });

  it('wears the caret while the list is ranked by it, and the column says so', () => {
    const columns: ColumnSpec[] = [COLUMNS[0], { ...COLUMNS[3], subSort: { key: 'change', label: 'Δ%', about: 'Volume Δ%' } }];
    render(<DataTable columns={columns} rows={ROWS} caption="Quotes" sort={{ key: 'change', direction: 'desc' }} onSortChange={() => undefined} />);
    const caret = (name: string) => screen.getByRole('button', { name }).querySelector('.rc-th-caret')?.textContent;
    expect([caret('Sort by Volume Δ%'), caret('Sort by Volume')]).toEqual(['▾', '']);
    expect(screen.getByRole('button', { name: 'Sort by Volume' }).closest('[role="columnheader"]')?.getAttribute('aria-sort')).toBe('descending');
  });
});

it('the row whose detail stands open is marked, and it alone', () => {
  const { container } = render(<DataTable columns={COLUMNS} rows={ROWS} caption="Quotes" openRow="spy" onRowClick={() => undefined} />);
  expect([...container.querySelectorAll('.rc-tr[data-open="true"]')].map((row) => row.querySelector('.rc-td-figure')?.textContent)).toEqual(['SPDR S&P 500']);
});
