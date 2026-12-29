/** "News for one stock" (v1 `_ticker_box`, `_TQ_JS`): a pick reads what is stored; only "Get headlines" asks IBKR. Under
 * the headlines stands the stock's newest earnings call (`module_news/call_card.py`). */
import { useEffect, useMemo, useRef, useState } from 'react';

import { readLive } from '../board/live';
import { Notice, SymbolTile } from '../components';
import { PICKS, rowOf } from '../components/focal';
import { SuggestBox } from '../components/suggest';
import { matchTickers, pickerFoot, type TickerName } from '../components/tickers';
import { useWatchLists, WatchSheet } from '../screener/watch';
import { askHeadlines } from './ask';
import { useNow } from './clock';
import { dayOf, metaLine, othersOf, plainCard, sources, stateOf, timeOf, type Card, type Stored } from './data';
import { Text } from './Headlines';

export type TickerBoxProps = {
  ticker: string | null;
  onPick: (ticker: string) => void;
  /** The page is on screen: the names are read then, not with the calendar. */
  shown: boolean;
  watch: ReturnType<typeof useWatchLists>;
  pinned: number | null;
};

export function TickerBox({ ticker, onPick, shown, watch, pinned }: TickerBoxProps) {
  const [names, setNames] = useState<TickerName[] | null>(null);
  const [unread, setUnread] = useState(false);
  useEffect(() => {
    if (!shown || names !== null) return;
    // v1 has no list either when the file of names could not be read; the next look at this page asks again.
    readLive<{ names: TickerName[] }>('news/v2/picker')
      .then((d) => (d.names.length > 0 ? setNames(d.names) : setUnread(true)))
      .catch(() => setUnread(true));
  }, [shown, names]);

  const picked = useMemo(() => (ticker === null ? '' : `${ticker} — ${(names && rowOf(names, ticker)?.name) || ticker}`), [ticker, names]);
  const [text, setText] = useState(picked);
  useEffect(() => setText(picked), [picked]);
  const typed = text === picked ? '' : text.trim();
  const found = useMemo(() => (typed === '' ? (names ?? []) : matchTickers(names ?? [], typed, Infinity)), [names, typed]);
  const foot = names === null ? [unread ? 'The list of names could not be read: type a symbol and press Enter' : 'Loading the names…'] : pickerFoot(found.length, 0, PICKS);

  const now = useRef(ticker);
  now.current = ticker;
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  const [stored, setStored] = useState<Stored | null>(null);
  const [source, setSource] = useState('');
  const [trouble, setTrouble] = useState<string | null>(null);
  const [card, setCard] = useState<Card | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [watchOpen, setWatchOpen] = useState(false);

  /** The stored headlines of one stock, if it is still the one picked when they come. */
  const load = (t: string) =>
    readLive<Stored>(`news/ticker/${encodeURIComponent(t)}`)
      .then((d) => now.current === t && setStored(d))
      .catch((e: Error) => now.current === t && setTrouble(`Could not read the stored headlines (${e.message}).`));

  useEffect(() => {
    setStored(null);
    setSource('');
    setTrouble(null);
    setCard(null);
    setWatchOpen(false);
    if (ticker === null) return;
    void load(ticker);
    readLive<{ card: Card | null }>(`news/call/${encodeURIComponent(ticker)}`)
      .then((d) => now.current === ticker && setCard(plainCard(d.card)))
      .catch((e: Error) => now.current === ticker && setTrouble((was) => was ?? `Could not read the earnings call (${e.message}).`));
  }, [ticker]);

  async function press(t: string) {
    setAsking(t);
    setTrouble(null);
    const why = await askHeadlines(t, () => here.current);
    if (!here.current) return;
    setAsking((was) => (was === t ? null : was));
    if (now.current !== t) return;
    setTrouble(why);
    await load(t);
  }

  const state = stored === null ? null : stateOf(stored);
  return (
    <section className="rc-nw-panel" data-rc="news-stock">
      <h2>News for one stock</h2>
      <div className="rc-nw-ask">
        <SuggestBox
          value={text}
          onChange={setText}
          suggestions={found.slice(0, PICKS).map((r) => ({ id: r.ticker, label: r.ticker, detail: r.name }))}
          foot={foot}
          onPick={(s) => {
            onPick(s.id);
            if (s.id === ticker) setText(picked);
          }}
          onEnterFree={names === null && unread ? (t) => onPick(t.toUpperCase()) : undefined}
          label="Ticker or company name"
          placeholder="Ticker or company name, e.g. NVDA"
        />
        <button type="button" className="rc-button" disabled={ticker === null || asking === ticker} onClick={() => ticker !== null && void press(ticker)}>Get headlines</button>
      </div>
      {ticker !== null && (
        <>
          <header>
            <SymbolTile ticker={ticker} lists={watch.count(ticker)} onOpen={() => setWatchOpen(!watchOpen)} />
            <span className="rc-nw-quiet">{stored === null ? (trouble === null ? 'Reading the stored headlines…' : '') : metaLine(stored)}</span>
          </header>
          {watchOpen && <WatchSheet key={ticker} ticker={ticker} watch={watch} onClose={() => setWatchOpen(false)} />}
          {asking === ticker && <Notice>{`Asking IBKR for ${ticker}, this takes a few seconds.`}</Notice>}
          {trouble !== null && <Notice tone="neg">{trouble}</Notice>}
          {state !== null && asking !== ticker && <Notice tone={state.bad ? 'neg' : 'neutral'}>{state.text}</Notice>}
          {stored !== null && <StoredRows d={stored} source={source} onSource={setSource} pinned={pinned} />}
          {card !== null && <CallCard c={card} />}
        </>
      )}
    </section>
  );
}

