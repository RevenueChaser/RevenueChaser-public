import { describe, expect, it } from 'vitest';

import type { Answer as Financials } from '../financials/data';
import financials from '../financials/financials.sample.json';
import { boardHref, chartOf, drawnOf, insidersOf, optionsOf, priced, rangeFrom, ratingsOf, reportsOn, shortOf, tickerFrom, valuationOf, type Analysts, type Answer, type Drawn, type Insiders, type InsiderTrade, type Options, type Price, type Short } from './data';
import { monthsOf, targetPoints, targetsOf, type Months, type Targets } from './history';
import wanted from './ticker.drawn.json';
import text from './ticker.sample.json';

/** `ticker.sample.json` is what the route itself answers (`app/tests/company_rows.py` `web_sample`; a pytest compares). */
const sample = text as unknown as Record<'full' | 'alone' | 'turnaround' | 'unknown' | 'broken', Answer>;
const NOW = Date.parse('2026-12-23T09:00:00Z');
const drawn = (board: string, of: Answer = sample.full): Drawn => {
  const card = of.cards.find((c) => c.board === board);
  if (card === undefined) throw new Error(`no ${board} in the sample`);
  return drawnOf(card, of.ticker, NOW);
};
const pairs = (d: Drawn) => d.lines.map((l) => `${l.label}: ${l.value}`);
const price = sample.full.price as Price;
const insiders = sample.full.insiders as Insiders;

describe('the address', () => {
  it('takes what the dashboard takes for a ticker, and nothing else', () => {
    expect(tickerFrom('?view=ticker&ticker=nvda')).toBe('NVDA');
    expect(tickerFrom('?ticker=BRK.B')).toBe('BRK.B');
    for (const bad of ['', '?ticker=', '?ticker=../x', '?ticker=ABCDEFGHIJKL', '?ticker=A%26b=1']) expect(tickerFrom(bad), bad).toBeNull();
  });
  it('opens a year unless the address names a range', () => {
    expect([rangeFrom(''), rangeFrom('?range=5Y'), rangeFrom('?range=toString')]).toEqual(['1Y', '5Y', '1Y']);
  });
  it('sends each board the ticker in the word that board reads', () => {
    expect(boardHref('module_leaps', 'NWND')).toBe('?view=board&board=module_leaps&tab=names&query=NWND');
    expect(boardHref('module_financials', 'NWND')).toBe('?view=board&board=module_financials&ticker=NWND');
    expect(boardHref('module_relatedness', 'NWND')).toBe('?view=board&board=module_relatedness&focal=NWND');
    expect(boardHref('module_value_chain', 'BRK.B')).toBe('?view=board&board=module_value_chain&open=BRK.B');
  });
  it('sends every board of the page a ticker, none only its front page', () => {
    const lists = [{ id: 'mine', name: 'Mine', tickers: ['NWND'] }] as unknown as Parameters<typeof boardHref>[2];
    for (const c of sample.full.cards) expect(boardHref(c.board, 'NWND', lists), c.board).toMatch(/=NWND$|&list=mine$/);
  });
});

describe('the closes', () => {
  it('start at the close the return tile of the same name is measured from', () => {
    const month = chartOf(price, '1M');
    const line = month.kind === 'chart' && 'c' in month.series[0] ? (month.series[0].c as number[]) : [];
    expect(line).toHaveLength(22);
    expect((line[21] / line[0] - 1) * 100).toBeCloseTo(price.returns.p1M as number, 6);
  });
  it('say how many sessions there are when the range is longer', () => {
    expect(chartOf(price, '5Y').method).toContain('all 300 sessions there are');
    expect(chartOf(price, '1Y').method).toContain('the last 253 sessions');
  });
  /** The marks of one kind, as `[day, value]`. */
  const marks = (range: '1M' | '1Y', trades: readonly InsiderTrade[], name: string) => {
    const body = chartOf(price, range, trades);
    const line = body.series.find((s) => s.name.startsWith(name));
    if (line === undefined || !('c' in line)) return null;
    return line.c.flatMap((v, i) => (v === null ? [] : [[new Date((body.t?.[i] ?? 0) * 1000).toISOString().slice(0, 10), v]]));
  };
  it('carry a mark on the close of each day insiders bought or sold, in the range shown', () => {
    expect(marks('1Y', insiders.rows, 'Insider buy')).toEqual([['2026-01-09', 152], ['2026-05-11', 238], ['2026-11-05', 366], ['2026-12-15', 394]]);
    expect(marks('1M', insiders.rows, 'Insider buy')).toEqual([['2026-12-15', 394]]);
    expect(marks('1M', insiders.rows, 'Insider sale')).toEqual([['2026-12-18', 397]]);
    expect(chartOf(price, '1M', insiders.rows).series.map((s) => s.mark)).toEqual([undefined, 'down', 'up']);
  });
  it('put a trade of a day without a session on the session before, and one newer than the closes nowhere', () => {
    const on = (day: string) => marks('1M', [{ ...insiders.rows[0], day }], 'Insider sale');
    expect(on('2026-12-20')).toEqual([['2026-12-18', 397]]);
    expect(on('2026-12-23')).toEqual([]);
  });
  it('stay one line when no insider bought or sold', () => {
    const other = insiders.rows.filter((r) => r.side === null);
    expect(other).toHaveLength(5);
    expect(chartOf(price, '1Y', other)).toEqual(chartOf(price, '1Y'));
  });
});

