/** The News board in v2 (claude-coordinator `repos/revenuechaser/_V2plan/plans/2026-12-24_0230_claude-a_v2-implied-
 * probability-news-plan.md`). v1 (`module_news/report.py`) is the input: the week's economic and FDA calendar, the watch
 * lists' earnings days and the IPOs; the headlines of the market and of single stocks; the posts of RC's X account. As in
 * v1 the page is read from the store when it is opened and then asks every two seconds for headlines newer than its own. */
import { useEffect, useMemo, useRef, useState } from 'react';

import { providerHealth } from '../board/health';
import { readLive } from '../board/live';
import { AppBar, Banner, CommandBox, Notice, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine } from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { amsterdamTime } from '../format/format';
import { panelName, useWatchLists } from '../screener/watch';
import { CalendarPage } from './Calendar';
import { PAGES, placeFrom, polled, type Answer, type Headline, type Page, type Place } from './data';
import { LaneCard, XLane } from './Headlines';
import { TickerBox } from './TickerBox';
import './news.css';

const BOARD = 'module_news';
/** v1's: the market's tape is read live, so a headline shows within seconds. */
const POLL_MS = 2000;
type Loaded = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'ready' };
const said = (e: unknown) => (e instanceof Error ? e.message : String(e));
/** What the dashboard takes for a ticker (`app/dashboard.py` `_TICKER_RE`). */
const TICKER = /^[A-Z0-9][A-Z0-9.-]{0,9}$/;

