/** The Credit Report board in v2 (claude-coordinator `repos/revenuechaser/board_leaps/plans/2026-12-24_0110_claude-a_v2-leaps-credit-plan.md`).
 * v1's page (`module_credit_report/board.py`) as words from the dashboard: the weekly report, the weeks side by side, and the
 * two debt sections. As in v1 the board is read from the store when it is opened. REFRESH reads it again; no press here
 * starts a reading of a report. */
import { useEffect, useMemo, useState } from 'react';

import { readLive } from '../board/live';
import { AppBar, CommandBox, Notice, ScreenToolbar, Shell, SkeletonRows, StatusLine } from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { footerLine, plainDays } from '../format/format';
import { plain, weekFrom, type Debts, type Report } from './data';
import { AiDebtPart, OwnDebtPart, ReportSection, TrendTable } from './Parts';
import './credit.css';

const BOARD = 'module_credit_report';
/** What a saved view keeps open. The week is a day and not a way to look, so no view keeps it. */
const FOLDS = ['help', 'files', 'companies'] as const;
type Fold = (typeof FOLDS)[number];
/** One of the two answers: what was read last stays while it is read again. */
type Lane<T> = { d: T | null; reading: boolean; why: string | null };

function useLane<T>(path: string, turn: number): Lane<T> {
  const [lane, setLane] = useState<Lane<T>>({ d: null, reading: true, why: null });
  useEffect(() => {
    let live = true;
    setLane((was) => ({ ...was, reading: true }));
    readLive<T>(path)
      .then((d) => live && setLane({ d, reading: false, why: null }))
      .catch((e: unknown) => live && setLane((was) => ({ d: was.d, reading: false, why: e instanceof Error ? e.message : String(e) })));
    return () => {
      live = false;
    };
  }, [path, turn]);
  return lane;
}

export default function CreditScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const [week, setWeek] = useState(() => weekFrom(address));
  const [turn, setTurn] = useState(0);
  /** Weeks picked: the same week picked again is read again, since that read may have failed. */
  const [picks, setPicks] = useState(0);
  const again = () => setTurn((n) => n + 1);
  const report = useLane<Report>(`credit-report/v2${week === null ? '' : `?week=${week}`}`, turn + picks);
  const debts = useLane<Debts>('credit-report/v2/debts', turn);
  const [folds, setFolds] = useState<readonly string[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const fold = (id: Fold, open: boolean) => setFolds((was) => (open === was.includes(id) ? was : open ? [...was, id] : was.filter((f) => f !== id)));

  const r = useMemo(() => plain(report.d), [report.d]);
  const debt = useMemo(() => plain(debts.d), [debts.d]);
  const newest = r?.weeks[0]?.date;
  useEffect(() => {
    if (r === null || report.reading) return;
    const q = new URLSearchParams(window.location.search);
    if (r.shown === null || r.shown === newest) q.delete('week');
    else q.set('week', r.shown);
    const to = `?${q}`;
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [r, report.reading, newest]);

  const views = useScreenViews(
    BOARD,
    () => ({ folds: [...folds] }),
    (state: ScreenState | null) => setFolds(Array.isArray(state?.folds) ? state.folds.filter((f) => FOLDS.includes(f as Fold)) : []),
  );

  const reading = report.reading || debts.reading;
  const down = report.why !== null || debts.why !== null || debts.d?.whole === false;
  const status = reading ? 'loading' : down ? 'down' : 'ready';
  const files = r?.files.length ?? 0;

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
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
        <>
          <ScreenToolbar
            name="Credit Report"
            state={status}
            count={r?.weeks.length ?? 0}
            scope="weekly reports"
            off={{ ADD: ADD_LATER, ...views.off, ...(reading ? { REFRESH: 'The board is being read' } : {}) }}
            layouts={views.layouts}
            onRefused={setNote}
            onAction={(action) => {
              setNote(null);
              if (action === 'REFRESH') again();
              else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
      }
      statusBar={<StatusLine rows={r?.weeks.length ?? 0} running={reading ? 'Reading…' : undefined} build="live read" asof={r?.shown ?? 'unknown'} />}
    >
      <div className="rc-cr" data-rc="credit">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {report.why !== null && (
          <Notice tone="neg">
            {r === null ? `The report did not load (${report.why}). Press REFRESH to try again.` : `The report below was read before; ${week === null ? 'the newest one' : plainDays(week)} could not be read now (${report.why}).`}
          </Notice>
        )}
        {r === null && report.reading && <SkeletonRows widths={['30%', '20%', '20%', '30%']} rows={12} running="Reading the report…" />}
        {r !== null && (
          <>
            <header className="rc-cr-head">
              <p>{r.sub}</p>
              <p data-rc="credit-age" data-tone={r.late || !r.read ? 'amber' : undefined}>{r.age}</p>
            </header>
            <details className="rc-cr-fold" data-rc="credit-help" open={folds.includes('help')} onToggle={(e) => fold('help', e.currentTarget.open)}>
              <summary>What am I looking at?</summary>
              {r.help.map((p) => <p key={p}>{p}</p>)}
            </details>
            <TrendTable t={r.trend} />
            {r.skipped !== undefined && r.skipped.lines.length > 0 && (
              <div className="rc-cr-skipped" data-rc="credit-skipped" data-tone="amber">
                <p>{r.skipped.head}</p>
                <ul>{r.skipped.lines.map((line, i) => <li key={i}>{line}</li>)}</ul>
              </div>
            )}
            {r.weeks.length > 0 && (
              <label className="rc-cr-pick">
                Report week
                <select className="rc-input" value={r.shown ?? ''} disabled={report.reading} onChange={(e) => {
                    setWeek(e.target.value);
                    setPicks((n) => n + 1);
                  }}>
                  {r.weeks.map((w) => <option key={w.date} value={w.date}>{w.label}</option>)}
                </select>
              </label>
            )}
            {r.sections.map((s) => <ReportSection key={s.title} s={s} />)}
            {files > 0 && (
              <details className="rc-cr-fold" data-rc="credit-files" open={folds.includes('files')} onToggle={(e) => fold('files', e.currentTarget.open)}>
                <summary>{`${files} report files`}</summary>
                <ul>{r.files.map((line) => <li key={line}>{line}</li>)}</ul>
              </details>
            )}
          </>
        )}
        {debts.why !== null && (
          <Notice tone="neg">{debts.d === null ? `The two debt sections did not load (${debts.why}). Press REFRESH to try again.` : `The debt sections below were read before; they could not be read now (${debts.why}).`}</Notice>
        )}
        {debts.d === null && debts.reading && <SkeletonRows widths={['30%', '20%', '20%', '30%']} rows={6} running="Reading the debt sections…" />}
        {debt !== null && (
          <>
            <AiDebtPart d={debt.ai} />
            <OwnDebtPart d={debt.own} open={folds.includes('companies')} onOpen={(open) => fold('companies', open)} />
          </>
        )}
        {r !== null && (
          <p className="rc-panel-footer" data-rc="panel-footer">
            {footerLine({ source: 'weekly report, SEC N-PORT, TickerInside', asof: r.shown, nowMs, build: 'live read' })}
          </p>
        )}
      </div>
    </Shell>
  );
}
