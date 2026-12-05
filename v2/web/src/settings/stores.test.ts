import { describe, expect, it } from 'vitest';

import { SAMPLE_AUTOMATIONS, SAMPLE_KINDS } from './fixture';
import { buildTask, chainOf, fetchText, lastText, storeRows } from './stores';

describe('storeRows', () => {
  const rows = storeRows(SAMPLE_KINDS, SAMPLE_AUTOMATIONS);

  it('draws one row per DuckDB in the mock order, whatever order the dashboard answers in', () => {
    expect(rows.map((row) => row.kind)).toEqual([
      'market', 'options', 'spine', 'fundamentals', 'ownership', 'sec_forms', 'delisted', 'prices', 'sec_reads',
    ]);
  });

  it('gives every row the same six cells, so every column stands in the same place', () => {
    for (const row of rows) expect(Object.keys(row).sort()).toEqual(['build', 'fetch', 'kind', 'last', 'on', 'order', 'title']);
  });

  it('shows the fetch hours of a file fetched at its own hours, and every hour otherwise', () => {
    expect(rows[0].fetch).toBe('07:45, 22:45');
    expect(rows[1].fetch).toBe('every hour :45');
    expect(rows.find((row) => row.kind === 'sec_reads')?.fetch).toBe('—');
  });

  it("takes the build time from the server timer's next run, not the registry's text", () => {
    // The registry still says 01:10 for the SEC reads; the timer starts at 02:35 (avo, 5 Dec 2026).
    expect(rows.find((row) => row.kind === 'sec_reads')?.build).toBe('02:35');
    expect(rows.find((row) => row.kind === 'prices')?.build).toBe('12:25');
  });

  it('falls back to the registry time when the timer gives no next run', () => {
    const quiet = SAMPLE_AUTOMATIONS.map((task) => (task.name === 'RC-Build-Spine' ? { ...task, next_run: null } : task));
    expect(storeRows(SAMPLE_KINDS, quiet).find((row) => row.kind === 'spine')?.build).toBe('05:05');
  });

  it('numbers the night chain from its head and says when a file builds on its own', () => {
    expect(rows.find((row) => row.kind === 'options')?.order).toBe('night chain 1 of 6');
    expect(rows.find((row) => row.kind === 'delisted')?.order).toBe('night chain 6 of 6');
    expect(rows.find((row) => row.kind === 'market')?.order).toBe('on its own');
    expect(rows.find((row) => row.kind === 'prices')?.order).toBe('on its own');
  });

  it('offers a switch only where the board may press one, and reads it from the file switch', () => {
    expect(rows.filter((row) => row.on === null).map((row) => row.kind)).toEqual(['sec_forms', 'delisted', 'sec_reads']);
    const off = SAMPLE_KINDS.map((kind) => (kind.kind === 'prices' ? { ...kind, switch_on: false } : kind));
    expect(storeRows(off, SAMPLE_AUTOMATIONS).find((row) => row.kind === 'prices')?.on).toBe(false);
  });

  it('keeps a served file the order does not name, after the named ones', () => {
    const more = [...SAMPLE_KINDS, { kind: 'news', hours: null, next_fetch: null }];
    expect(storeRows(more, SAMPLE_AUTOMATIONS).at(-1)?.kind).toBe('news');
  });
});

describe('the cells', () => {
  it('names each build task the way the registry does', () => {
    expect(buildTask('sec_forms')).toBe('RC-Build-Sec-Forms');
    expect(buildTask('market')).toBe('RC-Build-Market');
    expect(buildTask('sec_reads')).toBe('RC-SEC-Read');
  });

  it('says so when a fetch row cannot be read, rather than showing it as hourly', () => {
    expect(fetchText({ kind: 'spine', hours: null, next_fetch: null, error: 'bad hours' })).toBe('not readable');
  });

  it('writes the last run in Amsterdam time with how it ended', () => {
    expect(lastText({ at: '2026-12-05T08:25:00Z', tone: 'ok' })).toBe('5 Dec 09:25 · ok');
    expect(lastText({ at: '2026-12-05T08:25:00Z', tone: 'bad' })).toBe('5 Dec 09:25 · failed');
    expect(lastText({ at: '2026-12-05T13:01:00Z', tone: 'running' })).toBe('running since 5 Dec 14:01');
    expect(lastText({ at: null, tone: 'none' })).toBe('never ran');
  });

  it('finds no chain when the tasks name two heads', () => {
    const tasks = new Map(
      [
        { name: 'RC-Build-A', after: null },
        { name: 'RC-Build-B', after: 'RC-Build-A' },
        { name: 'RC-Build-C', after: null },
        { name: 'RC-Build-D', after: 'RC-Build-C' },
      ].map((task) => [task.name, task]),
    );
    expect(chainOf(tasks)).toEqual([]);
  });
});
