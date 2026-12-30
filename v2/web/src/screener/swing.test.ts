/** Swing Potential's kit without React (`swing.ts`): each figure and sentence against v1's own form
 * (`module_swing_potential/report.py`), over invented rows in the shape the job writes (`swing.sample.json`). */
import { describe, expect, it } from 'vitest';

import type { ColumnSpec, Envelope, TableBody, Value } from '../board/envelope';
import { barFilters, defaults, passAll, without, type FilterState } from './filters';
import type { Payload } from './kit';
import { LOADING_TEXT, noDataText } from './scan';
import { columnsAt, selectScreener } from './select';
import sample from './swing.sample.json';
import {
  barOf, caption, direction, flags, fmtVal, gateBlocks, hasSlider, levelsAt, levelsLine, METHODS, methodology,
  NO_FILTER_MATCH_TEXT, NO_MATCH_TEXT, NO_RUN_TEXT, outdated, problems, regimeOf,
  scanTiles, summaryProse, SWING_DATA, SWING_RULES, swingFooter, swingNotLoaded, swingText, WIDE_COLUMNS,
} from './swing';

const NOW = Date.parse('2026-12-10T09:00:00Z');
const ROWS = sample.envelope.data.rows as unknown as Payload[];
const HEAD = sample.head as unknown as Payload;
const RULES = sample.parts['swing-gates-000'].tickers.NWND as unknown as Payload;
const [NWND, ADVT, CNTS, FBRK] = ROWS;
const view = selectScreener(sample.envelope as unknown as Envelope, NOW, SWING_DATA)!;
const body = view.panels[0].body as TableBody;
const texts = (id: string) => {
  const row = body.rows.find((r) => r.id === id)!;
  return Object.fromEntries(body.columns.filter((c) => c.kind !== 'price').map((c: ColumnSpec) => [c.key, swingText(c, row.cells[c.key] as Value)]));
};

describe("a row's cells", () => {
  it("print v1's forms: signed 1M, RS with its plus, the cap as v1's usd", () => {
    expect(texts('NWND')).toEqual({
      ticker: 'NWND', quality: '100', change_1m: '+19.0%', market_cap: '$2.65B', rs_rating: '+99', levels: '$37.16 · $40.42 · $46.94',
      rr: '2.0', minervini: '8', weinstein: '5', qullamaggie: '7',
    });
    expect(texts('ADVT')).toMatchObject({ quality: '89', change_1m: '-1.2%', market_cap: '$412.3M', rs_rating: '+61', levels: '$11.00 · $12.50 · $15.50' });
  });

  it('keep the place of a missing value', () => {
    expect(texts('CNTS').market_cap).toBe('—');
    expect(texts('FBRK')).toMatchObject({ rs_rating: '—', rr: '—', levels: '$37.16 · $40.42 · N/A' });
  });

  it('stack 1D and 1W under the price, from their own keys', () => {
    expect(body.rows[1].cells.price).toEqual({ price: 12.5, d1: expect.closeTo(3.12, 6), w1: expect.closeTo(-4.56, 6) });
  });

  it('mark the price of a name with an old or a suspect price, and the header with it', () => {
    expect(body.rows.map((r) => r.partial)).toEqual([undefined, ['price'], ['price'], undefined]);
    expect(body.columns.find((c) => c.key === 'price')!.label).toBe('Price *');
  });

  it('carry the wide columns and the state of each gate', () => {
    const cells = body.rows[0].cells;
    expect([cells.atr_pct, cells.stop_dist]).toEqual([expect.closeTo(1.63 / 40.42), expect.closeTo(3.26 / 40.42)]);
    expect(METHODS.map((k) => body.rows[2].cells[`gate.${k}`])).toEqual(['fail', 'pass', 'fail']);
    expect(body.rows[3].cells['score.minervini']).toBe('6/7 of 7 known');
  });
});

it('at 1884 px the sector follows the name and the two risk figures the R:R (W8)', () => {
  expect(columnsAt(body.columns, true, WIDE_COLUMNS).map((c) => c.key)).toEqual([
    'ticker', 'sector', 'quality', 'price', 'change_1m', 'market_cap', 'rs_rating', 'levels', 'rr', 'atr_pct', 'stop_dist', 'minervini', 'weinstein', 'qullamaggie',
  ]);
});

