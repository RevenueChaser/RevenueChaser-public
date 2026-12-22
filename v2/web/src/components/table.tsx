/** `table` and `row-card`: the dense table of contract §11, and the stacked row card the phone's counterpart is.
 *
 * The rules this file exists to hold: a table never scrolls sideways; a box is a grid of cells, and a row never
 * sizes its own cells; a missing value stays in its place and shows "—"; every rankable column is sortable, and
 * a missing value in the sorted column sinks whichever way the column points.
 */
import { Fragment, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from 'react';

import type { ColumnSpec, PriceCell, Row, SortDirection, Value } from '../board/envelope';
import { clampPart, compact, compareValues, isMissing, MISSING, nextSort, num, pct, price } from '../format/format';
import { ROW_PX, useDensity } from '../theme/density';
import { PriceStack, SortableHeader, SymbolTile } from './cells';

/** Above this many rows only the rows on screen are drawn (plan rule R4, PP `:119-121`). */
export const WINDOW_ABOVE = 200;
const OVERSCAN = 8;
/** The phone floor of app.css: a table becomes stacked row cards instead of clipping (contract §5.2, §9). */
const PHONE = '(max-width: 640px)';

function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(() => window.matchMedia?.(PHONE).matches ?? false);
  useEffect(() => {
    const list = window.matchMedia?.(PHONE);
    if (list === undefined) return;
    const on = () => setNarrow(list.matches);
    list.addEventListener('change', on);
    return () => list.removeEventListener('change', on);
  }, []);
  return narrow;
}

/** The first and the end row of the slice on screen: the page scrolls, so the slice follows the top spacer's
 * place in the viewport. Rows are a fixed height, so the slice is arithmetic, never a measurement per row. */
function useWindow(count: number, rowPx: number, on: boolean) {
  const spacer = useRef<HTMLDivElement>(null);
  const [range, setRange] = useState<[number, number]>([0, Math.min(count, 60)]);
  useEffect(() => {
    if (!on) return;
    let frame = 0;
    const measure = () => {
      frame = 0;
      const top = spacer.current?.getBoundingClientRect().top ?? 0;
      // Clamped to `count`: scrolled past the list's end (or the list shrank under a scrolled page), an unclamped
      // first row grew the top spacer past the list and the page with it, on every scroll.
      const first = Math.min(count, Math.max(0, Math.floor(-top / rowPx) - OVERSCAN));
      const end = Math.min(count, Math.ceil((window.innerHeight - top) / rowPx) + OVERSCAN);
      setRange((current) => (current[0] === first && current[1] === Math.max(first, end) ? current : [first, Math.max(first, end)]));
    };
    const soon = () => {
      if (frame === 0) frame = requestAnimationFrame(measure);
    };
    measure();
    window.addEventListener('scroll', soon, { passive: true });
    window.addEventListener('resize', soon);
    return () => {
      window.removeEventListener('scroll', soon);
      window.removeEventListener('resize', soon);
      if (frame !== 0) cancelAnimationFrame(frame);
    };
  }, [count, rowPx, on]);
  return { spacer, range: on ? range : ([0, count] as [number, number]) };
}

/** The phone's row cards: their height follows their lines, so they cannot be windowed by arithmetic as the rows
 * are. Above `WINDOW_ABOVE` the first `CARD_STEP` cards mount, and `CARD_STEP` more each time the list's end comes
 * within two screens (R4: a 555-row list no longer mounts every card at load).
 * shortcut: cards scrolled past stay mounted; measure the heap at the list's end (F13) before windowing them. */
const CARD_STEP = 60;
function useGrow(count: number, on: boolean) {
  const end = useRef<HTMLDivElement>(null);
  const [shown, setShown] = useState(CARD_STEP);
  useEffect(() => {
    if (!on) return;
    let frame = 0;
    const check = () => {
      frame = 0;
      const top = end.current?.getBoundingClientRect().top ?? Infinity;
      if (top < 2 * window.innerHeight) setShown((n) => (n < count ? n + CARD_STEP : n));
    };
    const soon = () => {
      if (frame === 0) frame = requestAnimationFrame(check);
    };
    check();
    window.addEventListener('scroll', soon, { passive: true });
    window.addEventListener('resize', soon);
    return () => {
      window.removeEventListener('scroll', soon);
      window.removeEventListener('resize', soon);
      if (frame !== 0) cancelAnimationFrame(frame);
    };
  }, [count, on, shown]);
  return { end, shown: on ? Math.min(shown, count) : count };
}

