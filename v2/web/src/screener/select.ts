/** The generic screener's data side: a board's `layout` plus its envelope `data` become table rows, in the worker.
 *
 * Step 3 of the v2 Fundamentals board plan (claude-coordinator `repos/revenuechaser/board_fundamentals/plans/
 * 2026-12-09_2351_claude-b_v2-fundamentals-board-plan.md`, rows W5, W8, W9, W15, W20). The screen computes nothing
 * v1 does not already compute in the browser: the formatters and the two gate rules below are v1's own page rules
 * (`module_fundamentals/report.py`: `usd`, `fmtPct`, `periodAge`, `ruleState`, and the gate window's verdict),
 * ported as pure functions with the same output. One change from v1, on purpose: a missing value leaves its cell
 * empty (contract §11) where v1 printed "N/A".
 */
import type { ColumnSpec, Layout, PanelSpec, PriceCell, Row, TableBody, Tone, Value } from '../board/envelope';
import { isMissing } from '../format/format';
import type { FilterRow } from './filters';

type Payload = Record<string, unknown>;
type Gate = { name?: unknown; passed?: boolean; score?: unknown; rules?: Array<{ label?: unknown; threshold?: unknown; passed?: boolean | null }> };

/** v1 `usd`: `$` and `B` with two decimals, `M` / `K` with one, whole dollars below; no `T`. `symbol` is another
 * currency's (the Countries table's `money`). */
