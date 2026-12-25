/** The Dashboard grid's one-column view (#1812). Pure, so the unit tier checks it without a browser. */
import { verticalCompactor, type Layout, type LayoutItem } from 'react-grid-layout/core';

/** Below this grid width the widgets stack in one column (#1812): the phone is the Android app (contract §5.1), but a
 * page opened on one stays readable. The saved layout is left as it is and comes back on a wide screen. */
export const NARROW_PX = 720;

const besides = (a: LayoutItem, b: LayoutItem) => a.x < b.x + b.w && b.x < a.x + a.w;
const hit = (a: LayoutItem, b: LayoutItem) => besides(a, b) && a.y < b.y + b.h && b.y < a.y + a.h;

/** The arrangement to keep after a drag or resize (#2198). The grid's answer (`next`) names only the panels on screen,
 * with the gaps of the hidden ones closed. So each hidden panel's rows are opened again above the first panel that
 * stood under it, or below the last one over it when none did: it comes back between the same neighbours, and never
 * over another panel. The panel he dragged to other rows is no neighbour any more; one resized, or dragged sideways in
 * its own rows (#2689), still is.
 * Opening rows across the whole width keeps the order of `next`, so what he dropped stays where he dropped it.
 * A stop that moved nothing (a click on a header) keeps all. */
export function rearranged(whole: Layout, next: Layout, was: LayoutItem | null, now: LayoutItem | null): Layout {
  if (was !== null && now !== null && was.x === now.x && was.y === now.y && was.w === now.w && was.h === now.h) return whole;
  const onScreen = (item: LayoutItem) => next.some((placed) => placed.i === item.i);
  // Read where the grid put it: the pointer's own `now` may stand in a row that closed up after the drop.
  const landed = next.find((placed) => placed.i === now?.i);
  const dragged = was !== null && landed !== undefined && landed.y !== was.y ? landed.i : null;
  const gaps = whole
    .filter((item) => !onScreen(item))
    .map((item) => {
      // One dragged sideways stands in new columns too, and is as much under or over the hidden panels there.
      const near = whole.filter((o) => o.i !== dragged && (besides(o, item) || (o.i === landed?.i && besides(landed, item))));
      const placed = (side: Layout) => next.filter((o) => side.some((n) => n.i === o.i));
      const under = placed(near.filter((o) => o.y >= item.y + item.h));
      const over = placed(near.filter((o) => o.y + o.h <= item.y));
      return { item, at: under.length > 0 ? Math.min(...under.map((o) => o.y)) : Math.max(0, ...over.map((o) => o.y + o.h)) };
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

/** Places the panels a saved layout does not name (#2689): in the default place, or beside it in the same row, while
 * that is free. Else what he put there stays and the new panel's rows open right under it, so his top row keeps its
 * place and the new panel is still seen near where the default has it. */
export function fitted(named: Layout, missing: Layout): Layout {
  let out: LayoutItem[] = [...named];
  for (const item of missing) {
    const columns = [item.x, ...Array.from({ length: 12 - item.w + 1 }, (_, x) => x)];
    const x = columns.find((at) => !out.some((other) => hit({ ...item, x: at }, other)));
    if (x !== undefined) {
      out.push({ ...item, x });
      continue;
    }
    const over = out.filter((other) => besides(item, other));
    let y = Math.max(item.y, ...over.filter((o) => o.y <= item.y).map((o) => o.y + o.h));
    for (let through = over.filter((o) => o.y < y && o.y + o.h > y); through.length > 0; through = over.filter((o) => o.y < y && o.y + o.h > y))
      y = Math.max(...through.map((o) => o.y + o.h));
    out = [...out.map((other) => (other.y >= y ? { ...other, y: other.y + item.h } : other)), { ...item, y }];
  }
  return out;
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