/** Alignment follows the cell's place, not its kind: leftmost left, middle centred, rightmost right (contract §11). */
function align(index: number, last: number): 'left' | 'center' | 'right' {
  if (index === 0) return 'left';
  return index === last ? 'right' : 'center';
}

/** The one place a cell's string is decided, so two tables of one kind cannot format a column two ways. */
export function cellText(column: ColumnSpec, value: Value | PriceCell): string {
  if (isPriceCell(value)) return price(value.price, column.symbol ?? '', column.precision);
  if (isMissing(value)) return MISSING;
  switch (column.kind) {
    case 'percent':
      return pct(value, column.precision ?? 2);
    case 'currency':
      return compact(value, column.symbol ?? '');
    case 'number':
      return num(value, column.precision ?? 0);
    case 'price':
      return num(value, column.precision ?? 2);
    default:
      return String(value);
  }
}

function isPriceCell(value: unknown): value is PriceCell {
  return typeof value === 'object' && value !== null && 'price' in value && 'd1' in value && 'w1' in value;
}

export type DataTableProps = {
  columns: readonly ColumnSpec[];
  rows: readonly Row[];
  /** The default sort; a sort already in the URL wins over it (contract §11). */
  sort?: { key: string; direction: SortDirection } | null;
  onSortChange?: (sort: { key: string; direction: SortDirection }) => void;
  /** The ticker whose watch-list sheet is open, so the row can draw the tile pressed. */
  onOpenWatchLists?: (ticker: string) => void;
  /** On how many watch lists the ticker is: its tile wears the number (contract §9.1). */
  listCount?: (ticker: string) => number;
  onRowClick?: (rowId: string) => void;
  caption: string;
  /** A board's own number forms (the screener prints v1's); `cellText` otherwise. */
  formatCell?: (column: ColumnSpec, value: Value | PriceCell) => string;
  /** A board's own drawing of a cell (the screener's gate chips, W10); undefined keeps the text. */
  renderCell?: RenderCell;
  /** The groups, in order, each with its header's words: rows carry a group's `key` in `group`, each group is drawn
   * under its own header row (an empty one too, so a row can be dropped into it), keeps its order and sorts within
   * itself (a watch list's sections, as v1 draws them). A group with no words draws no header. A grouped table is
   * never windowed: its rows are not one height. */
  groups?: readonly { key: string; label: string }[];
  /** A grouped table whose rows avo orders by hand: a row dropped on a row goes before it, on a group's header to the
   * group's end (`before` null). Rows drag only while the table is unsorted: a sorted view is not his order. */
  onMove?: (rowId: string, group: string, before: string | null) => void;
  /** A group header dropped on another goes before it; on nothing, nowhere. Same rule as `onMove`. */
  onMoveGroup?: (group: string, before: string) => void;
  /** Buttons at the end of a group's header row (a section's rename, its add-here). */
  groupActions?: (group: string) => ReactNode;
};

/** Draws a cell from its formatted text ("" for a price cell); the cell's value, and so its sort, stays the row's. */
export type RenderCell = (column: ColumnSpec, row: Row, text: string) => ReactNode | undefined;

