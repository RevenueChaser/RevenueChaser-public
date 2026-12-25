/** What lives inside a row: the symbol tile and its watch-list sheet, the in-row graphics, the sortable header.
 *
 * Contract §9.1 (the tile is the watch-list control), §11 (the cell grid and the sort rules).
 */
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';

import type { PriceCell, SortDirection, Tone, Value } from '../board/envelope';
import { caretFor, isMissing, MISSING, pct, price as priceText, signTone } from '../format/format';
import { onTickerPage, openBoard, openTicker } from './boards';
import { useMarkUrl } from './marks';
import { monogramLetters, monogramTint, TILE_PX } from './monogram';

export type SymbolTileProps = {
  ticker: string;
  /** An ETF is a pill, a share a square, so the two read apart at a glance (contract §9.1). */
  etf?: boolean;
  /** On how many watch lists the name is: the number stands beside its tile (contract §9.1), none at 0. */
  lists?: number;
  /** False: the monogram, whatever we hold. A mark is asked for by its ticker, and that request stands in the door's log
   * and the browser's cache: a screen of private holdings may not name them there (#1818). */
  mark?: boolean;
  /** Tapping the tile opens the watch-list sheet; the hit area is at least the row's height. */
  onOpen?: () => void;
};

/** `symbol-tile`: 26 px at every row height, and it **is** the watch-list control (contract §9.1). */
export function SymbolTile({ ticker, etf = false, lists = 0, mark = true, onOpen }: SymbolTileProps) {
  // The company's own mark, served by us, never hot-linked; undefined means the monogram (contract §9.1).
  const markUrl = useMarkUrl(ticker);
  const [failedUrl, setFailedUrl] = useState<string>();
  const showMark = mark && markUrl !== undefined && markUrl !== failedUrl;
  return (
    <button
      type="button"
      className="rc-symbol-hit"
      data-rc="symbol-tile"
      aria-label={`${ticker} — watch lists`}
      aria-pressed={lists > 0}
      title={lists > 0 ? `${ticker} is on ${lists} watch list${lists === 1 ? '' : 's'}` : `Add ${ticker} to a watch list`}
      // The tile is its own control: a tap opens the lists, never the row's detail behind it.
      onClick={onOpen === undefined ? undefined : (event) => {
        event.stopPropagation();
        onOpen();
      }}
    >
      <span
        className="rc-symbol-tile"
        data-etf={etf}
        data-on-list={lists > 0}
        style={{ width: TILE_PX, height: TILE_PX, color: `var(${monogramTint(ticker)})` }}
      >
        {showMark ? (
          // Only the marks near the screen are asked for (#2814). `loading` stands before `src`: some browsers read them in order.
          <img className="rc-symbol-mark" loading="lazy" decoding="async" src={markUrl} alt="" onError={() => setFailedUrl(markUrl)} />
        ) : (
          <span className="rc-symbol-letters">{monogramLetters(ticker)}</span>
        )}
      </span>
      {lists > 0 && (
        <span className="rc-symbol-count" aria-hidden="true">
          {lists}
        </span>
      )}
    </button>
  );
}

export type WatchList = {
  id: string;
  name: string;
  holds: boolean;
  /** v1's two captions: `Your lists` and `Read by the jobs`. */
  group?: string;
  count?: number;
  /** The last press on this row was refused. */
  failed?: boolean;
  /** A press is on its way. */
  busy?: boolean;
};

export type WatchListMenuProps = {
  ticker: string;
  lists: readonly WatchList[];
  onToggle: (id: string) => void;
  /** `false`: the list was not made, so the typed name stays in its box. */
  onNewList: (name: string) => void | Promise<boolean>;
  onClose: () => void;
  /** What stands where the lists would: they are being read, could not be read, or there are none. */
  empty?: string;
  /** Why the last press changed nothing. */
  message?: string;
};

/** `watchlist-sheet`: the lists avo owns, a tick where the name is on one, and a `+ New list` row (§9.1).
 *
 * v1's menu keys (`core/reporting_common.py` `WATCHLIST_JS`): it opens on its first row, the arrows, Home and End walk
 * the rows, Escape closes it and gives the focus back, Tab and a click outside close it. A tile is not "outside": its
 * own press closes the menu or moves it to that name. */
