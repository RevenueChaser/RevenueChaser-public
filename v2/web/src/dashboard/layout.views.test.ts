import { describe, expect, it } from 'vitest';

import { WIDGETS } from '../hub/widgets';
import { TODAY_H, TODAY_PANELS } from '../today/data';
import { DEFAULT_LAYOUT, layoutFrom } from './DashboardScreen';

/** #2187 (plan M3, M9): a saved layout over the default, field by field, never thrown away whole. */
describe('a saved Dashboard view', () => {
  it('moves the panels it names and keeps the default for the rest', () => {
    const first = DEFAULT_LAYOUT[0];
    const out = layoutFrom([{ i: first.i, x: 6, y: 200, w: 6, h: 9 }]); // under the default's last panel: it takes no other's place
    expect(out[0]).toMatchObject({ i: first.i, x: 6, y: 200, w: 6, h: 9 });
    expect(out.slice(1)).toEqual(DEFAULT_LAYOUT.slice(1));
  });

  it('ignores a place outside the grid, an unknown panel and a non-list', () => {
    const first = DEFAULT_LAYOUT[0];
    expect(layoutFrom([{ i: first.i, x: 7, y: 0, w: 6, h: 4 }])).toEqual(DEFAULT_LAYOUT);
    expect(layoutFrom([{ i: 'nope', x: 0, y: 0, w: 1, h: 1 }])).toEqual(DEFAULT_LAYOUT);
    expect(layoutFrom('x')).toEqual(DEFAULT_LAYOUT);
  });
});

/** The default as it was before the panels of the day took the top. */
const boards = DEFAULT_LAYOUT.filter((item) => !TODAY_PANELS.some((panel) => panel.id === item.i)).map(({ i, x, y, w, h }) => ({ i, x, y: y - TODAY_H, w, h }));

describe('a layout saved before the panels of the day', () => {
  it('becomes the new default, and what he moved goes down with the rest', () => {
    expect(layoutFrom(boards)).toEqual(DEFAULT_LAYOUT);
    const moved = boards.map((item) => (item.i === 'price-history' ? { ...item, y: 0, w: 6 } : item));
    expect(layoutFrom(moved).find((item) => item.i === 'price-history')).toMatchObject({ y: TODAY_H, w: 6 });
    expect(layoutFrom(DEFAULT_LAYOUT.map(({ i, x, y, w, h }) => ({ i, x, y, w, h }))), 'one saved with them stays').toEqual(DEFAULT_LAYOUT);
  });
});

describe('a layout saved before the risk score (#1820 step 6)', () => {
  // The default as it was: the curve beside the VIX panel, everything under them eight rows higher.
  const before = boards.filter((item) => item.i !== 'macro-risk').map(({ i, x, y, w, h }) =>
    i === 'macro-curve' ? { i, x: 6, y: 10, w: 6, h: 8 } : { i, x, y: y >= 26 ? y - 8 : y, w, h });

  it('becomes the new default when nothing was moved', () => {
    expect(layoutFrom(before)).toEqual(DEFAULT_LAYOUT);
  });

  it('keeps a curve he moved himself where he put it', () => {
    const moved = before.map((item) => (item.i === 'macro-curve' ? { ...item, x: 0, y: 120, w: 12 } : item));
    expect(layoutFrom(moved).find((item) => item.i === 'macro-curve')).toMatchObject({ x: 0, y: 120 + TODAY_H, w: 12, h: 8 });
  });
});

const overlaps = (layout: typeof DEFAULT_LAYOUT) => layout.flatMap((a, i) => layout.slice(i + 1)
  .filter((b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h).map((b) => `${a.i} ${b.i}`));

describe('a panel added since the layout was saved (#2689)', () => {
  it('leaves the top row he changed as it is and stands right under it, and the rest goes down in its order', () => {
    // The curve moved up beside the VIX panel and made taller: the risk score's default place is taken.
    const vix = DEFAULT_LAYOUT.find((item) => item.i === 'macro-vix')!;
    const saved = DEFAULT_LAYOUT.filter((item) => item.i !== 'macro-risk').map(({ i, x, y, w, h }) => (i === 'macro-curve' ? { i, x: 6, y: vix.y, w: 6, h: 10 } : { i, x, y, w, h }));
    const out = layoutFrom(saved);
    const at = Object.fromEntries(out.map((item) => [item.i, item]));
    expect(overlaps(out)).toEqual([]);
    expect([at['macro-vix'], at['macro-curve']]).toMatchObject([{ x: 0, y: vix.y, w: 6, h: 8 }, { x: 6, y: vix.y, w: 6, h: 10 }]);
    expect(at['macro-risk']).toMatchObject({ x: 6, y: vix.y + 10 });
    for (const item of saved) expect(at[item.i].y - item.y, item.i).toBe(item.y < vix.y + 10 ? 0 : 8);
  });

  it('stands beside a panel he made narrower when there is room', () => {
    const saved = DEFAULT_LAYOUT.filter((item) => item.i !== 'macro-risk').map(({ i, x, y, w, h }) => (i === 'macro-vix' ? { i, x: 6, y, w, h } : { i, x, y, w, h }));
    const out = Object.fromEntries(layoutFrom(saved).map((item) => [item.i, item]));
    expect(out['macro-risk']).toMatchObject({ x: 0, y: out['macro-vix'].y });
  });
});

describe('the default layout (#2269 UXV2A-F12, #2385)', () => {
  it('puts the day first, then the market state, then the ranked lists', () => {
    const y = Object.fromEntries(DEFAULT_LAYOUT.map((item) => [item.i, item.y]));
    const lists = WIDGETS.map((widget) => y[widget.id]);
    expect(Math.max(...TODAY_PANELS.map((panel) => y[panel.id]))).toBeLessThan(y['macro-breadth']);
    for (const id of ['macro-breadth', 'macro-boards', 'macro-vix', 'macro-risk', 'macro-curve', 'macro-calendar']) expect(y[id]).toBeLessThan(Math.min(...lists));
  });

  it('stands the risk score beside the VIX panel, and no two panels overlap (#1820 step 6)', () => {
    const at = Object.fromEntries(DEFAULT_LAYOUT.map((item) => [item.i, item]));
    expect(at['macro-risk']).toMatchObject({ y: at['macro-vix'].y, x: 6, h: at['macro-vix'].h });
    const hit = DEFAULT_LAYOUT.flatMap((a, i) => DEFAULT_LAYOUT.slice(i + 1)
      .filter((b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h).map((b) => `${a.i} ${b.i}`));
    expect(hit).toEqual([]);
  });
});
