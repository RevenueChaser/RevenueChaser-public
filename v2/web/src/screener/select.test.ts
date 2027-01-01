import { describe, expect, it } from 'vitest';

import type { ColumnSpec, Envelope, Row, TableBody } from '../board/envelope';
import { compareValues } from '../format/format';
import { sortValue } from '../components/table';
import sample from './fundamentals.sample.json';
import real from '../../tests/fixtures/fundamentals-real.json';
import { cellTone, COMMODITY, covers, FLAGS_COLUMN, FUND_DATA, fundText, fyReasonLine, gateChip, gateVerdict, keepsAt, latestQuarterLine, newerQuarter, periodAge, periodShort, rulesCoverage, ruleState, SLIDER_START, SLIDERS } from './fundSelect';
import { columnsAt, fmtPct, rowsFor, selectScreener, usd, versionProblem } from './select';

/** Fundamentals plan step 3: the screener prints v1's number forms and keeps v1's two gate rules
 * (`module_fundamentals/report.py`), over a curated sample of ten large US-listed SEC filers (no ETFs). */
const ENVELOPE = sample as unknown as Envelope;
const NOW = Date.parse('2026-12-10T00:00:00Z');
const VIEW = selectScreener(ENVELOPE, NOW, FUND_DATA)!;
const MAIN = VIEW.panels[0].body as TableBody;
const TURN = VIEW.panels[1].body as TableBody;

function col(body: TableBody, key: string): ColumnSpec {
  return body.columns.find((c) => c.key === key)!;
}
function row(body: TableBody, id: string): Row {
  return body.rows.find((r) => r.id === id)!;
}
function text(body: TableBody, id: string, key: string): string {
  return fundText(col(body, key), row(body, id).cells[key]);
}

describe('v1 formatters', () => {
  it('usd: T and B with two decimals, M and K with one, whole dollars below', () => {
    expect([usd(4.43e12), usd(9.9999e11), usd(-1.2e12, '€')]).toEqual(['$4.43T', '$999.99B', '-€1.20T']);
    expect(usd(8.31e10)).toBe('$83.10B');
    expect(usd(-2.5e6)).toBe('-$2.5M');
    expect(usd(1234)).toBe('$1.2K');
    expect(usd(182.4)).toBe('$182');
  });

  it('fmtPct: a fraction with one decimal and no sign', () => {
    expect(fmtPct(1.142)).toBe('114.2%');
    expect(fmtPct(-0.042)).toBe('-4.2%');
  });

  it('newerQuarter: names a quarter filed after the period the card read', () => {
    expect(newerQuarter({ anchor_period_end: '2025-12-31', latest_quarter_end: '2026-09-30' })).toBe('Newer 10-Q Q3/2026');
    expect(newerQuarter({ quality_period_end: '2026-09-30', latest_quarter_end: '2026-09-30' })).toBeNull();
    expect(newerQuarter({ anchor_period_end: '2025-12-31' })).toBeNull();
    expect(latestQuarterLine({ latest_quarter_end: '2026-09-30' })).toBe('Newest 10-Q: Q3/2026, ended 2026-09-30');
    expect(latestQuarterLine({})).toBeNull();
    // #2176 L2: a 52/53-week end in a month's first 7 days closes the month before, as the scan labels it.
    expect(latestQuarterLine({ latest_quarter_end: '2026-10-03' })).toBe('Newest 10-Q: Q3/2026, ended 2026-10-03');
    expect(latestQuarterLine({ latest_quarter_end: '2026-01-02' })).toBe('Newest 10-Q: Q4/2025, ended 2026-01-02');
    expect(latestQuarterLine({ latest_quarter_end: '2026-10-08' })).toBe('Newest 10-Q: Q4/2026, ended 2026-10-08');
  });

  it('fyReasonLine: why a card reads the fiscal year while a newer quarter is filed (#2171)', () => {
    expect(fyReasonLine({ fy_reason: 'balance_missing:total_debt' })).toBe('Reads the fiscal year: the newest 10-Q has no total debt');
    expect(fyReasonLine({ fy_reason: 'flow_missing:operating_cash_flow+capex' })).toBe('Reads the fiscal year: the newest 10-Q has no year to date of operating cash flow, capex');
    expect(fyReasonLine({ fy_reason: 'flow_missing:gross_profit' })).toBe('Reads the fiscal year: the newest 10-Q has no year to date of gross profit');
    expect(fyReasonLine({ fy_reason: 'debt_from_10k_note' })).toBe("Reads the fiscal year: its debt comes from the 10-K's note, which no quarter repeats");
    expect(fyReasonLine({ fy_reason: 'something_new' })).toBe('Reads the fiscal year: something_new');
    expect(fyReasonLine({})).toBeNull();
  });

  it('periodShort: the Rule of 40 window, TTM or FY, without the comparison', () => {
    expect(periodShort('Q3/2026 vs Q3/2025')).toBe('TTM Q3/2026');
    expect(periodShort('FY2025 vs FY2024')).toBe('FY2025');
    expect(periodShort('FY2025')).toBe('FY2025');
    expect(periodShort('latest')).toBe('latest');
  });

  it('periodAge: months since the period ended, empty when no end is known', () => {
    expect(periodAge({ quality_period_end: '2026-09-26' }, NOW)).toBe('ended 2 mo ago');
    expect(periodAge({ anchor_period_end: '2026-08-29' }, NOW)).toBe('ended 3 mo ago');
    expect(periodAge({}, NOW)).toBe('');
  });
});

