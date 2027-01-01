/** The envelope the door serves, and the `layout` description the generic renderers read.
 *
 * `v2/schemas/envelope.schema.json` left `layout` as "null until step 8". This module is that shape: a board
 * says **what to draw** and the renderers here decide **how**, so a board never ships a React component.
 *
 * It is **not** a second JSON Schema file: `v2/tests/test_v2_schemas.py` pins `v2/schemas/` to one schema per
 * board plus the envelope's own, so a `layout.schema.json` there would fail that check. This module is the
 * contract, and the envelope schema's `layout` description points at it.
 *
 * Contract: `v2/design/CONTRACT.md` §7 (the panel's four parts), §10 (the chart contract), §11 (tables).
 */

/** A cell's value. `null` is a missing value and prints "—" in its own place (contract §11). */
export type Value = string | number | null;

/** How a column is read, which decides its alignment and its sort (contract §11). */
export type ColumnKind = 'text' | 'number' | 'percent' | 'currency' | 'date' | 'price';

export type ColumnSpec = {
  key: string;
  /** The header label. A price column's header carries `Price` over `1D | 1W`; that is the renderer's job. */
  label: string;
  kind: ColumnKind;
  /** false for a column nobody would rank by (contract §11: every column a reader would rank by is sortable). */
  sortable?: boolean;
  /** The currency symbol for a `currency` column, said once in the header (contract §3). */
  symbol?: string;
  /** Decimal places for a number, percent or price. */
  precision?: number;
  /** A muted second line under the figure, for a long value written `figure · detail` (contract §11). */
  detailKey?: string;
  /** A name printed whole while the table has the width for it: only the pane's edge cuts it (contract §11). */
  whole?: boolean;
  /** A mixed-currency column prints its code on every cell (contract §3). */
  codeKey?: string;
  /** A second figure of the same cell with its own sort target under the label (contract §11): the key it sorts by. */
  subSort?: { key: string; label: string; about: string };
  /** Marks this column's cells as partial or stale wherever the row says so. */
  partialKey?: string;
  /** This column gives up no width: its cells are drawn (bars, a scale, chips), so a narrower one is cut, not shortened. */
  firm?: boolean;
};

/** A price cell: the price, then `1D` and `1W` under it, split by the column's centre line (contract §3). */
export type PriceCell = { price: number | null; d1: number | null; w1: number | null };

/** A row of a table. `_symbol` and `_etf` make the row carry a symbol tile (contract §9.1). */
export type Row = {
  id: string;
  /** A cell is a plain value, or a `PriceCell` where the column stacks the price with `1D` and `1W` (§3). */
  cells: Record<string, Value | PriceCell>;
  symbol?: string;
  etf?: boolean;
  /** Per-cell marks: the key of a cell whose value is partial or stale (contract §8). */
  partial?: string[];
  /** A row drawn muted: shown for reference, not part of the result (Fundamentals' Turnaround pool, W16). */
  muted?: boolean;
  /** The key of the group the row sits under in a grouped table (`DataTable` `groups`: a watch list's section id). */
  group?: string;
};

export type TableBody = {
  kind: 'table';
  columns: ColumnSpec[];
  rows: Row[];
  /** The period this table is pinned to. Contract §11: one table, one period. */
  period?: string;
  /** The default sort, which the URL may override. */
  sort?: { key: string; direction: SortDirection } | null;
  /** The `data` list the rows come from (`rows`, `turnaround`); `rows` stays empty so the envelope holds each row
   * once (Fundamentals plan step 2). The renderer maps a payload row to a `Row` by the column keys.
   * Lifecycle's group tabs name a group here; its kit takes those rows out of `rows` (`lifecycle.ts` `unpack`). */
  rowsFrom?: string;
  /** The board part a row click fetches for the detail rail (Fundamentals: `fund-countries`). */
  detail?: { part: string } | null;
};

export type TileSpec = {
  id: string;
  label: string;
  value: string;
  delta?: { value: number; label?: string };
  comparison?: string;
  sparkline?: number[];
  /** A series whose rise is bad news (a yield, a credit spread): the line's tone is turned round (#2098). */
  upIsBad?: boolean;
};

export type TileBody = { kind: 'tiles'; tiles: TileSpec[] };

export type SeriesSpec = {
  /** The legend names every series in words (contract §10). */
  name: string;
  /** A partial series is drawn as partial, never as a finished line (contract §10). */
  partialFrom?: number;
  /** Measured values stand as points without a line between them, beside a line fitted to them. `levels` are short level
   * lines, drawn first: a point on the same value stands on its line and both are seen. `up` and `down` are triangles, so
   * two kinds of event on one line differ by shape too; the series' name ends with its triangle, for the legend. */
  mark?: 'points' | 'levels' | 'up' | 'down';
  /** The line goes on over a gap: a series that has no value at the x values another one brought. */
  joined?: boolean;
} & (
  | { points: Array<[number, number | null]> }
  /** Column form (#1762): one value per entry of the chart's `t`. A long series comes this way, so uPlot reads the
   * arrays as they are and nothing splits ten thousand pairs on the main thread. */
  | { c: Array<number | null> }
);

