/** The SPX Gamma board in v2 (claude-coordinator `repos/revenuechaser/_V2plan/plans/2026-12-24_0645_claude-a_v2-spx-gamma-
 * plan.md`). v1 (`module_spx_gamma/`) is the input: one stored day, drawn from the snapshot v1's own page was drawn from.
 * The nightly run brings the days; no press here starts a job, and REFRESH builds the open day again from the store. */
import { useEffect, useMemo, useRef, useState } from 'react';

import { readLive } from '../board/live';
import { AppBar, Banner, Chip, CommandBox, Dialog, Legend, NextStepCard, Notice, ScreenToolbar, Shell, SkeletonRows, StatusLine } from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { footerLine } from '../format/format';
import { Blocks, chipTone } from './Blocks';
import { months, type Answer, type Day, type Group, type Page } from './data';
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
  const pressed = useRef(false);
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [d, setD] = useState<Answer | null>(null);
  const [days, setDays] = useState<Day[] | null>(null);
  const [daysDown, setDaysDown] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [folds, setFolds] = useState<readonly string[]>([]);
  const [note, setNote] = useState<string | null>(null);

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
  const running = loaded.status === 'loading' ? `Reading ${asked ?? 'the newest day'}…` : undefined;
  const pick = (day: string) => {
    setPicking(false);
    setNote(null);
    setAsked(day);
  };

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
            onRefused={setNote}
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
        {note !== null && <Notice tone="neg">{note}</Notice>}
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
        {page !== null && (
          <>
            {page.banners.map((b) => <Banner key={b}>{b}</Banner>)}
            {page.builder !== '' && <p className="rc-spx-quiet">{page.builder}</p>}
            <header className="rc-spx-top" data-rc="spxgamma-top">
              <h2>{page.title}</h2>
              <button type="button" className="rc-button" aria-haspopup="dialog" disabled={days === null} onClick={() => setPicking(true)}>{`Day ${page.day} ▾`}</button>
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
        {picking && days !== null && <DayPicker days={days} open={page?.day ?? null} onPick={pick} onClose={() => setPicking(false)} />}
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

/** v1's calendar. A day that is not stored is drawn and cannot be picked: v1 starts a job for it, v2 starts none. */
function DayPicker({ days, open, onPick, onClose }: { days: readonly Day[]; open: string | null; onPick: (day: string) => void; onClose: () => void }) {
  return (
    <Dialog title="Day" onDismiss={onClose} actions={<button type="button" className="rc-button" onClick={onClose}>Close</button>}>
      <div className="rc-spx-days" data-rc="spxgamma-days">
        {months(days).map((m) => (
          <table key={m.name}>
            <caption>{m.name}</caption>
            <thead>
              <tr>{['Mo', 'Tu', 'We', 'Th', 'Fr'].map((w) => <th key={w} scope="col">{w}</th>)}</tr>
            </thead>
            <tbody>
              {m.weeks.map((week, i) => (
                <tr key={i}>
                  {week.map((x, at) => (
                    <td key={at}>
                      {x !== null && (
                        <button type="button" data-tone={x.tone || undefined} aria-current={x.day === open ? 'date' : undefined} disabled={!x.stored} aria-label={x.title === '' ? x.day : x.title} title={x.title === '' ? x.day : x.title} onClick={() => onPick(x.day)}>
                          {Number(x.day.slice(8))}
                        </button>
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ))}
      </div>
      <Legend entries={[{ name: 'positive net gamma', token: '--gex-pos-fg' }, { name: 'negative net gamma', token: '--gex-neg-fg' }]} />
      <p className="rc-spx-quiet">A greyed day is not stored. The nightly run stores each new session.</p>
    </Dialog>
  );
}
