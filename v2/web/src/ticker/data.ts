/** The ticker page (#1238 step 10; claude-coordinator `repos/revenuechaser/_V2plan/plans/2026-12-24_2338_claude-a_v2-ticker-
 * page-plan.md`): what `/api/company/v2` answers (`app/company.py`), and each board's card as lines of text. A card's slice
 * is a piece of the board's own file in that file's shape, so every figure goes through the board's own reader and reads as
 * it does there; nothing is computed here but counts. Pure. */
import type { ChartBody, ColumnSpec, Row } from '../board/envelope';
import { moversText, plural, rText, type Head as CoHead } from '../comovement/data';
import type { Name as EarningsName, Page as EarningsPage } from '../earnings/data';
import { plainPage } from '../earnings/words';
import type { Answer as Financials } from '../financials/data';
import { asofText, compact, MISSING, num, pct, price as money } from '../format/format';
import { hasPremium, namesOf, textOf, type Summed } from '../leaps/data';
import { columnsOf as peerColumns, figureText, peersIn } from '../relatedness/data';
import { AG_DATA, agText, drawn, score, signalLines, SIGNALS, tierName, unpackCards } from '../screener/ag';
import { FUND_DATA, FUND_RULES, fundText, gateChip } from '../screener/fundSelect';
import type { DataKit, Payload } from '../screener/kit';
import { rowsFor } from '../screener/select';
import { gateBlocks, METHODS, SWING_DATA, swingText } from '../screener/swing';
import type { OwnList } from '../screener/watch';
import { detailIn, newestSettled, quarterLines, statsOf, type Head as SecHead } from '../sec13f/data';
import { filingLine, graphIn, unnamedNote, type Company as ChainCompany } from '../valuechain/data';
import { focalRelation, rankLinks } from '../valuechain/links';
import type { Months, Targets } from './history';

export type State = 'data' | 'absent' | 'no_file' | 'unread';
export type Board = {
  board: string; name: string; source: string; as_of: string | null; run_id: string | null; state: State;
  /** Why there is no slice; null with one. */
  words: string | null; slice: unknown;
};
export type Identity = {
  state: State; words: string | null; exchange?: string | null; sector?: string | null; industry?: string | null; index?: string[]; themes?: string[];
};
export const RETURNS = [['p1W', '1W'], ['p1M', '1M'], ['p3M', '3M'], ['p6M', '6M'], ['pYTD', 'YTD'], ['p1Y', '1Y'], ['p3Y', '3Y'], ['p5Y', '5Y']] as const;
export type Price = {
  state: State; words: string | null; last: number; session: string; prev: number | null; market_cap: number | null; cap_session: string | null;
  returns: Record<(typeof RETURNS)[number][0], number | null>;
  range52: { low: number; high: number; sessions: number };
  closes: { days: string[]; values: number[] };
  source: string;
};
/** The five counts of the newest stored month, from the best to the worst (`company.RATINGS`). */
export const RATINGS = [['strong_buy', 'Strong buy'], ['buy', 'Buy'], ['hold', 'Hold'], ['sell', 'Sell'], ['strong_sell', 'Strong sell']] as const;
export type Analysts = {
  state: State; words: string | null; month: string; as_of: string | null; source: string; counts: Record<(typeof RATINGS)[number][0], number>;
};
/** One insider's trades of one kind on one day, newest first (`core/ownership.py` `insider_trades`). */
export type InsiderTrade = {
  day: string; name: string; /** How many more filed it together. */ others: number; role: string; trade: string;
  /** A trade on the open market; null for a grant, an exercise, a gift and the like. */
  side: 'buy' | 'sale' | null; shares: number; price: number | null; value: number | null; notes: string[];
};
export type Insiders = { state: State; words: string | null; as_of: string | null; source: string; rows: InsiderTrade[] };
/** One figure and the day it is of; both null when it is not stored. */
export type Figure = { value: number | null; as_of: string | null };
/** What is sold short (`app/company.py` `_short`): every figure with its own day, because three sources bring them. */
export type Short = {
  state: State; words: string | null; as_of: string; source: string;
  figures: Record<'shares' | 'change' | 'days_to_cover' | 'borrow_fee' | 'fails', Figure> & {
    /** Of the float, or of all shares where no float is stored. */
    percent: Figure & { of: 'float' | 'outstanding' | null };
    /** `capped`: the source counts no further. */
    available: Figure & { capped: boolean };
  };
};
/** What the stored option chains say (`app/company.py` `_options`): percent, points and dollars, each with its session. */
export type Level = Figure & { /** Part of the open interest behind it has no gamma. */ partial: boolean };
export type Options = {
  state: State; words: string | null; as_of: string; source: string;
  figures: Record<'iv30' | 'iv_rank' | 'iv_rv' | 'put_call', Figure> & Record<'put_wall' | 'gamma_flip' | 'call_wall', Level> & { move: Figure & { expiry: string | null } };
};
export type Missing = { state: 'absent' | 'unread'; words: string };
export type Answer = {
  ok: boolean; ticker: string; name: string; etf: boolean;
  /** False: nobody by this ticker. Null: the ticker list itself is missing, `words` says so. */
  known: boolean | null; words: string | null;
  identity: Identity | null; price: Price | { state: 'absent' | 'unread'; words: string } | null;
  analysts: Analysts | { state: 'absent' | 'unread'; words: string } | null;
  insiders: Insiders | { state: 'absent' | 'unread'; words: string } | null;
  /** These two are `history.ts`'s; an answer kept from an older server has neither. */
  targets?: Targets | Missing | null; months?: Months | Missing | null;
  short: Short | Missing | null; options: Options | Missing | null; cards: Board[];
};
export const priced = (p: Answer['price']): p is Price => p !== null && p.state === 'data';