/** `table`: one grid on the parent, fixed tracks, and nothing that scrolls sideways (contract §11). */
export function DataTable({
  columns,
  rows,
  sort = null,
  onSortChange,
  onOpenWatchLists,
  listCount,
  onRowClick,
  caption,
  formatCell = cellText,
  renderCell,
  groups,
  onMove,
  onMoveGroup,
  groupActions,
}: DataTableProps) {
  const grouped = groups !== undefined;
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set());
  // What is being dragged ('row' or 'group' and its key) and where it would land, so the drop line can be drawn.
  const [drag, setDrag] = useState<{ kind: 'row' | 'group'; key: string } | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [local, setLocal] = useState<{ key: string; direction: SortDirection } | null>(sort);
  const active = onSortChange ? sort : local;

  const sorted = useMemo(() => {
    const order = new Map<string | undefined, number>((groups ?? []).map((g, i) => [g.key, i]));
    const byGroup = (a: Row, b: Row) => (grouped ? (order.get(a.group) ?? 0) - (order.get(b.group) ?? 0) : 0);
    if (!active) return grouped ? [...rows].sort(byGroup) : [...rows];
    return [...rows].sort((a, b) => {
      const av = sortValue(a, active.key);
      const bv = sortValue(b, active.key);
      return byGroup(a, b) || compareValues(av, bv, active.direction);
    });
  }, [rows, active, grouped, groups]);
  const byGroup = useMemo(() => {
    const mine = new Map<string, Row[]>();
    if (grouped) for (const row of sorted) mine.set(row.group ?? '', [...(mine.get(row.group ?? '') ?? []), row]);
    return mine;
  }, [sorted, grouped]);

  function onSort(key: string) {
    const next = nextSort(active, key);
    if (onSortChange) onSortChange(next);
    else setLocal(next);
  }

  const narrow = useNarrow();
  const windowed = !narrow && !grouped && sorted.length > WINDOW_ABOVE;
  const canDrag = grouped && !active && (onMove !== undefined || onMoveGroup !== undefined);
  // Contract §7 as amended by #2187: one density for every table, the toolbar's slider (`theme/density.ts`).
  const rowPx = ROW_PX[useDensity()];
  const { spacer, range } = useWindow(sorted.length, rowPx, windowed);
  const cards = useGrow(sorted.length, narrow && sorted.length > WINDOW_ABOVE);
  // A windowed grid sizes its tracks from the rows it draws, so a wide value out of the slice would move every
  // column as the page scrolls. One hidden row carries, per column, the cell of the row with the longest text.
  // shortcut: longest by characters, not by measured pixels; measure when a board's widths still move.
  const widest = useMemo(() => {
    if (!windowed) return null;
    const size = (row: Row, column: ColumnSpec) => {
      const raw = row.cells[column.key];
      const detail = column.detailKey === undefined ? undefined : row.cells[column.detailKey];
      const text = isPriceCell(raw) ? String(raw.price ?? '') : clampPart(formatCell(column, raw));
      return Math.max(text.length, detail === undefined || isMissing(detail) ? 0 : String(detail).length);
    };
    return columns.map((column) => sorted.reduce((best, row) => (size(row, column) > size(best, column) ? row : best), sorted[0]));
  }, [windowed, columns, sorted, formatCell]);

  if (narrow) {
    return (
      <div className="rc-table" data-rc="table" data-cards="true">
        <div className="rc-table-caption">{caption}</div>
        <div className="rc-row-cards" role="list" aria-label={caption}>
          {sorted.slice(0, cards.shown).map((row) => (
            <div
              role="listitem"
              key={row.id}
              data-clickable={onRowClick !== undefined}
              onClick={onRowClick === undefined ? undefined : () => onRowClick(row.id)}
            >
              <RowCard
                columns={columns}
                row={row}
                onOpenWatchLists={onOpenWatchLists}
                listCount={listCount}
                formatCell={formatCell}
                renderCell={renderCell}
              />
            </div>
          ))}
        </div>
        {cards.shown < sorted.length && <div ref={cards.end} data-rc="cards-end" aria-hidden="true" />}
      </div>
    );
  }

  const last = columns.length - 1;
  const withSymbol = rows.some((row) => row.symbol !== undefined);
  // `minmax(0,max-content)` per column: the grid never grows past its pane, so a table narrows and its cells
  // clip rather than the page scrolling sideways (contract §11). The symbol column is the tile's fixed width.
  const tracks = `${withSymbol ? 'max-content ' : ''}${columns.map(() => 'minmax(0,max-content)').join(' ')}`;

  return (
    <div className="rc-table" data-rc="table" data-windowed={windowed}>
      <div className="rc-table-caption">{caption}</div>
      <div className="rc-table-grid" role="table" aria-label={caption} style={{ gridTemplateColumns: tracks }}>
        <div className="rc-tr rc-tr-head" role="row">
          {withSymbol && <div className="rc-th" role="columnheader" aria-label="Watch lists" />}
          {columns.map((column, index) => (
            <div className="rc-th-cell" role="columnheader" key={column.key}>
              {column.kind === 'price' && column.detailKey === undefined ? (
                <SortableHeader
                  label={column.label}
                  sortKey={`${column.key}`}
                  current={active}
                  onSort={onSort}
                  align={align(index, last)}
                  extraTargets={[
                    { key: `${column.key}.d1`, label: '1D' },
                    { key: `${column.key}.w1`, label: '1W' },
                  ]}
                />
              ) : (
                <SortableHeader
                  label={column.label}
                  sortKey={column.sortable === false ? null : column.key}
                  current={active}
                  onSort={onSort}
                  align={align(index, last)}
                />
              )}
            </div>
          ))}
        </div>
        {widest !== null && (
          <div className="rc-tr-sizer" aria-hidden="true" data-rc="table-sizer">
            {withSymbol && <div className="rc-td" />}
            {columns.map((column, index) => cellOf(widest[index], column, index))}
          </div>
        )}
        {windowed && <div ref={spacer} className="rc-tr-spacer" aria-hidden="true" style={{ height: range[0] * rowPx }} />}
        {grouped
          ? (groups ?? []).map((g) => {
              const hidden = closed.has(g.key);
              const mine = byGroup.get(g.key) ?? [];
              return (
                <Fragment key={`g:${g.key}`}>
                  {g.label !== '' && (
                    <div
                      className="rc-tr rc-tr-group"
                      role="row"
                      data-rc="table-group"
                      data-drop={over === `g:${g.key}`}
                      {...dropTarget(`g:${g.key}`, () =>
                        drag?.kind === 'row'
                          ? onMove?.(drag.key, g.key, null)
                          : drag?.kind === 'group' && drag.key !== g.key
                            ? onMoveGroup?.(drag.key, g.key)
                            : undefined,
                      )}
                    >
                      <div className="rc-td-group" role="cell">
                        {canDrag && onMoveGroup !== undefined && (
                          <span className="rc-grip" {...dragSource('group', g.key)} aria-label={`Move ${g.label}`} role="button" tabIndex={-1}>
                            ⋮⋮
                          </span>
                        )}
                        <button type="button" className="rc-group-cap" aria-expanded={!hidden} onClick={() => toggleGroup(g.key)}>
                          <span className="rc-group-caret" aria-hidden="true">{hidden ? '▸' : '▾'}</span>
                          {g.label}
                          <span className="rc-group-count">{mine.length}</span>
                        </button>
                        {groupActions?.(g.key)}
                      </div>
                    </div>
                  )}
                  {!hidden && mine.map(rowOf)}
                </Fragment>
              );
            })
          : sorted.slice(range[0], range[1]).map(rowOf)}
        {windowed && <div className="rc-tr-spacer" aria-hidden="true" style={{ height: Math.max(0, sorted.length - range[1]) * rowPx }} />}
      </div>
    </div>
  );

  function rowOf(row: Row) {
    return (
      <div
        className="rc-tr"
        role="row"
        key={row.id}
        data-drop={over === `r:${row.id}`}
        {...(canDrag && onMove !== undefined ? dragSource('row', row.id) : {})}
        {...dropTarget(`r:${row.id}`, () => (drag?.kind === 'row' && drag.key !== row.id ? onMove?.(drag.key, row.group ?? '', row.id) : undefined))}
        data-clickable={onRowClick !== undefined}
        data-muted={row.muted === true}
        onClick={onRowClick === undefined ? undefined : () => onRowClick(row.id)}
      >
        {withSymbol && (
          <div className="rc-td" role="cell" data-align="left">
            {row.symbol !== undefined && (
              <SymbolTile
                ticker={row.symbol}
                etf={row.etf}
                lists={listCount?.(row.symbol) ?? 0}
                onOpen={onOpenWatchLists === undefined ? undefined : () => onOpenWatchLists(row.symbol as string)}
              />
            )}
          </div>
        )}
        {columns.map((column, index) => cellOf(row, column, index))}
      </div>
    );
  }

  function dragSource(kind: 'row' | 'group', key: string) {
    return {
      draggable: true,
      onDragStart: (event: DragEvent) => {
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData('text/plain', key);
        setDrag({ kind, key });
      },
      onDragEnd: () => {
        setDrag(null);
        setOver(null);
      },
    };
  }

  function dropTarget(id: string, drop: () => void) {
    if (!canDrag || drag === null) return {};
    return {
      onDragOver: (event: DragEvent) => {
        event.preventDefault();
        if (over !== id) setOver(id);
      },
      onDrop: (event: DragEvent) => {
        event.preventDefault();
        drop();
        setDrag(null);
        setOver(null);
      },
    };
  }

  function toggleGroup(group: string) {
    setClosed((now) => {
      const next = new Set(now);
      if (!next.delete(group)) next.add(group);
      return next;
    });
  }

  function cellOf(row: Row, column: ColumnSpec, index: number) {
    const raw = row.cells[column.key];
    const partial = row.partial?.includes(column.key) ?? false;
    const detail = column.detailKey === undefined ? undefined : row.cells[column.detailKey];
    const code = column.codeKey === undefined ? undefined : row.cells[column.codeKey];
    const text = isPriceCell(raw) ? '' : formatCell(column, raw);
    const shown = clampPart(text);
    return (
      <div
        className="rc-td"
        role="cell"
        key={column.key}
        data-align={align(index, last)}
        data-partial={partial}
      >
        {isPriceCell(raw) ? (
          (renderCell?.(column, row, '') ?? <PriceStack cell={raw} symbol={column.symbol ?? ''} precision={column.precision} />)
        ) : (
          <>
            {/* A cut cell keeps its whole text as the title, so a cut name can still be read (#1851). */}
            <span className="rc-td-figure" title={titleOf(row, column.key) ?? (shown === text ? undefined : text)}>
              {renderCell?.(column, row, shown) ?? shown}
              {code !== undefined && !isMissing(code) && <span className="rc-td-code"> {String(code)}</span>}
            </span>
            {detail !== undefined && !isMissing(detail) && (
              <span className="rc-td-detail" title={titleOf(row, column.detailKey as string) ?? String(detail)}>{String(detail)}</span>
            )}
          </>
        )}
      </div>
    );
  }
}

