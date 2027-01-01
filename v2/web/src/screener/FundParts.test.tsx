/** @vitest-environment jsdom */
import { readFileSync } from 'node:fs';

import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ALL_GOOD_TEXT, COUNTRIES_NOTE, DISCLAIMER } from './fund';
import type { ColumnSpec, Row } from '../board/envelope';
import { AboutFold, RailSections, RulesSection, ScanPanel, screenerCell } from './FundParts';
import { ruleParts } from './ScanParts';

/** Fundamentals plan step 5: the rail's fixed sections (W14, W15), the SCAN panel (W2, W3) and the fold (W4). */
const NOW = Date.parse('2026-12-10T09:00:00Z');
const ORDER = ['Gates', 'Period and statements', 'Countries', 'Events and audit', 'Badges'];

function rule(i: number, passed: boolean | null) {
  return { label: `rule ${i}`, threshold: `≥ ${i}`, actual: 0.1 * i, unit: 'pct', passed };
}

const ROW = {
  period: 'FY2026',
  quality_basis: 'FY',
  quality_period_end: '2026-06-30',
  gates: {
    rule_of_40: { name: 'Rule of 40', passed: true, score: '62.0', rules: [rule(1, true)] },
    quality: { name: 'Quality', passed: false, score: '5/7', rules: [1, 2, 3, 4, 5, 6, 7].map((i) => rule(i, i !== 2)) },
    momentum: { name: 'Momentum', passed: false, score: '2/4', rules: [rule(1, true), rule(2, null)] },
  },
  corporate_event: { items: ['2.01', '5.02'], last_filing_date: '2026-11-03' },
  audit: [{ kind: 'restatement', date: '2026-08-14', form: '10-K/A' }],
  sector: 'Technology',
  index: ['S&P 500'],
  distorted: true,
};

function sections(container: HTMLElement) {
  return [...container.querySelectorAll('[data-rc="rail-section"]')];
}

describe('detail rail (W14)', () => {
  it('draws the five sections in one fixed order, for any row', () => {
    const { container } = render(<RailSections row={ROW} countries={null} nowMs={NOW} />);
    expect(sections(container).map((s) => s.getAttribute('aria-label'))).toEqual(ORDER);
  });

  it('an empty section stays in its place and shows "—"', () => {
    const { container } = render(<RailSections row={null} countries={null} nowMs={NOW} />);
    const all = sections(container);
    expect(all.map((s) => s.getAttribute('aria-label'))).toEqual(ORDER);
    for (const s of all) expect(s.querySelector('p')?.textContent).toBe('—');
  });

  it('a Turnaround row has no gates: only the sections it fills are drawn', () => {
    const { container } = render(<RailSections row={{ ticker: 'NWND', sector: 'Energy' }} countries={null} nowMs={NOW} />);
    expect(sections(container).map((s) => s.getAttribute('aria-label'))).toEqual(['Badges']);
  });

  it('fills period, events, audit and badges in v1 words', () => {
    const { container } = render(<RailSections row={ROW} countries={null} nowMs={NOW} />);
    const [, period, countries, events, badges] = sections(container);
    expect(period.textContent).toContain('FY2026 · ended 5 mo ago');
    expect(countries.textContent).toContain('—');
    expect(events.textContent).toContain('Deal closed (8-K 2.01) · CEO/CFO change (8-K 5.02) 3 Nov 2026');
    expect(events.textContent).toContain('Restatement · Aug 2026');
    expect(events.textContent).toContain('14 Aug 2026 10-K/A');
    expect(badges.textContent).toContain('Technology');
    expect(badges.textContent).toContain('Distorted');
  });

  it('countries: v1 table, its own currency, and the note', () => {
    const g = {
      period_end: '2025-12-31',
      unit: 'CAD',
      summary: { areas: 2, agree: 1, compared: 2 },
      rows: [
        { label: 'Canada', value: 2e9, compustat: 2.01e9, kind: 'agree', diff: 0.005 },
        { label: 'Americas', value: 5e8, compustat: null, kind: 'region', weak: true },
      ],
    };
    const { container } = render(<RailSections row={ROW} countries={g} nowMs={NOW} />);
    const text = sections(container)[2].textContent ?? '';
    expect(text).toContain('fiscal year to 31 Dec 2025 · 2 areas · 1 of 2 countries within 2% of Compustat');
    expect(text).toContain('C$2.00B');
    expect(text).toContain('✓ 0.5%');
    expect(text).toContain('weak');
    expect(text).toContain(COUNTRIES_NOTE);
    // v1's tones by kind, and v1's tooltip on a row that was not compared.
    const diffs = [...sections(container)[2].querySelectorAll('tbody td:last-child')];
    expect(diffs.map((d) => d.getAttribute('data-kind'))).toEqual(['agree', 'nc']);
    expect(diffs[1].getAttribute('title')).toBe('Not compared: Compustat has no one region code for this label (Asia Pacific, EMEA)');
    expect(diffs[0].getAttribute('title')).toBeNull();
    const css = readFileSync(`${process.cwd()}/src/components/components.css`, 'utf8')  // jsdom: import.meta.url is no file URL;
    for (const kind of ['agree', 'near', 'far', 'nc']) expect(css).toContain(`.rc-geo td[data-kind='${kind}']`);
  });
});

