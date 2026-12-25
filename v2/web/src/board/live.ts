/** Why a read gave nothing, and the status it came with: 403 is a login that may not read it. */
export class LiveError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

/** Reads a board's own answer from the dashboard, through the door: `/api/<board>/v2` and what stands beside it. A
 * locked store's reason with its remedy, the door's own refusal (`detail`) or no answer is thrown as one sentence. */
export async function readLive<T>(path: string): Promise<T> {
  const r = await fetch(new URL(`/api/v1/proxy/api/${path}`, window.location.href).href, { cache: 'no-store' });
  const body = (await r.json().catch(() => ({}))) as Record<string, unknown>;
  const why = [body.message ?? body.error ?? body.detail, body.remedy].filter((part) => typeof part === 'string').join(' ').replace(/\.$/, '');
  if (!r.ok || body.ok !== true) throw new LiveError(why || `HTTP ${r.status}`, r.status);
  return body as T;
}
