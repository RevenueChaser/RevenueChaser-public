/** v1's "Data incomplete." banner (`core/reporting_common.py` `provider_health_html`) as text, for every board that
 * carries the health its run recorded. */
type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj => (typeof v === 'object' && v !== null && !Array.isArray(v) ? (v as Obj) : {});
const int = (v: unknown): number => (typeof v === 'number' && Number.isFinite(v) ? Math.trunc(v) : 0);

const PROVIDER_NAMES: Record<string, string> = { unusual_whales: 'Unusual Whales', yfinance: 'Yahoo Finance', ibkr: 'Interactive Brokers' };

/** The first failed call and its own words; null where the run kept none. */
export function healthError(health: unknown): string | null {
  const failures = obj(health).failures;
  const first = Array.isArray(failures) ? obj(failures[0]) : {};
  return Object.keys(first).length ? `${String(first.endpoint ?? '')}: ${String(first.status || first.error || 'error')}` : null;
}

/** v1 `provider_health_html` as text; null on a clean run. `then` is what helps, on a board without a Fetch;
 * without `example` the failed call's words are left to `healthError`. */
export function providerHealth(health: unknown, then = 'run Fetch again later', example = true): string | null {
  const h = obj(health);
  const failed = int(h.failed);
  const auth = h.auth_error ? obj(h.auth_error) : null;
  if (failed <= 0 && !auth) return null;
  const provider = String(h.provider || 'unusual_whales');
  const name = PROVIDER_NAMES[provider] ?? provider;
  const parts: string[] = [];
  if (auth && provider === 'unusual_whales')
    parts.push(`Unusual Whales rejected the API key (HTTP ${String(auth.status ?? '?')}) — check UNUSUAL_WHALES_API_KEY in .env.`);
  else if (auth) parts.push(`${name} rejected the request (HTTP ${String(auth.status ?? '?')}).`);
  if (failed > 0) {
    let line = `${failed} of ${int(h.calls) || failed} ${name} calls failed`;
    const first = example ? healthError(h) : null;
    if (first !== null) line += ` (e.g. ${first})`;
    parts.push(`${line}.`);
  }
  return `Data incomplete. ${parts.join(' ')} This board may be missing rows — ${then}.`;
}
