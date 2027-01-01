/** The live screen (#1765), at `?view=live&list=<id>&sym=<ticker>`: one watch list, its prices as the ingest sees
 * them, and the chart of the ticker opened from it, with its bar size and indicators (`tf=`, `ind=`; #1684).
 *
 * Plan section 4 rules 6-9: a feed-down banner from `rc:feed`; a quiet symbol shows its quote's age, never "stale"
 * (A8); outside US market hours "closed" with the last quote and its time; every live price carries a live mark
 * and its time (A17). A symbol past the 90-line cap stays in its row and says so, it is never dropped.
 * The biggest move of the day stands on top (#2390, avo 25 Dec 2026), until the reader asks for the list's own order.
 */
import { useEffect, useMemo, useState, useSyncExternalStore, type FormEvent } from 'react';

import { CandleChart, DeltaChip, Notice, Panel, SegmentedControl, SkeletonRows, SymbolTile } from '../components';
import { amsterdamTime, dayText, num, nyDay, price, sameSession, stamp } from '../format/format';
import { useWatchLists, WatchSheet } from '../screener/watch';
import { startBars, startDaily, type Bars } from './bars';
import { byMove, changeOf, changeSpan, useCloses, type Close } from './closes';
import { FlowPanel } from './FlowPanel';
import { IndicatorMenu } from './IndicatorMenu';
import { clean, DAY, keepChoice, loadRegistry, query, sizeName, startChoice, type Choice, type Registry } from './indicators';
import { QuoteStore, startStream, useFeed, useQuote, type Feed } from './quotes';
import './live.css';

/** `v2/live/wants.py` `KEY`: what the door accepts as a ticker. */
const TICKER = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
/** A look elsewhere this short keeps the option flow. The server drops it seconds after the request does, and its sums with it. */
export const HOLD_MS = 45_000;
const CHART_PX = { Compact: 320, Expanded: 520 } as const;

/** Set to `list` while the reader wants the list's own order. */
const ORDER_KEY = 'rc.v2.live.order';

function keptOrder(): boolean {
  try {
    return window.localStorage.getItem(ORDER_KEY) !== 'list';
  } catch {
    return true;
  }
}

function keepOrder(moves: boolean): void {
  try {
    window.localStorage.setItem(ORDER_KEY, moves ? 'move' : 'list');
  } catch {
    // Storage is blocked: the order still changes, this page only.
  }
}

/** New York's weekday and minutes since midnight. */
function nyClock(ms: number): { weekday: string; minutes: number } {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York',
    weekday: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(new Date(ms));
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  return { weekday: get('weekday'), minutes: Number(get('hour')) * 60 + Number(get('minute')) };
}

/** US equity hours, 09:30-16:00 New York, Monday to Friday. The door names the holidays (`Feed.trading_day`) and
 * when today ends (`Feed.closes`): 13:00 on a half day. */
export function marketOpen(ms: number, closes?: number | null): boolean {
  if (closes != null && ms >= closes * 1000) return false;
  const { weekday, minutes } = nyClock(ms);
  if (weekday === 'Sat' || weekday === 'Sun') return false;
  return minutes >= 9 * 60 + 30 && minutes < 16 * 60;
}

/** The one line above the table: what the feed is doing, in words a glance can take. */
export function feedLine(feed: Feed, reached: boolean, open: boolean, lastMs: number | null, nowMs = Date.now()): { tone: string; text: string } {
  if (!reached) return { tone: 'muted', text: 'Connecting to the live feed' };
  if (feed.state === 'down') {
    const since = Number(feed.since);
    const from = since > 0 ? ` since ${amsterdamTime(since * 1000)}` : '';
    return { tone: 'amber', text: `Feed down${from}${feed.last_error ? ` · ${feed.last_error}` : ''}` };
  }
  if (feed.state === 'stale') return { tone: 'amber', text: 'Feed stale · the ingest stopped answering' };
  if (!open) return { tone: 'muted', text: lastMs === null ? 'Market closed' : `Market closed · last quote ${stamp(lastMs, nowMs)}` };
  return { tone: 'pos', text: `Live · ${feed.lines_used || 0} lines` };
}

