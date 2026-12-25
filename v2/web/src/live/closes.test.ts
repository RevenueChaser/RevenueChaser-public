import { describe, expect, it } from 'vitest';

import { byMove, changeOf, changeSpan, closesOf, type Close } from './closes';
import type { Feed } from './quotes';

const FEED: Feed = { state: 'live', since: '1', lines_used: '1', last_error: '', not_live: {}, trading_day: true, prior: ['2026-12-22', '2026-12-21'] };
const NOW = Date.parse('2026-12-23T16:00:00Z'); // 11:00 in New York
const quote = (last: number, at = NOW) => ({ last, ts: at / 1000, seq: 1 });
const close = (over: Partial<Close> = {}): Close => ({ last: 100, before: 80, day: '2026-12-22', beforeDay: '2026-12-21', split: null, ...over });
const TODAY = '2026-12-23';

const SPAN = { day: TODAY, before: '2026-12-22' };
/** Before today's open: the column still speaks of yesterday. */
const MORNING = { day: '2026-12-22', before: '2026-12-21' };

describe('the session of the change column', () => {
  it('is today from the opening bell, and the last one until then', () => {
    expect(changeSpan(FEED, 11 * 60, NOW)).toEqual(SPAN);
    expect(changeSpan(FEED, 9 * 60 + 29, NOW)).toEqual(MORNING);
  });
  it('is the last one on a day New York does not trade, and nothing while the feed has not said', () => {
    expect(changeSpan({ ...FEED, trading_day: false }, 11 * 60, NOW)).toEqual(MORNING);
    expect(changeSpan({ ...FEED, trading_day: null, prior: null }, 11 * 60, NOW)).toBeNull();
  });
});

describe('a name\'s change', () => {
  it('measures the live price against the close of the session before', () => {
    expect(changeOf(quote(96), close(), SPAN)).toBeCloseTo(-4);
  });
  it('is the settled one once that session is stored', () => {
    expect(changeOf(quote(999), close({ day: TODAY, beforeDay: '2026-12-22' }), SPAN)).toBeCloseTo(25);
    expect(changeOf(undefined, close(), MORNING)).toBeCloseTo(25);
  });
  it('still says the last session\'s move in the morning, before its close is stored', () => {
    const old = close({ day: '2026-12-21', beforeDay: '2026-12-18' });
    expect(changeOf(quote(96, NOW - 86_400_000), old, MORNING)).toBeCloseTo(-4);
  });
  it('never spans two sessions, nor a split', () => {
    expect(changeOf(quote(96), close({ day: '2026-12-21' }), SPAN)).toBeNull(); // the store is a day behind
    expect(changeOf(quote(96, NOW - 86_400_000), close(), SPAN)).toBeNull(); // yesterday's quote
    expect(changeOf(undefined, close({ beforeDay: '2026-12-18' }), MORNING)).toBeNull(); // no bar on the 21st: a halt
    expect(changeOf(quote(50), close({ split: TODAY }), SPAN)).toBeNull();
    expect(changeOf(quote(96), close({ split: '2026-12-24' }), SPAN)).toBeCloseTo(-4); // splits tomorrow
    expect(changeOf(undefined, close(), SPAN)).toBeNull();
  });
});

it('ranks by the size of the move, and leaves the rest in the list\'s order', () => {
  const moved: Record<string, number | null> = { A: null, B: 1, C: -4, D: null, E: 0 };
  expect(byMove(['A', 'B', 'C', 'D', 'E'], (s) => moved[s])).toEqual(['C', 'B', 'E', 'A', 'D']);
});

it('reads the closes from the Watch lists board, and skips a row without a price or a day', () => {
  const row = { t: 'AAA', last: 110, chg: 10, day: '2026-12-22', prev_day: '2026-12-21', split: null };
  const got = closesOf({ payload: { list: { id: 'one' }, sections: [{ rows: [row, { ...row, t: 'BBB', last: null }, { ...row, t: 'T10Y2Y', day: null }] }] } });
  expect([...got]).toEqual([['AAA', { last: 110, before: 100, day: '2026-12-22', beforeDay: '2026-12-21', split: null }]]);
});
