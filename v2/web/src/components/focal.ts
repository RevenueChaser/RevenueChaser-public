/** The company a board is about, for a board that shows one at a time (Value Chain, Relatedness): v1's ticker combobox
 * (`core/static/rc_filters.js`), the name that is open, and what is said of a name that cannot be opened. */
import { useEffect, useMemo, useState } from 'react';

import type { Suggestion } from './suggest';
import { matchTickers, pickerFoot, useTickerNames, type TickerName } from './tickers';

/** v1's combobox lists this many names. */
export const PICKS = 100;

/** The row a ticker names, however its share class is written (BRK.B, BRK-B); else the row of its company's other class. */
export function rowOf<T extends TickerName>(rows: readonly T[], ticker: string): T | undefined {
  const key = (t: string) => t.trim().toUpperCase().replace(/[./]/g, '-');
  return rows.find((r) => key(r.ticker) === key(ticker)) ?? rows.find((r) => r.also?.some((t) => key(t) === key(ticker)));
}

/** v1's picker: the ranked names among the filtered ones, and in words what the list leaves out. An untouched box
 * (`typed` empty) lists every name, the open company first, so Enter keeps it. An exact ticker the list cannot hold
 * stands first and says why, so Enter never takes a name that only contains it (LMT, CLMT; #2677). Without the full
 * ticker list (`names` empty) nobody can say whether what is typed is another ticker (SPY, SYRE), so no row is picked. */
export function pickerList(
  visible: readonly TickerName[], rows: readonly TickerName[], names: readonly TickerName[], typed: string, focal: string | null,
  failed = false,
): { suggestions: Suggestion[]; foot: string[]; unpicked?: boolean } {
  const open = visible.filter((r) => r.ticker === focal);
  const found = typed === '' ? [...open, ...visible.filter((r) => r.ticker !== focal)] : matchTickers(visible, typed, Infinity);
  const suggestions = found.slice(0, PICKS).map((r) => ({ id: r.ticker, label: r.ticker, detail: r.name }));
  if (typed === '') return { suggestions, foot: pickerFoot(found.length, 0, PICKS) };
  const hidden = matchTickers(rows, typed, Infinity).length - found.length;
  if (rowOf(visible, typed) !== undefined) return { suggestions, foot: pickerFoot(found.length, hidden, PICKS) };
  const kept = rowOf(rows, typed);
  const away = kept ?? rowOf(names, typed);
  if (away === undefined) {
    const lines = pickerFoot(found.length, hidden, PICKS);
    if (names.length > 0) return { suggestions, foot: lines };
    const wait = failed ? 'The full ticker list did not load: choose a row, Enter takes none' : 'Loading the full ticker list…';
    return { suggestions, foot: [...lines, wait], unpicked: true };
  }
  const why = kept ? 'hidden by your filters' : 'not on this board';
  return {
    suggestions: [{ id: away.ticker, label: away.ticker, detail: `${away.name} · ${why}` }, ...suggestions],
    foot: pickerFoot(found.length + 1, kept ? hidden - 1 : hidden, PICKS),
  };
}

type Options<T extends TickerName> = {
  /** `no data` is a board without a run; `down` did not load, and says only that. */
  status: 'loading' | 'no data' | 'down' | 'ready';
  rows: readonly T[];
  /** The rows the filters and the search leave. */
  visible: readonly T[];
  /** A name asked for before the rows are there (the address). */
  asked?: string | null;
  /** The name the board opens on; keep the function stable. Without it, the first row. */
  first?: (visible: readonly T[]) => string | null;
};

export function useFocal<T extends TickerName>({ status, rows, visible, asked: from = null, first }: Options<T>) {
  const ready = status === 'ready';
  const [focal, setFocal] = useState<string | null>(null);
  // A company asked for by a pick or a saved view, until the rows answer; `away` is one the board could not open.
  const [asked, setAsked] = useState<string | null>(from);
  const [away, setAway] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [names, askNames, namesFailed] = useTickerNames();
  const row = useMemo(() => rows.find((r) => r.ticker === focal), [rows, focal]);
  const focalText = row === undefined ? '' : `${row.ticker} — ${row.name || row.ticker}`;

  // v1 `rebuildOptions`: a focal company filtered out gives way to the first visible one.
  useEffect(() => {
    if (!ready) return;
    if (focal !== null && visible.some((r) => r.ticker === focal)) return;
    setFocal((focal === null ? first?.(visible) : undefined) ?? visible[0]?.ticker ?? null);
  }, [ready, visible, focal, first]);

  // The full ticker list, once the board is there: the box needs it to know a ticker that is not on this board (#2677).
  useEffect(() => {
    if (ready) askNames();
  }, [ready, askNames]);

  // A name that is not here is said, and the open company stays (#2627). A board that did not load says only that.
  useEffect(() => {
    if (status === 'loading' || asked === null) return;
    setAsked(null);
    if (status !== 'ready') return setAway(status === 'no data' ? asked.trim().toUpperCase() : null);
    const found = rowOf(visible, asked);
    if (found !== undefined) setFocal(found.ticker);
    if (found === undefined || found.ticker === focal) setText(focalText);
    setAway(found === undefined ? asked.trim().toUpperCase() : null);
  }, [status, visible, asked, focal, focalText]);

  // The words are for one pick: once its row can be seen they are over, also when a filter hides it again.
  useEffect(() => {
    if (away !== null && rowOf(visible, away) !== undefined) setAway(null);
  }, [away, visible]);

  useEffect(() => setText(focalText), [focal, focalText]);

  const typed = text === focalText ? '' : text.trim();
  const list = useMemo(() => pickerList(visible, rows, names, typed, focal, namesFailed), [visible, rows, names, typed, focal, namesFailed]);

  return {
    focal,
    row,
    /** The box: its text and its list. */
    box: { value: text, onChange: setText, onFirstUse: askNames, onPick: (s: Suggestion) => setAsked(s.id), ...list },
    ask: setAsked,
    /** Back to the board's own first name. */
    reset() {
      setFocal(null);
      setAway(null);
    },
    /** The name that could not be opened and why, or null. */
    away: away === null ? null : { ticker: away, hidden: rowOf(rows, away) !== undefined, known: rowOf(names, away) !== undefined },
  };
}