function quoteTime(tsSeconds: number, nowMs: number): string {
  const ageS = Math.max(0, Math.round(nowMs / 1000 - tsSeconds));
  return ageS < 60 ? `${ageS}s` : stamp(tsSeconds * 1000, nowMs);
}

type RowProps = {
  store: QuoteStore;
  sym: string;
  why?: string;
  close?: Close;
  change: (sym: string) => number | null;
  nowMs: number;
  open: boolean;
  chosen: boolean;
  onLists: number;
  onChoose: (sym: string) => void;
  onOpenLists: (sym: string) => void;
};

/** Why a ticker has no live quote, in the few words a cell holds. What is not the ingest's own reason is IBKR's refusal. */
const shortWhy = (why: string) => (why.includes('cap') ? 'line cap' : why.includes('options flow') ? 'options flow' : 'IBKR refused');
const notLive = (why: string) => `not live (${shortWhy(why)})`;

/** The quote's own mark: live with its age, the time of the last one, or why the ticker has none (A17): in short in a
 * row, in full (`whole`) at the opened ticker. */
function QuoteMark({ ts, why, nowMs, open, whole = false }: { ts?: number; why?: string; nowMs: number; open: boolean; whole?: boolean }) {
  if (why !== undefined) return <span className="rc-live-off" title={why}>{whole ? `not live: ${why}` : notLive(why)}</span>;
  if (ts === undefined) return '—';
  const live = open && sameSession(ts * 1000, nowMs); // an older session's price is never live
  return <span className={live ? 'rc-live-mark' : 'rc-live-age'}>{live ? 'live · ' : ''}{quoteTime(ts, nowMs)}</span>;
}

function Row({ store, sym, why, close, change, nowMs, open, chosen, onLists, onChoose, onOpenLists }: RowProps) {
  const q = useQuote(store, sym);
  const stored = q?.last === undefined ? close : undefined; // no live price: the stored close stands in, with its day
  return (
    <tr data-sym={sym} data-on={chosen} onClick={() => onChoose(sym)}>
      <td className="l">
        <span className="rc-live-name">
          <SymbolTile ticker={sym} lists={onLists} onOpen={() => onOpenLists(sym)} />
          <button type="button" className="rc-live-open" aria-pressed={chosen} aria-label={`${sym} chart`}>{sym}</button>
        </span>
      </td>
      <td className="c num">{stored ? <span className="rc-live-age">{price(stored.last)}</span> : price(q?.last ?? null)}</td>
      <td className="c num"><DeltaChip value={change(sym)} /></td>
      <td className="c num">{q?.bid === undefined ? '—' : price(q.bid)}</td>
      <td className="c num">{q?.ask === undefined ? '—' : price(q.ask)}</td>
      <td className="c num">{q?.vol === undefined ? '—' : num(q.vol)}</td>
      <td className="r">
        {stored ? (
          <span className="rc-live-off" title={why}>close {dayText(Date.parse(stored.day), nowMs)}{why === undefined ? '' : ` · ${shortWhy(why)}`}</span>
        ) : (
          <QuoteMark ts={q?.ts} why={why} nowMs={nowMs} open={open} />
        )}
      </td>
    </tr>
  );
}

type ChartProps = { store: QuoteStore; sym: string; feed: Feed; nowMs: number; open: boolean; size: keyof typeof CHART_PX; onSize: (size: keyof typeof CHART_PX) => void; flow: boolean; onFlow: () => void;
  choice: Choice; onChoice: (choice: Choice) => void; registry: Registry | null; menu: boolean; onMenu: () => void };

