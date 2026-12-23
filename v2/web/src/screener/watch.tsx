/** The watch lists on a board's tickers (Fundamentals plan step 5b, W11): the symbol tile is the control (contract §9.1).
 *
 * The lists come from the dashboard's `/api/watchlists` through the door's proxy. A tile wears the number of lists its
 * ticker is on, and a tap opens `WatchListMenu` with a tick on each list that holds the name. A tick is v1's own press,
 * `POST /api/watchlists/<id>/tick/<ticker>`, and the menu changes only when the dashboard answers: a refused press
 * leaves the ticks as they were and says why (contract §8: a refusal shows its reason, never a silent no-op).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { WatchListMenu } from '../components';
import type { WatchList } from '../components/cells';

export type OwnList = { id: string; name: string; group: string; count: number; tickers: string[] };

const PROXY = '/api/v1/proxy/api/watchlists';

/** What the dashboard writes down as the board a press came from (v1's `X-RC-Panel`), from the board's key. */
export const panelName = (board: string) => board.replace('module_', '');

const pressKey = (id: string, ticker: string) => `${id}|${ticker}`;

type Answer = { ok?: boolean; on?: boolean; error?: string; detail?: string; list_id?: string };

export function useWatchLists(panel: string, fetchFn: typeof fetch = fetch) {
  const [lists, setLists] = useState<OwnList[]>([]);
  const [status, setStatus] = useState<'reading' | 'failed' | 'ready'>('reading');
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set());
  /** The refused presses of the open menu, and the last one's reason. */
  const [failed, setFailed] = useState<ReadonlySet<string>>(new Set());
  const [message, setMessage] = useState<string | undefined>(undefined);
  // Presses answered while a read was on its way are newer than what it brings.
  const touched = useRef(new Map<string, boolean>());

  const reads = useRef(0);

  /** Reads the lists; false when they could not be read. An answer older than the last read's start is dropped. */
  const load = useCallback((): Promise<boolean> => {
    const mine = ++reads.current;
    setStatus('reading');
    touched.current.clear();
    return fetchFn(PROXY, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((d: { lists?: Array<Partial<OwnList> & { id: string; name: string }> }) => {
        if (mine !== reads.current) return true;
        setLists(
          (d.lists ?? []).map((l) => {
            const has = new Set(l.tickers ?? []);
            for (const [key, on] of touched.current) {
              const at = key.lastIndexOf('|');
              if (key.slice(0, at) !== l.id) continue;
              if (on) has.add(key.slice(at + 1));
              else has.delete(key.slice(at + 1));
            }
            return { id: l.id, name: l.name, group: l.group ?? '', count: l.count ?? has.size, tickers: [...has] };
          }),
        );
        setStatus('ready');
        return true;
      })
      .catch(() => {
        if (mine !== reads.current) return true;
        setStatus('failed');
        return false;
      });
  }, [fetchFn]);
  useEffect(() => void load(), [load]);

  const on = useMemo(() => {
    const n = new Map<string, number>();
    for (const l of lists) for (const t of l.tickers) n.set(t, (n.get(t) ?? 0) + 1);
    return n;
  }, [lists]);
  const count = useCallback((ticker: string) => on.get(ticker) ?? 0, [on]);

  function press(path: string, body: unknown): Promise<Answer> {
    return fetchFn(`${PROXY}/${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-RC-Panel': panel },
      body: JSON.stringify(body),
    }).then(async (r) => {
      const answer = (await r.json().catch(() => ({}))) as Answer;
      if (!r.ok || answer.ok !== true) throw new Error(answer.error ?? answer.detail ?? `HTTP ${r.status}`);
      return answer;
    });
  }
  const reason = (e: unknown) => (e instanceof Error ? e.message : String(e));

  /** One press on one list; answers with the refusal's words, or null. */
  async function toggle(id: string, ticker: string, want = !lists.find((l) => l.id === id)?.tickers.includes(ticker)): Promise<string | null> {
    const key = pressKey(id, ticker);
    setBusy((now) => new Set(now).add(key));
    setFailed((now) => new Set([...now].filter((k) => k !== key)));
    setMessage(undefined);
    try {
      const now = (await press(`${encodeURIComponent(id)}/tick/${encodeURIComponent(ticker)}`, { on: want })).on === true;
      touched.current.set(key, now);
      setLists((current) =>
        current.map((l) => {
          if (l.id !== id || l.tickers.includes(ticker) === now) return l;
          return now
            ? { ...l, count: l.count + 1, tickers: [...l.tickers, ticker] }
            : { ...l, count: Math.max(0, l.count - 1), tickers: l.tickers.filter((t) => t !== ticker) };
        }),
      );
      return null;
    } catch (e) {
      setFailed((now) => new Set(now).add(key));
      setMessage(`Not changed: ${reason(e)}`);
      return reason(e);
    } finally {
      setBusy((now) => new Set([...now].filter((k) => k !== key)));
    }
  }

  /** A new list with the open name on it; false when the list was not made. */
  async function create(name: string, ticker: string): Promise<boolean> {
    setMessage(undefined);
    let id: string | undefined;
    try {
      id = (await press('new', { name })).list_id;
    } catch (e) {
      setMessage(`Not made: ${reason(e)}`);
      return false;
    }
    const read = await load();
    const off = id === undefined ? 'the dashboard did not name the new list' : await toggle(id, ticker, true);
    const said = [
      ...(off === null ? [] : [`${ticker} could not be put on it: ${off}`]),
      ...(read ? [] : ['the lists could not be read again; close and open this menu']),
    ];
    if (said.length > 0) setMessage(`“${name}” was made, but ${said.join('; ')}`);
    return true;
  }

  /** The menu opens clean, and reads the lists again when the last read failed (v1 #2130). */
  function opened() {
    setFailed(new Set());
    setMessage(undefined);
    if (status === 'failed') void load();
  }

  /** The menu's rows for one ticker: every list, ticked where it holds the name. */
  function rows(ticker: string): WatchList[] {
    return lists.map((l) => ({
      id: l.id,
      name: l.name,
      group: l.group,
      count: l.count,
      holds: l.tickers.includes(ticker),
      failed: failed.has(pressKey(l.id, ticker)),
      busy: busy.has(pressKey(l.id, ticker)),
    }));
  }

  return { lists, status, count, rows, toggle, create, opened, message, reload: load };
}

export type WatchSheetProps = { ticker: string; watch: ReturnType<typeof useWatchLists>; onClose: () => void };

const EMPTY = {
  reading: 'Reading the lists…',
  failed: 'The lists could not be read. Close and open this menu to try again.',
  ready: 'No watch lists yet.',
};

/** The sheet over the page, bottom right. Mount it with `key={ticker}`: another name is another menu. */
export function WatchSheet({ ticker, watch, onClose }: WatchSheetProps) {
  const { opened } = watch;
  useEffect(opened, []); // once, when the menu opens
  const lists = watch.rows(ticker);
  return (
    <div className="rc-sheet-anchor" style={{ position: 'fixed', right: 16, bottom: 16, zIndex: 40 }}>
      <WatchListMenu
        ticker={ticker}
        lists={lists}
        empty={lists.length === 0 ? EMPTY[watch.status] : undefined}
        message={watch.message}
        onToggle={(id) => void watch.toggle(id, ticker)}
        onNewList={(name) => watch.create(name, ticker)}
        onClose={onClose}
      />
    </div>
  );
}