export function WatchListMenu({ ticker, lists, onToggle, onNewList, onClose, empty, message }: WatchListMenuProps) {
  const sheet = useRef<HTMLDivElement>(null);
  const opener = useRef(typeof document === 'undefined' ? null : (document.activeElement as HTMLElement | null));
  const [naming, setNaming] = useState(false);
  const newRow = useRef<HTMLButtonElement>(null);
  const made = useRef(false);
  const [sending, setSending] = useState(false);
  const read = lists.length > 0;
  useEffect(() => {
    sheet.current?.querySelector<HTMLElement>('.rc-sheet-row')?.focus();
  }, [read]);
  // The name box goes once the list is made: the focus stays in the menu.
  useEffect(() => {
    if (naming || !made.current) return;
    made.current = false;
    newRow.current?.focus();
  }, [naming]);
  useEffect(() => {
    const outside = (e: MouseEvent) => {
      const at = e.target as Element;
      if (!sheet.current?.contains(at) && at.closest?.('[data-rc="symbol-tile"]') == null) onClose();
    };
    document.addEventListener('mousedown', outside);
    return () => document.removeEventListener('mousedown', outside);
  }, [onClose]);

  function close() {
    onClose();
    opener.current?.focus();
  }
  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === 'Escape') close();
    else if (e.key === 'Tab' && !naming) return onClose();
    else if (!naming && ['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) {
      const rows = [...e.currentTarget.querySelectorAll<HTMLElement>('.rc-sheet-row')];
      const at = rows.indexOf(document.activeElement as HTMLElement);
      const next = e.key === 'Home' ? 0 : e.key === 'End' ? rows.length - 1 : at + (e.key === 'ArrowDown' ? 1 : -1);
      rows[(next + rows.length) % rows.length]?.focus();
    } else return;
    e.preventDefault();
  }

  const groups = [...new Set(lists.map((list) => list.group ?? ''))];
  return (
    <div className="rc-sheet" data-rc="watchlist-sheet" role="menu" aria-label={`Watch lists for ${ticker}`} ref={sheet} onKeyDown={onKeyDown}>
      <p className="rc-sheet-title">{ticker} · Watch lists</p>
      {empty !== undefined && <p className="rc-sheet-empty">{empty}</p>}
      {groups.map((group) => (
        <div key={group} role="group" aria-label={group || undefined}>
          {group !== '' && (
            <p className="rc-sheet-group" aria-hidden="true">
              {group}
            </p>
          )}
          {lists
            .filter((list) => (list.group ?? '') === group)
            .map((list) => (
              <button
                type="button"
                key={list.id}
                className="rc-sheet-row"
                role="menuitemcheckbox"
                aria-checked={list.holds}
                aria-disabled={list.busy || undefined}
                title={`${list.holds ? `Take ${ticker} off` : `Put ${ticker} on`} ${list.name}`}
                onClick={() => !list.busy && onToggle(list.id)}
              >
                <span className="rc-sheet-tick" aria-hidden="true">
                  {list.holds ? '✓' : ''}
                </span>
                <span className="rc-sheet-name">{list.name}</span>
                {(list.failed || list.count !== undefined) && (
                  <span className="rc-sheet-count" data-failed={list.failed === true}>
                    {list.failed ? 'not changed' : list.count}
                  </span>
                )}
              </button>
            ))}
        </div>
      ))}
      {message !== undefined && (
        <p className="rc-sheet-note" role="status" data-rc="watch-refused">
          {message}
        </p>
      )}
      {naming ? (
        <form
          className="rc-sheet-new"
          onSubmit={(e) => {
            e.preventDefault();
            const name = String(new FormData(e.currentTarget).get('name') ?? '').trim();
            if (name === '' || sending) return;
            setSending(true);
            void Promise.resolve(onNewList(name)).then((ok) => {
              setSending(false);
              made.current = ok !== false;
              if (ok !== false) setNaming(false);
            });
          }}
        >
          <input className="rc-input" name="name" aria-label="New list name" placeholder="New list name" autoFocus />
          <button type="submit" className="rc-button">
            {sending ? 'Creating…' : 'Create'}
          </button>
        </form>
      ) : (
        <button type="button" className="rc-sheet-row" data-new="true" role="menuitem" ref={newRow} onClick={() => setNaming(true)}>
          <span className="rc-sheet-tick" aria-hidden="true">
            +
          </span>
          New list
        </button>
      )}
      {!onTickerPage(ticker) && (
        <button type="button" className="rc-sheet-row" data-new="true" role="menuitem" onClick={() => openTicker(ticker, 'row')}>
          <span className="rc-sheet-tick" aria-hidden="true">
            →
          </span>
          Ticker page
        </button>
      )}
      <button type="button" className="rc-sheet-row" data-new="true" role="menuitem" onClick={() => openBoard('module_watchlists')}>
        <span className="rc-sheet-tick" aria-hidden="true">
          →
        </span>
        Open Watch lists
      </button>
      <button type="button" className="rc-sheet-close" onClick={close}>
        Close
      </button>
    </div>
  );
}

