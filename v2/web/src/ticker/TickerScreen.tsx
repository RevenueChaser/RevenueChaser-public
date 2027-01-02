/** The page of one company (#1238 step 10; claude-coordinator `repos/revenuechaser/_V2plan/plans/2026-12-24_2338_claude-a_v2-
 * ticker-page-plan.md`, choices C32): who it is, its price and returns, the valuation, and one card per board, each cut
 * from what that board last stored. The page starts no job; REFRESH reads everything again. */
import { useEffect, useMemo, useState } from 'react';

import { readLive } from '../board/live';
import { AppBar, ChartBlock, Chip, CommandBox, Notice, RangeBar, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine, SymbolTile, Tile } from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { Panel, PairList } from '../components/panel';
import { ADD_LATER } from '../components/views';
import type { Answer as Financials } from '../financials/data';
import { asofText, compact, pct, price as money, signTone } from '../format/format';
import type { Card as CallCard, Stored } from '../news/data';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import { AnalystCard, BoardCard, CardShell, Go, InsiderCard, NewsCard, OptionsCard, ShortCard, Valuation, type Read } from './cards';
import { boardHref, chartOf, priced, RANGES, rangeFrom, reportsOn, RETURNS, tickerFrom, type Answer, type Insiders, type InsiderTrade, type Price, type Range } from './data';
import { MonthCard, TargetCard } from './HistoryCards';
import './ticker.css';

const why = (e: unknown) => (e instanceof Error ? e.message : String(e));
const NO_VIEWS = 'The ticker page has one layout and no saved views';
/** What this page draws or links itself, and what is no board; every other board without a card is named at the foot. */
const OWN = ['module_news', 'module_financials', 'module_oipd', 'module_watchlists', 'module_settings', 'alerts'];
const noCompany = (d: Answer) => V2_BOARDS.filter((b) => !OWN.includes(b.key) && !d.cards.some((c) => c.board === b.key)).map((b) => b.name).join(', ');
const FULL_YEAR = RANGES['1Y'];

/** One read of its own; `turn` 0 is the page's opening, a later one a REFRESH. A failed read keeps what came before. */
function useRead<T>(path: string | null, turn: number): Read<T> & { busy: boolean } {
  const [read, setRead] = useState<Read<T> & { busy: boolean }>({ d: null, trouble: null, busy: true });
  useEffect(() => {
    if (path === null) return;
    let live = true;
    setRead((was) => ({ ...was, busy: true }));
    readLive<T>(path)
      .then((d) => live && setRead({ d, trouble: null, busy: false }))
      .catch((e: unknown) => live && setRead((was) => ({ ...was, trouble: why(e), busy: false })));
    return () => {
      live = false;
    };
  }, [path, turn]);
  return read;
}

export default function TickerScreen() {
  const address = useSearch();
  const ticker = tickerFrom(address);
  // Another company is another page: nothing of the last one stays on it.
  return <Company key={ticker ?? ''} ticker={ticker} address={address} />;
}