describe('the Reclaim list (RC-public #1834 N2)', () => {
  const both = structuredClone(sample.envelope) as unknown as { layout: { panels: unknown[] }; data: Record<string, unknown> };
  both.layout.panels.push(sample.reclaim.panel);
  both.data.reclaims = sample.reclaim.rows;
  const list = selectScreener(both as unknown as Envelope, NOW, SWING_DATA)!.panels[1].body as TableBody;

  it('prints the average, the distance above it and the days below, a missing value in its place', () => {
    for (const [id, cells] of Object.entries(sample.reclaim.cells)) {
      const row = list.rows.find((r) => r.id === id)!;
      expect(Object.fromEntries(list.columns.filter((c) => c.key in cells).map((c) => [c.key, swingText(c, row.cells[c.key] as Value)]))).toEqual(cells);
    }
  });

  it('at 1884 px adds the sector only: the two risk figures belong to the R:R, which this list has not', () => {
    const wide = columnsAt(list.columns, true, WIDE_COLUMNS);
    expect(wide.map((c) => c.key).slice(0, 4)).toEqual(['ticker', 'sector', 'price', 'sma50']);
    expect(wide).toHaveLength(list.columns.length + 1);
  });

  it('counts names, not setups', () => {
    const a = { shown: 2, total: 2, head: null, asof: '2026-12-08', nowMs: NOW, runId: 'sample0000ab' };
    expect([swingFooter({ ...a, from: 'reclaims' }), swingFooter({ ...a, from: 'rows' })].map((t) => t.slice(0, 15))).toEqual(['2 of 2 names · ', '2 of 2 setups ·']);
  });
});

describe('the Methods filter', () => {
  const facts = Object.values(view.facts.setups);
  const shown = (ticked: readonly string[]) => {
    const F: FilterState = { ...defaults(SWING_RULES), rules: Object.fromEntries(METHODS.map((k) => [k, ticked.includes(k)])) };
    return facts.filter((f) => passAll(f, F, new Date(NOW), 'filter')).map((f) => f.ticker).join(' ');
  };

  it('opens with Minervini ticked, and its chip says so', () => {
    expect(defaults(SWING_RULES).rules).toEqual({ minervini: true, weinstein: false, qullamaggie: false });
    expect(barFilters(defaults(SWING_RULES), {}, new Date(NOW), SWING_RULES)[0]).toMatchObject({ label: 'Methods', value: 'Minervini', on: true });
  });

  it.each([
    [[], 'NWND ADVT CNTS FBRK'],
    [['minervini'], 'NWND ADVT'],
    [['weinstein'], 'NWND CNTS'],
    [['qullamaggie'], 'NWND ADVT FBRK'],
    [['minervini', 'weinstein'], 'NWND'],
    [['minervini', 'qullamaggie'], 'NWND ADVT'],
    [['weinstein', 'qullamaggie'], 'NWND'],
    [['minervini', 'weinstein', 'qullamaggie'], 'NWND'],
  ])('%j ticked shows the names that pass every one, as v1', (ticked, names) => {
    expect(shown(ticked)).toBe(names);
  });

  it('stands beside the other filters: a name has to pass both', () => {
    const F: FilterState = { ...defaults(SWING_RULES), q: 'rail' };
    expect(facts.filter((f) => passAll(f, F, new Date(NOW), 'filter')).map((f) => f.ticker)).toEqual(['ADVT']);
    expect(facts.filter((f) => passAll(f, { ...F, q: 'contoso' }, new Date(NOW), 'filter'))).toEqual([]);
  });

  it('taking the chip off shows every name; a row from before the methods is never hidden', () => {
    expect(facts.every((f) => passAll(f, without(defaults(SWING_RULES), 'rules'), new Date(NOW), 'filter'))).toBe(true);
    const { methods: _none, ...old } = ADVT;
    expect(passAll(SWING_DATA.factOf(old), defaults(SWING_RULES), new Date(NOW), 'filter')).toBe(true);
  });
});

describe('the levels', () => {
  it("print v1's line under the bar", () => {
    expect(caption(NWND)).toBe('(R:R 2.0 · RS +99 · ATR 4.0% · Stop 8.1%)');
    expect(caption(FBRK)).toBe('(R:R n/a · RS — · ATR N/A · Stop 8.1%)');
    expect(levelsLine(levelsAt(NWND, null))).toBe('Stop $37.16 · Entry $40.42 · Target $46.94');
  });

  // v1 `setRR`: target = entry + R * (entry - stop).
  it.each([[1, '$43.68', '1.0'], [2, '$46.94', '2.0'], [3.5, '$51.83', '3.5'], [5, '$56.72', '5.0']])('at %f times the risk the target is %s', (r, target, said) => {
    expect(levelsLine(levelsAt(NWND, r))).toBe(`Stop $37.16 · Entry $40.42 · Target ${target}`);
    expect(caption(NWND, r)).toContain(`R:R ${said} ·`);
  });

  it('draw no bar without a target and no slider without an R:R', () => {
    expect(barOf(levelsAt(FBRK, null))).toBeNull();
    expect([hasSlider(NWND), hasSlider(FBRK)]).toEqual([true, false]);
    expect(barOf(levelsAt(NWND, null))).toEqual({ low: 37.16, high: 46.94, value: 40.42, lowLabel: '$37.16', highLabel: '$46.94' });
  });
});

