/** The live screen (#1765), at `?view=live&list=<id>`: one watch list, its prices as the ingest sees them.
 *
 * Plan section 4 rules 6-9: a feed-down banner from `rc:feed`; a quiet symbol shows its quote's age, never "stale"
 * (A8); outside US market hours "closed" with the last quote and its time; every live price carries a live mark
 * and its time (A17). A symbol past the 90-line cap stays in its row and says so, it is never dropped. The candle
 * chart comes in the next step, with the ingest's bars.
 */
import { useEffect, useMemo, useRef, useState } from 'react';

import { amsterdamTime, num, price } from '../format/format';
import { QuoteStore, startPolling, useFeed, useQuote, type Feed } from './quotes';
import './live.css';

interface WatchList {
  id: string;
  name: string;
  tickers: string[];
}

/** US equity hours, 09:30-16:00 New York, Monday to Friday (holidays read as open: the feed then says closed by its silence). */
export function marketOpen(ms: number): boolean {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York',
    weekday: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(new Date(ms));
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  if (get('weekday') === 'Sat' || get('weekday') === 'Sun') return false;
  const minutes = Number(get('hour')) * 60 + Number(get('minute'));
  return minutes >= 9 * 60 + 30 && minutes < 16 * 60;
}

/** The one line above the table: what the feed is doing, in words a glance can take. */
export function feedLine(feed: Feed, reached: boolean, open: boolean, lastMs: number | null): { tone: string; text: string } {
  if (!reached) return { tone: 'muted', text: 'Connecting to the live feed' };
  if (feed.state === 'down') {
    const since = Number(feed.since);
    return { tone: 'amber', text: since > 0 ? `Feed down since ${amsterdamTime(since * 1000)}` : `Feed down${feed.last_error ? ` · ${feed.last_error}` : ''}` };
  }
  if (feed.state === 'stale') return { tone: 'amber', text: 'Feed stale · the ingest stopped answering' };
  if (!open) return { tone: 'muted', text: lastMs === null ? 'Market closed' : `Market closed · last quote ${amsterdamTime(lastMs)}` };
  return { tone: 'pos', text: `Live · ${feed.lines_used || 0} lines` };
}

function quoteTime(tsSeconds: number, nowMs: number): string {
  const ageS = Math.max(0, Math.round(nowMs / 1000 - tsSeconds));
  return ageS < 60 ? `${ageS}s` : amsterdamTime(tsSeconds * 1000);
}

function Row({ store, sym, why, nowMs, open }: { store: QuoteStore; sym: string; why?: string; nowMs: number; open: boolean }) {
  const q = useQuote(store, sym);
  return (
    <tr data-sym={sym}>
      <td className="l"><b>{sym}</b></td>
      <td className="c num">{q?.last === undefined ? '—' : price(q.last)}</td>
      <td className="c num">{q?.bid === undefined ? '—' : price(q.bid)}</td>
      <td className="c num">{q?.ask === undefined ? '—' : price(q.ask)}</td>
      <td className="c num">{q?.vol === undefined ? '—' : num(q.vol)}</td>
      <td className="r">
        {why !== undefined ? (
          <span className="rc-live-off" title={why}>not live{why.includes('cap') ? ' (line cap)' : ''}</span>
        ) : q === undefined ? (
          '—'
        ) : (
          <span className={open ? 'rc-live-mark' : 'rc-live-age'}>{open ? 'live · ' : ''}{quoteTime(q.ts, nowMs)}</span>
        )}
      </td>
    </tr>
  );
}

export default function LiveScreen() {
  const store = useMemo(() => new QuoteStore(), []);
  const [lists, setLists] = useState<WatchList[]>([]);
  const [listId, setListId] = useState<string | null>(() => new URLSearchParams(window.location.search).get('list'));
  const [nowMs, setNowMs] = useState(() => Date.now());
  const need = useRef<{ list: string | null }>({ list: listId });
  need.current.list = listId;
  const { feed, reached } = useFeed(store);

  useEffect(() => {
    fetch('/api/v1/proxy/api/watchlists', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : { lists: [] }))
      .then((d: { lists?: WatchList[] }) => {
        const own = (d.lists ?? []).filter((l) => (l.tickers ?? []).length > 0);
        setLists(own);
        setListId((cur) => cur ?? own[0]?.id ?? null);
      })
      .catch(() => setLists([]));
  }, []);

  useEffect(() => startPolling(store, () => need.current), [store]);
  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 1_000);
    return () => clearInterval(t);
  }, []);

  function pick(id: string) {
    setListId(id);
    const q = new URLSearchParams(window.location.search);
    q.set('list', id);
    window.history.replaceState(null, '', `${window.location.pathname}?${q.toString()}`);
  }

  const list = lists.find((l) => l.id === listId);
  const tickers = list?.tickers ?? [];
  const lastTs = tickers.reduce<number | null>((m, s) => {
    const ts = store.quote(s)?.ts;
    return ts === undefined ? m : Math.max(m ?? 0, ts);
  }, null);
  const open = marketOpen(nowMs);
  const line = feedLine(feed, reached, open, lastTs === null ? null : lastTs * 1000);

  return (
    <main className="rc-live" data-rc="live-screen">
      <div className="rc-live-bar">
        <label className="l">
          <b>Live</b>{' '}
          <select value={listId ?? ''} onChange={(e) => pick(e.target.value)} aria-label="Watch list">
            {lists.map((l) => (
              <option key={l.id} value={l.id}>{l.name}</option>
            ))}
          </select>
        </label>
        <span className={`rc-live-feed rc-tone-${line.tone}`} role="status">{line.text}</span>
      </div>
      <table className="rc-live-table">
        <thead>
          <tr>
            <th className="l">Ticker</th>
            <th className="c">Last $</th>
            <th className="c">Bid</th>
            <th className="c">Ask</th>
            <th className="c">Vol</th>
            <th className="r">Quote</th>
          </tr>
        </thead>
        <tbody>
          {tickers.map((sym) => (
            <Row key={sym} store={store} sym={sym} why={feed.not_live[sym]} nowMs={nowMs} open={open} />
          ))}
        </tbody>
      </table>
      <p className="rc-live-note">Prices from IBKR snapshots, about one a second. A board price carries its own as-of date.</p>
    </main>
  );
}
