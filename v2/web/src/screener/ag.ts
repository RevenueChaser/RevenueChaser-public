/** Asymmetric Growth's side of the screener kit without React (`kit.ts`; claude-coordinator Asymmetric Growth plan,
 * PR B): the cards out of the packed envelope, v1's recount of the points at the reader's thresholds, and the page's
 * texts and figures as pure functions. The parts are `AgParts.tsx`.
 *
 * Every rule and sentence is v1's (`module_asymmetric_growth/report.py`: `rcAgCards`, `evalSub`, `rescore`, `cardHtml`
 * and the functions it calls), ported with the markup taken out. A missing value is "—" (contract §11) where v1
 * printed "N/A".
 */
import type { ColumnSpec, PriceCell, Row, Value } from '../board/envelope';
import { providerHealth } from '../board/health';
import type { DataKit, Payload, WideColumn } from './kit';
import { DISCLAIMER, int, obj, whenText, type ScanTile } from './scan';
import { fmtPct, num, pts, screenerText, SECTOR_COLUMN, strings, usd } from './select';
import { MISSING } from '../format/format';

const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

// ── The three signals and their nine rules ──
export const SIGNALS = ['growth', 'survival', 'momentum'] as const;
/** Each signal's rules, in the scan's order (`engine.py`); a card's `inputs` follow the nine. */
export const RULES = [
  ['rev_growth', 'accelerating', 'gross_margin'],
  ['fcf', 'net_debt_assets', 'runway'],
  ['dist_52w', 'vol_ratio', 'above_sma50'],
] as const;
const SIGNAL_NAMES: Record<string, string> = { growth: 'Accelerated Growth', survival: 'Survival / Runway', momentum: 'Momentum / Volume' };
export const signalName = (key: string, head: Payload | null) => String(obj(head?.signal_names)[key] ?? SIGNAL_NAMES[key]);
/** The rules a tick box switches off; a switched-off rule passes, also without a figure (v1). */
export const TOGGLES = [
  { id: 'accelerating', label: 'Accelerating growth' },
  { id: 'fcf', label: 'FCF > 0 required' },
  { id: 'above_sma50', label: 'Price > 50d MA required' },
] as const;
export type Slider = { id: string; label: string; max: number; step: number; scale: number };
/** v1's eight sliders: `max` and `step` are the track's own numbers, a threshold is the track's divided by `scale`. */
export const SLIDERS: readonly Slider[] = [
  { id: 'rev_growth', label: 'Revenue growth ≥', max: 100, step: 5, scale: 100 },
  { id: 'gross_margin', label: 'Gross margin ≥', max: 100, step: 5, scale: 100 },
  { id: 'net_debt_assets', label: 'Net debt / assets ≤', max: 100, step: 5, scale: 100 },
  { id: 'runway', label: 'Cash runway ≥', max: 10, step: 0.5, scale: 1 },
  { id: 'dist_52w', label: '52w proximity ≤', max: 100, step: 5, scale: 100 },
  { id: 'vol_ratio', label: 'Volume ratio ≥', max: 5, step: 0.1, scale: 1 },
  { id: 'rd_intensity', label: 'R&D / revenue ≥', max: 50, step: 5, scale: 100 },
  { id: 'dilution', label: 'Dilution warn >', max: 200, step: 5, scale: 100 },
];

/** By rule: a slider's threshold, or 1 / 0 for a tick box (a saved view keeps numbers only). */
export type Thresholds = Record<string, number>;

/** The scan's thresholds (`ag-head.thresholds`); null while the head is not in, or when one is missing. */
export function thresholdsFrom(head: Payload | null): Thresholds | null {
  const at = obj(head?.thresholds);
  const out: Thresholds = {};
  for (const { id } of [...SLIDERS, ...TOGGLES]) {
    const v = typeof at[id] === 'boolean' ? Number(at[id]) : num(at[id]);
    if (v === null) return null;
    out[id] = v;
  }
  return out;
}

/** v1 `fmtThr`. */
export function thresholdText(id: string, v: number): string {
  if (id === 'runway') return `${v}y`;
  if (id === 'vol_ratio') return `${v.toFixed(1)}×`;
  return `${(v * 100).toFixed(0)}%`;
}
/** The track's number for a threshold: 0.55 is 55, not 55.00000000000001. */
export const trackValue = (s: Slider, v: number) => Math.round(v * s.scale * 1e6) / 1e6;