export function usd(v: number, symbol = '$'): string {
  const a = Math.abs(v);
  const s = `${v < 0 ? '-' : ''}${symbol}`;
  if (a >= 1e9) return `${s}${(a / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `${s}${(a / 1e6).toFixed(1)}M`;
  if (a >= 1e3) return `${s}${(a / 1e3).toFixed(1)}K`;
  return `${s}${Math.round(a)}`;
}

/** v1 `fmtPct`: a fraction as a percentage with one decimal, no sign. */
export function fmtPct(v: number): string {
  return `${(v * 100).toFixed(1)}%`;
}

/** v1 `pts` (Turnaround's Ro40 change): signed, one decimal. */
export function pts(v: number): string {
  return `${v >= 0 ? '+' : ''}${v.toFixed(1)}`;
}

/** v1 `priceMoves` (D2) for a move already in percent: `+` from zero up, one decimal as `fmtPct`; missing is "". */
export function move(v: number | null): string {
  return v === null ? '' : `${pts(v)}%`;
}

/** v1 `periodAge`, as text: how long ago the card's one period ended; "" when no end is known. */
export function periodAge(c: Payload, nowMs: number): string {
  const end = (c.quality_period_end || c.anchor_period_end) as string | null | undefined;
  const ms = end ? nowMs - Date.parse(end) : NaN;
  if (!(ms >= 0)) return '';
  return `ended ${Math.round(ms / (30.44 * 864e5))} mo ago`;
}

export const GATES = ['rule_of_40', 'quality', 'momentum'] as const;
export type GateKey = (typeof GATES)[number];
export type RuleState = 'pass' | 'fail' | 'unknown';

/** v1 `ruleState`: the chip's state. The Rule of 40 reads its one rule; the others pass, or any unknown input
 * makes them unknown, else they fail. */
export function ruleState(c: Payload, k: GateKey): RuleState {
  const g = ((c.gates ?? {}) as Record<string, Gate | undefined>)[k];
  if (!g) return 'unknown';
  if (k === 'rule_of_40') {
    const r = (g.rules ?? [])[0];
    const p = r === undefined || r === null ? null : r.passed;
    return p === true ? 'pass' : p === false ? 'fail' : 'unknown';
  }
  if (g.passed) return 'pass';
  for (const r of g.rules ?? []) if (r.passed === null || r.passed === undefined) return 'unknown';
  return 'fail';
}

/** v1's gate window verdict: PASS if the gate passed, else FAIL if any rule failed, else UNKNOWN. */
export function gateVerdict(gate: Gate | null | undefined): 'PASS' | 'FAIL' | 'UNKNOWN' {
  if (!gate) return 'UNKNOWN';
  if (gate.passed) return 'PASS';
  return (gate.rules ?? []).some((r) => r.passed === false) ? 'FAIL' : 'UNKNOWN';
}

/** A cell's string on a screener, in v1's number forms; a missing value is an empty cell (contract §11). */
export function screenerText(column: ColumnSpec, value: Value | PriceCell): string {
  if (typeof value === 'object' && value !== null) return '';
  if (isMissing(value)) return '';
  if (column.key === 'ro40_change' && typeof value === 'number') return pts(value);
  if (typeof value !== 'number') return String(value);
  switch (column.kind) {
    case 'currency':
      return usd(value);
    case 'percent':
      return fmtPct(value);
    case 'number':
      return value.toFixed(column.precision ?? 0);
    default:
      return String(value);
  }
}

// W10: the columns drawn as gate chips (`v2_layout.py`: "Ro40, Q and M are the gate chips"), by gate; as Android's.
const GATE_COLUMNS: Record<string, GateKey> = { ro40: 'rule_of_40', quality_score: 'quality', momentum_score: 'momentum' };
const STATE_TONE: Record<string, Tone> = { pass: 'pos', fail: 'neg' };

/** W10: a gate column's chip, toned by v1 `ruleState` (pass pos, fail neg, else amber); null elsewhere. The text is
 * v1's chip text, `label + ' ' + gates[k].score` (`report.py`), never the column's own rounding: `ro40` 39.96 is
 * `Ro40 39.9`, not `Ro40 40` (DF86, `screeners.py` `_ro40_text`). The column's number stays the sort value. */
export function gateChip(column: ColumnSpec, row: Row): { label: string; tone: Tone } | null {
  const k = GATE_COLUMNS[column.key];
  if (k === undefined) return null;
  const score = isMissing(row.cells[`score.${k}`]) ? '—' : String(row.cells[`score.${k}`]);
  return { label: `${column.label} ${score}`, tone: STATE_TONE[String(row.cells[`gate.${k}`])] ?? 'amber' };
}

/** W16: Turnaround's commodity badge (v1 `report.py`, `b-comm`), on the Sector cell of an Energy / Basic Materials row. */
export const COMMODITY = 'commodity';
export const COMMODITY_TITLE = "Energy or Basic Materials: the turn may be the cycle's";

/** W16: a negative FY0 EBIT margin is drawn in the negative tone. */
export function cellTone(column: ColumnSpec, row: Row): Tone | null {
  const v = row.cells[column.key];
  return column.key === 'ebit_margin_fy0' && typeof v === 'number' && v < 0 ? 'neg' : null;
}

// The second lines W8 puts under a figure, from row keys v1 already reads. shortcut: keyed to Fundamentals' column
// keys; move them into the layout (`detailKey`) when a second screener needs its own.
const DETAIL: Record<string, string> = { period: '_age', market_cap: '_adr', status: '_reasons' };

// v1 `TURN_WHY`: a pool row's reasons, in words.
const TURN_WHY: Record<string, string> = {
  base: 'growth base', event: '8-K 2.01', fyshift: 'FY change', oneoff: 'one-off', ebit_floor: 'EBIT under -30%', no_ebit: 'no EBIT',
};

// W17: DISTORTED marks Growth, OLD YEAR marks Period, where the number is.
const MARKS: Array<[string, string]> = [['distorted', 'rev_growth_ttm'], ['old_period', 'period']];

/** W8: at 1884 px a Sector column follows the ticker (at 1187 the sector is in the detail rail). */
export const SECTOR_COLUMN: ColumnSpec = { key: 'sector', label: 'Sector', kind: 'text' };
export function columnsAt(columns: ColumnSpec[], wide: boolean): ColumnSpec[] {
  if (!wide || columns.length === 0 || columns.some((c) => c.key === SECTOR_COLUMN.key)) return columns;
  return [columns[0], SECTOR_COLUMN, ...columns.slice(1)];
}

/** The table's columns, with the second lines the rows carry. */
export function columnsFor(body: TableBody): ColumnSpec[] {
  return body.columns.map((c) => (c.detailKey === undefined && DETAIL[c.key] ? { ...c, detailKey: DETAIL[c.key] } : c));
}

function value(v: unknown): Value {
  if (typeof v === 'boolean') return v ? '✓' : '—'; // v1 `yn`: a no is a value, not a missing one
  if (typeof v === 'number' || typeof v === 'string') return v;
  return null;
}

function num(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null;
}

/** The Period cell names the window the Rule of 40 read (avo, 11 Dec 2026): `Q3/2026 vs Q3/2025` is `TTM Q3/2026`,
 * `FY2025 vs FY2024` is `FY2025`; the comparison stays whole in the profile. Anything else is left as it is. */
export function periodShort(p: string): string {
  const m = /^(Q\d\/\d{4}|FY\d{4}) vs /.exec(p);
  return m === null ? p : m[1].startsWith('Q') ? `TTM ${m[1]}` : m[1];
}

/** `newer 10-Q Q3/2026` when the newest quarter filed ended after the period the card read (avo, 11 Dec 2026), else
 * null: a card left on an older year says what it is missing. */
export function newerQuarter(c: Payload): string | null {
  const q = c.latest_quarter_end;
  const end = (c.quality_period_end || c.anchor_period_end) as string | null | undefined;
  if (typeof q !== 'string' || !end || q.slice(0, 10) <= String(end).slice(0, 10)) return null;
  return `newer 10-Q ${quarterOf(q)}`;
}

/** `Q3/2026` for a period end, as `pipeline._q_label`: a 52/53-week end in a month's first 7 days closes the month
 * before (#2176 L2), so `2026-10-03` is `Q3/2026` and `2026-01-02` is `Q4/2025`. */
function quarterOf(iso: string): string {
  const back = Number(iso.slice(8, 10) || 31) <= 7 ? 1 : 0;
  const months = Number(iso.slice(0, 4)) * 12 + Number(iso.slice(5, 7)) - 1 - back;
  return `Q${Math.floor((months % 12) / 3) + 1}/${Math.floor(months / 12)}`;
}

/** Why a card reads the fiscal year while a newer quarter is filed (#2171, C16; the scan's `fy_reason`, present only
 * then): the reason in words, the code's field name kept. An unknown code shows as it is. */
const FY_WHY: Record<string, string> = {
  ytd_incomplete_current: 'the newest 10-Q lacks a year-to-date figure the year has',
  ytd_incomplete_prior: 'last year\'s 10-Q lacks the same year-to-date figure',
  ytd_incomplete_prior2: 'the 10-Q two years back lacks the same year-to-date figure',
  fy_incomplete: 'the year lacks revenue, operating cash flow or capex',
  prior_year_inconsistent: 'last year was restated and its quarters no longer add up to it',
  year_inconsistent: 'the year was restated and its quarters no longer add up to it',
  prior_fy_missing: 'the year before has no report',
  prior_fy_incomplete: 'the year before lacks revenue',
  prior_fy_not_adjacent: 'the year before is not the adjacent year',
  debt_from_10k_note: 'its debt comes from the 10-K\'s note, which no quarter repeats',
  nonpositive_revenue: 'its trailing revenue is not positive',
  nonpositive_prior_ttm: 'last year\'s trailing revenue is not positive',
};
const FY_PART: Record<string, string> = {
  flow_missing: 'the newest 10-Q has no year to date of',
  balance_missing: 'the newest 10-Q has no',
  year_inconsistent: 'the year was restated and its quarters no longer add up to it:',
  negative: 'a negative piece in the trailing year:',
  negative_prior: 'a negative piece last year:',
};
export function fyReasonLine(c: Payload): string | null {
  const why = c.fy_reason;
  if (typeof why !== 'string' || why === '') return null;
  const [code, field] = why.split(':', 2);
  const text = field !== undefined && FY_PART[code] !== undefined ? `${FY_PART[code]} ${field.replace(/\+/g, ', ').replace(/_/g, ' ')}` : FY_WHY[why] ?? why;
  return `Reads the fiscal year: ${text}`;
}

/** The profile's line for the newest quarter filed (avo, 11 Dec 2026): `Newest 10-Q: Q3/2026, ended 2026-09-30`. */
export function latestQuarterLine(c: Payload): string | null {
  const q = c.latest_quarter_end;
  return typeof q === 'string' && /^\d{4}-\d{2}/.test(q) ? `Newest 10-Q: ${quarterOf(q)}, ended ${q.slice(0, 10)}` : null;
}

/** Payload rows → table rows, one cell per column key; anything missing is `null`. */
export function rowsFor(body: TableBody, data: unknown, nowMs: number, from = body.rowsFrom): Row[] {
  const list = from === undefined ? null : (data as Payload | null)?.[from];
  if (!Array.isArray(list)) return body.rows;
  return (list as Payload[]).map((c, index) => {
    const cells: Row['cells'] = {};
    for (const column of body.columns) {
      const v = c[column.key];
      if (column.kind === 'price') {
        // The stack prints 1D and 1W as percentages; the payload holds them as fractions (v1 `priceMoves`).
        const d1 = num(c.d1);
        const w1 = num(c.w1);
        cells[column.key] = { price: num(v), d1: d1 === null ? null : d1 * 100, w1: w1 === null ? null : w1 * 100 };
      } else if (column.key === 'period' && typeof v === 'string') {
        cells.period = periodShort(v);
      } else if (column.key === 'fy0' && !isMissing(v as Value)) {
        cells.fy0 = `FY${String(v)}`;
      } else {
        cells[column.key] = value(v);
      }
      if (column.detailKey !== undefined) cells[column.detailKey] = value(c[column.detailKey]);
    }
    if (!('sector' in cells)) cells.sector = value(c.sector); // W8's 1884 px column reads it
    const pool = from === 'turnaround_pool';
    if (from === 'turnaround' && 'status' in cells && cells.status === null) cells.status = 'Selected';
    if (pool && 'status' in cells) {
      cells.status = 'Pool';
      cells._reasons = strings(c.reasons).map((r) => TURN_WHY[r] ?? r).join(', ') || null;
    }
    const partial = MARKS.filter(([flag, key]) => c[flag] && key in cells).map(([, key]) => key);
    const age = periodAge(c, nowMs);
    cells._age = newerQuarter(c) ?? (age === '' ? null : age);
    cells._adr = c.adr ? '⚠ ADR' : null;
    // #2175 M5: on an "FY EBITDA" card the scan's `fcf_margin` is the EBITDA margin that stood in: not an FCF margin.
    if ('fcf_margin' in cells && String(c.ro40_basis ?? '').includes('EBITDA')) cells.fcf_margin = null;
    if (c.commodity) cells.commodity = COMMODITY;
    const gates = c.gates as Record<string, Gate> | undefined;
    for (const k of GATES) {
      if (!gates) continue;
      cells[`gate.${k}`] = ruleState(c, k);
      cells[`score.${k}`] = value(gates[k]?.score);
      cells[`verdict.${k}`] = gateVerdict(gates[k]);
    }
    const ticker = typeof c.ticker === 'string' ? c.ticker : null;
    return {
      id: ticker ?? `row-${index}`,
      symbol: ticker ?? undefined,
      cells,
      ...(partial.length ? { partial } : {}),
      ...(pool ? { muted: true } : {}),
    };
  });
}

function strings(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [];
}

/** One payload row's filter fields (step 4, `filters.ts`): what v1's filter bar and rule chips read of a row. */
export function factOf(c: Payload): FilterRow {
  const ed = c.earnings_date;
  return {
    ticker: typeof c.ticker === 'string' ? c.ticker : '',
    name: typeof c.name === 'string' ? c.name : '',
    index: strings(c.index),
    market_cap: num(c.market_cap),
    gics: Array.isArray(c.gics) ? strings(c.gics) : undefined,
    sector: typeof c.sector === 'string' ? c.sector : undefined,
    industry: typeof c.industry === 'string' ? c.industry : undefined,
    theme_ids: strings(c.theme_ids),
    earnings_date: typeof ed === 'number' || typeof ed === 'string' ? ed : null,
    rules: { rule_of_40: ruleState(c, 'rule_of_40'), quality: ruleState(c, 'quality'), momentum: ruleState(c, 'momentum') },
  };
}

/** Each table row's filter fields, by the row's id (`rowsFor`'s: the ticker, else `row-<n>`). */
export function factsFor(body: TableBody, data: unknown): Record<string, FilterRow> {
  const list = body.rowsFrom === undefined ? null : (data as Payload | null)?.[body.rowsFrom];
  const out: Record<string, FilterRow> = {};
  if (Array.isArray(list))
    (list as Payload[]).forEach((c, index) => {
      out[typeof c.ticker === 'string' ? c.ticker : `row-${index}`] = factOf(c);
    });
  return out;
}

export type ScreenerView = {
  title: string;
  scope: string;
  source: string;
  /** The head part's key (`fund-head`): the filter meta and the scanned universe's size. */
  head?: string;
  panels: PanelSpec[];
  /** Per table panel id, its rows' filter fields by row id. */
  facts: Record<string, Record<string, FilterRow>>;
  /** Per table panel id, what the detail rail reads of each row (W14), by row id. */
  rails: Record<string, Record<string, Payload>>;
  /** Per table panel id, the muted pool rows (Turnaround, W16). */
  pools: Record<string, Row[]>;
};

// The payload keys the detail rail reads; the rest of a row stays in the worker (R6).
const RAIL_KEYS = ['ticker', 'period', 'quality_basis', 'quality_period_end', 'anchor_period_end', 'gates', 'statements',
  'corporate_event', 'audit', 'sector', 'index', 'distorted', 'old_period', 'rev_growth_ttm', 'roic', 'latest_quarter_end', 'fy_reason'];

/** A column whose cells carry a W17 mark gets a `*` in its header. */
function starred(columns: ColumnSpec[], rows: Row[]): ColumnSpec[] {
  const marked = new Set(rows.flatMap((r) => r.partial ?? []));
  return columns.map((c) => (marked.has(c.key) ? { ...c, label: `${c.label} *` } : c));
}

/** The envelope version this page reads (`board/envelope.ts`); the APK refuses any other in `parseScreener`. */
export const SCHEMA_VERSION = 1;

/** Why an envelope must not be drawn, as the did-not-load detail; null when its version is the one this page reads. */
export function versionProblem(envelope: { schema_version?: unknown }, board: string): string | null {
  if (envelope.schema_version === SCHEMA_VERSION) return null;
  return `${board} sent envelope schema_version ${String(envelope.schema_version)}; this page reads ${SCHEMA_VERSION}`;
}

/** The worker's `select` for a screener board: the layout's table panels with their rows filled in. */
export function selectScreener(envelope: { layout?: Layout | null; data?: unknown }, nowMs: number): ScreenerView | null {
  const layout = envelope.layout;
  if (!layout) return null;
  const facts: ScreenerView['facts'] = {};
  const rails: ScreenerView['rails'] = {};
  const pools: ScreenerView['pools'] = {};
  const panels = layout.panels.map((panel) => {
    if (panel.body.kind !== 'table') return panel;
    const body = { ...panel.body, columns: columnsFor(panel.body) };
    const rows = rowsFor(body, envelope.data, nowMs);
    facts[panel.id] = factsFor(panel.body, envelope.data);
    if (body.rowsFrom === 'turnaround') pools[panel.id] = rowsFor(body, envelope.data, nowMs, 'turnaround_pool');
    rails[panel.id] = {};
    // A pool row opens the rail too (W16), so its payload row is read as the list's are.
    const lists: Array<[string | undefined, Row[]]> = [[body.rowsFrom, rows], ...(pools[panel.id] ? [['turnaround_pool', pools[panel.id]] as [string, Row[]]] : [])];
    for (const [from, drawn] of lists) {
      const list = (envelope.data as Payload | null)?.[from ?? ''];
      if (Array.isArray(list))
        (list as Payload[]).forEach((c, index) => {
          rails[panel.id][drawn[index]?.id ?? `row-${index}`] = Object.fromEntries(RAIL_KEYS.filter((k) => k in c).map((k) => [k, c[k]]));
        });
    }
    return { ...panel, body: { ...body, columns: starred(body.columns, rows), rows } };
  });
  return { title: layout.title, scope: layout.scope, source: layout.source, head: layout.head, panels, facts, rails, pools };
}

export type CoverageRow = { gate: string; id: string; label: string; threshold: string; pass: number; fail: number; unknown: number };

export type RuleOut = { id?: unknown; label?: unknown; threshold?: unknown; actual?: unknown; passed?: boolean | null };

function gateRules(c: Payload, gate: GateKey): RuleOut[] {
  return ((((c.gates ?? {}) as Record<string, Gate | undefined>)[gate]?.rules ?? []) as RuleOut[]);
}

/** The Rules section (avo 10 Dec 2026, "put this table on a second tab"): per sub-rule, how many cards passed, failed
 * or could not be judged (an input missing or set aside), over the rail rows of the main list; and per rule, the cards
 * it passed. Keyed by the rule's id: the scan writes a card's own label (FY or TTM basis), so a label splits a rule. */
export function rulesCoverage(
  rails: Record<string, Payload>,
  at: Record<string, number> = SLIDER_START,
  start: Record<string, number> = SLIDER_START,
): { rows: CoverageRow[]; passed: Array<{ gate: string; count: number }> } {
  // avo 12 Dec 2026 ("bunların da slider ile olması gerekiyordu"): a sub-rule whose slider moved is judged at the
  // slider's threshold (`clears`); growth and ROIC are one rule. A gate with a moved rule passes when every rule is
  // known and passed (`screeners._counted`); a gate with none of its rules moved keeps the scan's own verdict.
  const byId = Object.fromEntries(SLIDERS.map((s) => [s.id, s]));
  const moved = new Set(movedSliders(at, start));
  const judge = new Map<string, (c: Payload) => boolean | null>();
  for (const s of SLIDERS) {
    if (!moved.has(s.id) || judge.has(s.ruleId)) continue;
    const pair = s.ruleId === 'growth_or_roic';
    const main = pair ? byId.growth : s;
    const other = pair ? { slider: byId.roic, t: at.roic } : undefined;
    judge.set(s.ruleId, (c) => clears(c, main, at[main.id], other)?.pass ?? null);
  }
  const rows = new Map<string, CoverageRow>();
  const passed = new Map<string, { gate: string; count: number }>();
  for (const k of GATES) passed.set(k, { gate: GATE_NAMES[k], count: 0 });
  for (const c of Object.values(rails)) {
    const gates = (c.gates ?? {}) as Record<string, Gate | undefined>;
    for (const k of GATES) {
      const g = gates[k];
      if (!g) continue;
      const rules = gateRules(c, k);
      let every = rules.length > 0;
      let gateMoved = false;
      for (const r of rules) {
        const key = `${k}|${String(r.id ?? r.label ?? '')}`;
        const j = judge.get(String(r.id));
        // A moved rule is judged at the slider, so the scan's threshold text would be wrong as its tooltip.
        const row = rows.get(key) ?? { gate: GATE_NAMES[k], id: String(r.id ?? ''), label: RULE_NAMES[String(r.id)] ?? String(r.label ?? ''), threshold: j ? '' : String(r.threshold ?? ''), pass: 0, fail: 0, unknown: 0 };
        if (j !== undefined) gateMoved = true;
        const p = j !== undefined ? j(c) : r.passed === true || r.passed === false ? r.passed : null;
        if (p === true) row.pass += 1;
        else if (p === false) row.fail += 1;
        else row.unknown += 1;
        if (p !== true) every = false;
        rows.set(key, row);
      }
      if (gateMoved ? every : gateVerdict(g) === 'PASS') passed.get(k)!.count += 1;
    }
  }
  return { rows: [...rows.values()], passed: [...passed.values()] };
}

const GATE_NAMES: Record<GateKey, string> = { rule_of_40: 'Rule of 40', quality: 'Quality', momentum: 'Momentum' };
/** One name per rule id, whatever basis a card's own label names. */
const RULE_NAMES: Record<string, string> = {
  ro40: 'Revenue growth + FCF margin',
  // No numbers here: the row's threshold column is the scan's own, which a saved setting moves (live-funnel PR 5).
  growth_or_roic: 'Growth or ROIC',
  gross_margin: 'Gross margin',
  net_debt_ebitda: 'Net debt / EBITDA',
  near_52w_high: 'Near the 52-week high',
  rs_6m: '6-month RS vs SPY',
  above_200d: 'Price above the 200-day MA',
};

/** One threshold slider of the Rules section (avo 10 Dec 2026: "design these as sliders, and show how many stocks
 * each covers"). `rule` is the scan's sub-rule it moves; `value` reads the number the threshold applies to. */
export type Slider = {
  id: string;
  rule: string;
  label: string;
  min: number;
  max: number;
  step: number;
  start: number;
  unit: 'pct' | 'pts' | 'x';
  gate: GateKey;
  ruleId: string;
  value: (c: Payload, r: RuleOut) => number | null;
  pass: (v: number, t: number) => boolean;
};

const atLeast = (v: number, t: number) => v >= t;
const actual = (_c: Payload, r: RuleOut) => num(r.actual);
/** The card's growth, unless the scan set it aside (`screeners.data_mark`: beyond ±200%, or a revenue under $10M), so a
 * distorted growth never decides the rule on a slider either (Grok round 1: CRMD's 617% passed at any ROIC).
 * shortcut: the micro-revenue case is read off the scan's label note, as `ttm_revenue` is not on the card; ship a flag
 * from the scan if that note's wording changes. */
const growth = (c: Payload, r: RuleOut) => {
  const g = num(c.rev_growth_ttm);
  return g === null || Math.abs(g) > 2 || /distorted, unknown/.test(String(r.label ?? '')) ? null : g;
};

/** The scan's thresholds as sliders, each starting at the value the scan used (`module_fundamentals` gates). Quality's
 * "growth or ROIC" rule has two inputs, so two sliders; the price-above-200-day rule is yes/no and has none. */
export const SLIDERS: readonly Slider[] = [
  { id: 'ro40', rule: 'Rule of 40', label: 'Revenue growth + FCF margin', min: 0, max: 200, step: 5, start: 40, unit: 'pts', gate: 'rule_of_40', ruleId: 'ro40', value: actual, pass: atLeast },
  { id: 'growth', rule: 'Quality', label: 'Growth (or ROIC)', min: 0, max: 2, step: 0.05, start: 0.2, unit: 'pct', gate: 'quality', ruleId: 'growth_or_roic', value: growth, pass: atLeast },
  { id: 'roic', rule: 'Quality', label: 'ROIC (or growth)', min: 0, max: 2, step: 0.01, start: 0.15, unit: 'pct', gate: 'quality', ruleId: 'growth_or_roic', value: (c) => num(c.roic), pass: atLeast },
  { id: 'gross_margin', rule: 'Quality', label: 'Gross margin', min: 0, max: 1, step: 0.05, start: 0.3, unit: 'pct', gate: 'quality', ruleId: 'gross_margin', value: actual, pass: atLeast },
  { id: 'net_debt_ebitda', rule: 'Quality', label: 'Net debt / EBITDA below', min: 0, max: 10, step: 0.5, start: 3, unit: 'x', gate: 'quality', ruleId: 'net_debt_ebitda', value: actual, pass: (v, t) => v < t },
  { id: 'near_52w_high', rule: 'Momentum', label: 'Share of 52-week high', min: 0.5, max: 1, step: 0.05, start: 0.75, unit: 'pct', gate: 'momentum', ruleId: 'near_52w_high', value: actual, pass: atLeast },
  { id: 'rs_6m', rule: 'Momentum', label: '6-month return vs SPY', min: -0.5, max: 2, step: 0.05, start: 0, unit: 'pct', gate: 'momentum', ruleId: 'rs_6m', value: actual, pass: (v, t) => v > t },
];

/** How many cards clear a slider at `t`, of the cards the scan judged on that rule. A rule the scan could not judge
 * (an input missing, or a value it set aside, such as a distorted growth) stays unknown at every threshold; a judged
 * rule with no number (the scan's "Net cash") keeps the scan's verdict and is counted as `fixed`. Growth and ROIC are one rule: a card clears it
 * when either clears its own slider (`other` carries the second threshold). */
export function covers(cards: readonly Payload[], s: Slider, t: number, other?: { slider: Slider; t: number }): { pass: number; data: number; fixed: number } {
  let pass = 0;
  let data = 0;
  let fixed = 0;
  for (const c of cards) {
    const v = clears(c, s, t, other);
    if (v === null) continue;
    data += 1;
    if (v.fixed) fixed += 1;
    if (v.pass) pass += 1;
  }
  return { pass, data, fixed };
}

/** One card against one slider: null when the scan left the rule unknown, else whether it clears `t` and whether its
 * verdict is `fixed` (no number, so the scan's own verdict at every threshold). */
export function clears(c: Payload, s: Slider, t: number, other?: { slider: Slider; t: number }): { pass: boolean; fixed: boolean } | null {
  const r = gateRules(c, s.gate).find((x) => x.id === s.ruleId);
  if (r === undefined || (r.passed !== true && r.passed !== false)) return null;
  const v = s.value(c, r);
  const w = other === undefined ? null : other.slider.value(c, r);
  if (v === null && w === null) return { pass: r.passed, fixed: true };
  return { pass: (v !== null && s.pass(v, t)) || (other !== undefined && w !== null && other.slider.pass(w, other.t)), fixed: false };
}

/** The sliders avo moved off the scan's own value (avo 11 Dec 2026: "slider değişince ne oluyor görebileyim"). */
export function movedSliders(at: Record<string, number>, start: Record<string, number> = SLIDER_START): string[] {
  return SLIDERS.filter((s) => at[s.id] !== start[s.id]).map((s) => s.id);
}

/** Whether a card stays in the list at the thresholds `at`: it must clear every moved slider; a rule the scan left
 * unknown is not shown to clear it. Growth and ROIC are one rule, so moving either tests the pair once. */
export function keepsAt(c: Payload, at: Record<string, number>, start: Record<string, number> = SLIDER_START): boolean {
  const byId = Object.fromEntries(SLIDERS.map((s) => [s.id, s]));
  const moved = new Set(movedSliders(at, start));
  if (moved.has('roic')) moved.add('growth');
  moved.delete('roic');
  for (const id of moved) {
    const other = id === 'growth' ? { slider: byId.roic, t: at.roic } : undefined;
    if (clears(c, byId[id], at[id], other)?.pass !== true) return false;
  }
  return true;
}

export const SLIDER_START: Readonly<Record<string, number>> = Object.fromEntries(SLIDERS.map((s) => [s.id, s.start]));

/** Slider id -> the scan setting it saves to (`core/board_settings.FUND_THRESHOLDS`). The 52-week slider shows the share
 * of the high, the setting holds the distance under it (`DIST_52W_MAX` = 1 - share). */
export const SLIDER_KEYS: Readonly<Record<string, string>> = {
  ro40: 'RO40_MIN', growth: 'GROWTH_MIN', roic: 'ROIC_MIN', gross_margin: 'GM_MIN', net_debt_ebitda: 'ND_EBITDA_MAX',
  near_52w_high: 'DIST_52W_MAX', rs_6m: 'RS_6M_MIN',
};
const flip = (id: string, v: number) => (id === 'near_52w_high' ? Math.round((1 - v) * 1000) / 1000 : Math.round(v * 1000) / 1000);

/** The sliders at the thresholds a scan ran with (`fund-head.thresholds`, config scale); a missing key keeps the
 * config default, so an older payload starts where it always did. */
export function slidersFrom(values: unknown): Record<string, number> {
  const v = (values ?? {}) as Record<string, unknown>;
  const out: Record<string, number> = { ...SLIDER_START };
  for (const s of SLIDERS) {
    const x = v[SLIDER_KEYS[s.id]];
    if (typeof x === 'number' && Number.isFinite(x)) out[s.id] = flip(s.id, x);
  }
  return out;
}

/** The sliders as the settings they save to, on the config scale and the settings' 3-decimal grid. */
export function keysFrom(at: Record<string, number>): Record<string, number> {
  return Object.fromEntries(SLIDERS.map((s) => [SLIDER_KEYS[s.id], flip(s.id, at[s.id])]));
}

/** The `fund-matrix` part (`module_fundamentals/matrix.py`): every scanned name's rule inputs, in column form. A state is
 * `v` (compare `a` with the threshold), `P`/`F` (a fixed pass or fail), `n` (no input) or `a` (set aside by the scan at
 * any threshold). `exit` is the scan's verdict: `k` card, `m` Momentum only, `j` not judged, `n` passed nothing. */
export type MatrixColumn = { s: string; a?: Array<number | null> };
export type FundMatrix = {
  n: number;
  tickers: string[];
  exit: string;
  rules: Record<string, MatrixColumn>;
  rev_growth_ttm: MatrixColumn;
  roic: MatrixColumn;
};
export type Exit = 'k' | 'm' | 'j' | 'n';
export const EXITS: ReadonlyArray<{ key: Exit; label: string }> = [
  { key: 'k', label: 'Cards' },
  { key: 'm', label: 'Momentum only' },
  { key: 'j', label: 'Not judged' },
  { key: 'n', label: 'Passed nothing' },
];
/** The matrix's rules in the funnel's order, each with the sliders that move it (none for the 200-day rule). */
export const MATRIX_RULES: ReadonlyArray<{ id: string; label: string; sliders: string[] }> = [
  { id: 'ro40', label: 'Revenue growth + FCF margin', sliders: ['ro40'] },
  { id: 'growth_or_roic', label: 'Growth or ROIC', sliders: ['growth', 'roic'] },
  { id: 'gross_margin', label: 'Gross margin', sliders: ['gross_margin'] },
  { id: 'net_debt_ebitda', label: 'Net debt / EBITDA', sliders: ['net_debt_ebitda'] },
  { id: 'near_52w_high', label: 'Share of 52-week high', sliders: ['near_52w_high'] },
  { id: 'rs_6m', label: '6-month return vs SPY', sliders: ['rs_6m'] },
  { id: 'above_200d', label: 'Price above the 200-day MA', sliders: [] },
];

type Tri = boolean | null;
const SLIDER_BY_ID: Readonly<Record<string, Slider>> = Object.fromEntries(SLIDERS.map((s) => [s.id, s]));

function judge(c: MatrixColumn | undefined, i: number, slider: string | null, at: Record<string, number>): Tri {
  const s = c?.s[i];
  if (s === 'P') return true;
  if (s === 'F') return false;
  if (s !== 'v' || slider === null) return null;
  const v = c?.a?.[i];
  return typeof v === 'number' ? SLIDER_BY_ID[slider].pass(v, at[slider]) : null;
}
/** `tri.either`: true when any is true, false when both are false, else unknown. */
const either = (a: Tri, b: Tri): Tri => (a === true || b === true ? true : a === false && b === false ? false : null);

/** Every rule of name `i` at the thresholds `at`, as `screeners.evaluate_*` would judge it. */
export function rulesAt(m: FundMatrix, i: number, at: Record<string, number>): Record<string, Tri> {
  return {
    ro40: judge(m.rules.ro40, i, 'ro40', at),
    growth_or_roic: either(judge(m.rev_growth_ttm, i, 'growth', at), judge(m.roic, i, 'roic', at)),
    gross_margin: judge(m.rules.gross_margin, i, 'gross_margin', at),
    net_debt_ebitda: judge(m.rules.net_debt_ebitda, i, 'net_debt_ebitda', at),
    near_52w_high: judge(m.rules.near_52w_high, i, 'near_52w_high', at),
    rs_6m: judge(m.rules.rs_6m, i, 'rs_6m', at),
    above_200d: judge(m.rules.above_200d, i, null, at),
  };
}

/** Where name `i` leaves the scan at `at`: a port of `pipeline.build_payload`. A card needs the Rule of 40 or Quality
 * 3/3 (Momentum confirms, never admits alone); a name that passes nothing is "not judged" when the Rule of 40 or
 * Quality has no failed rule. */
export function exitAt(m: FundMatrix, i: number, at: Record<string, number>): Exit {
  const r = rulesAt(m, i, at);
  const quality = [r.growth_or_roic, r.gross_margin, r.net_debt_ebitda];
  const ro40 = r.ro40 === true;
  const q = quality.every((x) => x === true);
  const mo = r.near_52w_high === true && r.rs_6m === true && r.above_200d === true;
  if (ro40 || q) return 'k';
  if (mo) return 'm';
  return r.ro40 !== false || !quality.includes(false) ? 'j' : 'n';
}

/** The funnel at `at`: per rule pass / fail / no input / set aside over every scanned name, the four exits (they sum
 * to `n`), and the tickers that would be cards. */
export function funnelAt(m: FundMatrix, at: Record<string, number>) {
  const rules: Record<string, { pass: number; fail: number; none: number; aside: number }> = {};
  for (const r of MATRIX_RULES) rules[r.id] = { pass: 0, fail: 0, none: 0, aside: 0 };
  const exits: Record<Exit, number> = { k: 0, m: 0, j: 0, n: 0 };
  const cards = new Set<string>();
  const aside = (c: MatrixColumn | undefined, i: number) => c?.s[i] === 'a';
  for (let i = 0; i < m.n; i += 1) {
    const r = rulesAt(m, i, at);
    for (const { id } of MATRIX_RULES) {
      const row = rules[id];
      if (r[id] === true) row.pass += 1;
      else if (r[id] === false) row.fail += 1;
      else if (id === 'growth_or_roic' ? aside(m.rev_growth_ttm, i) || aside(m.roic, i) : aside(m.rules[id], i)) row.aside += 1;
      else row.none += 1;
    }
    const e = exitAt(m, i, at);
    exits[e] += 1;
    if (e === 'k') cards.add(m.tickers[i]);
  }
  return { rules, exits, cards };
}
export type Funnel = ReturnType<typeof funnelAt>;

/** The part, or null when it is malformed or does not reproduce the scan's own exits at the scan's thresholds (a
 * config change the page does not know yet): the funnel then shows its did-not-load state. */
export function matrixChecked(part: unknown, start: Record<string, number> = SLIDER_START): FundMatrix | null {
  const m = part as FundMatrix | null;
  if (!m || typeof m.n !== 'number' || !Array.isArray(m.tickers) || typeof m.exit !== 'string' || !m.rules) return null;
  if (m.tickers.length !== m.n || m.exit.length !== m.n) return null;
  for (let i = 0; i < m.n; i += 1) if (exitAt(m, i, start) !== m.exit[i]) return null;
  return m;
}
