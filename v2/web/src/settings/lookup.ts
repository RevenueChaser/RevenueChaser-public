/** The Database page's ticker lookup (#1318, S2): what the served files hold for one name, and since when.
 *
 * Read through the door's proxy (`/api/settings/lookup/<ticker>`, a READ route), from this one file: the hub
 * carries board envelopes and has no topic for a name the reader types.
 * When the hub grows a query for such a read, this read moves there (Brain, 6 Dec 2026): `lookupTicker` is the one
 * function to change.
 */
import type { ColumnSpec, Row } from '../board/envelope';

export type LookupTable = { table: string; rows: number | null; first: string | null; last: string | null; error?: string };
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

export const LOOKUP_COLUMNS: readonly ColumnSpec[] = [
  { key: 'file', label: 'File', kind: 'text' },
  { key: 'table', label: 'Table', kind: 'text' },
  { key: 'rows', label: 'Rows', kind: 'number' },
  { key: 'first', label: 'First day', kind: 'date' },
  { key: 'last', label: 'Last day', kind: 'date' },
];

/** One row a table that holds the name; a table that could not be read keeps its place with no figures. */
export function lookupRows(data: Lookup): Row[] {
  return data.files.flatMap((file) =>
    file.tables.map((table) => ({
      id: `${file.kind}.${table.table}`,
      cells: { file: file.kind, table: table.table, rows: table.rows, first: table.first, last: table.last },
      partial: table.error === undefined ? undefined : ['rows'],
    })),
  );
}

/** The served files that hold nothing for the name, each with why: not read, or asked and empty. */
export function emptyFiles(data: Lookup): string[] {
  return data.files
    .filter((file) => file.tables.length === 0)
    .map((file) => `${file.name}: ${file.error ?? `nothing stored, ${file.looked_at} tables asked`}`);
}
