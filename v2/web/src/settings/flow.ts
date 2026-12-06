/** The Database page's storage data flow (#1318, S3): sources → served files → boards, from the v1 page's own model.
 *
 * Read through the door's proxy (`/api/settings/flow`, a READ route) from this one file, like `lookup.ts`; it moves
 * to the hub when the hub has a query for such a read.
 */
export type FlowSource = { name: string; what: string };
export type FlowFile = { name: string; tables: string[]; health: { fresh: number; total: number; state: string }; note: string };
export type Flow = {
  sourceGroups: { group: string; items: FlowSource[] }[];
  files: FlowFile[];
  boardGroups: { group: string; boards: { name: string }[] }[];
  /** `srcTab`: [`<group>|<source>`, table]; `fileBoard`: [file, board]. */
  edges: { srcTab: [string, string][]; fileBoard: [string, string][] };
};

export type FlowState =
  | { status: 'loading' }
  /** `builtAt`: when the dashboard built this model; `staleError`: its last rebuild failed, and this is the one before. */
  | { status: 'ready'; flow: Flow; builtAt: string | null; staleError: string | null }
  /** The dashboard behind the door did not answer in time: the door's 504, no door, or our own time limit. */
  | { status: 'down'; detail: string }
  | { status: 'failed'; detail: string };

/** Longer than the door's own 15 s upstream limit, so the door's 504 normally answers first. */
export const FLOW_TIMEOUT_MS = 20_000;

export async function readFlow(get: typeof fetch = fetch, timeoutMs = FLOW_TIMEOUT_MS): Promise<FlowState> {
  const limit = new AbortController();
  const timer = setTimeout(() => limit.abort(), timeoutMs);
  try {
    const response = await get('/api/v1/proxy/api/settings/flow', { cache: 'no-store', signal: limit.signal });
    if (response.status === 504) return { status: 'down', detail: 'The dashboard behind the door did not answer.' };
    const body = (await response.json()) as { flow?: Flow; error?: string | null; built_at?: string | null; stale?: boolean };
    if (!response.ok || body.flow === undefined) {
      return { status: 'failed', detail: body.error ?? `The data flow could not be read (HTTP ${response.status}).` };
    }
    return { status: 'ready', flow: body.flow, builtAt: body.built_at ?? null, staleError: body.stale ? (body.error ?? 'unknown error') : null };
  } catch {
    return { status: 'down', detail: limit.signal.aborted ? `No answer in ${Math.round(timeoutMs / 1000)} s.` : 'The door did not answer.' };
  } finally {
    clearTimeout(timer);
  }
}

export const sourceId = (group: string, name: string) => `src:${group}|${name}`;
export const fileId = (name: string) => `file:${name}`;
export const boardId = (name: string) => `board:${name}`;

/** Every node on a path through `picked`: its sources, served files and boards, itself included. */
export function linked(flow: Flow, picked: string): Set<string> {
  const fileOf = new Map(flow.files.flatMap((file) => file.tables.map((table) => [table, file.name] as const)));
  // source → file, through the tables the source fills
  const feeds = flow.edges.srcTab.flatMap(([source, table]) => (fileOf.has(table) ? [[`src:${source}`, fileId(fileOf.get(table)!)] as const] : []));
  const reads = flow.edges.fileBoard.map(([file, board]) => [fileId(file), boardId(board)] as const);
  const files = new Set<string>();
  if (picked.startsWith('file:')) files.add(picked);
  for (const [source, file] of feeds) if (source === picked) files.add(file);
  for (const [file, board] of reads) if (board === picked) files.add(file);
  const out = new Set<string>([picked, ...files]);
  // a picked source or board shows its files only; a picked file shows both of its ends
  if (picked.startsWith('file:')) {
    for (const [source, file] of feeds) if (file === picked) out.add(source);
    for (const [file, board] of reads) if (file === picked) out.add(board);
  }
  return out;
}