describe('rows from the layout and data', () => {
  it('draws one row per payload row, in the payload order', () => {
    expect(MAIN.rows).toHaveLength(10);
    expect(MAIN.rows.map((r) => r.id).slice(0, 3)).toEqual(['NVDA', 'MSFT', 'AAPL']);
    expect(TURN.rows).toHaveLength(2);
  });

  it('prints each cell in v1 form', () => {
    expect(text(MAIN, 'NVDA', 'ticker')).toBe('NVDA');
    expect(row(MAIN, 'NVDA').cells.name).toBe('NVIDIA Corp');
    expect(text(MAIN, 'NVDA', 'rev_growth_ttm')).toBe('114.2%');
    expect(text(MAIN, 'NVDA', 'fcf_margin')).toBe('46.8%');
    expect(text(MAIN, 'NVDA', 'market_cap')).toBe('$4.43T');
    expect(text(MAIN, 'AAPL', 'roic')).toBe('56.2%');
    expect(text(MAIN, 'COST', 'market_cap')).toBe('$400.00B');
    expect(text(MAIN, 'AAPL', 'quality_score')).toBe('3/3');
    expect(text(MAIN, 'ADBE', 'momentum_score')).toBe('0/3');
    expect(text(MAIN, 'MSFT', 'period')).toBe('TTM Q1 FY2027');
    expect(row(MAIN, 'AAPL').cells._age).toBe('ended 2 mo ago');
  });

  it('stacks the price with 1D and 1W as percentages', () => {
    const cell = row(MAIN, 'NVDA').cells.price as { price: number; d1: number; w1: number };
    expect(cell.price).toBe(182.4);
    expect(cell.d1).toBeCloseTo(0.44, 10);
    expect(cell.w1).toBeCloseTo(-2.13, 10);
  });

  it('marks the ADR on the cap second line', () => {
    expect(col(MAIN, 'market_cap').detailKey).toBe('_adr');
    expect(row(MAIN, 'TSM').cells._adr).toBe('⚠ ADR');
    expect(row(MAIN, 'MSFT').cells._adr).toBeNull();
  });

  it('shows — in the place of a missing value (FU12)', () => {
    const snow = row(MAIN, 'SNOW');
    expect(snow.cells.roic).toBeNull();
    expect(snow.cells.fcf_margin).toBeNull();
    expect(snow.cells.price).toEqual({ price: null, d1: null, w1: null });
    expect(text(MAIN, 'SNOW', 'roic')).toBe('—');
    expect(text(MAIN, 'SNOW', 'ro40')).toBe('—');
  });

  it('prints the Turnaround cells as v1 does', () => {
    expect(text(TURN, 'INTC', 'fcf_turn')).toBe('✓');
    expect(text(TURN, 'INTC', 'ro40_up10')).toBe('—');
    expect(text(TURN, 'INTC', 'ebit_margin_fy0')).toBe('-4.2%');
    expect(text(TURN, 'INTC', 'ro40_change')).toBe('+12.3');
    expect(text(TURN, 'BA', 'ro40_change')).toBe('-3.0');
    expect(text(TURN, 'INTC', 'fy0')).toBe('FY2025');
    expect(text(TURN, 'BA', 'fy0')).toBe('—');
    expect(text(TURN, 'BA', 'ebit_margin_fy0')).toBe('—');
    expect(text(TURN, 'INTC', 'status')).toBe('Selected');
  });

  it('falls back to the inline rows when the body names no data list', () => {
    const body: TableBody = { kind: 'table', columns: [], rows: [{ id: 'x', cells: {} }] };
    expect(rowsFor(body, {}, NOW, FUND_DATA)).toEqual(body.rows);
  });
});