describe('gates in the rail (W15, avo D5 = B)', () => {
  it('the window verdict: PASS, FAIL when a rule failed, else UNKNOWN', () => {
    const { container } = render(<RailSections row={ROW} countries={null} nowMs={NOW} />);
    const gates = [...container.querySelectorAll('[data-rc="gate"]')];
    expect(gates.map((g) => g.querySelector('[data-rc="chip"]')?.textContent)).toEqual(['Pass', 'Fail', 'Unknown']);
    expect(gates[1].textContent).toContain('5/7 · fiscal year to 30 Jun 2026');
  });

  it('three rule lines, then "Show all rules" opens the rest', () => {
    const { container, getByText } = render(<RailSections row={ROW} countries={null} nowMs={NOW} />);
    const quality = () => container.querySelectorAll('[data-rc="gate"]')[1];
    expect(quality().querySelectorAll('[data-rc="rule"]')).toHaveLength(3);
    expect(quality().querySelectorAll('[data-rc="rule"]')[1].getAttribute('title')).toBe('✗ rule 2 · ≥ 2 · 20.0%');
    // The label says the 2 already, so the threshold is not drawn again.
    expect(quality().querySelectorAll('[data-rc="rule"]')[1].textContent).toBe('✗rule 220.0%');
    // Momentum has two rules: no link.
    expect(container.querySelectorAll('[data-rc="gate"]')[2].querySelector('button')).toBeNull();
    fireEvent.click(getByText('Show all rules'));
    expect(quality().querySelectorAll('[data-rc="rule"]')).toHaveLength(7);
    expect(quality().querySelector('button')).toBeNull();
  });

  it('another row opens with three rule lines again, not with the last row\'s "all"', () => {
    const { container, getByText, rerender } = render(<RailSections row={{ ...ROW, ticker: 'AAA' }} countries={null} nowMs={NOW} />);
    fireEvent.click(getByText('Show all rules'));
    rerender(<RailSections row={{ ...ROW, ticker: 'BBB' }} countries={null} nowMs={NOW} />);
    expect(container.querySelectorAll('[data-rc="gate"]')[1].querySelectorAll('[data-rc="rule"]')).toHaveLength(3);
  });
});

it.each([
  // The label says the threshold's number: it is not drawn again; otherwise it is.
  ['✓ Gross margin ≥30% · ≥ 30% · 48.8%', { mark: '✓', label: 'Gross margin ≥30%', threshold: '', actual: '48.8%' }],
  ['✓ Net Debt / EBITDA < 3× · < 3.0× · 0.14×', { mark: '✓', label: 'Net Debt / EBITDA < 3×', threshold: '', actual: '0.14×' }],
  ['? 6-month RS vs SPY positive · > 0 pp · N/A', { mark: '?', label: '6-month RS vs SPY positive', threshold: '> 0 pp', actual: 'N/A' }],
  ['a line of another shape', null],
])('a rule line in its parts: %s', (text, want) => expect(ruleParts(text)).toEqual(want));

