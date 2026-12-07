import { describe, expect, it } from 'vitest';

import { readWriters, writerRows, type LlmJob } from './LlmWriters';

const JOBS: LlmJob[] = [
  { job: 'profiles', label: 'Company profiles', where: 'Value Chain', provider: 'evren', model: 'evren-large', paid: false },
  { job: 'notes', label: 'Filing notes', where: 'SEC 13F', provider: 'deepseek', model: 'deepseek-chat', paid: true },
];

const answer = (status: number, body: unknown) => (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;

describe('readWriters', () => {
  it('reads the jobs through the door proxy', async () => {
    let asked = '';
    const get = (async (url: string) => { asked = url; return new Response(JSON.stringify({ ok: true, jobs: JOBS })); }) as unknown as typeof fetch;
    expect(await readWriters(get)).toEqual({ status: 'ready', jobs: JOBS });
    expect(asked).toBe('/api/v1/proxy/api/settings/llm-writers');
  });
  it('tells a dashboard that is away from a card that could not be read', async () => {
    expect(await readWriters(answer(504, {}))).toEqual({ status: 'down' });
    expect(await readWriters(answer(503, { ok: false, error: 'OSError: locked' }))).toEqual({ status: 'failed', detail: 'OSError: locked' });
  });
});

describe('writerRows', () => {
  it('writes the fee in words, one row a job', () => {
    expect(writerRows(JOBS).map((row) => [row.id, row.cells.fee])).toEqual([['profiles', 'no fee'], ['notes', 'paid · off-peak']]);
  });
});
