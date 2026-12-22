/** The Dashboard grid's one-column view (#1812). Pure, so the unit tier checks it without a browser. */
import type { Layout, LayoutItem } from 'react-grid-layout';

/** Below this grid width the widgets stack in one column (#1812): the phone is the Android app (contract §5.1), but a
 * page opened on one stays readable. The saved layout is left as it is and comes back on a wide screen. */
export const NARROW_PX = 720;

/** The arrangement to keep after a drag or resize (#2198): the grid's answer names only the panels on screen, and a
 * hidden one keeps its place for the day it comes back. A stop that moved nothing (a click on a header) keeps all:
 * the grid's answer has the gaps of the hidden panels closed, and storing it would lose where they stood.
 * After a real drag the others stand higher than before, so a panel that comes back can land a row or more lower. */
export function rearranged(whole: Layout, next: Layout, was: LayoutItem | null, now: LayoutItem | null): Layout {
  if (was !== null && now !== null && was.x === now.x && was.y === now.y && was.w === now.w && was.h === now.h) return whole;
  return [...next, ...whole.filter((item) => !next.some((placed) => placed.i === item.i))];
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
