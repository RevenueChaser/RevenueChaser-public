/** The Dashboard grid's one-column view (#1812). Pure, so the unit tier checks it without a browser. */
import { verticalCompactor, type Layout, type LayoutItem } from 'react-grid-layout/core';

/** Below this grid width the widgets stack in one column (#1812): the phone is the Android app (contract §5.1), but a
 * page opened on one stays readable. The saved layout is left as it is and comes back on a wide screen. */
export const NARROW_PX = 720;

/** The arrangement to keep after a drag or resize (#2198). The grid's answer (`next`) names only the panels on screen,
 * with the gaps of the hidden ones closed. So each hidden panel's rows are opened again above the first panel that
 * stood under it before the drag: it comes back between the same neighbours, and never over another panel.
 * Opening rows across the whole width keeps the order of `next`, so what he dropped stays where he dropped it.
 * A stop that moved nothing (a click on a header) keeps all. */
export function rearranged(whole: Layout, next: Layout, was: LayoutItem | null, now: LayoutItem | null): Layout {
  if (was !== null && now !== null && was.x === now.x && was.y === now.y && was.w === now.w && was.h === now.h) return whole;
  const onScreen = (item: LayoutItem) => next.some((placed) => placed.i === item.i);
  const closed = verticalCompactor.compact(whole.filter(onScreen), 12);
  const foot = Math.max(0, ...next.map((item) => item.y + item.h));
  const gaps = whole
    .filter((item) => !onScreen(item))
    .map((item) => {
      const under = whole.filter((o) => onScreen(o) && o.y >= item.y + item.h && o.x < item.x + item.w && item.x < o.x + o.w);
      return { item, at: Math.min(foot, ...under.map((o) => closed.find((c) => c.i === o.i)!.y)) };
    })
    .sort((a, b) => a.at - b.at || a.item.y - b.item.y);
  const opened = (list: typeof gaps) => list.reduce((rows, gap) => rows + gap.item.h, 0);
  return verticalCompactor.compact(
    [
      ...next.map((item) => ({ ...item, y: item.y + opened(gaps.filter((gap) => gap.at <= item.y)) })),
      ...gaps.map(({ item, at }, index) => ({ ...item, y: at + opened(gaps.slice(0, index)) })),
    ],
    12,
  );
}

/** The layout as one column, in the order the saved layout reads (top to bottom, then left to right). */
export function stacked(layout: Layout): Layout {
  let y = 0;
  return [...layout]
    .sort((a, b) => a.y - b.y || a.x - b.x)
    .map((item) => {
      const placed = { ...item, x: 0, y, w: 12 };
      y += item.h;
      return placed;
    });
}
