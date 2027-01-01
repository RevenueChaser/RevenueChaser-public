/** `table` and `row-card`: the dense table of contract §11, and the stacked row card the phone's counterpart is.
 *
 * The rules this file exists to hold: a table never scrolls sideways; a box is a grid of cells, and a row never
 * sizes its own cells; a missing value stays in its place and shows "—"; every rankable column is sortable, and
 * a missing value in the sorted column sinks whichever way the column points.
 */
import { Fragment, useEffect, useMemo, useRef, useState, type DragEvent, type KeyboardEvent, type ReactNode } from 'react';

import type { ColumnSpec, PriceCell, Row, SortDirection, Value } from '../board/envelope';
import { clampPart, compact, compareValues, isMissing, MISSING, nextHandSort, nextSort, num, pct, plainDays, price, type SortSpec } from '../format/format';
import { ROW_PX, useDensity } from '../theme/density';
import { PriceStack, SortableHeader, SymbolTile } from './cells';

/** Above this many rows only the rows on screen are drawn (plan rule R4, PP `:119-121`). */
export const WINDOW_ABOVE = 200;
const OVERSCAN = 8;
/** The phone floor of app.css: a table becomes stacked row cards instead of clipping (contract §5.2, §9). */
const PHONE = '(max-width: 640px)';

export function useNarrow(): boolean {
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
function useWindow(count: number, rowPx: number) {
  const spacer = useRef<HTMLDivElement>(null);
  const [range, setRange] = useState<[number, number]>([0, Math.min(count, 60)]);
  useEffect(() => {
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
  }, [count, rowPx]);
  return { spacer, range };
}

/** The rows on screen of a long list, between two spacers that stand for the others. Its own component, so a scroll
 * draws this and not the whole table; and a row drawn once is handed back as the same element, which React skips. The
 * table makes a new `rowOf` each time it is drawn, so nothing kept outlives a change of the table's data or state. */
function WindowedRows({ rows, rowPx, rowOf }: { rows: readonly Row[]; rowPx: number; rowOf: (row: Row) => ReactNode }) {
  const { spacer, range } = useWindow(rows.length, rowPx);
  const kept = useMemo(() => new Map<Row, ReactNode>(), [rowOf]);
  return (
    <>
      <div ref={spacer} className="rc-tr-spacer" aria-hidden="true" style={{ height: range[0] * rowPx }} />
      {rows.slice(range[0], range[1]).map((row) => {
        if (!kept.has(row)) kept.set(row, rowOf(row));
        return kept.get(row);
      })}
      <div className="rc-tr-spacer" aria-hidden="true" style={{ height: Math.max(0, rows.length - range[1]) * rowPx }} />
    </>
  );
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
    case 'date':
      return plainDays(String(value));
    default:
      return String(value);
  }
}

function isPriceCell(value: unknown): value is PriceCell {
  return typeof value === 'object' && value !== null && 'price' in value && 'd1' in value && 'w1' in value;
}

/** A price cell's width in characters: the price, or its longer move twice, because the centre line stands in the
 * middle. "+" is wider than "-" in the type, so of two equal moves the rise counts more. */
function priceSize({ price, d1, w1 }: PriceCell): number {
  const move = (value: number | null) => (value === null ? 1 : Math.abs(value).toFixed(1).length + (value < 0 ? 2 : 2.5));
  return Math.max((price ?? 0).toFixed(2).length, 2 * Math.max(move(d1), move(w1)) + 1);
}