/** What the dashboard takes for a ticker (`app/dashboard.py` `_TICKER_RE`). */
const TICKER = /^[A-Z0-9][A-Z0-9.-]{0,9}$/;
export function tickerFrom(search: string): string | null {
  const asked = new URLSearchParams(search).get('ticker')?.trim().toUpperCase() ?? '';
  return TICKER.test(asked) ? asked : null;
}

/* ── the chart of the stored closes ────────────────────────────────────── */
/** The sessions of each range, as the return tiles count them (`module_watchlists/indicators.py` `WINDOWS`). */
export const RANGES = { '1M': 21, '3M': 63, '6M': 126, '1Y': 252, '5Y': 1260 } as const;
export type Range = keyof typeof RANGES;
export const rangeFrom = (search: string): Range => {
  const asked = new URLSearchParams(search).get('range') ?? '';
  return Object.keys(RANGES).includes(asked) ? (asked as Range) : '1Y';
};
/** The sales first: the third colour of the ramp is the green one. */
const MARKS = [['sale', 'Insider sale ▼', 'down'], ['buy', 'Insider buy ▲', 'up']] as const;
/** The closes of one range: the line starts at the close its return tile is measured from. An insider's buy or sale stands on
 * the close of its day (of the session before it, on a day without one). */
export function chartOf(p: Price, range: Range, trades: readonly InsiderTrade[] = []): ChartBody {
  const from = Math.max(0, p.closes.values.length - RANGES[range] - 1);
  const values = p.closes.values.slice(from);
  const days = p.closes.days.slice(from);
  const sided = trades.filter((r) => r.side !== null);
  const marked = (side: InsiderTrade['side']) => {
    const at = new Set(sided.filter((r) => r.side === side && r.day <= days[days.length - 1]).map((r) => days.filter((day) => day <= r.day).length - 1));
    return values.map((v, i) => (at.has(i) ? v : null));
  };
  const short = p.closes.values.length <= RANGES[range];
  return {
    kind: 'chart',
    xKind: 'time',
    yLabel: '',
    t: days.map((day) => Date.parse(day) / 1000),
    // Both kinds or neither, whatever the range shows of them: the line keeps its colour when the range changes.
    series: [{ name: 'Close', c: values }, ...(sided.length === 0 ? [] : MARKS.map(([side, name, mark]) => ({ name, mark, c: marked(side) })))],
    legend: 'names',
    method: `The stored daily closes, on today's share basis: ${short ? `all ${values.length} sessions there are` : `the last ${values.length} sessions`}.${sided.length === 0 ? '' : ' ▲ ▼ mark the days insiders bought or sold on the open market in the last 12 months.'}`,
  };
}