/** One rule's input: its figure; for the growth pair and the 50-day rule the scan's own yes or no; null where a figure
 * is missing; `'aside'` where the scan set the rule aside (a runway nobody needs, a growth it distrusts). */
type Input = number | boolean | null | 'aside';

function inputOf(sub: Payload): Input {
  if (sub.not_needed || sub.suspicious) return 'aside';
  const v = sub.value;
  if (sub.op === 'pair') return Array.isArray(v) && num(v[0]) !== null && num(v[1]) !== null ? (v[0] as number) > (v[1] as number) : null;
  if (sub.op === 'bool') return v === null || v === undefined ? null : v === true;
  return num(v);
}

/** v1 `evalSub`, in its order: true, false, or null for unknown. */
function judge(id: string, v: Input, t: Thresholds): boolean | null {
  if (v === 'aside') return null;
  if (TOGGLES.some((x) => x.id === id)) {
    if (t[id] === 0) return true;
    return typeof v === 'number' ? v > 0 : v;
  }
  if (typeof v !== 'number') return null;
  return id === 'net_debt_assets' || id === 'dist_52w' ? v <= t[id] : v >= t[id];
}

export type Score = {
  /** Per signal: the rules passed, the rules known, and the rules the scan counted. */
  passed: number[];
  known: number[];
  total: number[];
  points: number;
  of: number;
  breakthrough: boolean;
};

/** v1 `rescore`: the card's points at the thresholds `t`; the scan's own counts while `t` is not known. */
export function score(c: Payload, t: Thresholds | null): Score {
  const inputs = list(c.inputs) as Array<Input | undefined>;
  const total = list(c.totals) as number[];
  const verdicts = RULES.map((rules, g) =>
    rules.flatMap((id, i) => {
      const v = inputs[g * 3 + i];
      return v === undefined ? [] : [t === null ? (v === null || v === 'aside' ? null : true) : judge(id, v, t)];
    }),
  );
  const passed = t === null ? (list(c.stored) as number[]) : verdicts.map((vs) => vs.filter((v) => v === true).length);
  const sum = (ns: number[]) => ns.reduce((a, b) => a + b, 0);
  const rd = num(c.rd_intensity);
  return {
    passed,
    known: verdicts.map((vs) => vs.filter((v) => v !== null).length),
    total,
    points: sum(passed),
    of: sum(total),
    breakthrough: t !== null && rd !== null && rd >= t.rd_intensity,
  };
}

/** The cells that follow the thresholds, by column. */
function scoreCells(s: Score): Row['cells'] {
  return {
    total_points: s.points,
    'of.total_points': s.of,
    ...Object.fromEntries(SIGNALS.flatMap((key, g) => [[key, s.passed[g]], [`of.${key}`, s.total[g]]])),
  };
}
export function rescored(row: Row, s: Score | undefined): Row {
  return s === undefined ? row : { ...row, cells: { ...row.cells, ...scoreCells(s) } };
}

// ── The cards out of the envelope ──
/** Whether a rule's code in `signals[1]` was written with its own value, the card's field, or the card's field and
 * last year's (`report.py` `_PASS_CODE`). */
const OWN = 'tfn';
const COPIED = 'TFN';

/** One packed card's signals, as `report.unpack_cards` restores them. */
function signalsOf(packed: unknown, card: Payload, shapes: unknown[], copies: Payload): Payload[] {
  const [shape, codes, ...values] = list(packed);
  let at = 0;
  let next = 0;
  return list(shapes[shape as number]).map(obj).map((g) => ({
    key: g.key,
    total: g.total,
    subs: list(g.subs).map(obj).map((r) => {
      const rule = obj(r.rule);
      const code = String(codes).charAt(at++);
      const field = card[String(copies[String(rule.param)])];
      const v = OWN.includes(code) ? values[next++] : COPIED.includes(code) ? field : [field, values[next++]];
      const sub: Payload = { ...rule, value: v, passed: 'tTx'.includes(code) ? true : 'nNz'.includes(code) ? null : false };
      for (const k of strings(r.optional)) sub[k] = values[next++];
      return sub;
    }),
  }));
}