describe('v1 gate rules', () => {
  const g = (passed: boolean, rules: Array<boolean | null>) => ({ passed, rules: rules.map((p) => ({ passed: p })) });

  it('ruleState: the Rule of 40 reads its one rule', () => {
    expect(ruleState({ gates: { rule_of_40: g(true, [true]) } }, 'rule_of_40')).toBe('pass');
    expect(ruleState({ gates: { rule_of_40: g(false, [false]) } }, 'rule_of_40')).toBe('fail');
    expect(ruleState({ gates: { rule_of_40: g(false, [null]) } }, 'rule_of_40')).toBe('unknown');
    expect(ruleState({ gates: { rule_of_40: g(false, []) } }, 'rule_of_40')).toBe('unknown');
  });

  it('ruleState: the others pass, else any unknown input is unknown, else fail', () => {
    expect(ruleState({ gates: { quality: g(true, [true, null]) } }, 'quality')).toBe('pass');
    expect(ruleState({ gates: { quality: g(false, [false, null]) } }, 'quality')).toBe('unknown');
    expect(ruleState({ gates: { quality: g(false, [false, true]) } }, 'quality')).toBe('fail');
    expect(ruleState({}, 'momentum')).toBe('unknown');
  });

  it('the window verdict: PASS if passed, FAIL if any rule failed, else UNKNOWN', () => {
    expect(gateVerdict(g(true, [true]))).toBe('PASS');
    expect(gateVerdict(g(false, [false, null]))).toBe('FAIL');
    expect(gateVerdict(g(false, [true, null]))).toBe('UNKNOWN');
    expect(gateVerdict(null)).toBe('UNKNOWN');
  });

  it('carries both rules on the sample rows, where they differ', () => {
    // SNOW's Momentum has a failed rule and an unknown one: the chip says unknown, the window says FAIL.
    expect(row(MAIN, 'SNOW').cells['gate.momentum']).toBe('unknown');
    expect(row(MAIN, 'SNOW').cells['verdict.momentum']).toBe('FAIL');
    expect(row(MAIN, 'ADBE').cells['gate.momentum']).toBe('fail');
    expect(row(MAIN, 'NVDA').cells['gate.rule_of_40']).toBe('pass');
    expect(row(MAIN, 'SNOW').cells['gate.rule_of_40']).toBe('unknown');
  });
});

describe('sort', () => {
  it('sinks the missing value whichever way the column points', () => {
    for (const direction of ['desc', 'asc'] as const) {
      for (const key of ['roic', 'price', 'ro40']) {
        const order = [...MAIN.rows].sort((a, b) => compareValues(sortValue(a, key), sortValue(b, key), direction));
        expect(order.at(-1)?.id).toBe('SNOW');
      }
    }
  });
});

