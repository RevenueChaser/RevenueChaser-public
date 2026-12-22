import { describe, expect, it } from 'vitest';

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
    expect(NARROW_PX).toBeLessThan(1187 - 240);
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

  it('takes the new places and keeps the hidden panel’s own', () => {
    const swapped = [{ ...closed[0], x: 6 }, { ...closed[1], x: 0 }];
    expect(rearranged(whole, swapped, closed[0], swapped[0])).toEqual([...swapped, whole[0]]);
  });

  it('keeps everything when nothing moved', () => {
    expect(rearranged(whole, closed, closed[0], { ...closed[0] })).toBe(whole);
  });
});
