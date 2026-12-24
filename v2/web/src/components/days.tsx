/** A few months of Monday-to-Friday weeks with one button a day, as v1's calendars draw them, and the window that picks
 * days in it. Shared by the boards that open or Fetch a day. */
import type { ReactNode } from 'react';

export type Month<D> = { name: string; weeks: (D | null)[][] };

/** Days in order, cut into months and weeks. `weekday` counts from Monday, 0 to 4. */
export function monthsOf<D extends { day: string; weekday: number }>(days: readonly D[]): Month<D>[] {
  const out: Month<D>[] = [];
  for (const d of days) {
    const name = d.day.slice(0, 7);
    if (out.at(-1)?.name !== name) out.push({ name, weeks: [] });
    const { weeks } = out[out.length - 1];
    if (weeks.length === 0 || d.weekday === 0) weeks.push([null, null, null, null, null]);
    weeks[weeks.length - 1][d.weekday] = d;
  }
  return out;
}

/** `day-grid`. `caption` draws a month's head, its plain name without it. */
export function DayGrid<D extends { day: string }>({ months, cell, caption, name }: {
  months: readonly Month<D>[];
  cell: (day: D) => ReactNode;
  caption?: (month: Month<D>) => ReactNode;
  /** The grid's `data-rc`. */
  name: string;
}) {
  return (
    <div className="rc-days" data-rc={name}>
      {months.map((m) => (
        <table key={m.name}>
          <caption>{caption === undefined ? m.name : caption(m)}</caption>
          <thead>
            <tr>{['Mo', 'Tu', 'We', 'Th', 'Fr'].map((w) => <th key={w} scope="col">{w}</th>)}</tr>
          </thead>
          <tbody>
            {m.weeks.map((week, i) => (
              <tr key={i}>{week.map((d, at) => <td key={at}>{d !== null && cell(d)}</td>)}</tr>
            ))}
          </tbody>
        </table>
      ))}
    </div>
  );
}