/* ── the cards ─────────────────────────────────────────────────────────── */
export type LineTone = 'pos' | 'neg' | 'amber' | 'sky';
/** `ticker`: the line is about another company, whose page it opens. */
export type Line = { label: string; value: string; tone?: LineTone; title?: string; ticker?: string };
export type Drawn = { scope?: string; lines: Line[]; notes: string[] };

const toned = (tone: string | undefined): LineTone | undefined =>
  tone === 'pos' || tone === 'neg' || tone === 'amber' || tone === 'sky' ? tone : undefined;

/** One payload row through the board's own row maker, as the board's table has it. */
const rowOf = (columns: ColumnSpec[], from: string, row: Payload, kit: DataKit, nowMs: number): Row =>
  rowsFor({ kind: 'table', columns, rows: [], rowsFrom: from }, { [from]: [row] }, nowMs, kit)[0];

/** The one company of the slice in the board's own plain words. */
function plainOne(slice: unknown): { title: string; name: EarningsName } {
  const { name, section } = slice as { name: EarningsName; section: string };
  const [{ title, rows }] = plainPage({ sections: [{ title: section, count: '1', rows: [name] }] } as unknown as EarningsPage).sections!;
  return { title, name: rows[0] };
}
function earnings(slice: unknown): Drawn {
  const { title, name: { cells, card } } = plainOne(slice);
  return {
    scope: title,
    lines: [
      ...(cells.datetime === undefined ? [] : [{ label: 'Reports', value: cells.datetime.t }]),
      ...card.tiles.map((t) => ({ label: t.label, value: t.value, tone: toned(t.tone), title: t.note })),
      ...(cells.expMove === undefined ? [] : [{ label: 'Expected move', value: cells.expMove.t }]),
    ],
    notes: [],
  };
}

type CoSlice = {
  groups: Record<string, { cut: string; cluster_label: string; mean_corr: number | null; cluster_n: number; no_shared: boolean }>;
  co_run: boolean; co: Array<[string, number]> | null; head: Pick<CoHead, 'cuts' | 'cut_words' | 'co_rule' | 'co_none'>;
};
function comovement(slice: unknown): Drawn {
  const { groups, co_run, co, head } = slice as CoSlice;
  return {
    lines: head.cuts.flatMap((cut, i) =>
      Object.values(groups).filter((g) => g.cut === cut).map((g) => ({
        label: head.cut_words[i] ?? cut,
        value: g.no_shared ? 'No shared move' : `${g.cluster_label} · ${rText({ mean: g.mean_corr })} · ${plural(g.cluster_n, 'name')}`,
      })),
    ),
    notes: [moversText(co_run, co, head)],
  };
}

const NAMED = 3;
function chain(slice: unknown, ticker: string): Drawn {
  const company = (slice as { company: ChainCompany | null }).company ?? undefined;
  const near = rankLinks(graphIn(slice, ticker).links).filter((l) => l.hop === 1);
  const side = (relation: string) => [...new Set(near.filter((l) => focalRelation(l) === relation).map((l) => (l.src === ticker ? l.dst : l.src)))];
  const line = (label: string, names: string[]): Line => ({
    label,
    value: names.length === 0 ? 'none found' : `${names.length}: ${names.slice(0, NAMED).join(', ')}${names.length > NAMED ? '…' : ''}`,
    title: names.length > NAMED ? names.join(', ') : undefined,
  });
  const filing = filingLine(company);
  return {
    lines: [line('Suppliers', side('supplier')), line('Customers', side('customer'))],
    notes: [filing.text, filing.warn ?? '', unnamedNote(company)].filter((text) => text !== ''),
  };
}

const CLOSEST = 5;
function relatedness(slice: unknown, ticker: string): Drawn {
  const peers = peersIn(slice, ticker);
  const column = peerColumns(0).find((c) => c.key === 'score') as ColumnSpec;
  return {
    scope: `closest ${Math.min(CLOSEST, peers.length)} of ${peers.length}, by score`,
    lines: peers.slice(0, CLOSEST).map((p) => ({ label: p.name || p.peer, value: figureText(column, p.score), ticker: p.peer })),
    notes: [],
  };
}

