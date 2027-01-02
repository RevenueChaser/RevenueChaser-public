/** What the Investors, ETFs, Congress and Insiders tabs share: a box that finds, a table drawn from v1's cells, tiles, and the
 * words for an answer that is not there. */
import { useEffect, useMemo, useState, type ReactNode } from 'react';

import type { ColumnSpec, Row } from '../board/envelope';
import { Chip, DataTable, Notice, sortValue } from '../components';
import { SuggestBox, type Suggestion } from '../components/suggest';
import { loadTickerNames } from '../components/tickers';
import { compareValues } from '../format/format';
import type { Sort } from '../state/url';
import { useLookup, type Got } from './load';
import type { Drawing, Drawn, Tile } from './tabs';

export type Watch = { count: (ticker: string) => number; onOpen: (ticker: string) => void };

/** A value once it has stood still for `ms`. */
export function useSettled<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return settled;
}

/** Draws an answer once it is there. `none` is said where the dashboard has none, `failed` for no answer. As in v1, the
 * answer before stays under the loading line until the next one comes; `old` tells the drawing that it is that one. */
export function Answer<T>({ got, retry, loading, none, failed, children }: { got: Got; retry: () => void; loading: string; none: string; failed: string; children: (body: T, old: boolean) => ReactNode }) {
  const [last, setLast] = useState<T | null>(null);
  const body = got.status === 'ready' ? (got.body as T | null) : got.status === 'loading' ? last : null;
  if (body !== last) setLast(body);
  if (got.status === 'failed')
    return (
      <Notice tone="neg">
        {`${failed} (${got.detail}). `}
        <button type="button" className="rc-button" onClick={retry}>
          Try again
        </button>
      </Notice>
    );
  if (got.status === 'ready' && body === null) return <Notice>{none}</Notice>;
  const old = got.status === 'loading';
  return (
    <>
      {old && <p className="rc-13f-quiet" role="status">{loading}</p>}
      {body !== null && children(body, old)}
    </>
  );
}

/** v1's picker: the list comes 250 ms after the last key, and the box shows what is picked until something is typed.
 * Give it the pick as its key, so a pick made elsewhere takes the box back. */
export function Finder<T>({ shown, label, placeholder, min, path, read, none, onPick }: { shown: string; label: string; placeholder: string; min: number; path: string; read: (body: T) => Suggestion[]; none: string; onPick: (id: string) => void }) {
  const [typed, setTyped] = useState<string | null>(null);
  const text = typed?.trim() ?? '';
  const asked = useSettled(text, 250);
  const { got } = useLookup(asked.length >= min ? `${path}?q=${encodeURIComponent(asked)}` : null);
  const mine = asked === text && text.length >= min;
  const found = mine && got.status === 'ready' && got.body !== null ? read(got.body as T) : [];
  return (
    <SuggestBox
      value={typed ?? shown}
      onChange={setTyped}
      suggestions={found}
      foot={!mine ? [] : got.status === 'failed' ? [`The search did not answer (${got.detail}).`] : got.status === 'ready' && found.length === 0 ? [none] : []}
      onPick={(hit) => {
        setTyped(null);
        onPick(hit.id);
      }}
      label={label}
      placeholder={placeholder}
    />
  );
}

