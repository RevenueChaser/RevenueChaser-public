/** What one board brings to the shared screener (Swing plan step 3, F16; board-move plan step 0a).
 *
 * Two halves, because the worker must not load React: `boards.ts` maps a board key to its `DataKit` (the worker's),
 * `kits.ts` to its `ScreenKit` (the screen's). The shared files know these types only. Fundamentals is the first kit
 * (`fundSelect.ts`, `fundKit.tsx`).
 */
import type { ReactNode } from 'react';

import type { ColumnSpec, PriceCell, Row, Value } from '../board/envelope';
import type { FilterRow, RuleChips } from './filters';

export type Payload = Record<string, unknown>;

/** A column for 1884 px only; it stands right of the column `after`, or of the first one. */
export type WideColumn = ColumnSpec & { after?: string };

/** The worker's half: how a payload row becomes a table row, its filter facts and its detail-rail fields. */
export type DataKit = {
  /** The envelope's `data` with its lists as rows, where a board packs them; absent, `data` is read as it is. */
  unpack?: (data: unknown) => Payload;
  /** A column's heading in full where the layout has a letter for it, by column key. */
  names?: Readonly<Record<string, string>>;
  /** The payload keys of the price cell's 1D and 1W moves, as fractions. */
  moves: readonly [string, string];
  /** A column's muted second line, by column key. */
  detail: Readonly<Record<string, string>>;
  /** `[flag, column]`: a row with the flag marks that column's cell, and the header gets a `*` (W17). */
  marks: ReadonlyArray<readonly [string, string]>;
  /** The payload keys the detail rail reads; the rest of a row stays in the worker (R6). */
  railKeys: readonly string[];
  /** A list with a muted pool under it: the list's `rowsFrom`, then the pool's own key. */
  pools: Readonly<Record<string, string>>;
  /** The cells no single payload key holds, laid over the ones `drawn` from the columns. `from` is the row's list. */
  rowCells: (row: Payload, drawn: Row['cells'], from: string | undefined, nowMs: number) => Row['cells'];
  factOf: (row: Payload) => FilterRow;
};

/** A board's threshold sliders and its Rules tab: their state lives in the board's own hook.
 *
 * A board that recounts its rows as a slider moves (Asymmetric Growth) also gives `rows`, `scan` and `rail`: the last
 * two stand in for the kit's own. */
export type Tuning = {
  /** The main list's rows with the cells that follow the sliders; the function changes only when those do. */
  rows?: (rows: Row[]) => Row[];
  /** What stands between the SCAN strip and the filter bar. */
  lead?: ReactNode;
  scan?: ScreenKit['scan'];
  rail?: ScreenKit['rail'];
  /** The ids the scan would keep at the moved thresholds; null keeps every row. */
  cards: ReadonlySet<string> | null;
  /** Why the list does not follow a moved slider, or null. */
  note: string | null;
  /** The sliders over the list. `shown` is the list's row count, null where the list on screen is not the filtered one. */
  sliders: (rails: Record<string, Payload>, shown: number | null) => ReactNode;
  /** The Rules tab, over the main list's rows; absent, the board has no such tab. */
  rules?: (rails: Record<string, Payload>, shown: number | null) => ReactNode;
  /** What a saved view keeps of the thresholds, and how a picked view (or RESET, `null`) sets them. */
  saved: unknown;
  restore: (saved: unknown) => void;
  /** A view's saved thresholds as this scan reads them; null when they are the scan's own. */
  own: (saved: unknown) => unknown;
};

/** The screen's half. `head` is the board's head part, null until it is in. */
export type ScreenKit = {
  /** The dashboard's run route the REFRESH press posts to, after `/run/`. */
  refresh: string;
  rules: RuleChips | null;
  /** The filter bar stands over every tab, and its Sector menu offers the sectors of all of them; absent, only over the first. */
  filterEveryTab?: boolean;
  /** The columns that follow the first one at 1884 px (W8), each only where the layout lacks it. */
  wide: readonly WideColumn[];
  /** By `rowsFrom`, columns the web's table adds after the layout's; the detail rail does not repeat them. */
  added?: Readonly<Record<string, readonly ColumnSpec[]>>;
  /** By `rowsFrom`, the layout's columns that step aside beside the open detail rail; the rail says each in full. */
  besideRail?: Readonly<Record<string, readonly string[]>>;
  /** The same beside the saved screens (#2388), which take less room than the detail rail. */
  besideScreens?: Readonly<Record<string, readonly string[]>>;
  loading: string;
  noMatch: string;
  noFilterMatch: string;
  didNotLoad: (detail: string) => string;
  /** The door has no envelope: the board's job has not written one yet. */
  noRun: string;
  /** The no-data text, or null when the run has data. */
  noData: (head: Payload | null) => string | null;
  /** Why the payload predates the rule chips, or null; with a text, the Rules filter is not drawn. */
  outdated: (head: Payload | null) => string | null;
  /** By `rowsFrom`, the lists that are not the board's own scan: their note, and the text when empty. */
  sideLists: Readonly<Record<string, { note: string; empty: string }>>;
  poolButton: (shown: boolean, n: number) => string;
  cellText: (column: ColumnSpec, value: Value | PriceCell) => string;
  renderCell: (column: ColumnSpec, row: Row, text: string) => ReactNode | undefined;
  /** A gate chip's words, which are not the cell's own text: the table sizes the column by them. */
  drawnText?: (column: ColumnSpec, row: Row) => string | undefined;
  scan: (head: Payload | null, nowMs: number) => ReactNode;
  /** What stands over the open tab's list, on a board whose tabs each have their own words; `from` is its `rowsFrom`. */
  tabHead?: (from: string | undefined, head: Payload | null, nowMs: number) => ReactNode;
  about: (head: Payload | null) => ReactNode;
  /** The part that holds a row's detail, where a board splits it over several; absent, the layout's one part. */
  detailPart?: (row: Payload) => string | null;
  /** The detail rail's sections; `detail` is the row's entry in its detail part, null until that is in. */
  rail: (row: Payload | null, detail: Payload | null, nowMs: number, head: Payload | null) => ReactNode;
  /** A saved screen's thresholds in words; absent, "Own thresholds". */
  tuned?: (saved: unknown) => string[];
  /** `from` is the open table's `rowsFrom`. */
  footer: (a: { from?: string; shown: number; total: number; head: Payload | null; asof: string | null; nowMs: number; runId: string }) => string;
  /** A hook: absent on a board without threshold sliders. A board's kit never changes while its screen is mounted. */
  useTuning?: (a: {
    board: string;
    headKey: string | undefined;
    head: Payload | null;
    /** The main list's rows as the detail rail reads them, by id; one object for one envelope. */
    rails: Record<string, Payload>;
    reload: number;
    onRequest: () => void;
  }) => Tuning;
};
