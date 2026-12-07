/** The Database page's data flow (#1318): the v1 Settings page's own model (`window.RC_FLOW` there), drawn the same way.
 *
 * Read through the door's proxy (`/api/settings/flow`, a READ route) from this one file, like `lookup.ts`; it moves
 * to the hub when the hub has a query for such a read.
 */
export type FlowSource = { name: string; what?: string | string[]; icon?: string; color?: string; plan?: boolean };
export type FlowHealth = { fresh: number; total: number; state: string; label?: string };
export type FlowFile = { name: string; tables: string[]; health: FlowHealth; note?: string; line?: string; tables_color?: string[]; old?: boolean };
export type FlowBoardFile = { name: string; tables: string[]; owner?: string | null; color?: string };
export type Flow = {
  sourceGroups: { group: string; items: FlowSource[] }[];
  files: FlowFile[];
  boardGroups: { group: string; boards: { name: string; color?: string }[] }[];
  boardFiles?: FlowBoardFile[];
  /** `srcTab`: [`<group>|<source>`, table]; `tabBoard`: [table, board, 'planned' | 'read'?] ('read': another board's file); the rest: [file or board, board or file]. */
  edges: {
    srcTab: [string, string][];
    tabBoard?: [string, string, string?][];
    fileBoard?: [string, string][];
    boardOwn?: [string, string][];
    boardRead?: [string, string][];
    /** [board, provider]: a provider the board calls itself. */
    boardProv?: [string, string][];
  };
  boardInfo?: Record<string, { needs?: string[]; note?: string; declared?: boolean }>;
  /** The column headers, when they are not the storage flow's own. */
  headers?: string[];
  /** A source's line takes the source's own colour (the board DuckDB flow), not v1's one source green. */
  srcLines?: boolean;
};

/** One board DuckDB file: the board that writes it, the boards that read it, its tables, size and last write. */
export type BoardCard = { name: string; owner: string | null; readers: string[]; tables: { name: string }[]; bytes: number | null; written_at: number | null };

export type FlowState =
  | { status: 'loading' }
  /** `builtAt`: when the dashboard built this model; `staleError`: its last rebuild failed, and this is the one before. */
  | { status: 'ready'; flow: Flow; cards: BoardCard[]; builtAt: string | null; staleError: string | null }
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
    const body = (await response.json()) as { flow?: Flow; board_cards?: BoardCard[]; error?: string | null; built_at?: string | null; stale?: boolean };
    if (!response.ok || body.flow === undefined) {
      return { status: 'failed', detail: body.error ?? `The data flow could not be read (HTTP ${response.status}).` };
    }
    return { status: 'ready', flow: body.flow, cards: body.board_cards ?? [], builtAt: body.built_at ?? null, staleError: body.stale ? (body.error ?? 'unknown error') : null };
  } catch {
    return { status: 'down', detail: limit.signal.aborted ? `No answer in ${Math.round(timeoutMs / 1000)} s.` : 'The door did not answer.' };
  } finally {
    clearTimeout(timer);
  }
}

/** A table's id carries its file where two files may hold the same table name; the label is the table name alone. */
export const tableLabel = (table: string) => table.slice(table.indexOf('\u0000') + 1);

export type Column = 'src' | 'file' | 'bd' | 'bf';
export type Picks = Record<Column, Record<string, 1>>;
export const noPicks = (): Picks => ({ src: {}, file: {}, bd: {}, bf: {} });
export const colOf = (id: string): Column => (id.startsWith('tab:') ? 'file' : (id.split(':')[0] as Column));