function StoredRows({ d, source, onSource, pinned }: { d: Stored; source: string; onSource: (key: string) => void; pinned: number | null }) {
  const now = useNow(60_000, pinned) / 1000;
  const days = new Map<string, Stored['rows']>();
  for (const r of d.rows) {
    if (source !== '' && (r.source ?? '') !== source) continue;
    const day = dayOf(r.published_at, now);
    days.set(day, [...(days.get(day) ?? []), r]);
  }
  return (
    <>
      <div className="rc-nw-chips" role="group" aria-label="Source">
        {sources(d).map((s) => (
          <button key={s.key} type="button" className="rc-button" aria-pressed={s.key === source} onClick={() => onSource(s.key)}>
            {s.label}
          </button>
        ))}
      </div>
      <div className="rc-nw-stored">
        {[...days].map(([day, rows]) => (
          <div key={day}>
            <h3>{day}</h3>
            <ul className="rc-nw-heads">
              {rows.map((r) => (
                <li key={r.headline_id} data-id={r.headline_id}>
                  <div className="rc-nw-meta">
                    <span>{`${timeOf(r.published_at)} · ${r.source ?? ''}`}</span>
                    {othersOf(r.tickers, d.ticker).map((t) => <span key={t} className="rc-chip">{t}</span>)}
                  </div>
                  <Text text={r.headline} url={r.url} />
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </>
  );
}

const Tags = ({ tags }: { tags: Card['tags'] }) => tags.map((t) => <span key={t.t} className="rc-nw-tag" data-of={t.c || undefined}>{t.t}</span>);
const Cites = ({ cites }: { cites: Card['cites'] }) =>
  cites.map((q, i) => (
    <details key={`${q.src} ${i}`} className="rc-nw-cite">
      <summary aria-label={`Source ${q.src}`}>{q.src}</summary>
      <blockquote>{q.quote}</blockquote>
    </details>
  ));

/** The newest earnings call as read by the language model: every line with the place it was read from. */
function CallCard({ c }: { c: Card }) {
  return (
    <section className="rc-nw-call" aria-label="Earnings call" data-rc="news-call">
      <header>
        <h2>{c.title}</h2>
        <Tags tags={c.tags} />
        <Cites cites={c.cites} />
      </header>
      {c.sections.map((s) => (
        <div key={s.title}>
          <h3>{s.title}</h3>
          <ul>
            {s.rows.map((r, i) => (
              <li key={i}>
                <p>
                  {r.parts.map((p, j) => <span key={j} data-of={p.c || undefined}>{p.c === 'said' ? `“${p.t}”` : p.t} </span>)}
                  <Tags tags={r.tags} />
                </p>
                <Cites cites={r.cites} />
              </li>
            ))}
          </ul>
        </div>
      ))}
      {[c.note, c.peer, c.foot].filter((line) => line !== '').map((line) => <p key={line} className="rc-nw-quiet">{line}</p>)}
    </section>
  );
}