/** A text's width in the page's own type; its characters where nothing can be measured (jsdom has no canvas). */
let ruler: CanvasRenderingContext2D | null | undefined;
function inkWidth(text: string): number {
  if (ruler === undefined) {
    ruler = typeof CanvasRenderingContext2D === 'undefined' ? null : document.createElement('canvas').getContext('2d');
    if (ruler) ruler.font = `12px ${getComputedStyle(document.body).fontFamily}`;
  }
  return ruler ? ruler.measureText(text).width : text.length;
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
  /** The row whose detail stands open beside the table: it keeps the accent's bar. */
  openRow?: string;
  caption: string;
  /** A board's own number forms (the screener prints v1's); `cellText` otherwise. */
  formatCell?: (column: ColumnSpec, value: Value | PriceCell) => string;
  /** A board's own drawing of a cell (the screener's gate chips, W10); undefined keeps the text. */
  renderCell?: RenderCell;
  /** The words `renderCell` draws where they are not the cell's own text (a chip's score for a sorted number): a
   * windowed table sizes the column by them. */
  drawnText?: (column: ColumnSpec, row: Row) => string | undefined;
  /** The groups, in order, each with its header's words: rows carry a group's `key` in `group`, each group is drawn
   * under its own header row (an empty one too, so a row can be dropped into it), keeps its order and sorts within
   * itself (a watch list's sections, as v1 draws them). A group with no words draws no header. A grouped table is
   * windowed only with `evenRows`. `count` replaces the header's number of rows ("4 · no numbers").
   * A grouped table that keeps its own sort (no `onSortChange`) stands in avo's hand order: a header's third press
   * gives that order back, Shift adds a second column, and another column set starts unsorted. */
  groups?: readonly { key: string; label: string; count?: string }[];
  /** The caller's word that every row fits the density's one height, so a long grouped table may be windowed (#1791).
   * It is not while a group has a header or a row can be dragged: those need every row in the page. */
  evenRows?: boolean;
  /** A grouped table whose rows avo orders by hand: a row is dragged by its grip and lands above or below the row it
   * is dropped on, by the half it is dropped on; the upper half of a group's header is the end of the group above,
   * the lower half the group's start (`before` null = the group's end). Rows drag only while the table is unsorted: a
   * sorted view is not his order. The arrow keys on a grip move its row or group one place (#2690). */
  onMove?: (rowId: string, group: string, before: string | null) => void;
  /** A group dragged by its header's grip lands before `before`, or last (null). Same rule as `onMove`. */
  onMoveGroup?: (group: string, before: string | null) => void;
  /** As wide as its pane: the free width goes to the columns after the first, so the name stays beside its tile. */
  fill?: boolean;
  /** The folded groups, where the caller keeps them (with `onFold`, a press on a header); else the table does. */
  folded?: ReadonlySet<string>;
  onFold?: (group: string) => void;
  /** Buttons at the end of a group's header row (a section's rename, its add-here). */
  groupActions?: (group: string) => ReactNode;
};

/** A grip's own name in the table, the same after a move has drawn its row again under another id. */
const gripKey = (kind: 'row' | 'group', group: string, name: string) => (kind === 'group' ? `g:${group}` : `r:${group}:${name}`);