describe('W10 gate chips and W16 Turnaround marks (as Android draws them)', () => {
  it('a gate column is a chip: the score, toned pass pos, fail neg, unknown amber', () => {
    expect(gateChip(col(MAIN, 'ro40'), row(MAIN, 'NVDA'))).toEqual({ label: '161.0', tone: 'pos' });
    expect(gateChip(col(MAIN, 'momentum_score'), row(MAIN, 'ADBE'))).toEqual({ label: '0/3', tone: 'neg' });
    expect(gateChip(col(MAIN, 'ro40'), row(MAIN, 'SNOW'))).toEqual({ label: '—', tone: 'amber' });
    expect(gateChip(col(MAIN, 'roic'), row(MAIN, 'NVDA'))).toBeNull();
  });

  it("the Ro40 chip prints v1's gate score, not the column rounded: 39.96 is 39.9, never 40 (DF86)", () => {
    const gates = { rule_of_40: { passed: false, score: '39.9', rules: [{ passed: false }] } };
    const [r] = rowsFor(MAIN, { rows: [{ ticker: 'X', ro40: 39.96, gates }] }, NOW, FUND_DATA);
    expect(gateChip(col(MAIN, 'ro40'), r)).toEqual({ label: '39.9', tone: 'neg' });
    expect(r.cells.ro40).toBe(39.96); // the sort keeps the number
  });

  it('an FY EBITDA card shows its margin and names it: the EBITDA margin that stood in (#2175 M5)', () => {
    const rows = rowsFor(MAIN, { rows: [{ ticker: 'APP', ro40_basis: 'FY EBITDA', fcf_margin: 0.6 }, { ticker: 'X', ro40_basis: 'TTM', fcf_margin: 0.2 }] }, NOW, FUND_DATA);
    expect(rows.map((r) => [r.cells.fcf_margin, r.cells._ebitda])).toEqual([[0.6, 'EBITDA'], [0.2, null]]);
    expect(rows.map((r) => sortValue(r, 'fcf_margin'))).toEqual([null, 0.2]); // on screen, not ranked (#3379)
  });

  it('the commodity key is on a row only when the payload says commodity', () => {
    const data = { turnaround: [{ ticker: 'XOM', commodity: true }, { ticker: 'INTC', commodity: false }] };
    const [xom, intc] = rowsFor(TURN, data, NOW, FUND_DATA);
    expect(xom.cells.commodity).toBe(COMMODITY);
    expect(intc.cells.commodity).toBeUndefined();
  });

  it('a negative FY0 EBIT margin takes the negative tone; a missing one none', () => {
    expect(cellTone(col(TURN, 'ebit_margin_fy0'), row(TURN, 'INTC'))).toBe('neg');
    expect(cellTone(col(TURN, 'ebit_margin_fy0'), row(TURN, 'BA'))).toBeNull();
    expect(cellTone(col(TURN, 'ro40_change'), row(TURN, 'INTC'))).toBeNull();
  });

  it("FU9: a Turnaround signal's ✓ and Selected are green, Pool amber, a missed signal plain", () => {
    expect(cellTone(col(TURN, 'fcf_turn'), row(TURN, 'INTC'))).toBe('pos');
    expect(cellTone(col(TURN, 'ro40_up10'), row(TURN, 'INTC'))).toBeNull();
    expect(cellTone(col(TURN, 'status'), row(TURN, 'INTC'))).toBe('pos');
    expect(cellTone(col(TURN, 'status'), { id: 'x', cells: { status: 'Pool' } })).toBe('amber');
  });
});

describe('the Flags column (FU5): v1 card badges in one cell', () => {
  const cells = (c: Record<string, unknown>) => rowsFor(MAIN, { rows: [{ ticker: 'X', ...c }] }, NOW, FUND_DATA)[0].cells;
  const event = { items: ['4.01', '5.02'], last_filing_date: '2026-11-02' };
  const audit = [{ kind: 'restatement', date: '2026-03-10' }, { kind: 'restatement', date: '2025-01-10' }, { kind: 'officer_change', date: '2026-02-01' }];

  it('puts the first badge on the cell and the rest under it, each in full in the title', () => {
    const x = cells({ distorted: true, corporate_event: event, audit });
    // The 8-K and the audit feed both say CEO/CFO change: one badge, both in the title.
    expect([x.flags, x._flags]).toEqual(['Distorted', 'Auditor change +2']);
    expect(String(x['title.flags']).split('\n')).toHaveLength(3);
    expect(x['title.flags']).toContain('Auditor change (8-K 4.01) · CEO/CFO change (8-K 5.02) 2 Nov 2026');
    expect(cellTone(FLAGS_COLUMN, { id: 'X', cells: x })).toBe('amber');
  });

  it('two audit badges give a name on each line, never the first one\'s month (#3379)', () => {
    const two = cells({ audit });
    expect([two.flags, two._flags]).toEqual(['Restatement', 'CEO/CFO change']);
    const three = cells({ audit, anchor_period_end: '2025-12-31', latest_quarter_end: '2026-09-30' });
    expect([three.flags, three._flags]).toEqual(['Restatement', 'CEO/CFO change +1']);
    expect(three['title.flags']).toContain('Mar 2026');
  });

  it('a badge alone fills both lines; no badge is a missing value', () => {
    expect([cells({ audit: audit.slice(2) }).flags, cells({ audit: audit.slice(2) })._flags]).toEqual(['CEO/CFO change', 'Feb 2026']);
    const late = cells({ anchor_period_end: '2025-12-31', latest_quarter_end: '2026-09-30' });
    expect([late.flags, late._flags, late._age]).toEqual(['Newer 10-Q', 'Q3/2026', 'ended 11 mo ago']);
    expect(cells({}).flags).toBeNull();
  });

  it('FU5, FU6: a marked cell says why', () => {
    const x = cells({ old_period: true, distorted: true, adr: true, anchor_period_end: '2018-12-31' });
    expect(x['title.period']).toBe('Old year: the period the rules read ended 31 Dec 2018: its rules are unknown');
    expect(x['title.rev_growth_ttm']).toContain('manual look');
    expect(x['title._adr']).toBe("ADR: the cap is the issuer's and ignores the depositary ratio");
  });
});