export type SortableHeaderProps = {
  label: string;
  /** Two lines where a cell stacks two figures: `Price` over `1D | 1W` (contract §3). */
  secondLine?: string;
  sortKey: string | null;
  current: { key: string; direction: SortDirection } | null;
  /** `add`: pressed with Shift, which a table sorted by two columns reads as "then by this one". */
  onSort: (key: string, add: boolean) => void;
  /** 1 or 2 where a table is sorted by two columns, drawn beside the caret. */
  rank?: number;
  align?: 'left' | 'center' | 'right';
  /** Each figure of a stacked cell is its own sort target (contract §11). */
  extraTargets?: ReadonlyArray<{ key: string; label: string; about?: string }>;
};

/** `column-sort`: the header cell is the control, and its hit area is 44 px tall (contract §11). */
export function SortableHeader({
  label,
  secondLine,
  sortKey,
  current,
  onSort,
  rank,
  align = 'left',
  extraTargets = [],
}: SortableHeaderProps) {
  if (sortKey === null) {
    return (
      <div className="rc-th" data-align={align} data-rc="header-cell">
        <span className="rc-th-label">{label}</span>
        {secondLine !== undefined && <span className="rc-th-second">{secondLine}</span>}
      </div>
    );
  }
  return (
    <div className="rc-th" data-align={align} data-rc="column-sort">
      <button
        type="button"
        className="rc-th-button"
        onClick={(event) => onSort(sortKey, event.shiftKey)}
        // `aria-sort` says the way, not which of two sorted columns comes first.
        aria-label={`Sort by ${label}${rank === undefined ? '' : rank === 1 ? ', sorts first' : ', sorts second'}`}
      >
        <span className="rc-th-label">{label}</span>
        <span className="rc-th-caret" aria-hidden="true">
          {caretFor(current, sortKey)}
          {rank}
        </span>
      </button>
      {extraTargets.length > 0 && (
        <span className="rc-th-second">
          {extraTargets.map((target, index) => (
            <span key={target.key}>
              {index > 0 && <span className="rc-th-split" aria-hidden="true" />}
              <button
                type="button"
                className="rc-th-sub"
                onClick={(event) => onSort(target.key, event.shiftKey)}
                aria-label={`Sort by ${target.about ?? target.label}`}
              >
                {target.label}
                <span className="rc-th-caret" aria-hidden="true">
                  {caretFor(current, target.key)}
                </span>
              </button>
            </span>
          ))}
        </span>
      )}
      {extraTargets.length === 0 && secondLine !== undefined && <span className="rc-th-second">{secondLine}</span>}
    </div>
  );
}

/** The price cell: the price, then `1D` and `1W` under it, split by the column's own centre line (contract §3).
 * No price, no `1D` and no `1W` is an empty cell; with one of them, a missing one shows "—" in its place
 * (contract §11), and with neither horizon the second line is left out. `precision` is the column's, as the table's other cells use it. */