/** The opened ticker's panel. Keyed by its ticker, so one name's bars never stand under another's title. */
function ChartPane({ store, sym, feed, nowMs, open, size, onSize, flow, onFlow, choice, onChoice, registry, menu, onMenu }: ChartProps) {
  const [bars, setBars] = useState<Bars | null>(null);
  const q = useQuote(store, sym);
  const [refused, setRefused] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const ask = query(choice);
  const daily = choice.tf === DAY;
  useEffect(() => {
    setRefused(null);
    setFailed(false);
    // The last chart stays until the new choice is answered, but not over a change of source: the other may have no answer.
    setBars((b) => (b !== null && (b.tf === DAY) !== daily ? null : b));
    if (!daily) return startBars(sym, setBars, fetch, ask, setRefused);
    return startDaily(sym, (got) => { setBars(got); setFailed(false); }, fetch, ask, setRefused, () => setFailed(true));
  }, [sym, ask, daily]);
  const rules = useMemo(() => Object.fromEntries(registry?.indicators.map((r) => [r.id, `${r.label}: ${r.rule}.`]) ?? []), [registry]);
  // The words follow the chart that is drawn, which may still be the bar size before.
  const tf = bars === null ? choice.tf : bars.tf ?? 1;
  const byDay = tf === DAY;
  const why = byDay ? bars?.error : feed.not_live[sym] ?? bars?.error;
  const last = bars?.t.at(-1);
  return (
    <Panel
      title={sym}
      scope={byDay ? '1 day' : `${tf} min`}
      description={byDay ? "The opened ticker's sessions, a day a candle, from the stored daily prices." : `The opened ticker's trades, ${tf === 1 ? 'minute by minute' : `${tf} minutes a candle`}, as IBKR streams them.`}
      honestScope={byDay ? 'Up to the last stored session. A session is stored about 13:00 the day after.' : 'Regular hours only; up to four tickers are charted at once.'}
      segmented={{ label: 'Chart size', options: ['Compact', 'Expanded'], selected: size, onSelect: (s) => onSize(s as keyof typeof CHART_PX) }}
      footer={byDay
        ? { source: 'Stored daily prices', asof: last === undefined ? null : new Date(last * 1000).toISOString().slice(0, 10), nowMs, build: 'split-adjusted' }
        : { source: 'IBKR', asof: bars === null ? null : new Date(bars.ts * 1000).toISOString(), nowMs, build: 'live, unsettled' }}
    >
      <p className="rc-live-last">
        <b className="num">{q?.last === undefined ? '—' : price(q.last, '$')}</b>{' '}
        <QuoteMark ts={q?.ts} why={feed.not_live[sym]} nowMs={nowMs} open={open} whole />
        <button type="button" className="rc-button" aria-pressed={flow} onClick={onFlow}>Options flow</button>
      </p>
      {registry !== null && (
        <div className="rc-live-tools">
          <SegmentedControl label="Bar size" options={registry.sizes.map(sizeName)} selected={sizeName(choice.tf)} onSelect={(name) => onChoice({ ...choice, tf: registry.sizes.find((m) => sizeName(m) === name)! })} />
          <button type="button" className="rc-button" aria-expanded={menu} onClick={onMenu}>
            Indicators{choice.ind.length > 0 && ` ${choice.ind.length}`}
          </button>
        </div>
      )}
      {registry !== null && menu && <IndicatorMenu registry={registry} on={choice.ind} onChange={(ind) => onChoice({ ...choice, ind })} />}
      {refused !== null && <Notice tone="amber" detail={refused}>The door does not take this choice, so the chart does not follow it.</Notice>}
      {failed && <Notice tone="amber">The stored daily prices could not be read. They are asked for again each minute.</Notice>}
      {byDay && last !== undefined && bars?.newest != null && last < bars.newest && (
        <Notice tone="amber">The stored prices of {sym} end on {dayText(last * 1000, nowMs)}; those of other tickers go on to {dayText(bars.newest * 1000, nowMs)}.</Notice>
      )}
      {bars !== null && bars.t.length > 0 ? (
        <CandleChart bars={bars} label={`${sym}, ${byDay ? 'daily' : `${tf}-minute`} candles and volume`} nowMs={nowMs} height={CHART_PX[size]} rules={rules} />
      ) : why !== undefined ? (
        <Notice tone="amber" detail={why}>{byDay ? `No daily candles for ${sym}.` : `IBKR gives no minute bars for ${sym}.`}</Notice>
      ) : byDay ? (
        !failed && refused === null && <SkeletonRows widths={['100%']} rows={8} running={`Reading the daily prices of ${sym}`} />
      ) : feed.state !== 'live' ? (
        <Notice tone="amber" detail={feed.last_error || undefined}>No minute bars for {sym} yet: the live feed is not running.</Notice>
      ) : refused === null && (
        <SkeletonRows widths={['100%']} rows={8} running={`Waiting for the first bars of ${sym}`} />
      )}
    </Panel>
  );
}