/** The card with what the recount reads in place of `signals`: 3,773 cards cross from the worker, so no sentence of a
 * rule goes along. */
function compact(card: Payload): Payload {
  const { signals, ...rest } = card;
  const groups = list(signals).map(obj);
  const inputs: Array<Input | undefined> = [];
  const totals: number[] = [];
  const stored: number[] = [];
  SIGNALS.forEach((key, g) => {
    const group = obj(groups.find((x) => x.key === key));
    const subs = list(group.subs).map(obj);
    RULES[g].forEach((id, i) => {
      const sub = subs.find((x) => x.param === id);
      inputs[g * 3 + i] = sub === undefined ? undefined : inputOf(sub);
    });
    totals.push(int(group.total));
    stored.push(subs.filter((x) => x.passed === true).length);
  });
  return { ...rest, inputs, totals, stored };
}

/** The market cap filter's Mega band: a smaller company has no Hiring tile (#1866). */
const MEGA = 200e9;

/** The envelope's packed cards as rows (`v2_split.py`: `columns[j][i]` is card `i`'s `keys[j]`, a card of another shape
 * stands whole in `odd`). `hiring` is on a mega cap only, and only when the store holds the counts: the company's
 * entry, or null. */
export function unpackCards(data: unknown): Payload {
  const P = obj(data);
  const keys = list(P.keys).map(String);
  const columns = list(P.columns).map(list);
  const [vocab, odd, copies] = [obj(P.vocab), obj(P.odd), obj(P.signal_copies)];
  const words = keys.map((k) => (Array.isArray(vocab[k]) ? (vocab[k] as unknown[]) : null));
  const at = keys.indexOf('signals');
  const hiring = P.hiring ? obj(P.hiring) : null;
  const rows = Array.from({ length: columns[0]?.length ?? 0 }, (_, i) => {
    let card = odd[String(i)] === undefined ? null : obj(odd[String(i)]);
    if (card === null) {
      card = {};
      for (let j = 0; j < keys.length; j++) if (j !== at) card[keys[j]] = words[j] === null ? columns[j][i] : words[j]![columns[j][i] as number];
      if (at >= 0) card.signals = signalsOf(columns[at][i], card, list(P.signal_shapes), copies);
    }
    const row = compact(card);
    return hiring !== null && (num(row.market_cap) ?? 0) >= MEGA ? { ...row, hiring: hiring[String(row.ticker)] ?? null } : row;
  });
  return { rows };
}

export const AG_DATA: DataKit = {
  unpack: unpackCards,
  moves: ['', ''], // v1 shows no 1D or 1W on this board, so the layout has no price stack
  detail: {},
  marks: [],
  railKeys: ['sector', 'industry', 'themes', 'index', 'tier', 'ps_ratio', 'rd_intensity', 'earnings_date',
    'flags', 'inputs', 'totals', 'stored', 'hiring', 'detail_part'],
  pools: {},
  rowCells: (c) => ({ ps_ratio: num(c.ps_ratio), rd_intensity: num(c.rd_intensity), ...scoreCells(score(c, null)) }),
  factOf: (c) => {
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
      rules: {},
    };
  },
};

// ── The two tab rows over the list ──
export const TIERS = ['Balanced + Strong', 'Balanced', 'Strong', 'No tier', 'ALL'] as const;
export const POINTS = ['ALL', '8-7', '6-5', '<5'] as const;
export const ALL_TIERS = TIERS.length - 1;

/** v1 `tierPass`: the tier is the scan's, the sliders never move it. `tier` is a place in `TIERS`. */
export function tierPass(c: Payload, tier: number): boolean {
  const strong = c.tier === 3 || c.tier === 2;
  return [strong, c.tier === 3, c.tier === 2, !strong, true][tier] ?? true;
}
/** v1 `pointBucket`, as a place in `POINTS`. */
export function pointsPass(points: number, at: number): boolean {
  return at === 0 || at === (points >= 7 ? 1 : points >= 5 ? 2 : 3);
}

