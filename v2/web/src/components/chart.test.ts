/** @vitest-environment jsdom */
import { expect, it } from 'vitest';

import { barRange, yScale } from './chart';

const line = { kind: 'chart', xKind: 'time', yLabel: 'Close, $', series: [], method: '' } as const;

it('draws one price over decades with a grid line at every doubling, and every other chart on a linear axis (VD4)', () => {
  expect(yScale({ ...line, series: [], doubling: true })).toEqual({ distr: 3, log: 2 });
  expect(yScale({ ...line, series: [] })).toEqual({});
  expect(yScale({ ...line, series: [] }, [0, 5])).toEqual({ range: [0, 5] });
});

it('bars grow from zero and keep a gap from the edge of the plot; no bars at all still get a scale (VD10)', () => {
  expect(barRange(20, 200)).toEqual([0, 210]);
  expect(barRange(-100, 300)).toEqual([-120, 320]);
  expect(barRange(-200, -20)).toEqual([-210, 0]);
  expect(barRange(0, 0)).toEqual([-1, 1]);
});