function Company({ ticker, address }: { ticker: string | null; address: string }) {
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const asked = (new URLSearchParams(address).get('ticker') ?? '').trim();
  const [turn, setTurn] = useState(0);
  const [note, setNote] = useState<string | null>(null);
  const [watchOpen, setWatchOpen] = useState(false);
  const watch = useWatchLists(panelName('module_ticker'));
  const symbol = ticker === null ? null : encodeURIComponent(ticker);
  const again = turn > 0 ? '&refresh=1' : '';
  const page = useRead<Answer>(symbol && `company/v2?ticker=${symbol}${again}`, turn);
  const models = useRead<Financials>(symbol && `financials/v2?ticker=${symbol}${again}`, turn);
  const stored = useRead<Stored>(symbol && `news/ticker/${symbol}`, turn);
  const call = useRead<{ card: CallCard | null }>(symbol && `news/call/${symbol}`, turn);

  const { d } = page;
  const status = ticker === null ? 'ready' : page.busy ? 'loading' : page.trouble === null ? 'ready' : 'down';
  const running = ticker !== null && page.busy ? `Reading what the boards hold for ${ticker}…` : undefined;
  const found = d !== null && d.known !== false;
  const shown = found ? d.cards.filter((c) => c.state !== 'absent') : [];
  const holding = shown.filter((c) => c.state === 'data').length;

  return (
    <Shell
      boards={V2_BOARDS}
      active=""
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: status === 'ready' ? 'pos' : status === 'down' ? 'neg' : 'amber', label: status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <ScreenToolbar
          name={`Ticker · ${ticker ?? '—'}`}
          state={status}
          count={holding}
          scope={found ? `${holding} of ${d.cards.length} boards hold it` : 'one company, every board'}
          off={{ ADD: ADD_LATER, LAYOUTS: NO_VIEWS, SAVE: NO_VIEWS, RESET: NO_VIEWS, ...(page.busy ? { REFRESH: 'The page is being read' } : {}) }}
          onRefused={setNote}
          onAction={(action) => {
            setNote(null);
            if (action !== 'REFRESH' || ticker === null) return;
            setTurn((n) => n + 1);
            void watch.reload();
          }}
        />
      }
      statusBar={<StatusLine rows={holding} running={running} build="live read" asof={d !== null && priced(d.price) ? d.price.session : 'unknown'} />}
    >
      <div className="rc-tk" data-rc="ticker">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {ticker === null && <Notice>{`${asked === '' ? 'No ticker in the address.' : `“${asked}” is not a ticker.`} Type a ticker or a company in the box at the top.`}</Notice>}
        {page.trouble !== null && (
          <Notice tone="neg">
            {d === null ? `The page did not load (${page.trouble}). Press Refresh to try again.` : `What stands below was read before; it could not be read again now (${page.trouble}).`}
          </Notice>
        )}
        {ticker !== null && d === null && page.busy && <SkeletonRows widths={['30%', '22%', '24%', '24%']} rows={12} running={running} />}
        {d?.known === false && <Notice>{`${d.ticker} is not in the ticker list.`}</Notice>}
        {ticker !== null && found && (
          <>
            {d.words !== null && <Notice tone="amber">{d.words}</Notice>}
            <Head d={d} lists={watch.count(ticker)} onLists={() => setWatchOpen(!watchOpen)} nowMs={nowMs} />
            {watchOpen && <WatchSheet key={ticker} ticker={ticker} watch={watch} onClose={() => setWatchOpen(false)} />}
            {d.price !== null && !priced(d.price) && <Notice tone={d.price.state === 'unread' ? 'neg' : 'neutral'}>{d.price.words}</Notice>}
            <div className="rc-tk-returns" data-rc="ticker-returns">
              {RETURNS.map(([key, label]) => {
                const v = priced(d.price) ? d.price.returns[key] : null;
                const tone = signTone(v);
                return <Tile key={key} label={label} value={pct(v, 1)} tone={tone === 'neutral' ? undefined : tone} />;
              })}
            </div>
            <div className="rc-tk-top">
              {priced(d.price) && <Closes key={d.price.session} p={d.price} trades={d.insiders?.state === 'data' ? (d.insiders as Insiders).rows : undefined} ticker={ticker} address={address} nowMs={nowMs} />}
              <Valuation ticker={ticker} read={models} nowMs={nowMs} />
            </div>
            {d.targets && <TargetCard d={d.targets} price={d.price} ticker={ticker} nowMs={nowMs} />}
            {d.insiders !== null && <InsiderCard d={d.insiders} nowMs={nowMs} />}
            {d.months && <MonthCard d={d.months} nowMs={nowMs} />}
            <div className="rc-tk-cards" data-rc="ticker-cards">
              {d.options && <OptionsCard d={d.options} nowMs={nowMs} />}
              {d.short && <ShortCard d={d.short} nowMs={nowMs} />}
              {V2_BOARDS.map(({ key }) => {
                if (key === 'module_news') return <NewsCard key={key} ticker={ticker} stored={stored} call={call} nowMs={nowMs} />;
                const card = shown.find((c) => c.board === key);
                return card === undefined ? null : <BoardCard key={key} card={card} ticker={ticker} nowMs={nowMs} />;
              })}
              {d.analysts !== null && <AnalystCard a={d.analysts} nowMs={nowMs} />}
              <WatchCard ticker={ticker} watch={watch} nowMs={nowMs} onLists={() => setWatchOpen(true)} />
            </div>
            <footer className="rc-tk-foot">
              {shown.length < d.cards.length && (
                <p data-rc="ticker-absent">
                  <b>Not on: </b>
                  {d.cards.filter((c) => c.state === 'absent').map((c) => (
                    <span key={c.board}>
                      <Go href={boardHref(c.board, ticker)}>{c.name}</Go> {`(${c.words})`}
                    </span>
                  ))}
                </p>
              )}
              <p data-rc="ticker-fitted">
                <Go href={boardHref('module_oipd', ticker)}>Implied Probability</Go> is fitted from the stored option chain when it opens.
              </p>
              {d.analysts?.state === 'absent' && <p>{d.analysts.words}</p>}
              {d.targets?.state === 'absent' && <p>{d.targets.words}</p>}
              {d.months?.state === 'absent' && priced(d.price) && <p>{d.months.words}</p>}
              {d.options?.state === 'absent' && <p>{d.options.words}</p>}
              {d.short?.state === 'absent' && <p>{d.short.words}</p>}
              {d.insiders?.state === 'absent' && <p>{d.insiders.words}</p>}
              <p>{`No card on this page for ${noCompany(d)}.`}</p>
            </footer>
          </>
        )}
      </div>
    </Shell>
  );
}