/** What a reader set: only what differs from the board's own start, so a later scan's thresholds still come through. */
export type Choice = Record<string, number>;
/** A saved or typed set, kept only for what this board has. */
export function cleanChoice(raw: unknown): Choice {
  const out: Choice = {};
  const from = obj(raw);
  for (const { id } of SLIDERS) if (num(from[id]) !== null) out[id] = num(from[id])!;
  for (const { id } of TOGGLES) if (from[id] === 0 || from[id] === 1) out[id] = from[id] as number;
  if (Number.isInteger(from.tier) && TIERS[from.tier as number] !== undefined) out.tier = from.tier as number;
  if (Number.isInteger(from.points) && POINTS[from.points as number] !== undefined) out.points = from.points as number;
  return out;
}
/** The choice without what equals `start`; null when nothing is left. */
export function ownChoice(raw: unknown, start: Choice): Choice | null {
  const own = Object.entries(cleanChoice(raw)).filter(([id, v]) => v !== start[id]);
  return own.length ? Object.fromEntries(own) : null;
}
/** A saved screen's own thresholds and tabs in words. */
export function choiceText(raw: unknown): string[] {
  const { tier, points, ...thresholds } = cleanChoice(raw);
  return [
    ...(tier === undefined ? [] : [`Tier: ${TIERS[tier]}`]),
    ...(points === undefined ? [] : [`Points: ${POINTS[points]}`]),
    ...(Object.keys(thresholds).length ? ['Own thresholds'] : []),
  ];
}

// ── The table ──
export const SIGNAL_LETTER: Record<string, string> = { growth: 'G', survival: 'S', momentum: 'M' };
const TIER_NAMES: Record<number, string> = { 3: 'Balanced', 2: 'Strong' };
export const tierName = (v: unknown): string | null => TIER_NAMES[v as number] ?? null;

/** The columns 1884 px adds: the sector after the name, and the two figures v1's card has beside the table's. */
export const WIDE_COLUMNS: readonly WideColumn[] = [
  SECTOR_COLUMN,
  { key: 'ps_ratio', label: 'P/S', kind: 'number', precision: 2, after: 'gross_margin' },
  { key: 'rd_intensity', label: 'R&D / Rev', kind: 'percent', after: 'runway_years' },
];

/** v1's `runway`: 999 is the scan's word for a company that funds itself. */
function runwayText(v: number | null): string {
  return v === null ? MISSING : v >= 999 ? 'self-funded' : `${v.toFixed(1)}y`;
}
export function agText(column: ColumnSpec, v: Value | PriceCell): string {
  if (column.key === 'tier') return tierName(v) ?? MISSING;
  if (typeof v === 'number' && column.key === 'price') return `$${v.toFixed(2)}`;
  if (typeof v === 'number' && column.key === 'runway_years') return runwayText(v);
  return screenerText(column, v);
}
/** `6/8` in the points column and `G 2/3` in a signal's: what the cell draws, which is not the number it sorts by. */
export function drawn(column: ColumnSpec, row: Row): string | undefined {
  const of = row.cells[`of.${column.key}`];
  if (of === undefined) return undefined;
  const letter = SIGNAL_LETTER[column.key];
  return `${letter === undefined ? '' : `${letter} `}${String(row.cells[column.key])}/${String(of)}`;
}

// ── The detail rail ──
export const RAIL_SECTIONS = ['Identity', 'Metrics', 'Filings', 'Signals', 'Flags', 'Institutional'] as const;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** v1 `focusLabel`: the industry (or the sector) and the first theme. */
export function focusLabel(c: Payload): string {
  const base = String(c.industry || c.sector || '');
  return [base, strings(c.themes)[0] ?? ''].filter(Boolean).join('/');
}
/** v1 `fmtDate`: the reader's own day. */
export function earningsText(c: Payload): string | null {
  const sec = num(c.earnings_date);
  if (sec === null) return null;
  const d = new Date(sec * 1000);
  return `Earnings ${MONTHS[d.getMonth()]} ${d.getDate()}`;
}

