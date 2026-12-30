/** The Alerts screen (#1238 step 17): set a price or a board condition, see what is armed and what fired. Not a board: it has no run and no
 * data day. The messages reach avo through the phone app; this screen says whether that path works. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { AppBar, CommandBox, Dialog, Notice, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine, SymbolTile } from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { SuggestBox } from '../components/suggest';
import { matchTickers, useTickerNames } from '../components/tickers';
import { amsterdamTime, plainDays, stamp } from '../format/format';
import { useWatchLists, WatchSheet } from '../screener/watch';
import { BoardAlerts } from './BoardAlerts';
import { distance, kept, money, NeedsYes, OPS, phoneLine, priceFrom, readWatch, watchLine, type Alert, type Kept, type Message, type Op, type Watch } from './data';
import './alerts.css';

const KEY = 'alerts';
const READ_EVERY_MS = 15_000;
const NONE_HERE = 'The Alerts screen has nothing to add, save or lay out';
/** `done` empties the row the press came from. */
type Press = { press: 'save' | 'arm'; body: object; done?: () => void };
const wordsOf = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function AlertsScreen() {
  const search = useSearch();
  const pinned = useMemo(() => new URLSearchParams(search).has('now'), [search]);
  const [nowMs, setNowMs] = useState(() => nowFromSearch(search));
  const [data, setData] = useState<Kept | null>(null);
  const [watch, setWatch] = useState<{ d: Watch | null; why: string | null }>({ d: null, why: null });
  const [readWhy, setReadWhy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState<(Press & { question: string }) | null>(null);
  const [ticker, setTicker] = useState('');
  const [op, setOp] = useState<Op>('above');
  const [price, setPrice] = useState('');
  const [remark, setRemark] = useState('');
  const [sheet, setSheet] = useState<string | null>(null);
  const [names, askNames] = useTickerNames();
  const lists = useWatchLists(KEY);

  /** Counts the presses: a read that began before one would put the list from before it back. */
  const presses = useRef(0);

  const read = useCallback(() => {
    if (!pinned) setNowMs(Date.now());
    const before = presses.current;
    kept().then((d) => (before === presses.current && setData(d), setReadWhy(null)), (e: unknown) => setReadWhy(wordsOf(e)));
    readWatch().then((d) => setWatch({ d, why: null }), (e: unknown) => setWatch({ d: null, why: wordsOf(e) }));
  }, [pinned]);
  useEffect(() => {
    read();
    const timer = window.setInterval(() => document.hidden || read(), READ_EVERY_MS);
    const back = () => document.hidden || read();
    document.addEventListener('visibilitychange', back);
    return () => (window.clearInterval(timer), document.removeEventListener('visibilitychange', back));
  }, [read]);

  /** One press. An alert that is already true asks first, and the yes sends the same press again. */
  async function send(press: 'save' | 'arm' | 'delete', body: object, done?: () => void) {
    setBusy(true);
    setNote(null);
    presses.current += 1;
    try {
      const d = await kept(press, body);
      presses.current += 1;
      setData(d);
      done?.();
    } catch (e) {
      if (e instanceof NeedsYes && press !== 'delete') setAsk({ press, body, done, question: e.message });
      else setNote(`Not done: ${wordsOf(e)}`);
    } finally {
      setBusy(false);
    }
  }
  const clear = () => (setTicker(''), setPrice(''), setRemark(''));
  function save() {
    const level = priceFrom(price);
    if (ticker.trim() === '' || level === null) return setNote(ticker.trim() === '' ? 'Type a ticker first.' : 'Type a price, such as 150 or 12.50, with a point for the decimals.');
    void send('save', { ticker: ticker.trim(), op, price: level, note: remark }, clear);
  }

  const armed = data?.alerts.filter((a) => a.armed) ?? [];
  const byFiring = new Map((data?.alerts ?? []).filter((a) => a.fired !== null).map((a) => [a.fired!.key, a]));
  const line = watchLine(armed, watch.d, watch.why, nowMs);
  const phone = phoneLine(armed.length, watch.d, nowMs);
  const status = data === null ? (readWhy === null ? 'loading' : 'down') : readWhy === null ? 'ready' : 'down';
  const suggestions = matchTickers(names, ticker).map((n) => ({ id: n.ticker, label: n.ticker, detail: n.name }));

  const name = (t: string) => (
    <span className="rc-al-name">
      <SymbolTile ticker={t} lists={lists.count(t)} onOpen={() => setSheet(t)} />
      <b>{t}</b>
    </span>
  );
  const remove = (a: Alert) => (
    <button type="button" className="rc-button" disabled={busy} aria-label={`Delete ${a.ticker} ${OPS[a.op]} ${money(a.price)}`} onClick={() => void send('delete', { id: a.id })}>
      Delete
    </button>
  );

  // The time is the quote's: the bid, the ask or the volume moves it too, and IBKR gives no time of the last trade.
  function armedRow(a: Alert) {
    const quote = watch.d?.quotes[a.ticker];
    const off = watch.d?.not_live[a.ticker];
    return (
      <tr key={a.id}>
        <td>{name(a.ticker)}</td>
        <td>{`${OPS[a.op]} ${money(a.price)}`}</td>
        <td data-end>
          {quote?.last === undefined ? '—' : money(quote.last)}
          {quote?.last !== undefined && <small>{`last quote ${stamp(quote.ts * 1000, nowMs)}`}</small>}
        </td>
        <td data-end>{distance(a, quote?.last)}</td>
        <td>{a.note || (off === undefined ? '—' : '')}{off !== undefined && <small data-tone="amber">{`not watched: ${off}`}</small>}</td>
        <td data-end>{remove(a)}</td>
      </tr>
    );
  }
  function firedRow(m: Message) {
    const a = byFiring.get(m.key);
    return (
      <tr key={m.key}>
        <td>{stamp(m.at * 1000, nowMs)}</td>
        <td>{m.ticker === undefined ? m.title : <span className="rc-al-name">{name(m.ticker)}{m.title.replace(`${m.ticker} `, '')}</span>}</td>
        <td>{plainDays(m.text)}{m.note ? <small>{m.note}</small> : null}</td>
        <td data-end>
          {a !== undefined && (
            <span className="rc-al-acts">
              <button type="button" className="rc-button" disabled={busy} aria-label={`Arm ${m.title} again`} onClick={() => void send('arm', { id: a.id })}>
                Arm again
              </button>
              {remove(a)}
            </span>
          )}
        </td>
      </tr>
    );
  }

  return (
    <Shell
      boards={V2_BOARDS}
      active={KEY}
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
          name="Alerts"
          state={status}
          count={armed.length}
          scope="armed"
          off={{ ADD: NONE_HERE, SAVE: NONE_HERE, LAYOUTS: NONE_HERE, RESET: NONE_HERE }}
          onRefused={setNote}
          onAction={(action) => action === 'REFRESH' && read()}
        />
      }
      statusBar={<StatusLine rows={data?.alerts.length ?? 0} build="live read" asof={amsterdamTime(nowMs)} />}
    >
      <div className="rc-al" data-rc="alerts">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {readWhy !== null && <Notice tone="neg">{`The alerts could not be read (${readWhy}). Press Refresh to try again.`}</Notice>}
        <form
          className="rc-al-form"
          aria-label="New price alert"
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <SuggestBox value={ticker} onChange={(t) => setTicker(t.toUpperCase())} suggestions={suggestions} onPick={(s) => setTicker(s.id)} onFirstUse={askNames} label="Ticker" placeholder="Ticker" unpicked />
          <SegmentedControl label="Condition" options={[OPS.above, OPS.below]} selected={OPS[op]} onSelect={(o) => setOp(o === OPS.above ? 'above' : 'below')} />
          <input className="rc-input rc-al-price" aria-label="Price" placeholder="Price" inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} />
          <input className="rc-input rc-al-note" aria-label="Note" placeholder="Note (optional)" maxLength={80} value={remark} onChange={(e) => setRemark(e.target.value)} />
          <button type="submit" className="rc-button" data-variant="primary" disabled={busy}>
            Set alert
          </button>
        </form>
        <p className="rc-al-line">
          <span data-rc="alerts-watch" data-tone={line.tone}>{line.text}</span> {phone !== null && <span data-rc="alerts-phone" data-tone={phone.tone}>{phone.text}</span>}
        </p>
        {data === null && readWhy === null && <SkeletonRows widths={['20%', '30%', '20%', '30%']} rows={4} running="Reading the alerts…" />}
        {data !== null && (
          <>
            <section aria-label="Armed">
              <h2>{`Armed ${armed.length} of ${data.armed_max}`}</h2>
              {armed.length === 0 ? (
                <p>An alert fires once, in New York's regular hours, and sends a message to your phone.</p>
              ) : (
                <table className="rc-al-table rc-al-armed">
                  <thead><tr><th>Ticker</th><th>Fires</th><th data-end>Last price</th><th data-end>To go</th><th>Note</th><th data-end><span className="rc-visually-hidden">Actions</span></th></tr></thead>
                  <tbody>{armed.map(armedRow)}</tbody>
                </table>
              )}
            </section>
            {data.board_options !== undefined && <BoardAlerts
              data={data}
              options={data.board_options}
              busy={busy}
              names={names}
              askNames={askNames}
              onSave={(body, clearRow) => void send('save', body, clearRow)}
              onDelete={(id) => void send('delete', { id })}
              onRefused={setNote}
              nameOf={name}
            />}
            <section aria-label="Messages">
              <h2>Messages</h2>
              {data.fired.length === 0 ? (
                <p>Nothing has fired yet.</p>
              ) : (
                <table className="rc-al-table rc-al-fired">
                  <thead><tr><th>Time</th><th>What</th><th>Details</th><th data-end><span className="rc-visually-hidden">Actions</span></th></tr></thead>
                  <tbody>{data.fired.map(firedRow)}</tbody>
                </table>
              )}
            </section>
          </>
        )}
        {ask !== null && (
          <Dialog
            title={ask.press === 'arm' ? 'Arm it anyway?' : 'Set it anyway?'}
            onDismiss={() => setAsk(null)}
            actions={
              <>
                <button type="button" className="rc-button" onClick={() => setAsk(null)}>Cancel</button>
                <button
                  type="button"
                  className="rc-button"
                  data-variant="primary"
                  onClick={() => {
                    setAsk(null);
                    void send(ask.press, { ...ask.body, sure: true }, ask.done);
                  }}
                >
                  {ask.press === 'arm' ? 'Arm it' : 'Set it'}
                </button>
              </>
            }
          >
            <p>{`${ask.question}.`}</p>
          </Dialog>
        )}
        {sheet !== null && <WatchSheet key={sheet} ticker={sheet} watch={lists} onClose={() => setSheet(null)} />}
      </div>
    </Shell>
  );
}
