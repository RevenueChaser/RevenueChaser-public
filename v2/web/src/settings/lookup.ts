/** The Database page's ticker lookup (#1318, S2): what the served files hold for one name, and since when.
 *
 * Read through the door's proxy (`/api/settings/lookup/<ticker>`, a READ route), from this one file: the hub
 * carries board envelopes and has no topic for a name the reader types.
 * When the hub grows a query for such a read, this read moves there (Brain, 6 Dec 2026): `lookupTicker` is the one
 * function to change.
 */
import { plainDays } from '../format/format';

export type LookupTable = { table: string; rows: number | null; first: string | null; last: string | null; error?: string; note?: string | null };
export type LookupFile = { kind: string; name: string; title: string; tables: LookupTable[]; looked_at: number; error: string | null };
export type Lookup = {
  ticker: string;
  name: string;
  cik: string | null;
  security_id: string | null;
  figi: string | null;
  cusip: string | null;
  isin: string | null;
  sector: string | null;
  industry: string | null;
  sic?: string | number | null;
  files: LookupFile[];
  errors: string[];
};

export type LookupState =
  | { status: 'idle' }
  | { status: 'loading'; ticker: string }
  | { status: 'ready'; data: Lookup }
  | { status: 'unknown'; ticker: string }
  /** The dashboard behind the door is not answering: the door's own 504, or no door at all. */
  | { status: 'down'; detail: string }
  | { status: 'failed'; detail: string };

/** A ticker as the dashboard takes it: upper case, and only what the door forwards as one path segment. */
export function cleanTicker(typed: string): string | null {
  const ticker = typed.trim().toUpperCase();
  return /^[A-Z0-9]+(?:[.-][A-Z0-9]+)*$/.test(ticker) && ticker.length <= 12 ? ticker : null;
}

/** `signal` cancels the read; a cancelled read rejects with the abort, so the caller drops it. */
export async function lookupTicker(ticker: string, get: typeof fetch = fetch, signal?: AbortSignal): Promise<LookupState> {
  let response: Response;
  try {
    response = await get(`/api/v1/proxy/api/settings/lookup/${encodeURIComponent(ticker)}`, { cache: 'no-store', signal });
  } catch (error) {
    if (signal?.aborted) throw error;
    return { status: 'down', detail: 'The door did not answer.' };
  }
  if (response.status === 404 || response.status === 400) return { status: 'unknown', ticker };
  if (response.status === 504) return { status: 'down', detail: 'The dashboard behind the door did not answer.' };
  if (!response.ok) return { status: 'failed', detail: `The served files could not be read (HTTP ${response.status}).` };
  return { status: 'ready', data: (await response.json()) as Lookup };
}

/** v1's "since when" (`module_settings/report.py` `lookupSince`): both ends, or the count alone for a table that keeps no date. */
export function lookupSince(table: LookupTable): string {
  if (table.error !== undefined) return `could not read — ${table.error}`;
  const n = table.rows ?? 0;
  const count = `${n} ${n === 1 ? 'row' : 'rows'}`;
  const since = table.first || table.last ? `${count} · ${table.first ?? '?'} → ${table.last ?? '?'}` : `${count} · no date kept`;
  return plainDays(table.note ? `${since} · ${table.note}` : since);
}

/** v1's split (`drillFill`): a file that holds rows for the name gets its own group; the rest share one. */
export function splitFiles(data: Lookup): { held: LookupFile[]; empty: LookupFile[] } {
  const held = data.files.filter((file) => file.tables.length > 0 && !file.error);
  return { held, empty: data.files.filter((file) => !held.includes(file)) };
}

/** v1's line for a file that holds nothing: why, read or not. */
export function emptyLine(file: LookupFile): string {
  return file.error ? `could not read — ${file.error}` : `nothing stored · ${file.looked_at} tables asked`;
}