function growth(slice: unknown, nowMs: number): Drawn {
  const { columns_shown: columns, head } = slice as { columns_shown: ColumnSpec[]; head: Payload };
  const [card] = unpackCards(slice).rows as Payload[];
  const row = rowOf(columns, 'rows', card, AG_DATA, nowMs);
  const signals: readonly string[] = SIGNALS;
  return {
    lines: [
      ...columns.filter((c) => !signals.includes(c.key)).map((c) => ({
        label: c.key === 'total_points' ? 'Points' : c.label,
        value: c.key === 'tier' ? (tierName(row.cells.tier) ?? MISSING) : (drawn(c, row) ?? agText(c, row.cells[c.key])),
      })),
      ...signalLines(score(card, null), head).map((s) => ({ label: s.name, value: s.count, tone: s.on ? ('pos' as const) : undefined })),
    ],
    notes: ["At the scan's thresholds."],
  };
}

function swing(slice: unknown, nowMs: number): Drawn {
  const { list, row: raw, columns, head } = slice as { list: string; row: Payload; columns: ColumnSpec[]; head: Payload };
  const row = rowOf(columns, list, raw, SWING_DATA, nowMs);
  const methods: readonly string[] = METHODS;
  return {
    scope: list === 'reclaims' ? '50-day reclaim' : undefined,
    lines: [
      ...columns.filter((c) => !methods.includes(c.key)).map((c) => ({ label: c.label, value: swingText(c, row.cells[c.key]) })),
      ...gateBlocks(raw, null, head).map((g) => ({ label: g.name, value: g.score, tone: g.passed ? ('pos' as const) : ('neg' as const) })),
    ],
    notes: [],
  };
}

const LISTS: Record<string, string> = { turnaround: 'Turnaround', turnaround_pool: 'Turnaround pool' };
function fundamentals(slice: unknown, nowMs: number): Drawn {
  const { list, row: raw, columns } = slice as { list: string; row: Payload; columns: ColumnSpec[] };
  const row = rowOf(columns, list, raw, FUND_DATA, nowMs);
  const names = new Map(FUND_RULES.chips.map((c) => [c.key, c.label]));
  const gate: Record<string, string> = { ro40: 'rule_of_40', quality_score: 'quality', momentum_score: 'momentum' };
  return {
    scope: LISTS[list],
    lines: columns.map((c): Line => {
      const chip = gateChip(c, row);
      if (chip === null) return { label: c.label, value: fundText(c, row.cells[c.key]) };
      return { label: names.get(gate[c.key]) ?? c.label, value: chip.label, tone: toned(chip.tone) };
    }),
    notes: [],
  };
}

function sec13f(slice: unknown, ticker: string): Drawn {
  const { cols, head: said } = slice as { cols: string[]; head: Pick<SecHead, 'stats' | 'quarters' | 'arriving_mark'> };
  const detail = detailIn(slice, ticker);
  if (detail === null) return { lines: [], notes: ['No 13F figures of this company in the board’s file.'] };
  const head = said as SecHead;
  const { period, stats } = statsOf(detail, cols, head);
  const settled = head.quarters[newestSettled(head.quarters)];
  const quarter = quarterLines(detail, cols, head).find((q) => q.label === settled?.label);
  return {
    scope: period || undefined,
    lines: [
      ...(quarter === undefined ? [] : [{ label: `Shares, ${quarter.label}`, value: quarter.shares }, { label: 'Change on the quarter', value: quarter.change || MISSING, tone: toned(quarter.tone) }]),
      ...stats.filter((s) => ['value', 'pct_out', 'holders', 'netflow', 'insider_buys'].includes(s.key)).map((s) => ({ label: s.label, value: s.text, tone: toned(s.tone), title: s.note || undefined })),
    ],
    notes: [],
  };
}

function leaps(slice: unknown): Drawn {
  const { keys, rows, largest, prints, source } = slice as { keys: string[]; rows: unknown[][]; largest: string | null; prints: number; source: string };
  const contracts = rows.map((r) => ({ t: '', ...Object.fromEntries(keys.map((key, i) => [key, r[i]])) }) as Summed);
  const names = namesOf(contracts)[0];
  const premium = hasPremium({ source });
  return {
    lines: [
      ...(names === undefined ? [] : [
        { label: 'Contracts', value: textOf('n', names.n) },
        { label: 'Volume', value: textOf('vol', names.vol) },
        ...(premium ? [{ label: 'Premium', value: textOf('prem', names.prem) }] : []),
        { label: `Calls · puts, ${premium ? 'premium' : 'volume'}`, value: (premium ? [names.calls, names.puts] : [names.cvol, names.pvol]).map((v) => textOf(premium ? 'prem' : 'vol', v)).join(' · ') },
        { label: 'Open interest change', value: `${textOf('chg', names.chg)} (${names.read} of ${names.n} read)` },
        { label: premium ? 'Largest by premium' : 'Largest by volume', value: largest ?? MISSING },
      ]),
      ...(prints === 0 ? [] : [{ label: 'Large prints', value: textOf('n', prints) }]),
    ],
    notes: [],
  };
}