/** The diagram's graph, as v1 builds it: node ids `src:<group>|<name>`, `file:`, `tab:`, `bd:`, `bf:`. */
export function flowGraph(D: Flow) {
  const fileOf: Record<string, string> = {};
  const tablesOf: Record<string, string[]> = {};
  for (const f of D.files) {
    tablesOf[f.name] = f.tables;
    for (const t of f.tables) fileOf[t] = f.name;
  }
  const OUT: Record<string, string[]> = {};
  const IN: Record<string, string[]> = {};
  const link = (a: string, b: string) => {
    (OUT[a] ??= []).push(b);
    (IN[b] ??= []).push(a);
  };
  for (const e of D.edges.srcTab) link(`src:${e[0]}`, `tab:${e[1]}`);
  for (const e of D.edges.tabBoard ?? []) link(`tab:${e[0]}`, `bd:${e[1]}`);
  for (const e of D.edges.fileBoard ?? []) link(`file:${e[0]}`, `bd:${e[1]}`);
  // a board's own file is solid; a file of another board it reads is a faint dashed line and lights only from the board
  for (const e of D.edges.boardOwn ?? []) link(`bd:${e[0]}`, `bf:${e[1]}`);
  const BFR: Record<string, string[]> = {};
  for (const e of D.edges.boardRead ?? []) (BFR[`bd:${e[0]}`] ??= []).push(`bf:${e[1]}`);

  const seedsOf = (id: string) => (id.startsWith('file:') ? [id, ...(tablesOf[id.slice(5)] ?? []).map((t) => `tab:${t}`)] : [id]);
  function reach(seeds: string[]): Record<string, 1> {
    const R: Record<string, 1> = {};
    for (const s of seeds) R[s] = 1;
    for (const s of seeds) for (const f of BFR[s] ?? []) R[f] = 1;
    for (const M of [OUT, IN]) {
      const seen: Record<string, 1> = {};
      const q = seeds.slice();
      while (q.length) {
        for (const b of M[q.pop()!] ?? []) {
          if (!seen[b]) {
            seen[b] = 1;
            R[b] = 1;
            q.push(b);
          }
        }
      }
    }
    return R;
  }
  /** What the picks light: the same column is any of them, different columns must all hold. `null`: nothing picked. */
  function lit(picks: Picks): Record<string, 1> | null {
    let L: Record<string, 1> | null = null;
    for (const k of Object.keys(picks) as Column[]) {
      const ids = Object.keys(picks[k]);
      if (!ids.length) continue;
      const U: Record<string, 1> = {};
      for (const id of ids) Object.assign(U, reach(seedsOf(id)));
      if (L === null) L = U;
      else for (const y of Object.keys(L)) if (!U[y]) delete L[y];
    }
    if (L) for (const f of D.files) if (f.tables.some((t) => L![`tab:${t}`])) L[`file:${f.name}`] = 1;
    return L;
  }
  return { fileOf, tablesOf, IN, lit };
}

