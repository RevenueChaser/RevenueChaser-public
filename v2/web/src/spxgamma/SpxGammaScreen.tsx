/** The SPX Gamma board in v2 (claude-coordinator `repos/revenuechaser/_V2plan/plans/2026-12-24_0645_claude-a_v2-spx-gamma-
 * plan.md`). v1 (`module_spx_gamma/`) is the input: one stored day, drawn from the snapshot v1's own page was drawn from.
 * The nightly run brings the days and Fetch one that is missing; REFRESH builds the open day again and starts no job. */
import { useEffect, useMemo, useRef, useState } from 'react';

import { readLive } from '../board/live';
import { AppBar, Banner, Chip, CommandBox, Dialog, Legend, NextStepCard, Notice, ScreenToolbar, Shell, SkeletonRows, StatusLine } from '../components';
import { DayGrid, monthsOf } from '../components/days';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { footerLine } from '../format/format';
import { runJob } from '../screener/refresh';
import { Blocks, chipTone } from './Blocks';
import { type Answer, type Day, type Group, type Page } from './data';
import './spxgamma.css';

const BOARD = 'module_spx_gamma';
const DAY = /^\d{4}-\d{2}-\d{2}$/;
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
    readLive<Answer>(`spxgamma/v2${query === '' ? '' : `?${query}`}`)
      .then((body) => {
        if (!live) return;
        setD(body);
        setLoaded({ status: 'ready' });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: why(e) }));
    return () => {
      live = false;
    };
  }, [asked, turn]);

  useEffect(() => {
    let live = true;
    readLive<{ days: Day[] }>('spxgamma/v2/days')
      .then((body) => live && (setDays(body.days), setDaysDown(null)))
      .catch((e: unknown) => live && setDaysDown(why(e)));
    return () => {
      live = false;
    };
  }, [turn]);

  const page: Page | null = d !== null && d.day !== null ? d : null;
  useEffect(() => {
    if (page === null) return;
    const q = new URLSearchParams(window.location.search);
    if (page.day === page.newest) q.delete('day');
    else q.set('day', page.day);
    const to = `?${q}`;
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [page]);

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

  const stored = (days ?? []).filter((x) => x.stored).length;
  const scope = days === null ? '' : 'stored days in the calendar';
  const running = fetching !== null ? fetching : loaded.status === 'loading' ? `Reading ${asked ?? 'the newest day'}…` : undefined;
  const pick = (day: string) => {
    setPicking(null);
    setNote(null);
    setAsked(day);
  };
  /** v1's Fetch of one day. The chain can hold no session for it: the run then builds the last one before it. */
  const fetchDay = async (day: string) => {
    setPicking(null);
    setNote(null);
    setFetching(`Fetch of ${day}: queued…`);
    const ended = await runJob('spxgamma', new URLSearchParams({ date: day }).toString(), 'Fetch', (status) => setFetching(`Fetch of ${day}: ${status}…`));
    if (ended.ok) {
      const body = await readLive<{ days: Day[] }>('spxgamma/v2/days').catch(() => null);
      const built = body?.days.filter((x) => x.stored && x.day <= day).at(-1)?.day ?? null;
      if (body !== null && built !== day) setNote({ ok: true, said: `The stored option chain has no session of ${day}, so the Fetch built the last one before it.` });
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
            off={{ ADD: ADD_LATER, ...views.off, ...(loaded.status === 'loading' ? { REFRESH: 'The day is being read' } : {}) }}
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
              ? `The board did not load (${loaded.detail}). Press REFRESH to try again.`
              : `${asked ?? 'The newest day'} could not be read (${loaded.detail}). ${page.day} stays open.`}
          </Notice>
        )}
        {daysDown !== null && <Notice tone="neg">{`The calendar could not be read (${daysDown}). Press REFRESH to try again.`}</Notice>}
        {d === null && loaded.status === 'loading' && <SkeletonRows widths={['40%', '30%', '30%']} rows={10} running={running} />}
        {d !== null && d.day === null && <NextStepCard title="SPX Gamma" what={d.message} action="Look again" onAction={() => setTurn((n) => n + 1)} />}
        {d !== null && d.day === null && fetchButton}
        {page !== null && (
          <>
            {page.banners.map((b) => <Banner key={b}>{b}</Banner>)}
            {page.builder !== '' && <p className="rc-spx-quiet">{page.builder}</p>}
            <header className="rc-spx-top" data-rc="spxgamma-top">
              <h2>{page.title}</h2>
              <button type="button" className="rc-button" aria-haspopup="dialog" disabled={days === null} onClick={() => setPicking('open')}>{`Day ${page.day} ▾`}</button>
              {fetchButton}
              {page.chips.map((c) => <Chip key={c.t} label={c.t} tone={chipTone(c.tone)} />)}
              <p className="rc-spx-quiet">{page.line}</p>
            </header>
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
          <button type="button" data-tone={x.tone || undefined} data-stored={x.stored} aria-current={x.day === open ? 'date' : undefined} aria-pressed={x.day === chosen ? true : undefined} aria-label={x.title === '' ? x.day : x.title} title={x.title === '' ? x.day : x.title} onClick={() => (x.stored ? onPick(x.day) : setChosen(x.day))}>
            {Number(x.day.slice(8))}
          </button>
        )}
      />
      <Legend entries={[{ name: 'positive net gamma', token: '--gex-pos-fg' }, { name: 'negative net gamma', token: '--gex-neg-fg' }]} />
      {chosen === null ? (
        <p className="rc-spx-quiet">A dashed day is not stored: pick it to Fetch it. The nightly run stores each new session.</p>
      ) : (
        <div className="rc-fetch" data-rc="spxgamma-fetch">
          <p>{`${chosen} ${kept ? 'is stored already; a Fetch builds it again from the stored data' : 'is not stored; a Fetch builds and stores it from the option chain the store holds'}. No provider is asked. v1 and the phone show it too.`}</p>
          <button type="button" className="rc-button" data-variant="primary" disabled={busy} onClick={() => onFetch(chosen)}>{`Fetch ${chosen}`}</button>
        </div>
      )}
    </Dialog>
  );
}