describe('each card reads as its board does', () => {
  it('Earnings Radar: the day, the tiles and the expected move', () => {
    expect(drawn('module_earnings_radar').scope).toBe('Tier B, watchlist');
    expect(pairs(drawn('module_earnings_radar'))).toEqual(['Reports: 24 Dec, before open', 'Action: Trade, bullish', 'Direction: ▲ Bullish', 'Confidence: 62%', 'Expected move: 6.4%']);
    expect(reportsOn(sample.full.cards)).toBe('24 Dec, before open');
    expect(reportsOn(sample.alone.cards)).toBeNull();
  });
  it('Co-movement: a group per level, and who moves with it', () => {
    const d = drawn('module_comovement');
    expect(d.lines.map((l) => l.label)).toEqual(['Coarse', 'Medium', 'Fine']);
    expect(d.lines[0].value).toBe('Semiconductors 75%, ×4.1 · r 0.55 · 4 names');
    expect(d.notes[0]).toContain('FBKM 0.61 · LTWR 0.45 · CNTS 0.35');
  });
  it('Value Chain: the two sides, and the filing', () => {
    const d = drawn('module_value_chain');
    expect(pairs(d)).toEqual(['Suppliers: 1: FBKM', 'Customers: 2: CNTS, ADVW']);
    expect(d.notes).toEqual(['10-K · filed 2026-02-20 · text: ok']);
  });
  it('Relatedness: the five closest, each a way to its own page', () => {
    const d = drawn('module_relatedness');
    expect(d.scope).toBe('closest 5 of 12, by score');
    expect(d.lines.map((l) => l.ticker)).toEqual(['BRIO', 'CSTL', 'DUNE', 'EVRA', 'FENN']);
    expect(d.lines[0].value).toBe('0.83');
  });
  it('the screeners: the board’s own column names, texts and tones', () => {
    expect(pairs(drawn('module_asymmetric_growth')).slice(0, 3)).toEqual(['Points: 8/8', 'Tier: Balanced', 'Rev. growth: 65.4%']);
    expect(pairs(drawn('module_swing_potential'))).toContain('Stop · Entry · Target: $37.16 · $40.42 · $46.94');
    expect(drawn('module_swing_potential').lines.at(-1)).toMatchObject({ label: 'Qullamaggie', value: '7/7', tone: 'pos' });
    expect(pairs(drawn('module_fundamentals'))).toContain('Rule of 40: 44.9');
    expect(drawn('module_fundamentals').lines.at(-1)).toMatchObject({ label: 'Momentum', value: '1/3', tone: 'neg' });
  });
  it('Fundamentals says when the company stands on the turnaround list, with that list’s figures', () => {
    const d = drawn('module_fundamentals', sample.turnaround);
    expect(d.scope).toBe('Turnaround');
    expect(d.lines).toHaveLength(3);
  });
  it('SEC 13F: the settled quarter, not the one still arriving', () => {
    const d = drawn('module_sec_13f');
    expect(d.scope).toBe('as of 2026 Q3');
    expect(pairs(d).slice(0, 2)).toEqual(['Shares, 2026 Q3: 1,050,000,000 shares', 'Change on the quarter: +4.0%']);
  });
  it('LEAPS: the sums of the named figures, whatever their order, and the largest contract', () => {
    expect(pairs(drawn('module_leaps'))).toEqual([
      'Contracts: 3', 'Volume: 7,855', 'Calls · puts, volume: 7,800 · 55', 'Open interest change: 0 (1 of 3 read)', 'Largest by volume: Call 250 · 15 Dec 2028',
    ]);
    const card = structuredClone(sample.full.cards.find((c) => c.board === 'module_leaps'));
    if (card === undefined) throw new Error('no LEAPS card');
    const slice = card.slice as { keys: string[]; rows: unknown[][]; prints: number; source: string };
    slice.keys.reverse();
    for (const row of slice.rows) row.reverse();
    expect(drawnOf(card, 'NWND', NOW)).toEqual(drawn('module_leaps'));
    Object.assign(slice, { prints: 2, source: 'uw' });
    expect(pairs(drawnOf(card, 'NWND', NOW)).at(-1)).toBe('Large prints: 2');
    expect(pairs(drawnOf(card, 'NWND', NOW))[2]).toMatch(/^Premium: /);
  });
  it('a board this page has no reader for says so', () => {
    const card = { ...sample.full.cards[0], board: 'module_new' };
    expect(drawnOf(card, 'NWND', NOW)).toEqual({ lines: [], notes: ['This page does not know how to draw this board yet.'] });
  });
});