describe('the detail rail', () => {
  it("lists a gate's rules with the label, threshold and unit of the run", () => {
    const blocks = gateBlocks(CNTS, RULES, HEAD);
    expect(blocks.map((b) => [b.name, b.score, b.passed])).toEqual([['Minervini Trend', '5/8', false], ['Weinstein Stage', '5/5', true], ['Qullamaggie', '4/7', false]]);
    expect(blocks[0].rules).toEqual([
      '✓ Price above 150 & 200-day MA · above both MAs · $40.42',
      '✓ 150-day MA above 200-day MA · above 200-day MA · $31.20',
      '✓ 200-day MA rising (1 month) · rising vs 1mo ago · +$1.23',
      '✓ 50-day MA above 150-day MA · above 150-day MA · $36.40',
      '✓ Price above 50-day MA · above 50-day MA · $40.42',
      '✓ At least 30% above 52-week low · ≥ 1.3× the low · 2.31×',
      '✓ Within 25% of 52-week high · ≥ 75% of the high · 98.2% of high',
      '✓ RS Rating at least 70 · ≥ 70 · 99.3',
    ]);
    expect(blocks[1].rules[1]).toBe('✗ 30-week MA rising · rising vs 1mo ago · -$0.51');
    expect(blocks[1].rules.slice(3)).toEqual(['? Volume at least 1.5× average on an up day · ≥ 1.5× 20-day avg, best up day of 10 · N/A', '✓ 3-month relative strength above SPY · beats SPY · +21.1%']);
  });

  it('shows titles and scores while the rules are not in, and a rule without a text by its id', () => {
    expect(gateBlocks(NWND, null, null).map((b) => [b.name, b.score, b.rules])).toEqual([['Minervini', '8/8', []], ['Weinstein', '5/5', []], ['Qullamaggie', '7/7', []]]);
    expect(gateBlocks(NWND, { minervini: [{ id: 'new_rule', passed: true, actual: 3 }] }, HEAD)[0].rules).toEqual(['✓ new_rule ·  · 3']);
  });

  it('says the direction in v1 words, also for a row from before `direction_ok`', () => {
    expect([direction(NWND).text, direction({ direction_ok: false }).text, direction({}).text]).toEqual(['Direction ✓', 'Direction ✗', 'Direction ?']);
    expect(direction({ gates: { direction: { passed: true } } }).tone).toBe('pos');
  });

  it("carries v1's price chips and an ETF's 13F line, each with why", () => {
    expect(flags(ADVT, HEAD).chips).toEqual([{ text: 'Check price', title: 'Price not moving (5+ identical closes in the last 60 sessions)' }]);
    expect(flags(CNTS, HEAD).chips[0]).toEqual({ text: 'Old price', title: 'No bar of the latest session: price and levels are from an older day' });
    expect(flags(FBRK, HEAD).holders).toEqual({ text: '13F · 1,204 holders · $3.21B (+$120.0M)', title: '13F, quarter ending 2026-09-30; no % for an ETF, its units change daily' });
    expect(flags(NWND, HEAD)).toEqual({ chips: [], holders: null });
  });

  it('prints every unit as v1', () => {
    expect([['price', 3], ['pct', 0.3], ['ratio', 1.5], ['rating', 70], ['diff_pct', -0.01], ['other', 7], ['pct', null]].map(([u, v]) => fmtVal(u, v)))
      .toEqual(['$3.00', '30.0%', '1.50×', '70.0', '-1.0%', '7', 'N/A']);
  });
});