/** `1.2 GB`: a file's size in the units a disk is read in. */
export function fileSize(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return 'no file';
  const units = ['B', 'kB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  return `${value >= 10 || unit === 0 ? Math.round(value) : value.toFixed(1)} ${units[unit]}`;
}

/** The board DuckDBs as a flow of their own (avo, 7 Dec 2026: "which store DuckDB and provider call it is made from"),
 *  in the storage flow's model: the store files its board reads and the providers its board calls → the board file
 *  (it opens its tables, its badge is its size on disk) → the board that writes it and the boards that read it. */
export function boardFlow(flow: Flow, cards: readonly BoardCard[]): Flow {
  const STORE = 'Store DuckDB';
  const CALL = 'Provider call';
  const files = flow.boardFiles ?? [];
  const size = new Map(cards.map((card) => [card.name, card.bytes]));
  const id = (file: string, table: string) => `${file}\u0000${table}`;
  const storeOf = new Map(flow.files.flatMap((f) => f.tables.map((t) => [t, f.name] as const)));
  // board → the store files it reads (a planned read counts) and the providers it calls
  const made = new Map<string, Set<string>>();
  const add = (board: string, source: string) => made.set(board, (made.get(board) ?? new Set()).add(source));
  for (const [table, board] of flow.edges.tabBoard ?? []) if (storeOf.has(table)) add(board, `${STORE}|${storeOf.get(table)}`);
  for (const [file, board] of flow.edges.fileBoard ?? []) add(board, `${STORE}|${file}`);
  for (const [board, provider] of flow.edges.boardProv ?? []) add(board, `${CALL}|${provider}`);
  const srcTab: [string, string][] = [];
  const tabBoard: [string, string, string?][] = [];
  const used = new Set<string>();
  // shortcut: the lines hang on tables, as in v1, so a file with no table yet has no line; give it a file-level line when one matters
  for (const f of files) {
    for (const [board, file] of flow.edges.boardOwn ?? []) {
      if (file !== f.name) continue;
      for (const t of f.tables) {
        tabBoard.push([id(f.name, t), board]);
        for (const source of made.get(board) ?? []) {
          srcTab.push([source, id(f.name, t)]);
          used.add(source);
        }
      }
    }
    for (const [board, file] of flow.edges.boardRead ?? []) if (file === f.name) for (const t of f.tables) tabBoard.push([id(f.name, t), board, 'read']);
  }
  const providers = [...new Set((flow.edges.boardProv ?? []).map((e) => e[1]))].filter((p) => used.has(`${CALL}|${p}`)).sort();
  return {
    headers: ['Made from', 'Board DuckDB · ▸ opens its tables', 'Board'],
    srcLines: true,
    sourceGroups: [
      { group: STORE, items: flow.files.filter((f) => used.has(`${STORE}|${f.name}`)).map((f) => ({ name: f.name, color: f.line })) },
      { group: CALL, items: providers.map((name) => ({ name, color: '#6f7b32' })) },
    ].filter((g) => g.items.length > 0),
    files: files.map((f) => ({
      name: f.name,
      tables: f.tables.map((t) => id(f.name, t)),
      health: { fresh: 0, total: 0, state: size.get(f.name) == null ? '' : 'ok', label: fileSize(size.get(f.name)) },
      line: f.color,
      tables_color: f.tables.map(() => f.color ?? ''),
    })),
    boardGroups: flow.boardGroups,
    edges: { srcTab, tabBoard },
  };
}

/** One file of the phone's flow deck: what feeds it and which boards read it (v1 `control_render._phone_flow`). */
export type PhoneSlide = { name: string; colour?: string; sources: string[]; boards: { name: string; own?: string }[] };

export function phoneSlides(D: Flow): PhoneSlide[] {
  const own = new Map(D.edges.boardOwn ?? []);
  return D.files.map((f) => {
    const tables = new Set(f.tables);
    const sources = [...new Set(D.edges.srcTab.filter((e) => tables.has(e[1])).map((e) => e[0].slice(e[0].indexOf('|') + 1)))].sort();
    const readers = new Set<string>();
    for (const e of D.edges.tabBoard ?? []) if (tables.has(e[0])) readers.add(e[1]);
    for (const e of D.edges.fileBoard ?? []) if (e[0] === f.name) readers.add(e[1]);
    return { name: f.name, colour: f.line, sources, boards: [...readers].sort().map((name) => ({ name, own: own.get(name) })) };
  });
}

/** SVG text does not wrap: at most `lines` lines of about `n` characters, the last one cut with an ellipsis. */
export function wrapLabel(text: string, n: number, lines = 2): string[] {
  const out: string[] = [];
  let cur = '';
  for (const w of text.split(/\s+/).filter(Boolean)) {
    if (cur && cur.length + 1 + w.length > n) {
      out.push(cur);
      cur = w;
    } else cur = cur ? `${cur} ${w}` : w;
  }
  if (cur) out.push(cur);
  if (!out.length) return [''];
  if (out.length > lines) {
    out.length = lines;
    out[lines - 1] = `${out[lines - 1].slice(0, n - 1).trimEnd()}\u2026`;
  }
  return out;
}