const HIRING_TIP = 'Certified H-1B applications (US Department of Labor): applications, not hires';
/** v1 `hiringTile`: null where v1 draws none. */
export function hiring(c: Payload): { value: string; change: string | null; up: boolean; title: string } | null {
  if (c.hiring === undefined) return null;
  if (c.hiring === null) return { value: MISSING, change: null, up: true, title: `${HIRING_TIP}. None found for this company` };
  const h = obj(c.hiring);
  const [count, before] = [Number(h.count), num(h.before)];
  const change = before ? Math.round((count / before - 1) * 1000) / 10 : null;
  return {
    value: count.toLocaleString('en-US'),
    change: change === null ? null : `${pts(change)}%`,
    up: change === null || change >= 0,
    title: `${HIRING_TIP}. Four quarters to ${String(h.to)}, change against the same four quarters a year earlier. Not part of the score`,
  };
}

/** v1 `provHtml`: the filings the card read; null until the card's part is in. */
export function filings(d: Payload | null): string | null {
  if (d === null) return null;
  const pe = obj(d.period_ends);
  const rev = list(pe.revenue);
  const day = (v: unknown) => (v ? String(v) : 'n/a');
  const fy = (v: unknown) => (v === null || v === undefined ? 'FY n/a' : `FY${String(v)}`);
  const years = pe.basis === 'TTM' ? `TTM to ${day(rev[0])} vs TTM to ${day(rev[1])}` : `${fy(d.anchor_fy)} vs ${fy(d.prior_fy)}`;
  return (
    `${years} · revenue ${day(rev[0])} · ${day(rev[1])} · ${day(rev[2])} · balance sheet ${day(pe.balance_sheet)}` +
    ` · cash flow ${day(pe.cash_flow)} · price ${day(pe.price_bar)}`
  );
}

/** v1 `sigHtml`: a signal is ticked with two passes. */
export function signalLines(s: Score, head: Payload | null): Array<{ on: boolean; name: string; count: string }> {
  return SIGNALS.map((key, g) => ({
    on: s.passed[g] >= 2,
    name: signalName(key, head),
    count: `${s.passed[g]}/${s.total[g]}${s.known[g] === s.total[g] ? '' : ` of ${s.known[g]} known`}`,
  }));
}

export const NOT_COMPARABLE_TITLE = 'Financial Services and Real Estate are not compared on revenue, margin and free cash flow: no tier';
/** v1's badge, tag, warning and "Data checks" line. */
export function flagsOf(c: Payload, d: Payload | null, s: Score, t: Thresholds | null, head: Payload | null) {
  const flags = strings(c.flags);
  const texts = obj(head?.flag_text);
  const checks = flags.filter((f) => f !== 'sector_not_comparable').map((f) => String(texts[f] ?? f));
  const dilution = num(d?.dilution_yoy);
  return {
    notComparable: flags.includes('sector_not_comparable'),
    breakthrough: s.breakthrough,
    dilution: t !== null && dilution !== null && dilution > t.dilution ? `WARNING: High dilution (${fmtPct(dilution)} shares)` : null,
    checks: checks.length ? `Data checks: ${checks.join(' · ')}` : null,
  };
}

/** v1 `shares`: counts of shares, never dollars. */
export const shares = (v: unknown) => (num(v) === null ? MISSING : usd(num(v)!, ''));
/** v1 `instTable`; null while the card's part is not in, and for a company with no 13F holder count. */
export function institutional(d: Payload | null): { title: string | null; verdict: string; tone: 'pos' | 'neg' | 'amber'; rows: Array<[string, string]> } | null {
  if (d === null || num(d.inst_holders) === null) return null;
  const q = list(obj(d.period_ends).inst_13f);
  const n = (k: string) => num(d[k]) ?? 0;
  const holders = n('inst_new') - n('inst_exited');
  const flow = n('inst_buy_flow') - n('inst_sell_flow');
  const [verdict, tone] =
    holders > 0 && flow > 0 ? (['Accumulating', 'pos'] as const) : holders < 0 && flow < 0 ? (['Distributing', 'neg'] as const) : (['Mixed', 'amber'] as const);
  const [held, change] = [num(d.inst_ownership_pct), num(d.inst_shares_delta_pct)];
  return {
    title: q[0] ? `13F ${String(q[0])}` : null,
    verdict,
    tone,
    rows: [
      // Above 100% is a share base mismatch (a reverse split), not a holding to read.
      ['Held', held === null ? MISSING : held > 1 ? 'check: above 100% of shares out' : `${fmtPct(held)} of shares out`],
      ['Holders', String(d.inst_holders)],
      ['New / Exited', `+${n('inst_new')} / -${n('inst_exited')}`],
      ['Buy / Sell (shares)', `${shares(d.inst_buy_flow)} / ${shares(d.inst_sell_flow)}`],
      [`Shares QoQ${q[1] ? ` (vs ${String(q[1])})` : ''}`, change === null ? MISSING : `${pts(change * 100)}%`],
    ],
  };
}

