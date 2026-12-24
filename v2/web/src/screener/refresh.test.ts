import { describe, expect, it, vi } from 'vitest';

import { JOB_URL, runJob, runRefresh } from './refresh';

/** D7 = B: the REFRESH press posts v1's job route through the door, then polls the job until it ends. */
function reply(status: number, body: unknown) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) } as Response);
}
const noPause = () => Promise.resolve();

describe('runRefresh', () => {
  it('posts to the named route (the model-only Value Chain refresh, #2187)', async () => {
    const fetchFn = vi
      .fn()
      .mockReturnValueOnce(reply(202, { ok: true, job_id: 'j2' }))
      .mockReturnValueOnce(reply(200, { ok: true, job: { status: 'done' } }));
    expect(await runRefresh('module_value_chain/refresh', fetchFn as unknown as typeof fetch, noPause)).toBeNull();
    expect(fetchFn.mock.calls[0][0]).toBe('/api/v1/proxy/run/module_value_chain/refresh');
  });

  it('posts no_fetch=1 with the panel header, polls the job and ends at done', async () => {
    const fetchFn = vi
      .fn()
      .mockReturnValueOnce(reply(202, { ok: true, job_id: 'j1' }))
      .mockReturnValueOnce(reply(200, { ok: true, job: { status: 'running' } }))
      .mockReturnValueOnce(reply(200, { ok: true, job: { status: 'done' } }));
    expect(await runRefresh('module_fundamentals', fetchFn as unknown as typeof fetch, noPause)).toBeNull();
    const [url, init] = fetchFn.mock.calls[0];
    expect(url).toBe('/api/v1/proxy/run/module_fundamentals');
    expect(init.method).toBe('POST');
    expect(init.body).toBe('no_fetch=1');
    expect(init.headers).toEqual({ 'Content-Type': 'application/x-www-form-urlencoded', 'X-RC-Panel': 'v2' });
    expect(fetchFn.mock.calls[1][0]).toBe(`${JOB_URL}j1`);
    expect(fetchFn).toHaveBeenCalledTimes(3);
  });

  it("a refused press says the dashboard's answer and polls nothing", async () => {
    const fetchFn = vi.fn().mockReturnValueOnce(reply(400, { ok: false, error: 'UW token expired' }));
    expect(await runRefresh('module_fundamentals', fetchFn as unknown as typeof fetch, noPause)).toBe('Refresh refused: UW token expired');
    expect(fetchFn).toHaveBeenCalledTimes(1);
  });

  it("a failed job says the job's error", async () => {
    const fetchFn = vi
      .fn()
      .mockReturnValueOnce(reply(202, { ok: true, job_id: 'j2' }))
      .mockReturnValueOnce(reply(200, { ok: true, job: { status: 'error', error: 'model crashed' } }));
    expect(await runRefresh('module_fundamentals', fetchFn as unknown as typeof fetch, noPause)).toBe('Refresh failed: model crashed');
  });

  it('another press has its own word, and hears the state of the job at every look', async () => {
    const fetchFn = vi
      .fn()
      .mockReturnValueOnce(reply(202, { ok: true, job_id: 'j3' }))
      .mockReturnValueOnce(reply(200, { ok: true, job: { status: 'queued' } }))
      .mockReturnValueOnce(reply(200, { ok: true, job: { status: 'running' } }))
      .mockReturnValueOnce(reply(200, { ok: true, job: { status: 'error', error: 'Run Refresh first' } }));
    const heard: string[] = [];
    expect(await runRefresh('module_comovement/variant/all/qqq/5/126', fetchFn as unknown as typeof fetch, noPause, 'Compute', (s) => heard.push(s))).toBe(
      'Compute failed: Run Refresh first',
    );
    expect(heard).toEqual(['queued', 'running', 'error']);
  });

  it('a door that is down says so', async () => {
    const fetchFn = vi.fn().mockRejectedValueOnce(new Error('Failed to fetch'));
    expect(await runRefresh('module_fundamentals', fetchFn as unknown as typeof fetch, noPause)).toBe('Refresh failed: Failed to fetch');
  });
});

describe('runJob', () => {
  it("posts the body it is given and hands back the job's own message at the end", async () => {
    const fetchFn = vi
      .fn()
      .mockReturnValueOnce(reply(202, { ok: true, job_id: 'j7' }))
      .mockReturnValueOnce(reply(200, { ok: true, job: { status: 'done', message: 'No earnings events on 2026-12-25.' } }));
    expect(await runJob('earnings', 'dates=2026-12-25', 'Fetch', undefined, fetchFn as unknown as typeof fetch, noPause)).toEqual({ ok: true, said: 'No earnings events on 2026-12-25.' });
    expect(fetchFn.mock.calls[0][0]).toBe('/api/v1/proxy/run/earnings');
    expect(fetchFn.mock.calls[0][1].body).toBe('dates=2026-12-25');
  });

  it.each([
    [409, { ok: false, error: "This board's Fetch is already queued or running.", job_id: 'j7' }, "Fetch refused: This board's Fetch is already queued or running."],
    [403, { detail: 'login required: no Tailscale-User-Login' }, 'Fetch refused: login required: no Tailscale-User-Login'],
  ])('a press answered %i is refused in the words of the answer and follows nothing', async (status, body, said) => {
    const fetchFn = vi.fn().mockReturnValueOnce(reply(status, body));
    expect(await runJob('spxgamma', 'date=2026-12-22', 'Fetch', undefined, fetchFn as unknown as typeof fetch, noPause)).toEqual({ ok: false, said });
    expect(fetchFn).toHaveBeenCalledTimes(1);
  });
});