describe('SCAN panel and the fold', () => {
  it('a clean run is one thin strip: the counts, the regime chip and one all-good line', () => {
    const { container } = render(<ScanPanel head={{ universe_total: 4210, distorted_count: 0, regime: 'RISK-OFF', data_quality: { non_usd_measured: 3 } }} />);
    const items = [...container.querySelectorAll('[data-rc="scan-item"]')];
    expect(items.map((t) => t.textContent)).toEqual(['Universe 4210', 'Distorted 0']);
    // v1's comparison texts stay, as each count's title.
    expect(items.map((t) => t.getAttribute('title'))).toEqual(['US-listed · all caps', 'manual review']);
    expect(container.querySelector('[data-rc="chip"]')?.textContent).toBe('RegimeRisk-off');
    expect(container.querySelector('[data-rc="all-good"]')?.textContent).toBe(ALL_GOOD_TEXT);
    expect(container.querySelector('[data-rc="banner"]')).toBeNull();
    // avo 10 Dec 2026 (compact upper panels): no panel head or body, no tiles; every part is a child of the strip.
    expect(container.querySelector('.rc-panel-head, .rc-panel-body, [data-rc="tile"]')).toBeNull();
    expect(container.querySelector('[data-rc="scan"].rc-scan-strip > [data-rc="all-good"]')).toBeTruthy();
  });

  it('problems are one note at the strip\'s end that opens to every banner', () => {
    const { container } = render(
      <ScanPanel head={{ summary: { spy_missing: true, ifrs_quality_unjudged: 4 }, data_quality: { non_usd_measured: 3 } }} />,
    );
    const note = container.querySelector('[data-rc="scan"] > details[data-rc="scan-notes"]') as HTMLDetailsElement;
    expect(note.open).toBe(false);
    expect(note.querySelector('summary')?.textContent).toMatch(/ \+1 more$/);
    expect(note.querySelectorAll('[data-rc="banner"]')).toHaveLength(2);
    expect(container.querySelector('[data-rc="all-good"]')).toBeNull();
  });

  it('the fold is closed and carries the disclaimer', () => {
    const { container } = render(<AboutFold head={{}} />);
    const fold = container.querySelector('details[data-rc="about"]') as HTMLDetailsElement;
    expect(fold.open).toBe(false);
    expect(fold.querySelector('summary')?.textContent).toBe('About these figures');
    expect(fold.textContent).toContain(DISCLAIMER);
    // FU2: v1's help is whole here, its Fetch / Refresh sentences and the filing-note paragraph included.
    expect(fold.textContent).toContain('Fetch runs the scan and stores the scores. Refresh shows the last Fetch');
    expect(fold.textContent).toContain('go whole, no cap; the largest measured segment note is 64,294 characters');
  });

  it("N3: the fold says the data's day and the scan's counts, over the funnel; a run without the line shows none", () => {
    const line = 'Data: close of 8 Dec · 4 shown of 5,123 stored · 2 left out for a data gap';
    const { container, rerender } = render(<AboutFold head={{ scan_line: line }} />);
    expect(container.querySelector('[data-rc="about"] [data-rc="scan-line"]')?.textContent).toBe(line);
    rerender(<AboutFold head={{ scan_line: '' }} />);
    expect(container.querySelector('[data-rc="scan-line"]')).toBeNull();
  });

  it("FU8: a region's Compustat figure says which countries it adds", () => {
    const rows = [
      { label: 'Europe', kind: 'agree', diff: 0, value: 10, compustat: 10, compustat_countries: ['France', 'Spain'] },
      { label: 'Japan', kind: 'agree', diff: 0, value: 5, compustat: 5 },
    ];
    const { container } = render(<RailSections row={{ ticker: 'X' }} countries={{ period_end: '2025-12-31', summary: {}, rows }} nowMs={0} />);
    const cells = [...container.querySelectorAll('.rc-geo tbody tr td:nth-child(3)')];
    expect(cells.map((c) => c.getAttribute('title'))).toEqual(['Its region code plus its own rows for France, Spain', null]);
  });
});