export type ChartBody = {
  kind: 'chart';
  /** 'time' draws the as-of rule on the chart; 'value' puts `data_asof` in the method line (contract §10). */
  xKind: 'time' | 'value';
  yLabel: string;
  /** The shared x values of the column form (#1762), `{t:[…], c:[…]}`; absent when every series carries `points`. */
  t?: number[];
  series: SeriesSpec[];
  /** The full sentence naming the rule that produced the line (contract §10). */
  method: string;
  /** A fixed-axis line chart offers `Fixed | Fit` (contract §10). `fixedRange` without it is a scale that several small
   * charts share, and offers no switch. */
  axis?: 'fixed' | 'fit';
  fixedRange?: [number, number];
  /** Absent means a line (contract §10). `'bars'` draws each series as bars on one axis. */
  mark?: 'line' | 'bars';
  /** A mirror chart sends the second series negative (below the line) and labels the y-axis in absolute values. */
  mirrored?: boolean;
  /** Bars of parts: each series stands on the one before it, the first at the base (contract §10). */
  stacked?: boolean;
  /** A stacked bar's whole, written over it; '' for a bar that has none. One a category. */
  tops?: string[];
  /** Vertical reference rules, each with its label (a spot marker on a strike chart). */
  markers?: Array<{ x: number; label: string }>;
  /** Category bars: x is the index 0..n-1 of this list and the axis prints its labels, so unevenly spaced strikes or
   * expiries get bars of one width (a value axis sizes every bar to the narrowest gap). Markers use the same index
   * space; a marker between two categories takes a fractional index. */
  categories?: string[];
  /** Decimals of the legend's last value on a line chart; 2 when absent (a count wants 0). */
  decimals?: number;
  /** 'last': the legend of a bar chart shows the newest bar, where a sum over the bars says nothing (a count per quarter).
   * 'names': names alone, where the last value says nothing (the far end of a distribution). */
  legend?: 'last' | 'names';
  /** Ranges around the first series of a column-form line chart, in its colour: the widest first and faintest. */
  bands?: Array<{ name: string; low: Array<number | null>; high: Array<number | null> }>;
  /** The y axis in steps of ×2, for one price over decades: a line that doubled early is not drawn flat. */
  doubling?: boolean;
  /** Compact y ticks with their sign (`2.5M`, `-2k`) for counts too long for the axis gutter. */
  compactTicks?: boolean;
};

export type JudgementBody = {
  kind: 'judgement';
  /** One big verdict word. No score without its rule (contract §9). */
  verdict: string;
  tone: Tone;
  metrics: Array<{ label: string; value: string }>;
  /** The rationale names the yardstick. */
  rationale: string;
};

export type PanelBody = TableBody | TileBody | ChartBody | JudgementBody;

export type SegmentedSpec = {
  /** Exclusive, and never a dropdown at five or fewer choices (contract §7). */
  options: string[];
  selected: string;
};

export type PanelSpec = {
  id: string;
  title: string;
  /** Printed after a dot in the header strip: `MARKET INDICES · UNITED STATES` (contract §7). */
  scope?: string;
  tone?: Tone;
  /** The one-sentence description and the honest scope every panel carries (contract §7). */
  description: string;
  honestScope: string;
  segmented?: SegmentedSpec;
  body: PanelBody;
  /** Overrides the board's footer where this panel has its own source or as-of. */
  footer?: Partial<FooterSpec>;
  /** The state this panel is in; `ready` draws its body (contract §8). */
  state?: PanelStateName;
};

export type FooterSpec = {
  /** `source · as of <HH:MM Amsterdam, or the day for a day-only as-of> · <age> · <delay or build id>` (contract §7). */
  source: string;
  asof: string | null;
  /** A run of days ago: its clock time says nothing without its day, `as of 27 Dec 22:15` (#3452). */
  dated?: boolean;
  /** Milliseconds, so the age is computed here and not written by a board. */
  nowMs: number;
  build: string;
};

export type RailSpec = {
  /** The one fixed rail per board: freshness, running jobs, today's alerts, next earnings, market hours (§6). */
  items: Array<{ label: string; value: string; tone?: Tone }>;
};

export type Layout = {
  layout_version: 1;
  title: string;
  scope: string;
  source: string;
  /** The sentence a board shows above a table when it draws a subset (contract §7). */
  subsetNote?: string;
  /** The board part with the run's own keys outside the rows (Fundamentals: `fund-head`). */
  head?: string;
  panels: PanelSpec[];
  rail?: RailSpec;
};

export type Envelope = {
  schema_version: 1;
  board: string;
  run_id: string;
  data_asof: string | null;
  built_at: string;
  private: boolean;
  renderer: 'generic' | 'bespoke';
  layout: Layout | null;
  data: Record<string, unknown>;
};

export type SortDirection = 'asc' | 'desc';

/** The colour a value carries. A tone is never a hex: it names the token the component reaches for. */
export type Tone = 'neutral' | 'pos' | 'neg' | 'amber' | 'sky';

/** Contract §8's ten rows, by name. `ready` is the eleventh: the body is drawn. */
export type PanelStateName =
  | 'ready'
  | 'loading'
  | 'loading-partial'
  | 'unconfigured'
  | 'no-data'
  | 'sample'
  | 'stale'
  | 'upstream-down'
  | 'gated'
  | 'unsaved'
  | 'refused';