/** One board's card. Its reader is the board's own, so a slice it cannot read is that card's fault alone (`cards.tsx`). */
export function drawnOf(card: Board, ticker: string, nowMs: number): Drawn {
  switch (card.board) {
    case 'module_earnings_radar': return earnings(card.slice);
    case 'module_comovement': return comovement(card.slice);
    case 'module_value_chain': return chain(card.slice, ticker);
    case 'module_relatedness': return relatedness(card.slice, ticker);
    case 'module_asymmetric_growth': return growth(card.slice, nowMs);
    case 'module_swing_potential': return swing(card.slice, nowMs);
    case 'module_fundamentals': return fundamentals(card.slice, nowMs);
    case 'module_sec_13f': return sec13f(card.slice, ticker);
    case 'module_leaps': return leaps(card.slice);
    default: return { lines: [], notes: ['This page does not know how to draw this board yet.'] };
  }
}

/** How many analysts say what. The month is said, because the newest stored one may be an old one. */
export function ratingsOf(a: Analysts): Drawn {
  const month = new Date(`${a.month}T00:00:00Z`).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' });
  const all = RATINGS.reduce((n, [key]) => n + a.counts[key], 0);
  return { scope: `${month}, ${plural(all, 'rating')}`, lines: RATINGS.map(([key, label]) => ({ label, value: String(a.counts[key]) })), notes: [] };
}

/* ── the insiders' trades ──────────────────────────────────────────────── */
export type TradeRow = { side: InsiderTrade['side']; day: string; who: string; role: string; trade: string; notes: string; shares: string; price: string; value: string };
/** The list as it is drawn, and how many trades of each kind it holds. */
export function insidersOf(d: Insiders, nowMs: number): { scope: string; rows: TradeRow[] } {
  const count = (side: InsiderTrade['side']) => d.rows.filter((r) => r.side === side).length;
  return {
    scope: `Last 12 months: ${plural(count('buy'), 'buy')} and ${plural(count('sale'), 'sale')} on the open market, ${plural(count(null), 'other trade')}`,
    rows: d.rows.map((r) => ({
      side: r.side,
      day: asofText(r.day, nowMs),
      who: r.others === 0 ? r.name : `${r.name} and ${r.others} more`,
      role: r.role,
      trade: r.trade,
      notes: r.notes.join(' · '),
      shares: num(r.shares),
      price: money(r.price, '$'),
      value: compact(r.value, '$'),
    })),
  };
}

/* ── the figures that each have a day of their own ─────────────────────── */
/** `lead`: the one figure of the card to read first. A figure that is not there keeps its row, with a dash and no day. */
export type FigureRow = { label: string; value: string; day: string; lead?: boolean };
const figureRow = (label: string, f: Figure, nowMs: number, say: (v: number) => string, lead = false): FigureRow => ({
  label,
  value: f.value === null ? MISSING : say(f.value),
  day: f.as_of === null ? '' : asofText(f.as_of, nowMs),
  ...(lead ? { lead } : {}),
});
/** The short interest card: FINRA's settlement, IBKR's loan desk, the SEC's fails. */
export function shortOf({ figures: f }: Short, nowMs: number): FigureRow[] {
  return [
    figureRow(f.percent.of === 'outstanding' ? 'Short % of shares outstanding' : 'Short % of float', f.percent, nowMs, (v) => `${num(v, 1)}%`, true),
    figureRow('Shares short', f.shares, nowMs, (v) => compact(v)),
    figureRow('Change on the settlement before', f.change, nowMs, (v) => pct(v, 1)),
    figureRow('Days to cover', f.days_to_cover, nowMs, (v) => num(v, 1)),
    figureRow('Borrow fee, a year', f.borrow_fee, nowMs, (v) => `${num(v, 2)}%`),
    figureRow('Shares to borrow', f.available, nowMs, (v) => `${f.available.capped ? 'over ' : ''}${compact(v)}`),
    figureRow('Fails to deliver', f.fails, nowMs, (v) => num(v)),
  ];
}

