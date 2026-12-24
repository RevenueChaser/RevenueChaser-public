/** @vitest-environment jsdom */
import { expect, it } from 'vitest';

import { yScale } from './chart';

const line = { kind: 'chart', xKind: 'time', yLabel: 'Close, $', series: [], method: '' } as const;

it('draws one price over decades with a grid line at every doubling, and every other chart on a linear axis (VD4)', () => {
  expect(yScale({ ...line, series: [], doubling: true })).toEqual({ distr: 3, log: 2 });
  expect(yScale({ ...line, series: [] })).toEqual({});
  expect(yScale({ ...line, series: [] }, [0, 5])).toEqual({ range: [0, 5] });
});
