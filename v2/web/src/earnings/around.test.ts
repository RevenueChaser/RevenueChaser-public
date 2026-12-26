import { describe, expect, it } from 'vitest';

import { dayOf, drawn, epsWords, lastOf, pathOf, percent, points, rowNotes, scale, toneOf, whenOf, type Around, type Report } from './around';
import file from './around.sample.json';

/** The invented answers of `module_earnings_radar/tests/around_rows.py`. */
const sample = file as unknown as Record<'whole' | 'fresh' | 'young' | 'none', Around>;
const report = (more: Partial<Report>): Report => ({ ...sample.whole.reports[0], ...more });

describe('words', () => {
  it('a figure has its sign, a rounded zero has none, and a missing one is a dash', () => {
    expect([0.0421, -0.0421, 0.0004, -0.0004, null, undefined].map(points)).toEqual(['+4.2', '-4.2', '0.0', '0.0', '—', '—']);
    expect([percent(0.1), percent(null)]).toEqual(['+10.0%', '—']);
    expect([0.0421, -0.0421, 0.0004, null].map(toneOf)).toEqual(['pos', 'neg', undefined, undefined]);
  });

  it("a report's EPS in the numbers of its own row", () => {
    expect(epsWords(report({ eps: 1.4, est: 1.31, beat: true }))).toBe('beat by $0.09');
    expect(epsWords(report({ eps: 1.22, est: 1.25, beat: false }))).toBe('missed by $0.03');
    expect(epsWords(report({ eps: 0.504, est: 0.5, beat: true }))).toBe('beat by $0.004');
    expect(epsWords(report({ eps: 1, est: 1, beat: false }))).toBe('met the estimate');
    expect(epsWords(report({ est: null, beat: null }))).toBe('no estimate stored');
    expect(epsWords(report({ eps: null, beat: null }))).toBe('EPS not stored');
  });

  it('a row says when its hour, its day or its price is not sure', () => {
    expect(rowNotes(report({}))).toEqual([]);
    expect(rowNotes(report({ known: false, also: ['2025-05-01'], unsure: '2025-04-10', own: { line: null, moves: [] } }))).toEqual([
      'hour not known: +1d is two sessions', 'these weeks also hold the report of 1 May 2025', 'another source says 10 Apr 2025: not in the averages', 'no price from four weeks before: not in the averages',
    ]);
  });

  it('days and distances', () => {
    expect(dayOf('2026-01-05')).toBe('5 Jan 2026');
    expect([-20, -5, -3, 0, 1, 10].map(whenOf)).toEqual(['4 weeks before', '1 week before', '3 days before', 'the last close before the report', '1 day after', '2 weeks after']);
  });
});

describe('lines', () => {
  it('the coming report stands out over all past ones; without it the newest does and is not drawn twice', () => {
    const whole = drawn(sample.whole, '8', 'own', false);
    expect([whole.lead.name, whole.others.length, whole.means.map((m) => m.n)]).toEqual(['Coming report, 24 Dec 2026', 8, [7]]);
    const young = drawn(sample.young, '8', 'own', false);
    expect([young.lead.name, young.others.length, young.means[0].line]).toEqual(['Newest report, 22 Oct 2026', 2, null]);
    expect(drawn({ ...sample.whole, coming: { ...(sample.whole.coming as NonNullable<Around['coming']>), out: true } }, '4', 'own', false).lead.name).toBe('Report just out, 24 Dec 2026');
  });

  it('four reports or eight, beat apart from the rest, and the fund taken off', () => {
    expect(drawn(sample.whole, '4', 'own', false).past).toHaveLength(4);
    expect(drawn(sample.whole, '8', 'own', true).means.map((m) => [m.name, m.n])).toEqual([['Beat', 3], ['Did not beat', 3]]);
    expect(drawn(sample.whole, '8', 'rel', false).lead.line).toEqual(sample.whole.coming?.rel?.line);
    expect(drawn(sample.young, '8', 'rel', false).others).toEqual([]);
  });

  it('a missing close breaks the path', () => {
    const at = (v: number) => v;
    expect(pathOf([0, 1, null, 3, 4], at, at)).toBe('M0.0 0.0L1.0 1.0M3.0 3.0L4.0 4.0');
    expect(pathOf([0, 1, 2, 3], at, at, 1, 2)).toBe('M1.0 1.0L2.0 2.0');
    expect([lastOf([0, 1, null]), lastOf([null])]).toEqual([1, -1]);
  });

  it.each([[[0.12, -0.03]], [[-0.4]], [[0.001]], [[1.7, 0.2]], [[]]])('the scale of %j holds every value and 0, with round steps', (values) => {
    const { lo, hi, ticks } = scale(values);
    for (const v of [0, ...values]) expect(v >= lo && v <= hi).toBe(true);
    expect(ticks).toContain(0);
    expect(ticks.length).toBeGreaterThanOrEqual(2);
    expect(ticks.length).toBeLessThanOrEqual(8);
  });
});