describe('the Long-term tab (#61)', () => {
  const LONG = VIEW.panels[2].body as TableBody;

  it('a score with a part missing says "2/3" under it and is marked; the missing part is a dash', () => {
    const first = LONG.rows[0];
    expect([text(LONG, first.id, 'score'), first.cells[col(LONG, 'score').detailKey!]]).toEqual(['79', '2/3']);
    expect(first.partial).toEqual(['score']);
    expect(text(LONG, first.id, 'l')).toBe('—');
    expect(LONG.rows[1].cells.f_parts).toBe('3/4');
  });

  it('a score with all three parts carries no mark', () => {
    const full = LONG.rows[2];
    expect(full.partial).toBeUndefined();
    expect(full.cells.parts).toBeNull();
    expect([LONG.rows[0].cells.name, full.cells.name]).toEqual(['NVIDIA Corp', 'Merger filing 16 Nov · Apple Inc']);
    expect(text(LONG, full.id, 'l')).toBe('80');
  });
});

describe('the detail rail of a Turnaround pool row (W16)', () => {
  it('reads the pool row as it reads the list rows', () => {
    const data = { rows: [], turnaround: [{ ticker: 'INTC', sector: 'Technology' }], turnaround_pool: [{ ticker: 'GOLF', sector: 'Basic Materials' }] };
    const view = selectScreener({ layout: ENVELOPE.layout, data }, NOW, FUND_DATA)!;
    const turn = view.panels.find((p) => p.body.kind === 'table' && p.body.rowsFrom === 'turnaround')!;
    expect(view.rails[turn.id].GOLF).toEqual({ ticker: 'GOLF', sector: 'Basic Materials' });
    expect(view.rails[turn.id].INTC).toEqual({ ticker: 'INTC', sector: 'Technology' });
  });

  it('carries the newest quarter and the fiscal-year reason, so the period lines can say them (#2171)', () => {
    const data = { rows: [], turnaround: [{ ticker: 'ULTA', latest_quarter_end: '2026-11-01', fy_reason: 'balance_missing:total_debt' }] };
    const view = selectScreener({ layout: ENVELOPE.layout, data }, NOW, FUND_DATA)!;
    const turn = view.panels.find((p) => p.body.kind === 'table' && p.body.rowsFrom === 'turnaround')!;
    const rail = view.rails[turn.id].ULTA;
    expect(latestQuarterLine(rail)).toBe('Newest 10-Q: Q4/2026, ended 2026-11-01');
    expect(fyReasonLine(rail)).toBe('Reads the fiscal year: the newest 10-Q has no total debt');
  });
});

describe('W8: the Sector column at 1884 px', () => {
  it('follows the ticker when wide, and carries each row\'s sector', () => {
    expect(columnsAt(MAIN.columns, false)).toBe(MAIN.columns);
    expect(columnsAt(MAIN.columns, true).slice(0, 3).map((c) => c.key)).toEqual(['ticker', 'sector', 'period']);
    expect(columnsAt(TURN.columns, true)).toBe(TURN.columns); // Turnaround has its own Sector column
    expect(row(MAIN, 'NVDA').cells.sector).toBe('Technology');
  });
});