/** Writes the address without a reload, so a list, its open ticker and that ticker's option flow can be sent to someone. */
function remember(list: string | null, sym: string | null, flow: string | null) {
  const q = new URLSearchParams(window.location.search);
  for (const [key, value] of [['list', list], ['sym', sym], ['flow', flow]] as const) {
    if (value === null) q.delete(key);
    else q.set(key, value);
  }
  window.history.replaceState(null, '', `${window.location.pathname}?${q.toString()}`);
}

function onVisibility(listener: () => void): () => void {
  document.addEventListener('visibilitychange', listener);
  return () => document.removeEventListener('visibilitychange', listener);
}
const isHidden = () => document.visibilityState === 'hidden';

export default function LiveScreen() {
  const store = useMemo(() => new QuoteStore(), []);
  const start = useMemo(() => new URLSearchParams(window.location.search), []);
  const watch = useWatchLists('live');
  const [picked, setPicked] = useState(() => start.get('list'));
  const [asked, setAsked] = useState(() => {
    const named = start.get('sym') ?? start.get('flow') ?? '';
    return TICKER.test(named) ? named.toUpperCase() : null;
  });
  // Only for the ticker the address opens: `flow=` naming nothing, or another one, would take 80 lines for a name nobody asked for.
  const [flow, setFlow] = useState(() => asked !== null && start.get('flow')?.toUpperCase() === asked);
  const hidden = useSyncExternalStore(onVisibility, isHidden);
  const [size, setSize] = useState<keyof typeof CHART_PX>('Compact');
  const [choice, setChoice] = useState(() => startChoice(start)); // one for every ticker
  const [registry, setRegistry] = useState<Registry | null>(null);
  const [menu, setMenu] = useState(false);
  function chooseChart(next: Choice) {
    setChoice(next);
    keepChoice(next);
  }
  const [sheetFor, setSheetFor] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const { feed, reached } = useFeed(store);

  const lists = useMemo(() => watch.lists.filter((l) => l.tickers.length > 0), [watch.lists]);
  const list = lists.find((l) => l.id === picked) ?? lists[0];
  const listId = list?.id ?? picked;
  const tickers = list?.tickers ?? [];
  // The first ticker is open from the start, so the pane never jumps in later.
  const sym = asked ?? tickers[0] ?? null;
  useEffect(() => {
    let gone = false;
    loadRegistry().then((got) => {
      if (gone) return;
      setRegistry(got);
      setChoice((c) => clean(c, got));
    }, () => undefined); // the plain chart needs no registry
    return () => { gone = true; };
  }, [sym]); // read once; after a failed read the next ticker asks again

  const open = marketOpen(nowMs, feed.closes) && feed.trading_day !== false;
  const { closes, failed: noCloses } = useCloses(list?.id ?? null, tickers, nowMs);
  const [moves, setMoves] = useState(keptOrder);
  const span = changeSpan(feed, nyClock(nowMs).minutes, nowMs);
  const day = span?.day ?? null;
  // A name that lost its line keeps its last price on screen, but an old price is no move of now.
  const change = (s: string) => changeOf(feed.not_live[s] === undefined ? store.quote(s) : undefined, closes?.get(s), span);
  // Rows change places at most once a minute, and when a name gets its first figure: not under the reader's finger.
  const known = tickers.filter((s) => change(s) !== null).length;
  const minute = Math.floor(nowMs / 60_000);
  const rows = useMemo(() => (moves ? byMove(tickers, change) : tickers), [moves, tickers, closes, day, known, minute]);
  // A tab hidden for longer lets the option contracts go, until it is looked at again. Not while the market is closed:
  // they hold no lines then, and asking again would empty the closing table.
  const [released, setReleased] = useState(false);
  useEffect(() => {
    if (!hidden) {
      setReleased(false);
      setNowMs(Date.now()); // a hidden tab's clock runs slow: old figures would look fresh
      return undefined;
    }
    if (!open) return undefined;
    const t = setTimeout(() => setReleased(true), HOLD_MS);
    return () => clearTimeout(t);
  }, [hidden, open]);
  const flowSym = flow && !released ? sym : null;
  useEffect(() => startStream(store, { list: listId, sym, flow: flowSym }), [store, listId, sym, flowSym]);
  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 1_000);
    return () => clearInterval(t);
  }, []);

  function pick(id: string) {
    setPicked(id);
    setAsked(null);
    remember(id, null, flow ? lists.find((l) => l.id === id)?.tickers[0] ?? null : null);
  }

  function choose(next: string) {
    setAsked(next);
    remember(listId, next, flow ? next : null);
  }

  function toggleOrder() {
    setMoves(!moves);
    keepOrder(!moves);
  }

  function toggleFlow() {
    setFlow(!flow);
    remember(listId, sym, flow ? null : sym);
  }

  function openTyped(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const box = event.currentTarget.elements.namedItem('ticker') as HTMLInputElement;
    const typed = box.value.trim().toUpperCase();
    if (!TICKER.test(typed)) return;
    choose(typed);
    box.value = '';
  }

  const lastTs = tickers.reduce<number | null>((m, s) => {
    const ts = store.quote(s)?.ts;
    return ts === undefined ? m : Math.max(m ?? 0, ts);
  }, null);
  const live = open && feed.state === 'live'; // a price is marked live only while the feed is
  const line = feedLine(feed, reached, open, lastTs === null ? null : lastTs * 1000, nowMs);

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
        <form onSubmit={openTyped}>
          <input name="ticker" placeholder="Open ticker" aria-label="Open ticker" autoComplete="off" spellCheck={false} />
        </form>
        <span className={`rc-live-feed rc-tone-${line.tone}`} role="status">{line.text}</span>
      </div>
      <div className="rc-live-panes" data-size={size}>
        <div>
          {tickers.length === 0 && watch.status === 'failed' ? (
            <Notice tone="amber">The watch lists could not be read. Load the page again to try once more.</Notice>
          ) : tickers.length === 0 && watch.status === 'ready' ? (
            <Notice>No watch list has a ticker yet. Any ticker opens from the box above.</Notice>
          ) : tickers.length === 0 ? (
            <SkeletonRows widths={['20%', '12%', '12%', '12%', '12%', '14%', '18%']} rows={12} running="Reading the watch lists" />
          ) : (
            <table className="rc-live-table">
              <thead>
                <tr>
                  <th className="l">Ticker</th>
                  <th className="c">Last $</th>
                  <th className="c" aria-sort={moves ? 'descending' : 'none'}>
                    <button type="button" className="rc-live-sort" aria-pressed={moves} onClick={toggleOrder}
                      title={moves ? "Biggest move first. Press for the list's own order." : 'The list\'s own order. Press for the biggest move first.'}>
                      {day === null || day === nyDay(nowMs) ? 'Day %' : `${dayText(Date.parse(day), nowMs)} %`}{moves ? ' ↓' : ''}
                    </button>
                  </th>
                  <th className="c">Bid</th>
                  <th className="c">Ask</th>
                  <th className="c">Vol</th>
                  <th className="r">Quote</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => (
                  <Row
                    key={s}
                    store={store}
                    sym={s}
                    why={feed.not_live[s]}
                    close={closes?.get(s)}
                    change={change}
                    nowMs={nowMs}
                    open={live}
                    chosen={s === sym}
                    onLists={watch.count(s)}
                    onChoose={choose}
                    onOpenLists={setSheetFor}
                  />
                ))}
              </tbody>
            </table>
          )}
          <p className="rc-live-note">Prices from IBKR snapshots, about one a second. {noCloses ? 'The stored closes could not be read, so a change may be missing.' : 'The change is against the close before; until its own close is stored, about 13:00 the next day, it also counts trades outside market hours.'}</p>
        </div>
        {sym !== null && (
          <div className="rc-live-chart" data-flow={flow}>
            <ChartPane key={sym} store={store} sym={sym} feed={feed} nowMs={nowMs} open={live} size={size} onSize={setSize} flow={flow} onFlow={toggleFlow}
              choice={choice} onChoice={chooseChart} registry={registry} menu={menu} onMenu={() => setMenu(!menu)} />
            {flow && <FlowPanel key={`flow-${sym}`} sym={sym} feed={feed} reached={reached} paused={released || (hidden && !open)} nowMs={nowMs} />}
          </div>
        )}
      </div>
      {sheetFor !== null && (
        <WatchSheet key={sheetFor} ticker={sheetFor} watch={watch} onClose={() => setSheetFor(null)} />
      )}
    </main>
  );
}
