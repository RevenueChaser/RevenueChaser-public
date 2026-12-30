/** The SPX Gamma board in v2 (claude-coordinator `repos/revenuechaser/_V2plan/plans/2026-12-24_0645_claude-a_v2-spx-gamma-
 * plan.md`). v1 (`module_spx_gamma/`) is the input: one stored day, drawn from the snapshot v1's own page was drawn from.
 * The nightly run brings the days and Fetch one that is missing; REFRESH builds the open day again and starts no job.
 * `?stock=TSLA` is its second view (#62): the stored gamma levels of one name of the option watch list. */
import { useEffect, useMemo, useRef, useState } from 'react';

import { readLive } from '../board/live';
import { AppBar, Banner, Chip, CommandBox, Dialog, Legend, NextStepCard, Notice, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine } from '../components';
import { DayGrid, monthsOf } from '../components/days';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { SuggestBox } from '../components/suggest';
import { footerLine, plainDays } from '../format/format';
import { runJob } from '../screener/refresh';
import { Blocks, chipTone } from './Blocks';
import { plain, type Answer, type Day, type Group, type Page } from './data';
import './spxgamma.css';

const BOARD = 'module_spx_gamma';
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const SPX = 'SPX';
const STOCK = 'Single stock';
type Loaded = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'ready' };
const why = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function SpxGammaScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  /** The day asked for; null is the newest. */
  const [asked, setAsked] = useState<string | null>(() => {
    const day = new URLSearchParams(address).get('day') ?? '';
    return DAY.test(day) ? day : null;
  });
  /** The single stock asked for; '' is that view with no name picked, null the SPX view. */
  const [stock, setStock] = useState<string | null>(() => new URLSearchParams(address).get('stock')?.toUpperCase() ?? null);
  const single = stock !== null;
  const [turn, setTurn] = useState(0);
  useJobEnds(BOARD, () => setTurn((n) => n + 1));
  const pressed = useRef(false);
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [d, setD] = useState<Answer | null>(null);
  const [days, setDays] = useState<Day[] | null>(null);
  const [daysDown, setDaysDown] = useState<string | null>(null);
  /** The open calendar: `open` picks a day to read, `fetch` starts on the newest day to Fetch. */
  const [picking, setPicking] = useState<'open' | 'fetch' | null>(null);
  const [fetching, setFetching] = useState<string | null>(null);
  const [folds, setFolds] = useState<readonly string[]>([]);
  const [note, setNote] = useState<{ ok: boolean; said: string | null } | null>(null);

  useEffect(() => {
    let live = true;
    setLoaded({ status: 'loading' });
    const again = pressed.current;
    pressed.current = false;
    const query = [asked === null ? '' : `day=${asked}`, again ? 'rebuild=1' : ''].filter(Boolean).join('&');
    const path = stock === null ? `spxgamma/v2${query === '' ? '' : `?${query}`}` : `spxgamma/v2/stock${stock === '' ? '' : `?ticker=${encodeURIComponent(stock)}`}`;
    readLive<Answer>(path)
      .then((body) => {
        if (!live) return;
        setD(plain(body));
        setLoaded({ status: 'ready' });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: why(e) }));
    return () => {
      live = false;
    };
  }, [asked, stock, turn]);

  useEffect(() => {
    if (single) return;
    let live = true;
    readLive<{ days: Day[] }>('spxgamma/v2/days')
      .then((body) => live && (setDays(body.days), setDaysDown(null)))
      .catch((e: unknown) => live && setDaysDown(why(e)));
    return () => {
      live = false;
    };
  }, [single, turn]);

  const page: Page | null = d !== null && d.day !== null ? d : null;
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    if (page === null && !single && !q.has('stock')) return;
    if (stock === null) q.delete('stock');
    else q.set('stock', stock);
    if (single || page === null || page.day === page.newest) q.delete('day');
    else q.set('day', page.day);
    const to = `?${q}`;
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [page, single, stock]);

  // A printout shows every fold, and they go back afterwards, as v1's do.
  useEffect(() => {
    let closed: HTMLDetailsElement[] = [];
    const before = () => {
      closed = [...document.querySelectorAll<HTMLDetailsElement>('.rc-spx details:not([open])')];
      for (const e of closed) e.open = true;
    };
    const after = () => {
      for (const e of closed) e.open = false;
      closed = [];
    };
    window.addEventListener('beforeprint', before);
    window.addEventListener('afterprint', after);
    return () => {
      window.removeEventListener('beforeprint', before);
      window.removeEventListener('afterprint', after);
    };
  }, []);

  // Saved views keep which groups stand open. The day is not kept: a view opened next week must not show last week's.
  const views = useScreenViews(
    BOARD,
    () => ({ folds: [...folds] }),
    (state: ScreenState | null) => setFolds(Array.isArray(state?.folds) ? state.folds.filter((f): f is string => typeof f === 'string') : []),
  );

  /** Why no page is open. A stock's sentence goes with the name it was read for, so it is not shown while another is read. */
  const said = d !== null && d.day === null && (!single || loaded.status === 'ready') ? d.message : null;
  const names = d?.names ?? [];
  const stored = single ? names.length : (days ?? []).filter((x) => x.stored).length;
  const scope = single ? 'names of the option watch list' : days === null ? '' : 'stored days in the calendar';
  const wanted = single ? stock || 'the option watch list' : (asked ?? 'the newest day');
  const running = fetching !== null ? fetching : loaded.status === 'loading' ? `Reading ${plainDays(wanted)}…` : undefined;
  /** The other view starts empty: an SPX page never stands under a stock's name. */
  const turnTo = (view: string) => {
    if ((view === STOCK) === single) return;
    setNote(null);
    setD(null);
    setStock(view === STOCK ? '' : null);
  };
  const pick = (day: string) => {
    setPicking(null);
    setNote(null);
    setAsked(day);
  };
  /** v1's Fetch of one day. The chain can hold no session for it: the run then builds the last one before it. */
  const fetchDay = async (day: string) => {
    setPicking(null);
    setNote(null);
    setFetching(`Fetch of ${plainDays(day)}: queued…`);
    const ended = await runJob('spxgamma', new URLSearchParams({ date: day }).toString(), 'Fetch', (status) => setFetching(`Fetch of ${plainDays(day)}: ${status}…`));
    if (ended.ok) {
      const body = await readLive<{ days: Day[] }>('spxgamma/v2/days').catch(() => null);
      const built = body?.days.filter((x) => x.stored && x.day <= day).at(-1)?.day ?? null;
      if (body !== null && built !== day) setNote({ ok: true, said: `The stored option chain has no session of ${plainDays(day)}, so the Fetch built the last one before it.` });
      setAsked(built);
      setTurn((n) => n + 1);
    } else setNote(ended);
    setFetching(null);
  };

  const fetchButton = (
    <button type="button" className="rc-button" aria-haspopup="dialog" disabled={days === null || fetching !== null} onClick={() => setPicking('fetch')}>
      {fetching === null ? 'Fetch…' : 'Fetching…'}
    </button>
  );

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: loaded.status === 'ready' ? 'pos' : loaded.status === 'down' ? 'neg' : 'amber', label: loaded.status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
          <ScreenToolbar
            name="SPX Gamma"
            state={loaded.status}
            count={stored}
            scope={scope}
            off={{ ADD: ADD_LATER, ...views.off, ...(loaded.status === 'loading' ? { REFRESH: `The ${single ? 'stock' : 'day'} is being read` } : {}) }}
            layouts={views.layouts}
            onRefused={(reason) => setNote({ ok: false, said: reason })}
            onAction={(action) => {
              setNote(null);
              if (action === 'REFRESH') {
                pressed.current = page !== null;      // with no page open it only asks again
                setTurn((n) => n + 1);
              } else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
      }
      statusBar={<StatusLine rows={stored} running={running} build={page?.built_from ?? 'live read'} asof={page?.day ?? 'unknown'} />}
    >
      <div className="rc-spx" data-rc="spxgamma">
        {note !== null && <Notice tone={note.ok ? 'amber' : 'neg'}>{note.said}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {loaded.status === 'down' && (
          <Notice tone="neg">
            {page === null
              ? `The board did not load (${loaded.detail}). Press Refresh to try again.`
              : `${single ? stock : plainDays(asked ?? 'The newest day')} could not be read (${loaded.detail}). ${single ? page.title : plainDays(page.day)} stays open.`}
          </Notice>
        )}
        {!single && daysDown !== null && <Notice tone="neg">{`The calendar could not be read (${daysDown}). Press Refresh to try again.`}</Notice>}
        {d === null && loaded.status === 'loading' && <SkeletonRows widths={['40%', '30%', '30%']} rows={10} running={running} />}
        {page?.banners.map((b) => <Banner key={b}>{b}</Banner>)}
        {page !== null && page.builder !== '' && <p className="rc-spx-quiet">{page.builder}</p>}
        <header className="rc-spx-top" data-rc="spxgamma-top">
          <SegmentedControl label="View" options={[SPX, STOCK]} selected={single ? STOCK : SPX} onSelect={turnTo} />
          {single && names.length > 0 && <StockPicker names={names} open={stock} onPick={setStock} />}
          {page !== null && <h2>{page.title}</h2>}
          {!single && page !== null && <button type="button" className="rc-button" aria-haspopup="dialog" disabled={days === null} onClick={() => setPicking('open')}>{`Day ${plainDays(page.day)} ▾`}</button>}
          {!single && d !== null && fetchButton}
          {page?.chips.map((c) => <Chip key={c.t} label={c.t} tone={chipTone(c.tone)} />)}
          {page !== null && <p className="rc-spx-quiet">{page.line}</p>}
        </header>
        {said !== null && stock === '' && <p className="rc-spx-note">{said}</p>}
        {said !== null && stock !== '' && (
          <NextStepCard title={stock ?? 'SPX Gamma'} what={said} action="Look again" onAction={() => setTurn((n) => n + 1)} />
        )}
        {page !== null && (
          <>
            <details className="rc-spx-fold" data-rc="spxgamma-help">
              <summary>What am I looking at?</summary>
              {page.help.map((p) => <p key={p} className="rc-spx-note">{p}</p>)}
            </details>
            <div className="rc-spx-groups">
              {page.groups.map((g) => (
                <GroupBox
                  key={g.id}
                  g={g}
                  day={page.day}
                  open={folds.includes(g.id)}
                  onToggle={(open) => setFolds((was) => (open === was.includes(g.id) ? was : open ? [...was, g.id] : was.filter((id) => id !== g.id)))}
                />
              ))}
            </div>
            <p className="rc-spx-quiet" data-rc="spxgamma-footer">{page.footer}</p>
            <p className="rc-panel-footer" data-rc="panel-footer">{footerLine({ source: page.source, asof: page.day, nowMs, build: page.built_from })}</p>
          </>
        )}
        {picking !== null && days !== null && (
          <DayPicker days={days} open={page?.day ?? null} start={picking === 'fetch' ? (days.at(-1)?.day ?? null) : null} busy={fetching !== null} onPick={pick} onFetch={(day) => void fetchDay(day)} onClose={() => setPicking(null)} />
        )}
      </div>
    </Shell>
  );
}