// ── The SCAN strip, the problems and the fold ──
/** v1's eight tiles in v1's order, over every card, not over the filtered list. */
export function scanTiles(head: Payload | null, cards: readonly Payload[], scores: readonly Score[]): ScanTile[] {
  const tier = (n: number) => String(cards.filter((c) => c.tier === n).length);
  const points = (at: number) => String(scores.filter((s) => pointsPass(s.points, at)).length);
  const scored = head?.scored ? obj(head.scored) : null;
  return [
    scored !== null
      ? { label: 'Scored', value: String(scored.scored), comparison: `of ${String(scored.screened)} screened · ${String(scored.universe)} in universe` }
      : { label: 'Scanned Universe', value: head === null ? MISSING : String(num(head.universe_total) || int(obj(head.summary).scanned)), comparison: 'all market caps' },
    { label: 'Balanced', value: tier(3), comparison: '3 strong signals' },
    { label: 'Strong', value: tier(2), comparison: '2 strong signals' },
    { label: '8-7 pts', value: points(1), comparison: '7 points or more' },
    { label: '6-5 pts', value: points(2), comparison: '5-6 points' },
    { label: '<5 pts', value: points(3), comparison: '0-4 points' },
    { label: 'Themed', value: String(cards.filter((c) => strings(c.themes).length > 0).length), comparison: 'any pinned theme of the rotation map' },
    { label: 'Technological Breakthrough', value: thresholdsFrom(head) === null ? MISSING : String(scores.filter((s) => s.breakthrough).length), comparison: 'High R&D intensity' },
  ];
}

/** The amber lines: provider health and v1's QA line. */
export function problems(head: Payload | null): string[] {
  if (head === null) return [];
  const s = obj(head.summary);
  const health = providerHealth(head.provider_health);
  const errors = int(s.score_errors);
  const kinds = Object.entries(obj(s.score_error_types)).sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, v]) => `${k} x${String(v)}`).join(', ');
  return [
    ...(health === null ? [] : [health]),
    ...(errors ? [`QA: ${errors} ticker(s) could not be scored (${kinds}); see the log.`] : []),
  ];
}

type MethodRow = { section: string | null; signal: string; criteria: string };
export function methodology(head: Payload | null): MethodRow[] {
  return list(head?.methodology).map(obj).map((r) => ({
    section: r.section === null ? null : String(r.section ?? ''),
    signal: String(r.signal ?? ''),
    criteria: String(r.criteria ?? ''),
  }));
}

export const TITLE = 'Asymmetric Growth Hunter';
export const SUB_LINE = 'Asymmetric growth hunt: 3 signals (accelerated growth, survival, momentum)';
/** v1's status line: the last sync, and the session the prices are of. */
export function syncLine(head: Payload | null): string | null {
  if (head === null) return null;
  return [`Last sync: ${String(head.last_sync ?? '')} EOD`, ...(head.data_as_of ? [`Prices: session ${String(head.data_as_of)}`] : [])].join(' · ');
}

export const LOADING_CARDS_TEXT = 'Loading cards…';
export const NO_MATCH_TEXT = 'No companies could be scored from the stored data. Press Fetch to load the per-ticker inputs.';
export const NO_FILTER_MATCH_TEXT = 'No companies match the current filters.';
export const NO_RUN_TEXT = 'No Asymmetric Growth data yet. Click Refresh to generate it.';
export const cardsNotLoaded = (detail: string) => `The cards could not be loaded (${detail}). Press Refresh to rebuild the board.`;

export function agFooter(a: { shown: number; total: number; asof: string | null; nowMs: number; runId: string }): string {
  return (
    `${a.shown} of ${a.total} candidates · SEC EDGAR filings · daily bars and market caps (prices store) · SEC Form 13F · ` +
    `${whenText(a.asof, a.nowMs)} · build ${a.runId.slice(0, 8)} · ${DISCLAIMER}`
  );
}
