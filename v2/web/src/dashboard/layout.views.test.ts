import { describe, expect, it } from 'vitest';

import { DEFAULT_LAYOUT, layoutFrom } from './DashboardScreen';

/** #2187 (plan M3, M9): a saved layout over the default, field by field, never thrown away whole. */
describe('a saved Dashboard view', () => {
  it('moves the panels it names and keeps the default for the rest', () => {
    const first = DEFAULT_LAYOUT[0];
    const out = layoutFrom([{ i: first.i, x: 6, y: 40, w: 6, h: 9 }]);
    expect(out[0]).toMatchObject({ i: first.i, x: 6, y: 40, w: 6, h: 9 });
    expect(out.slice(1)).toEqual(DEFAULT_LAYOUT.slice(1));
  });

  it('ignores a place outside the grid, an unknown panel and a non-list', () => {
    const first = DEFAULT_LAYOUT[0];
    expect(layoutFrom([{ i: first.i, x: 7, y: 0, w: 6, h: 4 }])).toEqual(DEFAULT_LAYOUT);
    expect(layoutFrom([{ i: 'nope', x: 0, y: 0, w: 1, h: 1 }])).toEqual(DEFAULT_LAYOUT);
    expect(layoutFrom('x')).toEqual(DEFAULT_LAYOUT);
  });
});