/** The names of the option watch list. One without a recent chain says so and can still be picked. */
function StockPicker({ names, open, onPick }: { names: readonly { t: string; day: string | null }[]; open: string; onPick: (ticker: string) => void }) {
  const [text, setText] = useState(open);
  // Set while rendering, not in an effect: an effect of the first render could run after the first letter and wipe it.
  const [was, setWas] = useState(open);
  if (was !== open) {
    setWas(open);
    setText(open);
  }
  const typed = text === open ? '' : text.trim().toUpperCase();
  const found = names.filter((n) => n.t.includes(typed)).sort((a, b) => Number(b.t.startsWith(typed)) - Number(a.t.startsWith(typed)));
  return (
    <SuggestBox
      value={text}
      onChange={setText}
      suggestions={found.map((n) => ({ id: n.t, label: n.t, ...(n.day === null ? { why: 'no recent chain' } : {}) }))}
      foot={found.length === 0 ? [`${typed} is not on the option watch list`] : []}
      onPick={(s) => {
        setText(s.id);
        onPick(s.id);
      }}
      label="Stock"
      placeholder="Type a ticker"
    />
  );
}

function GroupBox({ g, day, open, onToggle }: { g: Group; day: string; open: boolean; onToggle: (open: boolean) => void }) {
  if (g.fold) {
    return (
      <details className="rc-spx-panel" data-rc={`spxgamma-${g.id}`} open={open} onToggle={(e) => onToggle(e.currentTarget.open)}>
        <summary>{g.title}</summary>
        <div className="rc-spx-body">
          <Blocks blocks={g.blocks} day={day} />
        </div>
      </details>
    );
  }
  return (
    <section className="rc-spx-panel" data-rc={`spxgamma-${g.id}`}>
      <h2>
        {g.title} {g.label !== '' && <small>{g.label}</small>}
      </h2>
      <div className="rc-spx-body">
        <Blocks blocks={g.blocks} day={day} />
      </div>
    </section>
  );
}

