/** The Dashboard grid's one-column view (#1812). Pure, so the unit tier checks it without a browser. */
import type { Layout } from 'react-grid-layout';

/** Below this grid width the widgets stack in one column (#1812): the phone is the Android app (contract §5.1), but a
 * page opened on one stays readable. The saved layout is left as it is and comes back on a wide screen. */
export const NARROW_PX = 720;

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