describe('the envelope version (as the APK `parseScreener`)', () => {
  it('reads version 1 and refuses any other, so the screen shows its did-not-load state', () => {
    expect(versionProblem(ENVELOPE, 'module_fundamentals')).toBeNull();
    expect(versionProblem({ ...ENVELOPE, schema_version: 2 }, 'module_fundamentals')).toBe(
      'module_fundamentals sent envelope schema_version 2; this page reads 1',
    );
    expect(versionProblem({}, 'module_fundamentals')).not.toBeNull();
  });
});

describe('the Rules section counts (avo 10 Dec 2026)', () => {
  it('counts each sub-rule as pass, fail or unknown, and each rule by its verdict', () => {
    const gate = (name: string, passed: boolean, rules: Array<boolean | null>) => ({
      name,
      passed,
      rules: rules.map((p, i) => ({ label: `${name} ${i}`, threshold: '≥ 1', passed: p })),
    });
    const rails = {
      A: { gates: { rule_of_40: gate('Rule of 40', true, [true]), quality: gate('Quality', false, [true, false]) } },
      B: { gates: { rule_of_40: gate('Rule of 40', false, [null]), quality: gate('Quality', true, [true, true]) } },
    };
    const { rows, passed } = rulesCoverage(rails);
    expect(rows.map((r) => [r.label, r.pass, r.fail, r.unknown])).toEqual([
      ['Rule of 40 0', 1, 0, 1],
      ['Quality 0', 2, 0, 0],
      ['Quality 1', 1, 1, 0],
    ]);
    expect(passed).toEqual([
      { gate: 'Rule of 40', count: 1 },
      { gate: 'Quality', count: 1 },
      { gate: 'Momentum', count: 0 },
    ]);
  });

  it('recounts a rule at a moved slider and its gate with it (avo 12 Dec 2026)', () => {
    const card = (actual: number | null, passed: boolean | null) => ({
      gates: { rule_of_40: { name: 'Rule of 40', passed: passed === true, rules: [{ id: 'ro40', actual, passed }] } },
    });
    const rails = { A: card(55, true), B: card(30, false), C: card(null, null) };
    const at = (ro40: number) => rulesCoverage(rails, { ...SLIDER_START, ro40 });
    expect(at(40).rows[0]).toMatchObject({ pass: 1, fail: 1, unknown: 1 });
    expect(at(25).rows[0]).toMatchObject({ pass: 2, fail: 0, unknown: 1 });
    expect(at(25).passed[0]).toEqual({ gate: 'Rule of 40', count: 2 });
    expect(at(60).passed[0]).toEqual({ gate: 'Rule of 40', count: 0 });
  });

  it("keeps an untouched gate's own verdict when another gate's slider moves, and drops a moved rule's scan text", () => {
    // Quality passed by the scan with a rule it did not judge (a waiver): moving Rule of 40 must not drop it.
    const card = {
      gates: {
        rule_of_40: { name: 'Rule of 40', passed: true, rules: [{ id: 'ro40', actual: 55, passed: true, threshold: '≥ 40%' }] },
        quality: { name: 'Quality', passed: true, rules: [{ id: 'q1', passed: null, threshold: '≥ 1' }] },
      },
    };
    const { rows, passed } = rulesCoverage({ A: card }, { ...SLIDER_START, ro40: 50 });
    expect(passed.map((p) => p.count)).toEqual([1, 1, 0]);
    expect(rows.map((r) => [r.id, r.threshold])).toEqual([
      ['ro40', ''],
      ['q1', '≥ 1'],
    ]);
  });

  it("keys a sub-rule by its id, so a card's own FY or TTM label does not split it (Fable H1)", () => {
    const card = (label: string, passed: boolean) => ({ gates: { rule_of_40: { name: 'Rule of 40', passed, rules: [{ id: 'ro40', label, passed }] } } });
    const { rows } = rulesCoverage({ A: card('Revenue growth + FCF margin (FY)', true), B: card('Revenue growth + FCF margin (TTM)', false) });
    expect(rows.map((r) => [r.id, r.label, r.pass, r.fail])).toEqual([['ro40', 'Revenue growth + FCF margin', 1, 1]]);
  });
});