export default function NewsScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const pinned = useMemo(() => (new URLSearchParams(address).has('now') ? nowFromSearch(address) : null), [address]);
  const [turn, setTurn] = useState(0);
  useJobEnds(BOARD, () => setTurn((n) => n + 1));
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [d, setD] = useState<Answer | null>(null);
  const [stopped, setStopped] = useState<string | null>(null);
  const [place, setPlace] = useState<Place>(() => {
    const q = new URLSearchParams(address);
    return placeFrom((key) => q.get(key));
  });
  const [day, setDay] = useState<string | null>(null);
  const [ticker, setTicker] = useState<string | null>(() => {
    const asked = new URLSearchParams(address).get('ticker')?.toUpperCase() ?? '';
    return TICKER.test(asked) ? asked : null;
  });
  const [note, setNote] = useState<string | null>(null);
  const watch = useWatchLists(panelName(BOARD));

  useEffect(() => {
    let live = true;
    setLoaded({ status: 'loading' });
    readLive<Answer>('news/v2')
      .then((body) => {
        if (!live) return;
        setD(body);
        setStopped(null);
        setLoaded({ status: 'ready' });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: said(e) }));
    return () => {
      live = false;
    };
  }, [turn]);

  // The page is of a moment: past the release it counts down to, and past midnight, it is read again by itself. The wait
  // is counted from the server's own clock, so a wrong one here never reads in a loop.
  const wait = d === null || pinned !== null ? null : d.turns_at - d.now;
  useEffect(() => {
    if (wait === null) return;
    const t = setTimeout(() => setTurn((n) => n + 1), Math.max(wait, 0) * 1000 + 1000);
    return () => clearTimeout(t);
  }, [wait, d?.now]);

  // v1 `newsPoll`: while the page is in sight, what was written after the newest row here.
  const since = useRef(0);
  since.current = d?.since ?? 0;
  const ready = d !== null;
  useEffect(() => {
    if (!ready) return;
    let live = true;
    let busy = false;
    const t = setInterval(() => {
      if (document.hidden || busy) return;
      busy = true;
      readLive<{ rows: Headline[] }>(`news/headlines?since=${since.current}`)
        .then((body) => {
          if (!live) return;
          setD((was) => (was === null ? was : polled(was, body.rows)));
          setStopped(null);
        })
        .catch((e: unknown) => live && setStopped(said(e)))
        .finally(() => {
          busy = false;
        });
    }, POLL_MS);
    return () => {
      live = false;
      clearInterval(t);
    };
  }, [ready]);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const put = (key: string, value: string | null) => (value === null ? q.delete(key) : q.set(key, value));
    put('page', place.page === 'cal' ? null : place.page);
    put('tab', place.tab === 'econ' ? null : place.tab);
    put('ticker', ticker);
    const to = `?${q}`;
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [place, ticker]);

  const views = useScreenViews(BOARD, () => ({ ...place }), (state: ScreenState | null) => setPlace(placeFrom((key) => state?.[key])));

  const heads = d === null ? 0 : d.lanes.market.rows.length + d.lanes.stocks.rows.length;
  const label = (key: Page, name: string) => (d === null || key === 'cal' ? name : `${name} ${key === 'x' ? d.lanes.x.rows.length : heads}`);
  const pages = PAGES.map(([key, name]) => label(key, name));
  const rows = d === null ? 0 : place.page === 'cal' ? d.calendar.econ.rows.length + d.calendar.fda.rows.length : place.page === 'x' ? d.lanes.x.rows.length : heads;
  const missed = (d?.health ?? []).map((health) => providerHealth(health, 'the timer asks again within the hour')).filter((line) => line !== null);

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={
            <CommandBox
              boards={V2_BOARDS}
              onPickBoard={openBoard}
              onPickTicker={(t) => {
                setTicker(t);
                setPlace((was) => ({ ...was, page: 'heads' }));
              }}
            />
          }
          freshness={{ tone: loaded.status === 'down' || stopped !== null ? 'neg' : loaded.status === 'ready' ? 'pos' : 'amber', label: stopped === null ? loaded.status : 'stopped' }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
          <ScreenToolbar
            name="News"
            state={loaded.status}
            count={rows}
            scope={d?.title ?? ''}
            off={{ ADD: ADD_LATER, ...views.off, ...(loaded.status === 'loading' ? { REFRESH: 'The board is being read' } : {}) }}
            layouts={views.layouts}
            onRefused={setNote}
            onAction={(action) => {
              setNote(null);
              if (action === 'REFRESH') setTurn((n) => n + 1);
              else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
      }
      statusBar={<StatusLine rows={rows} running={loaded.status === 'loading' ? 'Reading the board…' : undefined} build="live read" asof={d?.stamp == null ? 'unknown' : amsterdamTime(d.stamp * 1000)} />}
    >
      <div className="rc-nw" data-rc="news">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {loaded.status === 'down' && (
          <Notice tone="neg">
            {d === null ? `The board did not load (${loaded.detail}). Press REFRESH to try again.` : `The board below was read before; it could not be read now (${loaded.detail}).`}
          </Notice>
        )}
        {missed.map((line) => <Banner key={line}>{line}</Banner>)}
        {stopped !== null && <Notice tone="amber">{`New headlines do not come in now (${stopped}). The page keeps asking.`}</Notice>}
        {d === null && loaded.status === 'loading' && <SkeletonRows widths={['12%', '48%', '20%', '20%']} rows={10} running="Reading the board…" />}
        {d !== null && (
          <>
            <header className="rc-nw-top">
              <div>
                <p className="rc-nw-quiet">{d.eyebrow}</p>
                <h1>{d.title}</h1>
                <p className="rc-nw-quiet">{d.sub}</p>
              </div>
              <p className="rc-nw-quiet">{d.updated}</p>
            </header>
            <SegmentedControl label="Page" options={pages} selected={pages[PAGES.findIndex(([key]) => key === place.page)]} onSelect={(v) => setPlace((was) => ({ ...was, page: PAGES[pages.indexOf(v)][0] }))} />
            {place.page === 'cal' && (
              <CalendarPage
                c={d.calendar} highlight={d.highlight} noHighlight={d.no_highlight} today={d.today} day={d.calendar.week.some((w) => w.day === day) ? (day ?? d.today) : d.today} onDay={setDay}
                tab={place.tab} onTab={(tab) => setPlace((was) => ({ ...was, tab }))} pinned={pinned}
              />
            )}
            {/* Kept while another page is shown: an ask that runs, and the stock that was picked, stay as in v1. */}
            <div className="rc-nw-page" hidden={place.page !== 'heads'}>
              <TickerBox ticker={ticker} onPick={setTicker} shown={place.page === 'heads'} watch={watch} pinned={pinned} />
              <div className="rc-nw-lanes">
                <LaneCard lane={d.lanes.market} name="market" pinned={pinned} />
                <LaneCard lane={d.lanes.stocks} name="stocks" pinned={pinned} />
              </div>
            </div>
            {place.page === 'x' && <XLane lane={d.lanes.x} pinned={pinned} />}
            <details className="rc-nw-help" data-rc="news-help">
              <summary>What am I looking at?</summary>
              {d.help.map((p) => <p key={p}>{p}</p>)}
            </details>
            <p className="rc-panel-footer" data-rc="panel-footer">{d.foot}</p>
          </>
        )}
      </div>
    </Shell>
  );
}
