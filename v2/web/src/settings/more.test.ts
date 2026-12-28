import { describe, expect, it } from 'vitest';

import { catalogGroups, countWords, fieldValue, freshRule, lagWords, pickBoards, pickNeeds, readAge, readPart, stateNote, tryHref, whenWords, type BoardCard, type NeedRow } from './more';

const answer = (status: number, body: unknown = {}) => (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;

const row = (need: string, kind: string | null, state: string, extra: Partial<NeedRow> = {}): NeedRow => ({
  need, kind, table: 't', dataset: null, day_column: 'day', max_lag: 2, unit: 'sessions', ask_param: null, ask_required: false,
  declared: [], planned: [], state, newest_day: null, lag: null, rows: null, keys: null, error: null, ...extra,
});

describe('catalogGroups', () => {
  it('puts the groups with a problem first, keeps the file order, and leads each group with its problems', () => {
    const groups = catalogGroups([
      row('a', 'spine', 'fresh'),
      row('b', 'prices', 'fresh'),
      row('c', 'prices', 'stale'),
      row('d', 'market', 'unreadable'),
      row('e', null, 'fresh'),
    ]);
    expect(groups.map((g) => g.file)).toEqual(['prices', 'market', 'spine', 'other']);
    expect(groups[0].rows.map((r) => r.need)).toEqual(['c', 'b']);
    expect(groups.map((g) => g.open)).toEqual([true, true, false, false]);
  });

  it('counts a state it does not know as a problem', () => {
    expect(catalogGroups([row('x', 'spine', 'odd')])[0].open).toBe(true);
  });
});

describe('the words', () => {
  it('says the freshness rule and the lag as v1 does', () => {
    expect(freshRule(row('a', 'spine', 'fresh', { max_lag: 1 }))).toBe('≤ 1 session');
    expect(freshRule(row('a', 'spine', 'fresh', { unit: 'days', max_lag: 3 }))).toBe('≤ 3 days');
    expect(freshRule(row('a', 'spine', 'fresh', { day_column: null }))).toBe('no date: present or absent');
    expect(lagWords(row('a', 'spine', 'stale', { lag: 4 }))).toBe('4 sessions behind');
    expect(lagWords(row('a', 'spine', 'missing', { lag: 4 }))).toBeNull();
    expect(lagWords(row('a', 'spine', 'fresh', { lag: 0 }))).toBeNull();
  });

  it('counts a group', () => {
    expect(countWords([row('a', 'spine', 'fresh'), row('b', 'spine', 'missing')])).toBe('2 needs · fresh 1 · stale 0 · missing 1');
  });

  it('writes a choice by its label and nothing as a dash', () => {
    expect(fieldValue({ key: 'OPERATING_ONLY', value: 1, choices: [[1, 'Operating only'], [0, 'Every type']] })).toBe('Operating only');
    expect(fieldValue({ key: 'MIN_PRICE', value: 5000000 })).toBe('5,000,000');
    expect(fieldValue({ key: 'X', value: null })).toBe('—');
  });

  it('writes a run time in Amsterdam, a bare day in the same words without a clock', () => {
    const now = Date.parse('2026-12-28T10:00:00Z');
    expect(whenWords('2026-12-13T03:23:33+00:00', now)).toBe('13 Dec, 04:23');
    expect(whenWords('2026-12-11', now)).toBe('11 Dec');
    expect(whenWords('2025-12-11', now)).toBe('11 Dec 2025');
    expect(whenWords(null)).toBeNull();
  });

  it('says the clock of the read, and that it is old after an hour', () => {
    const read = Date.parse('2026-12-24T09:05:00Z');
    expect(readAge(read, read + 59 * 60_000)).toEqual({ clock: '10:05', stale: false });
    expect(readAge(read, read + 60 * 60_000)).toEqual({ clock: '10:05', stale: true });
  });

  it('links the catalog through the door, and no ask of a need', () => {
    const route = { method: 'GET', path: '/needs/<need>', what: 'x' };
    expect(tryHref({ ...route, example: '/needs' })).toBe('/api/v1/proxy/needs');
    expect(tryHref({ ...route, example: '/needs/prices.bars?summary=1' })).toBeNull();
    expect(tryHref(route)).toBeNull();
  });

  it('says a card that is not ok', () => {
    const card = { key: 'k', label: 'News', state: 'error', error: 'ValueError: bad' } as BoardCard;
    expect(stateNote(card)).toEqual({ tone: 'neg', text: 'News: ValueError: bad' });
    expect(stateNote({ ...card, state: 'ok' })).toBeNull();
  });
});

describe('readPart', () => {
  it('reads a part, says a 504 as down and a 503 with its own line', async () => {
    const ok = await readPart('/x', pickNeeds, answer(200, { ok: true, catalog: [], routes: [], built_at: '2026-12-13T11:00:00+00:00' }));
    expect(ok).toMatchObject({ status: 'ready', builtAt: '2026-12-13T11:00:00+00:00' });
    expect(await readPart('/x', pickNeeds, answer(504))).toEqual({ status: 'down' });
    expect(await readPart('/x', pickBoards, answer(503, { ok: false, error: 'OSError: locked' }))).toEqual({ status: 'failed', detail: 'OSError: locked' });
    expect(await readPart('/x', pickBoards, answer(200, { ok: true }))).toEqual({ status: 'failed', detail: 'HTTP 200' });
  });
});
