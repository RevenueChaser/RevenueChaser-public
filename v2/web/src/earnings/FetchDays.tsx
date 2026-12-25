/** v1's "Load Earnings Today" and "Load Earnings by Day": the weekdays from 12 weeks back to 8 weeks ahead, picked one by one or a
 * month at a time. The Fetch scores the reporters of the picked days and writes the board, so the window says first what it would
 * replace and with how many companies, and it can put the page before this one back (avo, 25 Dec 2026, #2873). */
import { useEffect, useMemo, useState } from 'react';

import { Dialog, Notice } from '../components';
import { DayGrid, monthsOf } from '../components/days';

const BACK = 12;
const AHEAD = 8;
type Weekday = { day: string; weekday: number };

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

/** The weekdays of every month the window touches, as v1 draws them: whole months, never a cut one. */
export function weekdays(now: Date): Weekday[] {
  const monday = now.getDate() - ((now.getDay() + 6) % 7);
  const first = new Date(now.getFullYear(), now.getMonth(), monday - BACK * 7);
  const last = new Date(now.getFullYear(), now.getMonth(), monday + AHEAD * 7 + 6);
  const out: Weekday[] = [];
  for (let d = new Date(first.getFullYear(), first.getMonth(), 1); d <= last || d.getMonth() === last.getMonth(); d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1)) {
    const weekday = (d.getDay() + 6) % 7;
    if (weekday < 5) out.push({ day: iso(d), weekday });
  }
  return out;
}

type Standing = { names: number | null; last_sync: string };
/** What `/api/earnings/v2/before-fetch` answers for the picked days (`app/runners.earnings_before_fetch`). */
export type Before = { board: Standing; kept: (Standing & { id: string }) | null; picked: { days: number; names: number; days_not_covered: number } };

const companies = (n: number) => `${n} ${n === 1 ? 'company' : 'companies'}`;
/** A page in a few words; `names` is null on a page whose head the dashboard cannot read. */
const pageOf = (p: Standing) => [p.names === null ? 'a page of an older version' : companies(p.names), p.last_sync === '' ? '' : `last sync ${p.last_sync}`].filter((w) => w !== '').join(', ');

/** The window's sentences: what stands, and what a Fetch of `what` would do to it. `loses`: fewer companies would stand after it. */
export function beforeSaid(b: Before, what: string): { stands: string; comes: string; loses: boolean } {
  const { board, picked } = b;
  const reach = picked.days_not_covered > 0 ? ` The stored calendar does not reach ${picked.days_not_covered === 1 ? '1 of these days' : `${picked.days_not_covered} of these days`}.` : '';
  const stands = board.names === 0 ? 'The board shows no company now.' : `On the board now: ${pageOf(board)}.`;
  if (picked.names === 0) return { stands, comes: `The stored calendar has no report for ${what}. A Fetch leaves the board as it is.${reach}`, loses: false };
  const loses = board.names === null || board.names > picked.names;
  return { stands, comes: `A Fetch for ${what} ${board.names === 0 ? 'brings' : 'replaces them with'} at most ${companies(picked.names)}.${reach}`, loses };
}

/** The counts for these days, read again a moment after the last press on a day. A failed read says so and stops no Fetch. */
function useBefore(days: string): Before | string | null {
  const [read, setRead] = useState<{ days: string; got: Before | string } | null>(null);
  useEffect(() => {
    let left = false;
    const timer = setTimeout(async () => {
      let got: Before | string;
      try {
        const response = await fetch(`/api/v1/proxy/api/earnings/v2/before-fetch?dates=${encodeURIComponent(days)}`, { cache: 'no-store' });
        const answer = (await response.json()) as Partial<Before> & { error?: string; detail?: string };
        got = response.ok && answer.board !== undefined && answer.picked !== undefined ? (answer as Before) : (answer.error ?? answer.detail ?? `HTTP ${response.status}`);
      } catch (error) {
        got = error instanceof Error ? error.message : String(error);
      }
      if (!left) setRead({ days, got });
    }, 250);
    return () => {
      left = true;
      clearTimeout(timer);
    };
  }, [days]);
  return read?.days === days ? read.got : null;
}

export function FetchDays({ now, onFetch, onPutBack, onClose }: { now: Date; onFetch: (days: string[]) => void; onPutBack: (page: string) => void; onClose: () => void }) {
  const months = useMemo(() => monthsOf(weekdays(now)), [now]);
  const today = iso(now);
  const [picked, setPicked] = useState<readonly string[]>([]);
  const before = useBefore(picked.length === 0 ? today : picked.join(','));
  const what = picked.length === 0 ? 'today' : picked.length === 1 ? picked[0] : `the ${picked.length} picked days`;
  const said = before === null || typeof before === 'string' ? null : beforeSaid(before, what);
  const kept = before === null || typeof before === 'string' ? null : before.kept;
  // It opens on this month, as v1's does.
  useEffect(() => {
    const at = document.querySelector('[data-rc="earnings-days"] [aria-current="date"]');
    at?.scrollIntoView?.({ block: 'center' });
  }, []);
  const toggle = (days: readonly string[]) =>
    setPicked((was) => (days.every((d) => was.includes(d)) ? was.filter((d) => !days.includes(d)) : [...new Set([...was, ...days])].sort()));
  return (
    <Dialog title="Fetch earnings" onDismiss={onClose} actions={<button type="button" className="rc-button" onClick={onClose}>Close</button>}>
      <div className="rc-fetch" data-rc="earnings-fetch">
        <button type="button" className="rc-button" data-variant={picked.length === 0 ? 'primary' : undefined} onClick={() => onFetch([today])}>Fetch today</button>
        <button type="button" className="rc-button" data-variant={picked.length === 0 ? undefined : 'primary'} disabled={picked.length === 0} onClick={() => onFetch([...picked])}>
          {`Fetch selected (${picked.length})`}
        </button>
        <p>Scores the companies that report on these days, from the stored data; no provider is asked. The result replaces this board, on v1 and the phone too; the page that stands is kept.</p>
      </div>
      <div className="rc-er-before" data-rc="earnings-before" aria-live="polite">
        {before === null && <p>Counting the companies…</p>}
        {typeof before === 'string' && <p>{`The companies could not be counted (${before}). A Fetch still works.`}</p>}
        {said !== null && <p>{said.stands}</p>}
        {said !== null && (said.loses ? <Notice tone="amber">{said.comes}</Notice> : <p>{said.comes}</p>)}
        {kept !== null && (
          <div className="rc-fetch" data-rc="earnings-kept">
            <button type="button" className="rc-button" onClick={() => onPutBack(kept.id)}>Put it back</button>
            <p>{`The page before this one: ${pageOf(kept)}.`}</p>
          </div>
        )}
      </div>
      <DayGrid
        name="earnings-days"
        months={months}
        caption={(m) => {
          const all = m.weeks.flat().flatMap((d) => (d === null ? [] : [d.day]));
          return <button type="button" title={`Select every weekday in ${m.name}`} onClick={() => toggle(all)}>{`${m.name} · all weekdays`}</button>;
        }}
        cell={(d) => (
          <button type="button" aria-label={d.day} aria-pressed={picked.includes(d.day)} aria-current={d.day === today ? 'date' : undefined} onClick={() => toggle([d.day])}>
            {Number(d.day.slice(8))}
          </button>
        )}
      />
    </Dialog>
  );
}
