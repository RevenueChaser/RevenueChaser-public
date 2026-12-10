/** The watch list on the screener (Fundamentals plan step 5b, W11): the symbol tile is the control (contract §9.1).
 *
 * The lists come from the dashboard's `/api/watchlists` through the door's proxy, as the Live screen reads them;
 * a tile wears the on-a-list mark when its ticker is on any list, and a tap opens `WatchListMenu` with a tick on
 * each list that holds the name. A tick is written with v1's own press, `POST /api/watchlists/<id>/tick/<ticker>`,
 * and the menu changes only when the dashboard answers: a refused press leaves the ticks as they were and says so
 * in the menu (contract §8: a refusal shows its reason, never a silent no-op). The door does not forward the tick
 * today, on purpose (`v2/door/proxy.py`: a tick can remove a name, and a removal is a guarded press).
 */
import { useEffect, useMemo, useState } from 'react';

import { WatchListMenu } from '../components';
import type { WatchList } from '../components/cells';

export type OwnList = { id: string; name: string; tickers: string[] };

const PROXY = '/api/v1/proxy/api/watchlists';

/** The menu's words when a press is refused, or for `+ New list`, which the door does not carry either. */
export const LISTS_IN_V1 = 'Lists are edited in v1 for now.';

/** The menu's rows for one ticker: every list, ticked where it holds the name. */
export function menuFor(lists: readonly OwnList[], ticker: string): WatchList[] {
  return lists.map((list) => ({ id: list.id, name: list.name, holds: list.tickers.includes(ticker) }));
}

export function useWatchLists(fetchFn: typeof fetch = fetch) {
  const [lists, setLists] = useState<OwnList[]>([]);
  const [refused, setRefused] = useState(false);

  useEffect(() => {
    let live = true;
    fetchFn(PROXY, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : { lists: [] }))
      .then((d: { lists?: OwnList[] }) => {
        if (live) setLists((d.lists ?? []).map((l) => ({ id: l.id, name: l.name, tickers: l.tickers ?? [] })));
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [fetchFn]);

  const held = useMemo(() => new Set(lists.flatMap((l) => l.tickers)), [lists]);

  function toggle(id: string, ticker: string) {
    const on = !lists.find((l) => l.id === id)?.tickers.includes(ticker);
    fetchFn(`${PROXY}/${encodeURIComponent(id)}/tick/${encodeURIComponent(ticker)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-RC-Panel': 'fundamentals' },
      body: JSON.stringify({ on }),
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((answer: { on?: boolean } | null) => {
        if (typeof answer?.on !== 'boolean') {
          setRefused(true);
          return;
        }
        const now = answer.on;
        setLists((current) =>
          current.map((l) =>
            l.id !== id ? l : { ...l, tickers: now ? [...l.tickers.filter((t) => t !== ticker), ticker] : l.tickers.filter((t) => t !== ticker) },
          ),
        );
      })
      .catch(() => setRefused(true));
  }

  return { lists, held, toggle, refused };
}

export type WatchSheetProps = {
  ticker: string;
  lists: readonly OwnList[];
  onToggle: (id: string, ticker: string) => void;
  onClose: () => void;
  /** True once a tick press was refused: the menu says where lists are edited. */
  refused?: boolean;
};

/** The sheet over the page, bottom right. shortcut: `+ New list` and a refused tick say "edited in v1", because the
 * door's route table carries neither `/api/watchlists/new` nor the tick press; wire both when it does. */
export function WatchSheet({ ticker, lists, onToggle, onClose, refused = false }: WatchSheetProps) {
  const [asked, setAsked] = useState(false);
  return (
    <div className="rc-sheet-anchor" style={{ position: 'fixed', right: 16, bottom: 16, zIndex: 40 }}>
      <WatchListMenu
        ticker={ticker}
        lists={menuFor(lists, ticker)}
        onToggle={(id) => onToggle(id, ticker)}
        onNewList={() => setAsked(true)}
        onClose={onClose}
      />
      {(refused || asked) && (
        <p className="rc-sheet-note" role="status" data-rc="watch-refused">
          {LISTS_IN_V1}
        </p>
      )}
    </div>
  );
}
