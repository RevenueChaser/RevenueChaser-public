import { describe, expect, it } from 'vitest';

import {
  addNames,
  calKey,
  cells,
  countRange,
  dayRule,
  dayState,
  estimate,
  isDefault,
  nights,
  periodState,
  pickCell,
  queueState,
  rangeBody,
  rangeOf,
  restoreApplied,
  scopeOf,
  sendRequest,
  shareOf,
  storeApplied,
  sumWords,
  type Applied,
  type Calendar,
  type Universe,
} from './fetchx';

const U: Universe = {
  sets: [
    { key: 'A', label: 'A · operating', tier: 'A', words: 'w', offered: true, n: 100, on: true },
    { key: 'E', label: 'B · ETF + CEF', tier: 'B', words: 'w', offered: true, n: 20, on: true },
    { key: 'R', label: 'B · the rest', tier: 'B', words: 'w', offered: true, n: 30, on: true },
    { key: 'C', label: 'C · over the counter', tier: 'C', words: 'w', offered: false, n: 5, on: false },
  ],
  include: [{ key: 'anchors', words: 'a', on: true }, { key: 'watchlist', words: 'w', on: true }],
  size: 150, total: 155, as_of: '2026-12-12', filled: 140,
  tickers: { E: ['SPY', 'QQQ'], R: ['XYZW'] },
};
const ALL: Applied = { on: { A: true, E: true, R: true }, include: ['anchors', 'watchlist'], hand: [] };

describe('the universe', () => {
  it('starts from the server, then takes what this browser applied, ignoring what is not offered', () => {
    expect(restoreApplied(U, () => null)).toEqual(ALL);
    const kept: Record<string, string> = { 'rc-ctl-universe': JSON.stringify({ sets: ['A', 'C'], include: ['anchors'] }), 'rc-ctl-hand': '["TSM","bad name",3]' };
    expect(restoreApplied(U, (k) => kept[k] ?? null)).toEqual({ on: { A: true, E: false, R: false }, include: ['anchors'], hand: ['TSM'] });
    // a kept universe with no offered set left is not taken
    expect(restoreApplied(U, (k) => (k === 'rc-ctl-universe' ? JSON.stringify({ sets: ['C'], include: [] }) : null)).on).toEqual(ALL.on);
  });

  it('stores under v1 keys', () => {
    const out: Record<string, string> = {};
    storeApplied(U, { on: { A: true, E: false, R: true }, include: ['watchlist'], hand: ['TSM'] }, (k, v) => (out[k] = v));
    expect(out).toEqual({ 'rc-ctl-hand': '["TSM"]', 'rc-ctl-universe': '{"sets":["A","R"],"include":["watchlist"]}' });
  });

  it('asks a part of B by its names, both parts as tier B, and keeps the hand names and the groups', () => {
    expect(isDefault(U, ALL)).toBe(true);
    expect(isDefault(U, { ...ALL, hand: ['TSM'] })).toBe(false);
    const a: Applied = { on: { A: true, E: true, R: false }, include: ['anchors'], hand: ['TSM'] };
    expect(scopeOf(U, a.on, a)).toEqual({ tiers: ['A'], names: ['TSM', 'SPY', 'QQQ'], include: ['anchors'] });
    expect(scopeOf(U, { E: true, R: true }, ALL)).toEqual({ tiers: ['B'], names: [], include: ['anchors', 'watchlist'] });
  });

  it('says a draft and adds names by hand', () => {
    expect(sumWords(U, { A: true, R: true }, ['X']).words).toBe('A · operating + B · the rest · 130 names + 1 by hand');
    expect(sumWords(U, {}, []).words).toBe('no tier set · 0 names');
    expect(addNames(['TSM'], 'asml, tsm;  brk.b  $$$')).toEqual(['TSM', 'ASML', 'BRK.B']);
  });
});

