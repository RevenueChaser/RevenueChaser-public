/** The stored closes of a watch list and the day's change against them (#2390): what moved, and a price for a name
 * without a live quote. The closes are the Watch lists board's own rows, read through the door's proxy.
 *
 * The whole column speaks of one day (`changeSpan`), so two names are never ranked by the moves of two days.
 */
import { useEffect, useState } from 'react';

import { nyDay } from '../format/format';
import type { Feed, Quote } from './quotes';

export interface Close {
  last: number;
  /** The close before it. */
  before: number | null;
  /** The session of `last`, `2026-12-23`, and of `before`. */
  day: string;
  beforeDay: string | null;
  /** The ex-date of a split after it: from that day the close is on another share count than a quote. */
  split: string | null;
}
export type Closes = ReadonlyMap<string, Close>;

type BoardRow = { t: string; last: number | null; chg: number | null; day?: string | null; prev_day?: string | null; split?: string | null };
type Board = { payload: { list: { id: string }; sections: { rows: BoardRow[] }[] } };
const HOUR_MS = 3_600_000;

export function closesOf(board: Board): Closes {
  const rows = board.payload.sections.flatMap((s) => s.rows).filter((r) => r.last !== null && r.day);
  return new Map(
    rows.map((r) => [r.t, { last: r.last!, before: r.chg === null ? null : r.last! - r.chg, day: r.day!, beforeDay: r.prev_day ?? null, split: r.split ?? null }]),
  );
}

/** The closes of one list, read again when its names change and every hour: a session is stored the next morning, about
 * 07:00 in New York. `null` until they are there; a read that fails later leaves the ones it had, each with its own day. */
export function useCloses(list: string | null, tickers: readonly string[], nowMs: number): { closes: Closes | null; failed: boolean } {
  const [got, setGot] = useState<{ list: string; closes: Closes | null; failed: boolean } | null>(null);
  const hour = Math.floor(nowMs / HOUR_MS);
  const names = tickers.join(' ');
  useEffect(() => {
    if (list === null) return undefined;
    let gone = false;
    fetch(`/api/v1/proxy/api/watchlists/${encodeURIComponent(list)}/board`, { cache: 'no-store' })
      .then((r) => (r.ok ? (r.json() as Promise<Board>) : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((board) => {
        if (board.payload.list.id !== list) throw new Error('another list'); // an unknown id opens the first one
        const closes = closesOf(board);
        if (!gone) setGot({ list, closes, failed: false });
      })
      .catch(() => {
        if (!gone) setGot((old) => ({ list, closes: old?.list === list ? old.closes : null, failed: true }));
      });
    return () => {
      gone = true;
    };
  }, [list, names, hour]);
  return got !== null && got.list === list ? got : { closes: null, failed: false };
}

/** The session the change column speaks of and the one before it: today from the opening bell of a trading day, else the
 * last one. `null` while the feed has not said what day it is. */
export type Span = { day: string; before: string };
export function changeSpan(feed: Feed, minutes: number, nowMs: number): Span | null {
  if (!feed.prior) return null;
  const [last, before] = feed.prior;
  return feed.trading_day === true && minutes >= 9 * 60 + 30 ? { day: nyDay(nowMs), before: last } : { day: last, before };
}

/** One name's change over that session, percent. Once its close is stored it is the settled one; until then the last
 * price, also one from outside market hours, against the close before. `null` when a part is missing or of another day:
 * never a change over two sessions, nor over a split. */
export function changeOf(q: Quote | undefined, close: Close | undefined, span: Span | null): number | null {
  if (close === undefined || span === null) return null;
  if (close.day === span.day) return close.before && close.beforeDay === span.before ? (close.last / close.before - 1) * 100 : null;
  if (close.day !== span.before || q?.last === undefined || nyDay(q.ts * 1000) < span.day) return null;
  if (close.split !== null && close.split <= span.day) return null;
  return (q.last / close.last - 1) * 100;
}

/** The biggest move first, up or down; names without one stay below, in the list's own order. */
export function byMove(tickers: readonly string[], change: (sym: string) => number | null): string[] {
  const size = new Map(
    tickers.map((s) => {
      const moved = change(s);
      return [s, moved === null ? -1 : Math.abs(moved)];
    }),
  );
  return [...tickers].sort((a, b) => size.get(b)! - size.get(a)!);
}