/** Where a drag would land: the row (`r:`), header (`g:`) or table end the line is drawn on, and its side. */
type DropLine = { id: string; side: 'above' | 'below' };
type Landing = { line: DropLine; drop: () => void };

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
  openRow,
  caption,
  formatCell = cellText,
  renderCell,
  drawnText,
  groups,
  evenRows = false,
  onMove,
  onMoveGroup,
  groupActions,
  folded,
  onFold,
  fill = false,
}: DataTableProps) {
  const grouped = groups !== undefined;
  const [ownClosed, setClosed] = useState<ReadonlySet<string>>(new Set());
  const closed = folded ?? ownClosed;
  // What is being dragged ('row' or 'group' and its key) and the line where it would land.
  const [drag, setDrag] = useState<{ kind: 'row' | 'group'; key: string } | null>(null);
  const [line, setLine] = useState<DropLine | null>(null);
  const [local, setLocal] = useState<readonly SortSpec[]>(sort ? [sort] : []);
  const handOrder = grouped && onSortChange === undefined;
  // Another column set (a Watch lists tab) starts in the hand order: a column of the old one means nothing on it.
  const shape = columns.map((column) => column.key).join('|');
  const [sortedShape, setSortedShape] = useState(shape);
  if (handOrder && shape !== sortedShape) {
    setSortedShape(shape);
    setLocal([]);
  }
  const active = useMemo<readonly SortSpec[]>(() => (onSortChange ? (sort ? [sort] : []) : local), [onSortChange, sort, local]);

  const sorted = useMemo(() => {
    const order = new Map<string | undefined, number>((groups ?? []).map((g, i) => [g.key, i]));
    const byGroup = (a: Row, b: Row) => (grouped ? (order.get(a.group) ?? 0) - (order.get(b.group) ?? 0) : 0);
    if (active.length === 0) return grouped ? [...rows].sort(byGroup) : [...rows];
    return [...rows].sort((a, b) => {
      let by = byGroup(a, b);
      for (const s of active) by ||= compareValues(sortValue(a, s.key), sortValue(b, s.key), s.direction);
      return by;
    });
  }, [rows, active, grouped, groups]);
  const byGroup = useMemo(() => {
    const mine = new Map<string, Row[]>();
    if (grouped) for (const row of sorted) mine.set(row.group ?? '', [...(mine.get(row.group ?? '') ?? []), row]);
    return mine;
  }, [sorted, grouped]);

  function onSort(key: string, add: boolean) {
    // The names run A to Z on the first press, the figures from the largest (v1's Watch lists).
    if (handOrder) return setLocal((now) => nextHandSort(now, key, key === columns[0].key ? 'asc' : 'desc', add));
    const next = nextSort(active[0] ?? null, key);
    if (onSortChange) onSortChange(next);
    else setLocal([next]);
  }

  // A move draws the table again and the browser lets go of the grip: the focus goes back to it (`data-grip`), so the
  // next arrow key moves the same row again. Until the move is drawn, the grip pressed (`from`) keeps the focus itself.
  // A press or a focus elsewhere ends that.
  const grid = useRef<HTMLDivElement>(null);
  const held = useRef<{ from: string; to: string } | null>(null);
  useEffect(() => {
    const grip = held.current;
    if (grip === null) return;
    if (document.activeElement !== document.body) {
      const on = (document.activeElement as HTMLElement | null)?.dataset.grip;
      if (on !== grip.from && on !== grip.to) held.current = null;
      return;
    }
    [...(grid.current?.querySelectorAll<HTMLElement>('.rc-grip') ?? [])].find((one) => one.dataset.grip === grip.to)?.focus();
  });
  useEffect(() => {
    const letGo = () => (held.current = null);
    document.addEventListener('pointerdown', letGo);
    return () => document.removeEventListener('pointerdown', letGo);
  }, []);

  const narrow = useNarrow();
  const plain = !grouped || (evenRows && onMove === undefined && onMoveGroup === undefined && groups.every((g) => g.label === ''));
  const windowed = !narrow && plain && sorted.length > WINDOW_ABOVE;
  const canDrag = grouped && active.length === 0 && (onMove !== undefined || onMoveGroup !== undefined);
  // Contract §7 as amended by #2187: one density for every table, the toolbar's slider (`theme/density.ts`).
  const rowPx = ROW_PX[useDensity()];
  const cards = useGrow(sorted.length, narrow && sorted.length > WINDOW_ABOVE);
  // A windowed grid sizes its tracks from the rows it draws, so a wide value out of the slice would move every
  // column as the page scrolls. One hidden row carries, per column, the cell of the row with the widest text: the
  // longest by characters, and among nearly as long words the widest in the page's own type ("MGM GROWTH" is wider
  // than "Lilly Illinois"; by characters alone a list of names moved up to 27 px, #1791).
  const widest = useMemo(() => {
    if (!windowed) return null;
    return columns.map((column) => {
      const parts = (row: Row): [figure: string, detail: string] => {
        const raw = row.cells[column.key];
        const detail = column.detailKey === undefined ? undefined : row.cells[column.detailKey];
        return [isPriceCell(raw) ? '' : (drawnText?.(column, row) ?? formatCell(column, raw)), detail === undefined || isMissing(detail) ? '' : String(detail)];
      };
      const sizes = sorted.map((row) => {
        const raw = row.cells[column.key];
        const [figure, detail] = parts(row);
        return Math.max(isPriceCell(raw) ? priceSize(raw) : figure.length, detail.length);
      });
      const most = sizes.reduce((a, b) => Math.max(a, b), 0);
      const longest = sorted[sizes.indexOf(most)];
      if (column.kind !== 'text') return longest;
      const inked = (row: Row) => Math.max(...parts(row).map(inkWidth));
      return sorted.reduce((best, row, at) => {
        if (sizes[at] < 0.7 * most) return best;
        const width = inked(row);
        return width > best.width ? { row, width } : best;
      }, { row: longest, width: inked(longest) }).row;
    });
  }, [windowed, columns, sorted, formatCell, drawnText]);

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
  // A price column gives up no width: half a pixel short cut its moves ("+17.7…", Dell measure, 23 Dec 2026).
  // A `firm` column gives up none either: what it draws would be cut. The grips have their own column.
  const withGrip = grouped && onMove !== undefined;
  const tracks = `${withGrip ? 'max-content ' : ''}${withSymbol ? 'max-content ' : ''}${columns.map((column, index) => `minmax(${column.kind === 'price' || column.firm ? 'max-content' : '0'},${fill && index > 0 ? 'auto' : 'max-content'})`).join(' ')}`;

  return (
    <div className="rc-table" data-rc="table" data-windowed={windowed}>
      <div className="rc-table-caption">{caption}</div>
      <div className="rc-table-grid" ref={grid} role="table" aria-label={caption} data-drop-end={line?.id === 'end'} style={{ gridTemplateColumns: tracks }}>
        <div className="rc-tr rc-tr-head" role="row">
          {withGrip && <div className="rc-td-grip" role="columnheader" aria-label="Move" />}
          {withSymbol && <div className="rc-th" role="columnheader" aria-label="Watch lists" />}
          {columns.map((column, index) => {
            const at = active.findIndex((s) => s.key === column.key || s.key === column.subSort?.key);
            return (
              <div
                className="rc-th-cell"
                role="columnheader"
                key={column.key}
                aria-sort={at < 0 ? undefined : active[at].direction === 'asc' ? 'ascending' : 'descending'}
              >
                {column.kind === 'price' && column.detailKey === undefined ? (
                  <SortableHeader
                    label={column.label}
                    sortKey={`${column.key}`}
                    current={active[0] ?? null}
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
                    current={active[at] ?? null}
                    rank={at >= 0 && active.length > 1 && active[at].key === column.key ? at + 1 : undefined}
                    onSort={onSort}
                    align={align(index, last)}
                    extraTargets={column.subSort === undefined ? undefined : [column.subSort]}
                  />
                )}
              </div>
            );
          })}
        </div>
        {widest !== null && (
          <div className="rc-tr-sizer" aria-hidden="true" data-rc="table-sizer">
            {withSymbol && <div className="rc-td" />}
            {columns.map((column, index) => cellOf(widest[index], column, index))}
          </div>
        )}
        {windowed ? (
          <WindowedRows rows={sorted} rowPx={rowPx} rowOf={rowOf} />
        ) : grouped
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
                      data-drop={line?.id === `g:${g.key}` ? line.side : undefined}
                      data-dragging={drag?.kind === 'group' && drag.key === g.key}
                      {...dropTarget((below) => (drag?.kind === 'row' ? rowOnHeader(g.key, below) : groupOn(g.key, below)))}
                    >
                      <div className="rc-td-group" role="cell">
                        {onMoveGroup !== undefined && gripOf('group', g.key, g.key, g.label)}
                        <button type="button" className="rc-group-cap" aria-expanded={!hidden} onClick={() => toggleGroup(g.key)}>
                          <span className="rc-group-caret" aria-hidden="true">{hidden ? '▸' : '▾'}</span>
                          {g.label}
                          <span className="rc-group-count">{g.count ?? mine.length}</span>
                        </button>
                        {groupActions?.(g.key)}
                      </div>
                    </div>
                  )}
                  {!hidden && mine.map(rowOf)}
                </Fragment>
              );
            })
          : sorted.map(rowOf)}
      </div>
    </div>
  );

  function rowOf(row: Row) {
    return (
      <div
        className="rc-tr"
        role="row"
        key={row.id}
        data-drop={line?.id === `r:${row.id}` ? line.side : undefined}
        data-dragging={drag?.kind === 'row' && drag.key === row.id}
        {...dropTarget((below) => (drag?.kind === 'row' ? rowOnRow(row, below) : groupOn(row.group ?? '', true)))}
        data-clickable={onRowClick !== undefined}
        data-muted={row.muted === true}
        data-open={row.id === openRow || undefined}
        onClick={onRowClick === undefined ? undefined : () => onRowClick(row.id)}
      >
        {withGrip && (
          <div className="rc-td-grip" role="cell">
            {gripOf('row', row.id, row.group ?? '', nameOf(row))}
          </div>
        )}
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

  /** The handle; on a sorted table it keeps its place, unseen, so nothing moves sideways. */
  function gripOf(kind: 'row' | 'group', key: string, group: string, name: string) {
    return (
      <span
        className="rc-grip"
        {...(canDrag ? { ...dragSource(kind, key), title: 'Drag, or press the up or down arrow key' } : { 'aria-hidden': true })}
        aria-label={`Move ${name}`}
        role="button"
        tabIndex={canDrag ? 0 : -1}
        data-grip={gripKey(kind, group, name)}
        onKeyDown={(event: KeyboardEvent) => {
          if (!canDrag || (event.key !== 'ArrowUp' && event.key !== 'ArrowDown')) return;
          event.preventDefault(); // the page does not scroll under the row
          const down = event.key === 'ArrowDown';
          const to = kind === 'row' ? stepRow(key, group, down) : stepGroup(key, down);
          if (to === null || event.repeat) return;
          held.current = { from: gripKey(kind, group, name), to: gripKey(kind, to.group, name) };
          if (kind === 'row') onMove?.(key, to.group, to.before);
          else onMoveGroup?.(key, to.before);
        }}
      >
        ⋮⋮
      </span>
    );
  }

  function nameOf(row: Row): string {
    const raw = row.cells[columns[0].key];
    return isPriceCell(raw) ? row.id : formatCell(columns[0], raw);
  }

  /** One place up or down; past its group's end the row goes on into the next group drawn. Null at the table's ends. */
  function stepRow(rowId: string, group: string, down: boolean): { group: string; before: string | null } | null {
    const mine = byGroup.get(group) ?? [];
    const at = mine.findIndex((row) => row.id === rowId);
    if (down && at < mine.length - 1) return { group, before: mine[at + 2]?.id ?? null };
    if (!down && at > 0) return { group, before: mine[at - 1].id };
    const drawn = drawnGroups();
    const next = drawn[drawn.findIndex((g) => g.key === group) + (down ? 1 : -1)];
    return next === undefined ? null : { group: next.key, before: down ? (byGroup.get(next.key)?.[0]?.id ?? null) : null };
  }

  function stepGroup(group: string, down: boolean): { group: string; before: string | null } | null {
    const heads = (groups ?? []).filter((g) => g.label !== '');
    const at = heads.findIndex((g) => g.key === group);
    if (down ? at === heads.length - 1 : at === 0) return null;
    return { group, before: down ? (heads[at + 2]?.key ?? null) : heads[at - 1].key };
  }

  /** The groups on screen: a header, or rows with none. */
  function drawnGroups() {
    return (groups ?? []).filter((g) => g.label !== '' || byGroup.has(g.key));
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
        setLine(null);
      },
    };
  }

  /** `land` says, for the upper or the lower half of the thing under the pointer, where the dragged one would go. */
  function dropTarget(land: (below: boolean) => Landing | null) {
    if (!canDrag || drag === null) return {};
    const at = (event: DragEvent) => {
      const box = event.currentTarget.getBoundingClientRect();
      return land(event.clientY - box.top > box.height / 2);
    };
    return {
      onDragOver: (event: DragEvent) => {
        event.preventDefault();
        const next = at(event)?.line ?? null;
        if (next?.id !== line?.id || next?.side !== line?.side) setLine(next);
      },
      onDrop: (event: DragEvent) => {
        event.preventDefault();
        at(event)?.drop();
        setDrag(null);
        setLine(null);
      },
    };
  }

  /** A row on a row: before it, or before the one after it (the group's end when there is none). */
  function rowOnRow(row: Row, below: boolean): Landing | null {
    if (drag === null || drag.key === row.id) return null;
    const group = row.group ?? '';
    const others = (byGroup.get(group) ?? []).filter((r) => r.id !== drag.key);
    const before = below ? (others[others.indexOf(row) + 1]?.id ?? null) : row.id;
    return { line: { id: `r:${row.id}`, side: below ? 'below' : 'above' }, drop: () => onMove?.(drag.key, group, before) };
  }

  /** A row on a header: the end of the group drawn above it, or this group's start. The first header has no group above. */
  function rowOnHeader(group: string, below: boolean): Landing | null {
    if (drag === null) return null;
    const drawn = drawnGroups();
    const above = below ? undefined : drawn[drawn.findIndex((g) => g.key === group) - 1];
    const first = (byGroup.get(group) ?? []).find((r) => r.id !== drag.key)?.id ?? null;
    return {
      line: { id: `g:${group}`, side: above === undefined ? 'below' : 'above' },
      drop: () => (above === undefined ? onMove?.(drag.key, group, first) : onMove?.(drag.key, above.key, null)),
    };
  }

  /** A group on another's header, upper half: before it. Anywhere else in a group: before the next header, or last. */
  function groupOn(group: string, below: boolean): Landing | null {
    if (drag?.kind !== 'group' || drag.key === group) return null;
    // Counted in all the groups: one without a header is none of the headers, yet the next header stands under it.
    const all = groups ?? [];
    const before = below ? (all.slice(all.findIndex((g) => g.key === group) + 1).find((g) => g.label !== '' && g.key !== drag.key)?.key ?? null) : group;
    return {
      line: before === null ? { id: 'end', side: 'below' } : { id: `g:${before}`, side: 'above' },
      drop: () => onMoveGroup?.(drag.key, before),
    };
  }

  function toggleGroup(group: string) {
    if (onFold !== undefined) return onFold(group);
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
    const shown = column.whole === true ? text : clampPart(text);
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
            <span className="rc-td-figure" title={titleOf(row, column.key) ?? (shown === text && column.whole !== true ? undefined : text)}>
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

/** A sorted key may point inside a stacked price cell: `price.d1` is its own sort target (contract §11). A row whose
 * figure is not what the column ranks says what to rank it by in its own `sort.<cell key>` (#3379). */
export function sortValue(row: Row, key: string): Value {
  const [head, part] = key.split('.');
  if (`sort.${key}` in row.cells) return row.cells[`sort.${key}`] as Value;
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