describe('the Backfill calendar', () => {
  const C: Calendar = {
    dataset: 'alpaca/bars', provider: 'Alpaca', first: 'first bar 2026-12-01', from: '2026-12-02', groups: true, page: 10000,
    names_per_session: { '2026-12-02': { A: 100, E: 20, R: 30 }, '2026-12-03': { A: 50 }, '2026-12-04': {} },
    sets: [{ k: 'A', label: 'A', n: 100 }, { k: 'E', label: 'E', n: 20 }],
    cap: 200, used: 150,
  };
  const on = ALL.on;

  it('reads a day as v1 does', () => {
    expect(dayState(C, '2026-12-10', '2026-12-01', on, 150)).toBe('notoff');
    expect(dayState(C, '2026-12-10', '2026-12-02', on, 150)).toBe('filled');
    expect(dayState(C, '2026-12-10', '2026-12-03', on, 150)).toBe('partly');
    expect(dayState(C, '2026-12-10', '2026-12-04', on, 150)).toBe('missing');
    expect(dayState(C, '2026-12-10', '2026-12-05', on, 150)).toBe('nosess');
    expect(dayState(C, '2026-12-10', '2026-12-10', on, 150)).toBe('future');
    // only the sets the universe holds count: A alone is the whole of an A-only universe
    expect(dayState(C, '2026-12-10', '2026-12-03', { A: true }, 100)).toBe('partly');
    expect(dayState({ ...C, names_per_session: null, missing: ['2026-12-03'] }, '2026-12-10', '2026-12-03', on, 150)).toBe('missing');
  });

  it('says the 98% rule only under a calendar that counts names (#3064)', () => {
    expect(dayRule(C)).toContain('98% of the names');
    expect(dayRule({ ...C, names_per_session: null })).toBe('weekends and market holidays are not sessions');
  });

  it('a market holiday is no session, and a day is measured against the names that could have a price (#3064)', () => {
    const c = { ...C, holidays: ['2026-12-04'], names_possible: { '2026-12-02': { A: 100, E: 20, R: 30 }, '2026-12-03': { A: 51 } } };
    expect(dayState(c, '2026-12-10', '2026-12-04', on, 150)).toBe('nosess');
    expect(dayState(c, '2026-12-10', '2026-12-03', on, 150)).toBe('filled');
    expect(dayState({ ...c, names_possible: { '2026-12-03': { A: 60 } } }, '2026-12-10', '2026-12-03', on, 150)).toBe('partly');
    expect(countRange(c, '2026-12-10', '2026-12-02', '2026-12-05', on, 150)).toMatchObject({ filled: 2, missing: 0, offered: 2 });
  });

  it('counts a range and names its state', () => {
    const n = countRange(C, '2026-12-10', '2026-12-01', '2026-12-05', on, 150);
    expect(n).toEqual({ filled: 1, partly: 1, missing: 1, notoff: 1, offered: 3 });
    expect(periodState(n)).toBe('partly');
    expect(periodState({ filled: 0, partly: 0, missing: 0, notoff: 2, offered: 0 })).toBe('notoff');
  });

  it('draws years, months and a month of days starting on Monday', () => {
    expect(cells(C, '2026-12-10', { at: 'y' })).toHaveLength(1);
    expect(cells(C, '2026-12-10', { at: 'm', y: 2026 })).toHaveLength(12);
    const days = cells(C, '2026-12-10', { at: 'd', y: 2026, m: 11 });
    expect(days.filter((c) => c.blank)).toHaveLength(1); // 1 Dec 2026 is a Tuesday
    expect(days).toHaveLength(32);
  });

  it('picks a range with two presses and swaps an end before the start', () => {
    let r = pickCell({ a: null, b: null, aEnd: null }, '2026-12-03', '2026-12-03');
    expect(rangeOf(C, '2026-12-10', r)).toEqual({ lo: '2026-12-03', hi: '2026-12-03', picked: true, done: false });
    r = pickCell(r, '2026-12-02', '2026-12-02');
    expect(r).toEqual({ a: '2026-12-02', b: '2026-12-03', aEnd: '2026-12-03' });
    expect(rangeOf(C, '2026-12-10', { a: null, b: null, aEnd: null })).toEqual({ lo: '2026-12-02', hi: '2026-12-09', picked: false, done: false });
  });

  it('estimates calls and nights, and sends the range with the ticked sets', () => {
    expect(estimate(C, 10, 2000).calls).toBe(2);
    expect(estimate({ ...C, groups: false, calls_per_session: 3 }, 4, 0).calls).toBe(12);
    expect(nights(C, 40)).toBe("1 night under Alpaca's cap of 200 a day (150 used today)");
    expect(nights(C, 300)).toBe("3 nights under Alpaca's cap of 200 a day (150 used today)");
    expect(rangeBody(U, C, ALL, { E: true }, '2026-12-02', '2026-12-04')).toEqual({
      tiers: [], names: ['SPY', 'QQQ'], include: ['anchors', 'watchlist'], backfill_from: '2026-12-02', backfill_to: '2026-12-04',
    });
    expect(rangeBody(U, { ...C, groups: false }, ALL, {}, 'a', 'b')).toEqual({ backfill_from: 'a', backfill_to: 'b' });
  });
});

describe('a press', () => {
  it('names the calendar as v1 does', () => {
    expect(calKey('alpaca/bars')).toBe('alpaca-bars');
  });

  it('puts one request in the queue and says a refusal', async () => {
    const calls: [string, RequestInit][] = [];
    const ok = (async (url: string, init: RequestInit) => {
      calls.push([url, init]);
      return new Response(JSON.stringify({ id: 42 }), { status: 202 });
    }) as unknown as typeof fetch;
    expect(await sendRequest('alpaca/bars', { tiers: ['A'] }, ok)).toEqual({ id: '42' });
    expect(calls[0][0]).toBe('/api/v1/proxy/api/build/request/alpaca/bars');
    expect(calls[0][1].body).toBe('{"tiers":["A"]}');
    expect(calls[0][1].method).toBe('POST');
    expect((calls[0][1].headers as Record<string, string>)['X-RC-Panel']).toBe('v2');
    const no = (async () => new Response(JSON.stringify({ error: 'a fetch is running' }), { status: 409 })) as unknown as typeof fetch;
    expect(await sendRequest('spine/security', undefined, no)).toEqual({ error: 'a fetch is running' });
  });

  it('follows the request through the queue', () => {
    const q = { active: [{ id: 7, status: 'running' }, { id: 42, status: 'queued' }], finished: [{ id: 3, status: 'failed', note: 'HTTP 500' }] };
    expect(queueState(q, '42')).toEqual({ state: { tone: 'q', text: 'queued · 2nd in line' }, again: true });
    expect(queueState(q, '7').again).toBe(true);
    expect(queueState(q, '3')).toEqual({ state: { tone: 'f', text: 'failed', raw: 'HTTP 500' }, again: false });
    expect(queueState(q, '9').again).toBe(false);
  });
});

it("writes a share beside its count as v1 does: one decimal, also on a whole number, and nothing without a whole (SE1e)", () => {
  expect(['700/1000', '2457/3510', '98/100', '1/3'].map((x) => shareOf(...(x.split('/').map(Number) as [number, number])))).toEqual([' (70.0%)', ' (70.0%)', ' (98.0%)', ' (33.3%)']);
  expect([shareOf(null, 10), shareOf(5, null), shareOf(5, 0)]).toEqual(['', '', '']);
});