describe('screenerCell (W10, W16)', () => {
  const sector: ColumnSpec = { key: 'sector', label: 'Sector', kind: 'text' };
  const margin: ColumnSpec = { key: 'ebit_margin_fy0', label: 'FY0 EBIT margin', kind: 'percent', precision: 1 };
  const ro40: ColumnSpec = { key: 'ro40', label: 'Ro40', kind: 'number', precision: 0 };
  const row = (cells: Row['cells']): Row => ({ id: 'X', cells });

  it('draws a gate column as a toned chip', () => {
    const { container } = render(<>{screenerCell(ro40, row({ ro40: 62, 'gate.rule_of_40': 'fail', 'score.rule_of_40': '62' }), '62')}</>);
    const chip = container.querySelector('[data-rc="chip"]')!;
    expect(chip.textContent).toBe('62');
    expect(chip.getAttribute('data-tone')).toBe('neg');
  });

  it("prints 1D and 1W as v1's priceMoves: one decimal, + from zero up, a missing move — (D2, FU12)", () => {
    const priceCol: ColumnSpec = { key: 'price', label: 'Price', kind: 'price', symbol: '$', precision: 2 };
    const c = render(<>{screenerCell(priceCol, row({ price: { price: 10, d1: 1.23, w1: -3.41 } }), '')}</>).container;
    expect(c.querySelector('.rc-price-d1')?.textContent).toBe('+1.2%');
    expect(c.querySelector('.rc-price-w1')?.textContent).toBe('-3.4%');
    const flat = render(<>{screenerCell(priceCol, row({ price: { price: 10, d1: 0, w1: null } }), '')}</>).container;
    expect(flat.querySelector('.rc-price-d1')?.textContent).toBe('+0.0%');
    expect(flat.querySelector('.rc-price-w1')?.textContent).toBe('—');
  });

  it('FU12: a price cell with no figure at all shows —', () => {
    const priceCol: ColumnSpec = { key: 'price', label: 'Price', kind: 'price', symbol: '$', precision: 2 };
    const c = render(<>{screenerCell(priceCol, row({ price: { price: null, d1: null, w1: null } }), '')}</>).container;
    expect(c.textContent).toBe('—');
  });

  it('puts the commodity badge on the Sector cell only on a commodity row', () => {
    const on = render(<>{screenerCell(sector, row({ sector: 'Energy', commodity: 'commodity' }), 'Energy')}</>).container;
    expect(on.querySelector('[data-rc="chip"]')?.getAttribute('title')).toBe("Energy or Basic Materials: the turn may be the cycle's");
    // A name over the table's 15 characters stays whole, as in v1.
    expect(screenerCell(sector, row({ sector: 'Consumer Cyclical' }), 'Consumer Cycli…')).toBe('Consumer Cyclical');
  });

  it('tones a negative FY0 EBIT margin and leaves a positive one as text', () => {
    const { container } = render(<>{screenerCell(margin, row({ ebit_margin_fy0: -0.042 }), '-4.2%')}</>);
    expect(container.querySelector('[data-tone="neg"]')?.textContent).toBe('-4.2%');
    expect(screenerCell(margin, row({ ebit_margin_fy0: 0.1 }), '10.0%')).toBeUndefined();
  });
});

describe('Rules tab table (avo 11 Dec 2026: rule, then its sub-rules, then the next rule)', () => {
  it('each rule row is followed by its own sub-rules, and the sliders are not on this tab', () => {
    const card = (q: boolean) => ({
      gates: {
        rule_of_40: { name: 'Rule of 40', passed: true, rules: [{ id: 'ro40', label: 'Ro40', passed: true }] },
        quality: { name: 'Quality', passed: q, rules: [{ id: 'gross_margin', label: 'GM', passed: q }, { id: 'net_debt_ebitda', label: 'ND', passed: true }] },
      },
    });
    const { container } = render(<RulesSection rails={{ A: card(true), B: card(false) }} head={null} />);
    const kinds = [...container.querySelectorAll('[data-rc="rules-coverage"] tbody tr')].map((tr) => tr.getAttribute('data-rc'));
    expect(kinds).toEqual(['rule-row', 'subrule-row', 'rule-row', 'subrule-row', 'subrule-row', 'rule-row']);
    expect(container.querySelector('[data-rc="sliders"]')).toBeNull();
  });
});