/** Who it is, and the last close against the one before. */
function Head({ d, lists, onLists, nowMs }: { d: Answer; lists: number; onLists: () => void; nowMs: number }) {
  const who = d.identity;
  const reports = reportsOn(d.cards);
  const p = priced(d.price) ? d.price : null;
  const move = p === null || p.prev === null || p.prev === 0 ? null : (p.last / p.prev - 1) * 100;
  return (
    <header className="rc-tk-head" data-rc="ticker-head">
      <div>
        <SymbolTile ticker={d.ticker} etf={d.etf} lists={lists} onOpen={onLists} />
        <h1>
          {d.ticker} <span>{d.name}</span>
        </h1>
        {[who?.exchange, who?.sector, who?.industry, ...(who?.index ?? [])].filter((text): text is string => !!text).map((text) => <Chip key={text} label={text} />)}
        {d.etf && <Chip label="ETF" tone="sky" />}
        {reports !== null && <Chip label="Reports" value={reports} tone="amber" />}
        <Go href={`?view=live&sym=${encodeURIComponent(d.ticker)}`} className="rc-tk-open">Live chart</Go>
      </div>
      {who?.state === 'unread' && <Notice tone="neg">{`Sector, indexes and themes: ${who.words}`}</Notice>}
      {(who?.themes ?? []).length > 0 && <p className="rc-tk-quiet">{`Themes: ${who?.themes?.join(', ')}`}</p>}
      {p !== null && (
        <div className="rc-tk-quote" data-rc="ticker-quote">
          <b>{money(p.last, '$')}</b>
          <span data-tone={signTone(move)}>{`${pct(move)} on the close before`}</span>
          <span>{`Market cap ${compact(p.market_cap, '$')}${p.cap_session === null || p.cap_session === p.session ? '' : ` of ${asofText(p.cap_session, nowMs)}`}`}</span>
          <span>{`Close of ${asofText(p.session, nowMs)}`}</span>
          <span className="rc-tk-range">
            {`Closes of ${p.range52.sessions < FULL_YEAR ? `${p.range52.sessions} sessions` : '52 weeks'}`}
            <RangeBar low={p.range52.low} high={p.range52.high} value={p.last} lowLabel={money(p.range52.low, '$')} highLabel={money(p.range52.high, '$')} />
          </span>
        </div>
      )}
    </header>
  );
}

function Closes({ p, trades, ticker, address, nowMs }: { p: Price; trades?: readonly InsiderTrade[]; ticker: string; address: string; nowMs: number }) {
  const [range, setRange] = useState<Range>(() => rangeFrom(address));
  const body = useMemo(() => chartOf(p, range, trades), [p, range, trades]);
  const pick = (next: string) => {
    setRange(next as Range);
    const q = new URLSearchParams(window.location.search);
    if (next === '1Y') q.delete('range');
    else q.set('range', next);
    window.history.replaceState(window.history.state, '', `${window.location.pathname}?${q}${window.location.hash}`);
  };
  return (
    <div className="rc-tk-card" data-rc="ticker-chart">
      <Panel
        title="Daily closes"
        description="The stored daily closes of the last five years."
        honestScope="Closes only, on today's share basis; the last one is the newest stored session, not a live price."
        footer={{ source: p.source, asof: p.session, nowMs, build: 'live read' }}
      >
        <SegmentedControl label="Range" options={Object.keys(RANGES)} selected={range} onSelect={pick} />
        <ChartBlock body={body} dataAsof={p.session} label={`${ticker} daily closes, ${range}`} height={300} />
      </Panel>
    </div>
  );
}

function WatchCard({ ticker, watch, nowMs, onLists }: { ticker: string; watch: ReturnType<typeof useWatchLists>; nowMs: number; onLists: () => void }) {
  const on = watch.lists.filter((l) => l.tickers.includes(ticker));
  return (
    <CardShell board="module_watchlists" name="Watch lists" footer={{ source: 'Your watch lists', asof: new Date(nowMs).toISOString(), nowMs, build: 'live read' }} href={boardHref('module_watchlists', ticker, watch.lists)}>
      {watch.status === 'failed' && <Notice tone="neg">The lists could not be read. Press Refresh to try again.</Notice>}
      {watch.status === 'reading' && on.length === 0 && <p className="rc-tk-quiet">Reading the lists…</p>}
      {watch.status === 'ready' && on.length === 0 && <p className="rc-tk-quiet">{`${ticker} is on none of your lists.`}</p>}
      {on.length > 0 && <PairList rows={on.map((l) => [l.name, `${l.count} ${l.count === 1 ? 'name' : 'names'}`])} />}
      <button type="button" className="rc-button" onClick={onLists}>Add or remove</button>
    </CardShell>
  );
}
