/** v1's "Load Earnings Today" and "Load Earnings by Day": the weekdays from 12 weeks back to 8 weeks ahead, picked one by one or a
 * month at a time. The Fetch scores the reporters of the picked days and writes the board. */
import { useEffect, useMemo, useState } from 'react';

import { Dialog } from '../components';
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

export function FetchDays({ now, busy, onFetch, onClose }: { now: Date; busy: boolean; onFetch: (days: string[]) => void; onClose: () => void }) {
  const months = useMemo(() => monthsOf(weekdays(now)), [now]);
  const today = iso(now);
  const [picked, setPicked] = useState<readonly string[]>([]);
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
        <button type="button" className="rc-button" data-variant={picked.length === 0 ? 'primary' : undefined} disabled={busy} onClick={() => onFetch([today])}>Fetch today</button>
        <button type="button" className="rc-button" data-variant={picked.length === 0 ? undefined : 'primary'} disabled={busy || picked.length === 0} onClick={() => onFetch([...picked])}>
          {`Fetch selected (${picked.length})`}
        </button>
        <p>Scores the companies that report on these days, from the stored data; no provider is asked. The result replaces this board, on v1 and the phone too.</p>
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