/** v1's calendar. A stored day opens; one that is not stored is asked about first and then fetched, where v1 starts the job at
 * the first press. The newest day can be fetched again while its session is still being stored. */
function DayPicker({ days, open, start, busy, onPick, onFetch, onClose }: {
  days: readonly Day[];
  open: string | null;
  start: string | null;
  busy: boolean;
  onPick: (day: string) => void;
  onFetch: (day: string) => void;
  onClose: () => void;
}) {
  const [chosen, setChosen] = useState(start);
  const kept = days.some((x) => x.day === chosen && x.stored);
  return (
    <Dialog title="Day" onDismiss={onClose} actions={<button type="button" className="rc-button" onClick={onClose}>Close</button>}>
      <DayGrid
        name="spxgamma-days"
        months={monthsOf(days)}
        cell={(x) => (
          <button type="button" data-tone={x.tone || undefined} data-stored={x.stored} aria-current={x.day === open ? 'date' : undefined} aria-pressed={x.day === chosen ? true : undefined} aria-label={plainDays(x.title || x.day)} title={plainDays(x.title || x.day)} onClick={() => (x.stored ? onPick(x.day) : setChosen(x.day))}>
            {Number(x.day.slice(8))}
          </button>
        )}
      />
      <Legend entries={[{ name: 'positive net gamma', token: '--gex-pos-fg' }, { name: 'negative net gamma', token: '--gex-neg-fg' }]} />
      {chosen === null ? (
        <p className="rc-spx-quiet">A dashed day is not stored: pick it to Fetch it. The nightly run stores each new session.</p>
      ) : (
        <div className="rc-fetch" data-rc="spxgamma-fetch">
          <p>{`${plainDays(chosen)} ${kept ? 'is stored already; a Fetch builds it again from the stored data' : 'is not stored; a Fetch builds and stores it from the option chain the store holds'}. No provider is asked. v1 and the phone show it too.`}</p>
          <button type="button" className="rc-button" data-variant="primary" disabled={busy} onClick={() => onFetch(chosen)}>{`Fetch ${plainDays(chosen)}`}</button>
        </div>
      )}
    </Dialog>
  );
}