export function PriceStack({
  cell,
  symbol = '',
  precision,
  move = pct,
}: {
  cell: PriceCell;
  symbol?: string;
  precision?: number;
  /** How a `1D` / `1W` move prints; a board with its own v1 form passes it (Fundamentals: `screener/select.ts` `move`). */
  move?: (value: number | null) => string;
}) {
  const moves = !isMissing(cell.d1) || !isMissing(cell.w1);
  if (isMissing(cell.price) && !moves) return null;
  return (
    <span className="rc-price" data-rc="price-cell">
      <span className="rc-price-value">{isMissing(cell.price) ? MISSING : priceText(cell.price, symbol, precision)}</span>
      {moves && (
        <span className="rc-price-changes">
          <span className="rc-price-d1" data-tone={signTone(cell.d1)}>
            {move(cell.d1)}
          </span>
          <span className="rc-price-split" aria-hidden="true">
            |
          </span>
          <span className="rc-price-w1" data-tone={signTone(cell.w1)}>
            {move(cell.w1)}
          </span>
        </span>
      )}
    </span>
  );
}

export type RangeBarProps = {
  low: number;
  high: number;
  value: number | null;
  /** The two end labels, so the bar is not read against a legend elsewhere. */
  lowLabel?: string;
  highLabel?: string;
};

/** `range-bar`: an in-row graphic (contract §9). */
export function RangeBar({ low, high, value, lowLabel, highLabel }: RangeBarProps) {
  const span = high - low;
  const at = isMissing(value) || span <= 0 ? null : Math.min(100, Math.max(0, (((value as number) - low) / span) * 100));
  return (
    <span className="rc-range" data-rc="range-bar" role="img" aria-label={`${low} to ${high}, at ${value ?? 'no value'}`}>
      <span className="rc-range-low">{lowLabel ?? low}</span>
      <span className="rc-range-track">
        {at !== null && <span className="rc-range-dot" style={{ left: `${at}%` }} />}
      </span>
      <span className="rc-range-high">{highLabel ?? high}</span>
    </span>
  );
}

export type HeatCellProps = {
  value: Value;
  text: string;
  /** 0..1 — how strong the tint is. The rule behind it is printed on the screen, not left to a legend (§9). */
  intensity: number;
};

/** `heat-cell`: the colour rule is printed on the screen, not left to a legend (contract §9). */
export function HeatCell({ value, text, intensity }: HeatCellProps) {
  const tone: Tone = signTone(value) === 'neutral' ? 'neutral' : signTone(value);
  const alpha = Math.min(1, Math.max(0, intensity));
  return (
    <span className="rc-heat" data-rc="heat-cell" data-tone={tone} style={{ opacity: 0.35 + alpha * 0.65 }}>
      {text}
    </span>
  );
}

export type SparklineProps = {
  points: readonly number[];
  width?: number;
  height?: number;
  label: string;
  /** A rise is bad news (a yield, a credit spread): a rising line takes the neg tone (#2098). */
  upIsBad?: boolean;
};

/** `sparkline`: an inline SVG line, drawn from the panel's own series and nothing else (contract §10). */
export function Sparkline({ points, width = 72, height = 20, label, upIsBad = false }: SparklineProps) {
  if (points.length < 2) {
    return (
      <span className="rc-sparkline" data-rc="sparkline" data-empty="true" role="img" aria-label={`${label}: no series`}>
        —
      </span>
    );
  }
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const step = width / (points.length - 1);
  const path = points
    .map((point, index) => `${index === 0 ? 'M' : 'L'}${(index * step).toFixed(1)} ${(height - ((point - min) / span) * height).toFixed(1)}`)
    .join(' ');
  const rising = points[points.length - 1] >= points[0];
  return (
    <svg
      className="rc-sparkline"
      data-rc="sparkline"
      data-tone={rising !== upIsBad ? 'pos' : 'neg'}
      viewBox={`0 0 ${width} ${height}`}
      width={width}
      height={height}
      role="img"
      aria-label={label}
    >
      <path d={path} fill="none" stroke="currentColor" strokeWidth="1.4" />
    </svg>
  );
}