/** Why a cell is marked, from the row's own `title.<cell key>`; undefined where the row says nothing. */
function titleOf(row: Row, key: string): string | undefined {
  const title = row.cells[`title.${key}`];
  return typeof title === 'string' ? title : undefined;
}

/** A sorted key may point inside a stacked price cell: `price.d1` is its own sort target (contract §11). */
export function sortValue(row: Row, key: string): Value {
  const [head, part] = key.split('.');
  const raw = row.cells[head];
  if (part === undefined) return isPriceCell(raw) ? raw.price : raw;
  if (isPriceCell(raw)) return part === 'd1' ? raw.d1 : part === 'w1' ? raw.w1 : raw.price;
  return isPriceCell(raw) ? raw.price : raw;
}

export type RowCardProps = {
  columns: readonly ColumnSpec[];
  row: Row;
  /** The phone's unit of a table row; the web draws it in a detail rail and in narrow panes (contract §9). */
  onOpenWatchLists?: (ticker: string) => void;
  listCount?: (ticker: string) => number;
  formatCell?: (column: ColumnSpec, value: Value | PriceCell) => string;
  renderCell?: RenderCell;
};

/** `row-card`: one table row as a card — the shape a table takes instead of scrolling sideways (contract §5.2). */
export function RowCard({ columns, row, onOpenWatchLists, listCount, formatCell = cellText, renderCell }: RowCardProps) {
  const [head, ...rest] = columns;
  // A cell's muted second line (`figure · detail`, contract §11), as the table draws it under the figure.
  const detailOf = (column: ColumnSpec | undefined) => {
    const detail = column?.detailKey === undefined ? undefined : row.cells[column.detailKey];
    return detail === undefined || isMissing(detail) ? null : <span className="rc-td-detail" title={titleOf(row, column?.detailKey as string)}>{String(detail)}</span>;
  };
  return (
    <div className="rc-row-card" data-rc="row-card" data-muted={row.muted === true}>
      <div className="rc-row-card-head">
        {row.symbol !== undefined && (
          <SymbolTile
            ticker={row.symbol}
            etf={row.etf}
            lists={listCount?.(row.symbol) ?? 0}
            onOpen={onOpenWatchLists === undefined ? undefined : () => onOpenWatchLists(row.symbol as string)}
          />
        )}
        <span className="rc-row-card-title">{head === undefined ? row.id : formatCell(head, row.cells[head.key])}</span>
        {detailOf(head)}
      </div>
      <dl className="rc-row-card-body">
        {rest.map((column) => {
          const raw = row.cells[column.key];
          return (
            <div className="rc-row-card-line" key={column.key} data-partial={row.partial?.includes(column.key) ?? false}>
              <dt>{column.label}</dt>
              <dd>
                {isPriceCell(raw) ? (
                  (renderCell?.(column, row, '') ?? <PriceStack cell={raw} symbol={column.symbol ?? ''} precision={column.precision} />)
                ) : (
                  renderCell?.(column, row, formatCell(column, raw)) ?? formatCell(column, raw)
                )}
                {detailOf(column)}
              </dd>
            </div>
          );
        })}
      </dl>
    </div>
  );
}