/** The options card, and what has to be said of its levels. */
export function optionsOf({ figures: f }: Options, nowMs: number): { rows: FigureRow[]; notes: string[] } {
  const level = (label: string, d: Level) => figureRow(`${label}${d.partial && d.value !== null ? ' *' : ''}`, d, nowMs, (v) => money(v, '$'));
  const walls = [f.put_wall, f.gamma_flip, f.call_wall].filter((d) => d.value !== null);
  return {
    rows: [
      figureRow('Expected move', f.move, nowMs, (v) => `±${num(v, 1)}%${f.move.expiry === null ? '' : ` by ${asofText(f.move.expiry, nowMs)}`}`, true),
      figureRow('IV30', f.iv30, nowMs, (v) => `${num(v, 1)}%`),
      figureRow('IV rank', f.iv_rank, nowMs, (v) => num(v)),
      figureRow('IV30 less realized', f.iv_rv, nowMs, (v) => `${v > 0 ? '+' : ''}${num(v, 1)} pts`),
      figureRow('Put/call volume', f.put_call, nowMs, (v) => num(v, 2)),
      level('Put wall', f.put_wall),
      level('Gamma flip', f.gamma_flip),
      level('Call wall', f.call_wall),
    ],
    notes: [
      ...(walls.length > 0 ? ['Walls and flip are not tested as price levels.'] : []),
      ...(walls.some((d) => d.partial) ? ['* Part of the open interest has no gamma, so this can be off.'] : []),
    ],
  };
}

/** The day a company reports, from its Earnings Radar card. */
export function reportsOn(cards: readonly Board[]): string | null {
  const card = cards.find((c) => c.board === 'module_earnings_radar' && c.state === 'data');
  return card === undefined ? null : plainOne(card.slice).name.cells.datetime?.t ?? null;
}

/* ── the valuation, from the Financials board's own answer ─────────────── */
/** What stands on the page of the five models: the figures a share is worth by each, and the credit grades. */
export function valuationOf(d: Financials): { values: Line[]; credit: Line[] } {
  const pairs = (key: string) => (d.sections.find((s) => s.key === key)?.blocks ?? []).flatMap((b) => (b.kind === 'pairs' ? b.rows : []));
  const share = (row: { label: string }) => row.label.startsWith('Per Share');
  const line = (from: string) => (r: { label: string; value: string }): Line => ({ label: `${from}${r.label}`, value: r.value });
  const GRADE = { healthy: 'pos', moderate: 'amber', stressed: 'neg', unknown: undefined } as const;
  return {
    values: [...pairs('dcf').filter((r) => r.strong || share(r)).map(line('DCF · ')), ...pairs('comps').filter((r) => r.strong || share(r)).map(line('Peers · '))],
    credit: pairs('credit').flatMap((r) => (r.grade === undefined ? [] : [{ label: r.label, value: `${r.value} · ${r.grade}`, tone: GRADE[r.grade] }])),
  };
}

/* ── where a board opens ───────────────────────────────────────────────── */
/** What stands before the ticker in each board's address, so that the board opens on it. */
const ASKED: Record<string, string> = {
  module_financials: 'ticker=', module_oipd: 'ticker=', module_news: 'page=heads&ticker=', module_relatedness: 'focal=', module_leaps: 'tab=names&query=',
  module_value_chain: 'open=', module_sec_13f: 'open=', module_earnings_radar: 'open=', module_comovement: 'open=',
  module_fundamentals: 'open=', module_asymmetric_growth: 'open=', module_swing_potential: 'open=',
};
export function boardHref(board: string, ticker: string, lists: readonly OwnList[] = []): string {
  if (board === 'module_watchlists') {
    const holds = lists.find((l) => l.tickers.includes(ticker));
    return `?view=watchlists${holds === undefined ? '' : `&list=${encodeURIComponent(holds.id)}`}`;
  }
  const part = ASKED[board];
  return `?view=board&board=${board}${part === undefined ? '' : `&${part}${encodeURIComponent(ticker)}`}`;
}
