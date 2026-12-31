import { describe, expect, it } from 'vitest';

import { backupChoices, changesFor, feeWords, NO_BACKUP, pickBackup, pickProvider, picksOf, readWriters, saveWriters, writerGreyed, type LlmJob } from './LlmWriters';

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

describe('feeWords', () => {
  it('writes the fee in words, off-peak for the DeepSeek API alone', () => {
    expect([feeWords(false, 'evren'), feeWords(true, 'deepseek'), feeWords(true, 'claude')]).toEqual(['no fee', 'paid · off-peak', 'paid']);
  });
});

const EVREN = { provider: 'evren', label: 'EVREN (no fee)', models: ['evren-a'], paid: false, available: true, missing: null, selectable: true };
const DEEP = { provider: 'deepseek', label: 'DeepSeek API (paid, off-peak)', models: ['ds-flash', 'ds-pro'], paid: true, available: true, missing: null, selectable: true };
const NAMING: LlmJob = {
  job: 'relatedness.naming', label: 'Relatedness · theme naming', where: 'naming.py', provider: 'evren', model: 'evren-a', paid: false,
  writers: [EVREN, DEEP], writer_key: 'RELATEDNESS_NAMING_WRITER', model_key: 'RELATEDNESS_NAMING_MODEL',
};

describe('the picker (#1318, avo 12 Dec 2026)', () => {
  it('moves the model with the provider and sends only a moved job, writer and model together', () => {
    const picks = picksOf([NAMING]);
    expect(changesFor([NAMING], picks)).toEqual({});
    const moved = pickProvider(NAMING, 'deepseek', picks[NAMING.job]);
    expect(moved).toEqual({ provider: 'deepseek', model: 'ds-flash', backup: NO_BACKUP, backupModel: NO_BACKUP });
    expect(changesFor([NAMING], { [NAMING.job]: moved })).toEqual({ RELATEDNESS_NAMING_WRITER: 'deepseek', RELATEDNESS_NAMING_MODEL: 'ds-flash' });
    expect(changesFor([NAMING], { [NAMING.job]: { provider: 'evren', model: 'evren-a', backup: NO_BACKUP, backupModel: NO_BACKUP } })).toEqual({});
  });
});

describe('the backup (avo 28 Dec 2026)', () => {
  const BACKED: LlmJob = {
    ...NAMING, backup_provider: NO_BACKUP, backup_model: NO_BACKUP, backup_writers: ['evren', 'deepseek'],
    backup_writer_key: 'RELATEDNESS_NAMING_BACKUP_WRITER', backup_model_key: 'RELATEDNESS_NAMING_BACKUP_MODEL', no_backup: '',
  };
  const now = picksOf([BACKED])[BACKED.job]!;
  it('offers every writer but the main one, and sends the backup pair alone', () => {
    expect(backupChoices(BACKED, now).map((w) => w.provider)).toEqual(['deepseek']);
    const picked = pickBackup(BACKED, 'deepseek', now);
    expect(picked).toEqual({ provider: 'evren', model: 'evren-a', backup: 'deepseek', backupModel: 'ds-flash' });
    expect(changesFor([BACKED], { [BACKED.job]: picked })).toEqual({ RELATEDNESS_NAMING_BACKUP_WRITER: 'deepseek', RELATEDNESS_NAMING_BACKUP_MODEL: 'ds-flash' });
    expect(pickBackup(BACKED, NO_BACKUP, picked)).toEqual(now);
  });
  it('drops a backup when the main writer moves onto it, so the save is never refused for that', () => {
    const picked = pickProvider(BACKED, 'deepseek', pickBackup(BACKED, 'deepseek', now));
    expect(picked).toEqual({ provider: 'deepseek', model: 'ds-flash', backup: NO_BACKUP, backupModel: NO_BACKUP });
  });
});

describe('writerGreyed', () => {
  it('greys a writer without its key or one the job refuses, never the pair the job runs with now', () => {
    expect(writerGreyed(DEEP, NAMING)).toBe(false);
    expect(writerGreyed({ ...DEEP, available: false, missing: 'LITELLM_RC_KEY', selectable: undefined }, NAMING)).toBe(true);
    expect(writerGreyed({ ...DEEP, selectable: false }, NAMING)).toBe(true);
    expect(writerGreyed({ ...EVREN, available: false, selectable: false }, NAMING)).toBe(false);
  });
});

describe('saveWriters', () => {
  const PAID = { RELATEDNESS_NAMING_WRITER: 'deepseek', RELATEDNESS_NAMING_MODEL: 'ds-flash' };
  it('asks first when only the confirm is missing, and sends confirm_paid on the second press', async () => {
    const sent: unknown[] = [];
    const get = (async (url: string, init: RequestInit) => {
      sent.push([url, JSON.parse(String(init.body))]);
      return sent.length === 1
        ? new Response(JSON.stringify({ ok: false, errors: ['confirm the paid writer first: …'], paid: 'Relatedness on DeepSeek. Every run is paid.' }), { status: 400 })
        : new Response(JSON.stringify({ ok: true, jobs: [NAMING] }));
    }) as unknown as typeof fetch;
    expect(await saveWriters(PAID, false, get)).toEqual({ status: 'confirm', paid: 'Relatedness on DeepSeek. Every run is paid.' });
    expect(await saveWriters(PAID, true, get)).toEqual({ status: 'saved', jobs: [NAMING] });
    expect(sent).toEqual([
      ['/api/v1/proxy/api/settings/llm-writers/save', { changes: PAID, confirm_paid: false }],
      ['/api/v1/proxy/api/settings/llm-writers/save', { changes: PAID, confirm_paid: true }],
    ]);
  });
  it('refuses with every reason when something besides the confirm is wrong, and resets with no body', async () => {
    const refused = answer(400, { ok: false, errors: ['a move to a paid writer is avo’s own: it needs the Tailscale login', 'confirm the paid writer first: …'], paid: 'x' });
    expect(await saveWriters(PAID, false, refused)).toEqual({
      status: 'refused', detail: 'Not saved: a move to a paid writer is avo’s own: it needs the Tailscale login; confirm the paid writer first: …',
    });
    let asked = '';
    const reset = (async (url: string) => { asked = url; return new Response(JSON.stringify({ ok: true, jobs: [] })); }) as unknown as typeof fetch;
    expect(await saveWriters(null, false, reset)).toEqual({ status: 'saved', jobs: [] });
    expect(asked).toBe('/api/v1/proxy/api/settings/llm-writers/reset');
  });
});
