import { expect, it } from 'vitest';

import sample from './backtest.sample.json';
import { chartOf, doubled, first, fresh, NEWEST, pieces, sorted, tried, type Answer, type Result, type Rule } from './data';

const board = sample.board as unknown as Answer;
const held = sample.held as unknown as Result;

it('the opening rule and a fresh condition hold only choices the board offers (BT01)', () => {
  const rule = first(board);
  expect(board.holds).toContain(rule.hold);
  for (const c of [...rule.buy, ...board.kinds.map(fresh)]) {
    const kind = board.kinds.find((k) => k.kind === c.kind);
    for (const f of kind?.fields ?? []) expect(f.choices).toContain(c[f.name]);
  }
});

it('the words of every kind carry each of its pickers once (BT01)', () => {
  for (const kind of board.kinds) {
    const parts = pieces(kind);
    expect(parts.flatMap((p) => ('field' in p ? [p.field] : [])).sort()).toEqual(kind.fields.map((f) => f.name).sort());
    expect(parts.map((p) => ('field' in p ? `{${p.field}}` : p.text)).join('')).toBe(kind.words);
  }
});

it('the same rule is found in any order of its conditions, another hold is another rule (BT03)', () => {
  const two = board.tries[0].rule!;
  const turned: Rule = { ...two, buy: [...two.buy].reverse() };
  expect(two.buy.length).toBeGreaterThan(1);
  expect(tried(turned, board.tries)?.key).toBe(board.tries[0].key);
  expect(tried({ ...turned, hold: 999 }, board.tries)).toBeUndefined();
  expect(doubled(two)).toBe(false);
  expect(doubled({ hold: 20, buy: [two.buy[0], { ...two.buy[0] }] })).toBe(true);
});

it('a try without a number stands last whichever way the column points (contract §11)', () => {
  const none = board.tries.find((t) => t.gap_n === null)!.key;
  for (const direction of ['asc', 'desc'] as const) expect(sorted(board.tries, { key: 'gap_n', direction }).at(-1)?.key).toBe(none);
  const days = sorted(board.tries, NEWEST).map((t) => t.at);
  expect(days).toEqual([...days].sort((a, b) => b - a));
});

it('the chart: two lines over the same months, on an axis whose steps double', () => {
  const body = chartOf(held.chart!);
  expect(body.doubling).toBe(true);
  expect(body.series.map((s) => s.name)).toEqual(held.chart!.names);
  for (const s of body.series) expect('c' in s && s.c).toHaveLength(held.chart!.months.length);
});