describe('the scan strip and the fold', () => {
  it("shows v1's five tiles in v1's order, a missing count in its place", () => {
    expect(scanTiles(HEAD).map((t) => `${t.label} ${t.value} | ${t.comparison}`)).toEqual([
      'Scanned universe 3,520 | of 5,423 stored · US-listed', 'Minervini 525 | 7 price rules · RS ranks', 'Weinstein 23 | 5/5 stage 2',
      'Qullamaggie 337 | 6/7 breakout', 'Average quality 81.51 | 40/30/30 quality',
    ]);
    expect(scanTiles({ universe_total: 9 })[0]).toEqual({ label: 'Scanned universe', value: '9', comparison: 'US-listed · all caps' });
    expect(scanTiles({ avg_quality: 82 })[4].value).toBe('82.0');
    expect(scanTiles(null).map((t) => t.value)).toEqual(['—', '—', '—', '—', '—']);
  });

  it("says each problem in v1's words, and nothing on a clean run", () => {
    expect(problems(HEAD)).toEqual([]);
    const provider_health = { provider: 'yfinance', calls: 10, failed: 2, failures: [{ endpoint: 'quote', status: 429 }] };
    expect(problems({ provider_health, summary: { stale_ohlc: 1234, spy_missing: true } })).toEqual([
      'Data incomplete. 2 of 10 Yahoo Finance calls failed (e.g. quote: 429). This board may be missing rows — run Fetch again later.',
      'Stale price cache (refetch failed, last cached bars used): 1,234 tickers.',
      "SPY has no bar of the latest session: the RS rating and Weinstein's relative-strength rule are unknown, so no name passes Weinstein on this Fetch.",
    ]);
  });

  it("carries v1's summary, regime and methodology", () => {
    expect(regimeOf(HEAD)).toMatchObject({ label: 'RISK-OFF', tone: 'neg' });
    expect(summaryProse(HEAD)).toBe(
      'Regime RISK-OFF (SPY 724 < 200DMA 733) — momentum against it. 3,520 stocks in the filtered universe; 525 pass the Minervini gate. ' +
      'Layer 1: three momentum traders (Minervini Trend / Weinstein Stage 2 / Qullamaggie breakout) filter. ' +
      'Layer 2: survivors ranked by the 40/30/30 quality. Strongest 4 LONG. SPY 3mo +1.2%.',
    );
    expect(methodology(HEAD)[1]).toEqual({ screener: 'Quality', criteria: '40 × Minervini rules passed/8', scoring: '0–100; ranks the board' });
  });

  it("the empty states in v1's words (SW8)", () => {
    expect([LOADING_TEXT, NO_FILTER_MATCH_TEXT, NO_RUN_TEXT]).toEqual([
      'Loading the scan…', 'No setups match the current filters.', 'No Swing Potential data yet. Click Refresh to generate it.',
    ]);
    expect(swingNotLoaded('door answered 503')).toBe('The scan did not load (door answered 503). Press Refresh.');
    expect(noDataText({ no_data: true, no_data_reason: 'no_scan_stored', no_data_message: 'No stored scan yet.' })).toBe('No stored scan yet.');
    expect(NO_MATCH_TEXT).toBe("No name met the screeners' thresholds in this scan. That means no setup passed the rules, not that the market had no activity.");
  });

  it('says when the scan is from before version 4', () => {
    expect([outdated(null), outdated(HEAD), outdated({ selection_version: '10' })]).toEqual([null, null, null]);
    for (const version of [undefined, '3', 'v5']) expect(outdated({ selection_version: version })).toMatch(/^Scored before v4/);
  });

  it('dates the footer by the data, with the three horizons', () => {
    expect(swingFooter({ shown: 2, total: 4, asof: '2026-12-08', nowMs: NOW, runId: 'sample0000ab' })).toBe(
      '2 of 4 setups · identity spine (names) · daily bars and market caps (prices store) · 1D: previous close to last close · 1W: five trading days · ' +
      '1M: 21 trading days · as of 8 Dec · 2 days ago · build sample00 · For information only, not financial advice.',
    );
  });
});

/** The strings the phone's test reads too (`v2/android` `SwingTest.kt`), so the two ports cannot drift apart. */
describe('the strings both clients print', () => {
  const X = sample.expected;
  /** The shared sample has v1's own form of these three (as `SwingTest.kt`). */
  const plain = (text: string) => text.replace('Scanned Universe', 'Scanned universe').replace('Avg Quality', 'Average quality').replace('$-', '-$');

  it.each(Object.keys(X.cells) as Array<keyof typeof X.cells>)('%s: the cells, the line under the bar and the levels', (id) => {
    const row = body.rows.find((r) => r.id === id)!;
    const payload = ROWS.find((r) => r.ticker === id)!;
    const shown = texts(id);
    expect(Object.fromEntries(Object.keys(X.cells[id]).map((k) => [k, (METHODS as readonly string[]).includes(k) ? row.cells[`score.${k}`] : shown[k]]))).toEqual(X.cells[id]);
    expect([caption(payload), levelsLine(levelsAt(payload, null))]).toEqual([X.caption[id], X.levels[id]]);
  });

  it('the slider, the rule lines, the tiles, the problems, the summary and the methodology', () => {
    for (const at of X.slider) expect([levelsLine(levelsAt(NWND, at.r)), caption(NWND, at.r)]).toEqual([at.levels, at.caption]);
    expect(Object.fromEntries(gateBlocks(NWND, RULES, HEAD).map((b) => [b.name, b.rules]))).toEqual(Object.fromEntries(Object.entries(X.rules).map(([name, rules]) => [name, rules.map(plain)])));
    expect(scanTiles(HEAD).map((t) => `${t.label} ${t.value} | ${t.comparison}`)).toEqual(X.tiles.map(plain));
    expect(problems({ summary: { stale_ohlc: 1234, spy_missing: true } })).toEqual(X.problems);
    expect(summaryProse(HEAD)).toBe(X.summary);
    expect(methodology(HEAD).map((m) => `${m.screener}: ${m.criteria} · ${m.scoring}`)).toEqual(X.methodology);
  });
});