it('the valuation is the Financials board’s own figures', () => {
  const found = valuationOf(financials.nord as unknown as Financials);
  expect(found.values.map((l) => `${l.label}: ${l.value}`).slice(0, 2)).toEqual(['DCF · WACC: 9.1%', 'DCF · Per Share (Gordon): $64.48']);
  expect(found.credit[0]).toEqual({ label: 'Gross Debt/EBITDA', value: '1.60x · healthy', tone: 'pos' });
});

/** `ticker.drawn.json` is every card of the sample as this page draws it. The phone's twin is held to the same file
 * (`CompanyTest.kt`), so the two cannot say different figures. A changed text is changed there by hand. */
it('each card of the sample is drawn as the phone draws it', () => {
  const line = (l: Drawn['lines'][number]) => [l.label, l.value, l.tone ?? '', l.ticker ?? ''];
  const { valuation, analysts, insiders: trades, short, options, targets, months, ...cards } = wanted as unknown as Record<string, unknown>;
  const found = Object.entries(sample).map(([key, a]) => [
    key,
    Object.fromEntries(a.cards.filter((c) => c.state === 'data').map((c) => {
      const d = drawnOf(c, a.ticker, NOW);
      return [c.board, { scope: d.scope ?? '', lines: d.lines.map(line), notes: d.notes }];
    })),
  ] as const);
  expect(Object.fromEntries(found.filter(([, boards]) => Object.keys(boards).length > 0))).toEqual(cards);
  const { values, credit } = valuationOf(financials.nord as unknown as Financials);
  expect([...values, ...credit].map(line)).toEqual(valuation);
  const said = ratingsOf(sample.full.analysts as Analysts);
  expect({ ...said, lines: said.lines.map(line) }).toEqual(analysts);
  const list = insidersOf(insiders, NOW);
  expect({ scope: list.scope, rows: list.rows.map((r) => [r.side ?? '', r.day, r.who, r.role, r.trade, r.notes, r.shares, r.price, r.value]) }).toEqual(trades);
  expect(shortOf(sample.full.short as Short, NOW).map((r) => [r.label, r.value, r.day])).toEqual(short);
  const chain = optionsOf(sample.full.options as Options, NOW);
  expect({ rows: chain.rows.map((r) => [r.label, r.value, r.day]), notes: chain.notes }).toEqual(options);
  const aims = targetsOf(sample.full.targets as Targets, price.last, NOW);
  expect({
    tiles: aims.tiles,
    rows: aims.rows.map((r) => [r.day, r.firm, r.grade, r.change, r.tone ?? '', r.target, r.prior]),
    notes: aims.notes,
    points: targetPoints(sample.full.targets as Targets, price).filter((x) => x.target !== null).map((x) => [new Date(x.at * 1000).toISOString().slice(0, 10), String(x.target)]),
  }).toEqual(targets);
  const table = monthsOf(sample.full.months as Months);
  expect({
    summary: table.summary.map((r) => [r.label, ...r.cells]),
    years: table.years.map((y) => [y.year, ...y.cells.map((c) => c.text), y.total]),
    steps: table.years.map((y) => y.cells.map((c) => String(c.step))),
    rule: table.rule,
    notes: table.notes,
  }).toEqual(months);
});

describe('the option figures', () => {
  const said = (change: (f: Options['figures']) => void) => {
    const d = structuredClone(sample.full.options) as Options;
    change(d.figures);
    return optionsOf(d, NOW);
  };
  it('a name without a history keeps its volatility and a dash for the rest', () => {
    const { rows, notes } = said((f) => {
      for (const key of Object.keys(f) as Array<keyof Options['figures']>) if (key !== 'iv30') Object.assign(f[key], { value: null, as_of: null });
    });
    expect(rows.map((r) => r.value)).toEqual(['—', '42.0%', '—', '—', '—', '—', '—', '—']);
    expect(notes).toEqual([]);
  });
  it('a level with part of the chain behind it is marked and said so', () => {
    const { rows, notes } = said((f) => { f.put_wall.partial = true; });
    expect(rows[5]).toMatchObject({ label: 'Put wall *', value: '$380.00' });
    expect(notes).toHaveLength(2);
  });
});

describe('the short interest', () => {
  const said = (change: (f: Short['figures']) => void) => {
    const d = structuredClone(sample.full.short) as Short;
    change(d.figures);
    return shortOf(d, NOW);
  };
  it('keeps the row of a figure that is not stored, with a dash and no day', () => {
    const rows = said((f) => { f.change = { value: null, as_of: null }; });
    expect(rows).toHaveLength(7);
    expect(rows[2]).toEqual({ label: 'Change on the settlement before', value: '—', day: '' });
  });
  it('says what the percent is of, and that a capped count is a floor', () => {
    const rows = said((f) => { f.percent.of = 'outstanding'; f.available.capped = false; });
    expect(rows[0]).toEqual({ label: 'Short % of shares outstanding', value: '4.2%', day: '15 Dec', lead: true });
    expect(rows[5].value).toBe('10.0M');
    expect(said(() => undefined)[5].value).toBe('over 10.0M');
  });
});

it('a price that could not be read is no price', () => {
  expect([sample.full, sample.alone, sample.broken, sample.unknown].map((a) => priced(a.price))).toEqual([true, false, false, false]);
});
