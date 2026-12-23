import { describe, expect, it } from 'vitest';

import { exitAt, funnelAt, type FundMatrix, matrixChecked, rulesAt, SLIDER_START } from './fundSelect';

// Five invented names, one per path through `pipeline.build_payload` (the scan's thresholds: Ro40 40, growth 20%,
// ROIC 15%, gross margin 30%, ND/EBITDA 3, 75% of the high, RS > 0).
//   CARD: Rule of 40 45.   MOMO: fails Ro40 and Quality, Momentum 3/3.   UNJD: Ro40 set aside, Quality fails gross
//   margin only through a missing input.   NONE: fails all.   NETC: Ro40 38, Quality 3/3 with Net cash, growth 18% or
//   ROIC 16%.
const M: FundMatrix = {
  n: 5,
  tickers: ['CARD', 'MOMO', 'UNJD', 'NONE', 'NETC'],
  exit: 'kmjnk',
  rules: {
    ro40: { s: 'vvavv', a: [45, 10, 672.5, 5, 38] },
    gross_margin: { s: 'vvnvv', a: [0.5, 0.1, null, 0.1, 0.4] },
    net_debt_ebitda: { s: 'vvvvP', a: [1, 5, 1, 5, null] },
    near_52w_high: { s: 'vvvvv', a: [0.9, 0.9, 0.5, 0.5, 0.9] },
    rs_6m: { s: 'vvvvv', a: [0.1, 0.1, -0.1, -0.1, 0.1] },
    above_200d: { s: 'PPFFP' },
  },
  rev_growth_ttm: { s: 'vvavv', a: [0.3, 0, 6.17, 0, 0.18] },
  roic: { s: 'vvvvv', a: [0.2, 0, 0.3, 0, 0.16] },
};

describe('the live funnel (fund-matrix)', () => {
  it('reproduces the scan at its own thresholds', () => {
    expect(M.tickers.map((_, i) => exitAt(M, i, SLIDER_START)).join('')).toBe(M.exit);
    expect(matrixChecked(M)).toBe(M);
    expect(matrixChecked({ ...M, exit: 'kkjnk' })).toBeNull();
    expect(matrixChecked(null)).toBeNull();
  });

  it('re-evaluates growth or ROIC at both thresholds (tri.either), not the scan verdict', () => {
    expect(rulesAt(M, 4, SLIDER_START).growth_or_roic).toBe(true);           // ROIC 16% >= 15%
    expect(rulesAt(M, 4, { ...SLIDER_START, roic: 0.2 }).growth_or_roic).toBe(false);
    expect(exitAt(M, 4, { ...SLIDER_START, roic: 0.2 })).toBe('m');           // Ro40 38 fails, Momentum 3/3
    expect(exitAt(M, 4, { ...SLIDER_START, roic: 0.2, ro40: 35 })).toBe('k');
  });

  it('keeps a set-aside value out at any threshold, and the exits sum to n', () => {
    expect(rulesAt(M, 2, { ...SLIDER_START, ro40: 0 }).ro40).toBeNull();
    const f = funnelAt(M, { ...SLIDER_START, ro40: 5 });
    expect(f.exits.k + f.exits.m + f.exits.j + f.exits.n).toBe(M.n);
    expect([...f.cards].sort()).toEqual(['CARD', 'MOMO', 'NETC', 'NONE']);
    expect(f.rules.ro40).toEqual({ pass: 4, fail: 0, none: 0, aside: 1 });
    expect(f.rules.growth_or_roic.aside).toBe(0);                            // UNJD: ROIC 30% passes the pair
    expect(f.rules.gross_margin.none).toBe(1);
  });
});
