import { describe, expect, it } from 'vitest';

import type { Layout } from 'react-grid-layout/core';

import { NARROW_PX, rearranged, stacked } from './layout';

/** #1812: on a narrow screen the widgets stack in one column, in the order the saved layout reads. */
describe('the one-column view', () => {
  const saved = [
    { i: 'b', x: 6, y: 0, w: 6, h: 12 },
    { i: 'a', x: 0, y: 0, w: 6, h: 10 },
    { i: 'c', x: 0, y: 10, w: 6, h: 8 },
  ];

  it('puts every widget full width, one under the other, top row first and left before right', () => {
    const one = stacked(saved);
    expect(one.map((item) => item.i)).toEqual(['a', 'b', 'c']);
    expect(one.every((item) => item.x === 0 && item.w === 12)).toBe(true);
    expect(one.map((item) => item.y)).toEqual([0, 10, 22]);
  });

  it('keeps each height and leaves the saved layout untouched', () => {
    const before = JSON.stringify(saved);
    expect(stacked(saved).map((item) => item.h)).toEqual([10, 12, 8]);
    expect(JSON.stringify(saved)).toBe(before);
  });

  it('starts below a laptop width, so 1187 px keeps the grid', () => {
    expect(NARROW_PX).toBeLessThan(1187 - 64);
    expect(NARROW_PX).toBeGreaterThan(411);
  });
});

/** #2198: a drag while some panels are off the screen. */
describe('the arrangement after a drag', () => {
  const whole = [
    { i: 'off', x: 0, y: 0, w: 12, h: 5 },
    { i: 'a', x: 0, y: 5, w: 6, h: 8 },
    { i: 'b', x: 6, y: 5, w: 6, h: 8 },
  ];
  const closed = [
    { i: 'a', x: 0, y: 0, w: 6, h: 8 },
    { i: 'b', x: 6, y: 0, w: 6, h: 8 },
  ];

  const places = (layout: Layout) => Object.fromEntries(layout.map(({ i, x, y }) => [i, [x, y]]));

  it('takes the new places and gives the hidden panel its own row back, over nothing', () => {
    const swapped = [{ ...closed[0], x: 6 }, { ...closed[1], x: 0 }];
    expect(places(rearranged(whole, swapped, closed[0], swapped[0]))).toEqual({ off: [0, 0], a: [6, 5], b: [0, 5] });
  });

  it('keeps a hidden panel between the neighbours it had', () => {
    const three = [
      { i: 'top', x: 0, y: 0, w: 12, h: 4 },
      { i: 'off', x: 0, y: 4, w: 12, h: 5 },
      { i: 'a', x: 0, y: 9, w: 6, h: 8 },
      { i: 'b', x: 6, y: 9, w: 6, h: 8 },
    ];
    const next = [three[0], { ...three[2], x: 6, y: 4 }, { ...three[3], x: 0, y: 4 }];
    expect(places(rearranged(three, next, three[2], next[1]))).toEqual({ top: [0, 0], off: [0, 4], a: [6, 9], b: [0, 9] });
  });

  it.each([
    ['the first made shorter', { p1: [0, 4], p2: [4, 8], p3: [12, 8] }, 'p1', ['p1', 'off', 'p2', 'p3']],
    ['the first dragged to the foot', { p2: [0, 8], p3: [8, 8], p1: [16, 8] }, 'p1', ['off', 'p2', 'p3', 'p1']],
    ['the last dragged to the top', { p3: [0, 8], p1: [8, 8], p2: [16, 8] }, 'p3', ['p3', 'p1', 'off', 'p2']],
    ['the one under it made taller', { p1: [0, 8], p2: [8, 12], p3: [20, 8] }, 'p2', ['p1', 'off', 'p2', 'p3']],
  ])('reads the neighbours after the drag: %s', (_, rows, moved, order) => {
    const column = ['p1', 'off', 'p2', 'p3'].map((i, at) => ({ i, x: 0, y: at * 8, w: 12, h: 8 }));
    const next = Object.entries(rows).map(([i, [y, h]]) => ({ i, x: 0, y, w: 12, h }));
    const packed = { p1: 0, p2: 8, p3: 16 }[moved];
    const was = { i: moved, x: 0, y: packed!, w: 12, h: 8 };
    const kept = rearranged(column, next, was, next.find((item) => item.i === moved)!);
    expect([...kept].sort((a, b) => a.y - b.y).map((item) => item.i)).toEqual(order);
  });

  it.each([['at once', 0], ['with the pointer a row lower, closed up by the grid', 1]])('brings the hidden top panels back above one dragged sideways (#2689): %s', (_, drop) => {
    const top = [
      { i: 'off1', x: 0, y: 0, w: 12, h: 5 },
      { i: 'off2', x: 0, y: 5, w: 6, h: 5 },
      { i: 'off3', x: 6, y: 5, w: 6, h: 5 },
      { i: 'vix', x: 0, y: 10, w: 6, h: 8 },
      { i: 'risk', x: 6, y: 10, w: 6, h: 8 },
      { i: 'curve', x: 0, y: 18, w: 12, h: 8 },
    ];
    const was = { i: 'vix', x: 0, y: 0, w: 6, h: 8 };
    const next = [{ ...was, x: 6 }, { i: 'risk', x: 6, y: 8, w: 6, h: 8 }, { i: 'curve', x: 0, y: 16, w: 12, h: 8 }];
    expect(places(rearranged(top, next, was, { ...was, x: 6, y: drop }))).toEqual({ off1: [0, 0], off2: [0, 5], off3: [6, 5], vix: [6, 10], risk: [6, 18], curve: [0, 26] });
  });

  it('keeps everything when nothing moved', () => {
    expect(rearranged(whole, closed, closed[0], { ...closed[0] })).toBe(whole);
  });
});