describe('the threshold sliders (avo 10 Dec 2026)', () => {
  const slider = (id: string) => SLIDERS.find((s) => s.id === id)!;
  const ro40 = (actual: unknown, passed: boolean | null) => ({ gates: { rule_of_40: { rules: [{ id: 'ro40', actual, passed }] } } });

  it('counts the cards that clear a threshold, of the cards the scan judged', () => {
    const cards = [ro40(55, true), ro40(40, true), ro40(12, false), ro40(null, null)];
    expect(covers(cards, slider('ro40'), 40)).toEqual({ pass: 2, data: 3, fixed: 0 });
    expect(covers(cards, slider('ro40'), 60)).toEqual({ pass: 0, data: 3, fixed: 0 });
    // Starts where the scan's own rule stands.
    expect(slider('ro40').start).toBe(40);
  });

  it('a value the scan set aside stays unknown, and a judged text value keeps its verdict (Fable H2)', () => {
    // CRMD: Ro40 672.5 that the scan distrusts (passed null) is not counted at any threshold.
    expect(covers([ro40(672.5, null)], slider('ro40'), 40)).toEqual({ pass: 0, data: 0, fixed: 0 });
    // AGPU: net debt / EBITDA "Net cash" passed in the scan, and still passes here.
    const debt = (actual: unknown, passed: boolean) => ({ gates: { quality: { rules: [{ id: 'net_debt_ebitda', actual, passed }] } } });
    expect(covers([debt('Net cash', true), debt(2.9, true), debt(3, false)], slider('net_debt_ebitda'), 3)).toEqual({ pass: 2, data: 3, fixed: 1 });
  });

  it('growth or ROIC is one rule with two sliders', () => {
    const q = (g: number | null, r: number | null, passed: boolean | null) => ({
      rev_growth_ttm: g,
      roic: r,
      gates: { quality: { rules: [{ id: 'growth_or_roic', actual: g ?? r, passed }] } },
    });
    const cards = [q(0.25, 0.05, true), q(0.1, 0.2, true), q(null, 0.1, false), q(null, null, null)];
    expect(covers(cards, slider('growth'), 0.2, { slider: slider('roic'), t: 0.15 })).toEqual({ pass: 2, data: 3, fixed: 0 });
  });

  it('on real cards, a growth the scan set aside never decides the rule on a slider (Grok round 1)', () => {
    const rows = (real as unknown as { rows: Record<string, unknown>[] }).rows;
    const crmd = rows.filter((r) => r.ticker === 'CRMD');
    // CRMD: growth 617% is DISTORTED; only its ROIC (45.5%) can carry the rule.
    expect(covers(crmd, slider('roic'), 0.15, { slider: slider('growth'), t: 0.2 })).toEqual({ pass: 1, data: 1, fixed: 0 });
    expect(covers(crmd, slider('roic'), 0.5, { slider: slider('growth'), t: 0.2 })).toEqual({ pass: 0, data: 1, fixed: 0 });
    // At the scan's own thresholds every real card the scan passed still passes.
    const passed = rows.filter((r) => (r.gates as { quality: { rules: { passed: unknown }[] } }).quality.rules[0].passed === true).length;
    expect(covers(rows, slider('growth'), 0.2, { slider: slider('roic'), t: 0.15 }).pass).toBe(passed);
  });

  it('a moved slider keeps only the cards that clear it; a rule the scan left unknown drops out (avo 11 Dec 2026)', () => {
    expect(keepsAt(ro40(672.5, null), SLIDER_START)).toBe(true);
    const at = { ...SLIDER_START, ro40: 60 };
    expect(keepsAt(ro40(55, true), at)).toBe(false);
    expect(keepsAt(ro40(80, true), at)).toBe(true);
    expect(keepsAt(ro40(672.5, null), at)).toBe(false);
    // Moving ROIC tests growth-or-ROIC as one rule: CRMD's distorted growth does not carry it past ROIC 50%.
    const crmd = (real as unknown as { rows: Record<string, unknown>[] }).rows.find((r) => r.ticker === 'CRMD')!;
    expect(keepsAt(crmd, { ...SLIDER_START, roic: 0.4 })).toBe(true);
    expect(keepsAt(crmd, { ...SLIDER_START, roic: 0.5 })).toBe(false);
  });
});