export function Tiles({ tiles }: { tiles: readonly Tile[] }) {
  return (
    <dl className="rc-13f-tiles" data-rc="13f-tiles">
      {tiles.map((t) => (
        <div key={t.label}>
          <dt>{t.label}</dt>
          <dd>{t.value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Card({ title, note, className = '', children }: { title: string; note?: string; className?: string; children: ReactNode }) {
  return (
    <section className={`rc-13f-card ${className}`} aria-label={title}>
      <h2>{title}</h2>
      {note !== undefined && <p className="rc-13f-quiet">{note}</p>}
      {children}
    </section>
  );
}

function DrawnCell({ of: d }: { of: Drawn }) {
  return (
    <span className="rc-13f-cell">
      <span data-tone={d.tone} data-fixed={d.fixed}>
        {d.bar !== undefined && <i className="rc-13f-bar" aria-hidden="true"><i style={{ width: `${Math.round(100 * d.bar)}%` }} /></i>}
        {d.text}
        {d.tag !== undefined && <Chip label={d.tag} tone="amber" />}
      </span>
      {(d.sub || d.link !== undefined) && (
        <small title={d.link === undefined ? d.sub : undefined}>
          {d.sub}
          {d.link !== undefined && (d.link.url === null ? d.link.text : <a href={d.link.url} target="_blank" rel="noopener noreferrer">{d.link.text}</a>)}
          {d.after}
        </small>
      )}
    </span>
  );
}

/** The first `show` rows of a list. A sort ranks the whole list, never the rows that happen to be drawn. */
export function DrawnTable({ columns, rows, first, show, caption, watch }: { columns: readonly ColumnSpec[]; rows: readonly Drawing[]; first: Sort; show: number; caption: string; watch: Watch }) {
  const [sort, setSort] = useState<Sort>(first);
  const drawn = useMemo(() => new Map(rows.map((r) => [r.row.id, r.drawn])), [rows]);
  const top = useMemo(
    () => rows.map((r) => r.row).sort((a, b) => compareValues(sortValue(a, sort.key), sortValue(b, sort.key), sort.direction)).slice(0, show),
    [rows, sort, show],
  );
  return (
    <DataTable
      columns={columns as ColumnSpec[]}
      rows={top}
      sort={sort}
      onSortChange={setSort}
      caption={caption}
      fill
      listCount={watch.count}
      onOpenWatchLists={watch.onOpen}
      renderCell={(column: ColumnSpec, row: Row) => {
        const cell = drawn.get(row.id)?.[column.key];
        return cell === undefined ? undefined : <DrawnCell of={cell} />;
      }}
      drawnText={(column, row) => drawn.get(row.id)?.[column.key]?.text}
    />
  );
}

const STEP = 50;
/** Such a table of a list that is searched, fifty rows a press. Another `query` starts at its first rows and keeps the sort. */
export function SteppedTable({ query, ...table }: { query: string; columns: readonly ColumnSpec[]; rows: readonly Drawing[]; first: Sort; caption: string; watch: Watch }) {
  const [show, setShow] = useState(STEP);
  const [shownFor, setShownFor] = useState(query);
  if (shownFor !== query) {
    setShownFor(query);
    setShow(STEP);
  }
  const { rows, caption } = table;
  const left = rows.length - show;
  return (
    <>
      <p role="status" className={rows.length === 0 ? undefined : 'rc-visually-hidden'}>{caption}</p>
      {rows.length > 0 && <DrawnTable {...table} show={show} />}
      {left > 0 && (
        <div className="rc-13f-more">
          <button type="button" className="rc-button" onClick={() => setShow(show + STEP)}>
            {`Show ${Math.min(STEP, left)} more of ${rows.length.toLocaleString('en-US')}`}
          </button>
        </div>
      )}
    </>
  );
}

/** Company names for the rows: the same list the ticker boxes read, once a page. */
export function useNames(): (ticker: string) => string {
  const [names, setNames] = useState<ReadonlyMap<string, string>>(new Map());
  useEffect(() => {
    let live = true;
    void loadTickerNames().then((rows) => live && setNames(new Map(rows.map((r) => [r.ticker, r.name]))));
    return () => {
      live = false;
    };
  }, []);
  return useMemo(() => (ticker: string) => names.get(ticker) ?? '', [names]);
}

/** Such a table with v1's press under it: the first `top` rows, or all. Give it a key per list, so a new one starts closed. */
export function TopTable({ top, ...table }: { top: number; columns: readonly ColumnSpec[]; rows: readonly Drawing[]; first: Sort; caption: string; watch: Watch }) {
  const [all, setAll] = useState(false);
  return (
    <>
      <DrawnTable {...table} show={all ? table.rows.length : top} />
      {table.rows.length > top && (
        <div className="rc-13f-more">
          <button type="button" className="rc-button" onClick={() => setAll(!all)}>
            {all ? `Show top ${top}` : `Show all ${table.rows.length.toLocaleString('en-US')}`}
          </button>
        </div>
      )}
    </>
  );
}
