/** The VIX board's pure helpers: labels, the mirrored series, the change series and the empty state. */
import { describe, expect, it } from 'vitest';

import {
  atmPercent,
  categoryIndex,
  changeSeries,
  expiryLabel,
  indices,
  isEmptyVix,
  negate,
  sessionSeconds,
  shortExpiry,
  signedCount,
  strikeLabel,
  strikePairs,
  termSentences,
  vixTab,
  type VixData,
  type VixPositioningExpiry,
} from './data';

const expiry: VixPositioningExpiry = {
  expiry: '2026-12-23',
  dte_days: 5,
  new_expiry: false,
  call_oi_total: 134716,
  put_oi_total: 114460,
  strikes: [16, 17, 18],
  call_oi: [1000, 3000, 2000],
  put_oi: [1500, 2500, 1200],
  call_oi_change: [120, -40, 300],
  put_oi_change: [-80, 210, null],
};

const empty: VixData = {
  session: null,
  prior_session: null,
  oi_date: null,
  prior_oi_date: null,
  spot: null,
  greeks_note: 'Greeks are indicative.',
  positioning: { expiries: [] },
  term: { expiries: [] },
  history: { sessions: [], front_call_oi: [], vix_close: [] },
};

describe('VIX board data', () => {
  it('labels an expiry with its short day and days to expiry', () => {
    expect(shortExpiry('2026-12-23')).toBe('23 Dec');
    expect(expiryLabel('2026-12-23', 5)).toBe('23 Dec · 5d');
    expect(expiryLabel('2027-01-06', 19)).toBe('6 Jan · 19d');
    // An unreadable day is kept as it came rather than guessed.
    expect(shortExpiry('unknown')).toBe('unknown');
  });

  it('sends puts below the zero line and pairs each strike with its value', () => {
    expect(negate([10, 0, 25])).toEqual([-10, 0, -25]);
    expect(strikePairs(expiry.strikes, negate(expiry.put_oi))).toEqual([
      [16, -1500],
      [17, -2500],
      [18, -1200],
    ]);
    expect(strikePairs([16, 17], [null, 5])).toEqual([[16, null], [17, 5]]);
  });

  it('builds both change series, and a new expiry has no comparison', () => {
    expect(changeSeries(expiry)).toEqual({
      calls: [[16, 120], [17, -40], [18, 300]],
      puts: [[16, -80], [17, 210], [18, null]],
    });
    const fresh = {
      ...expiry,
      new_expiry: true,
      call_oi_change: [null, null, null],
      put_oi_change: [null, null, null],
    };
    expect(changeSeries(fresh)).toBeNull();
  });

  it('does not call an expiry new because it has no open interest on either session', () => {
    const none = { ...expiry, strikes: [], call_oi: [], put_oi: [], call_oi_change: [], put_oi_change: [] };
    expect(changeSeries(none)).toEqual({ calls: [], puts: [] });
  });

  it('states each term chart in its own numbers, with the last close that was stored', () => {
    const term = {
      expiries: [
        { expiry: '2026-12-23', dte_days: 5, atm_strike: 17.5, atm_iv: 0.812, call_oi: 84000, put_oi: 100100 },
        { expiry: '2026-12-30', dte_days: 12, atm_strike: 17.5, atm_iv: 0.764, call_oi: 47300, put_oi: 55200 },
      ],
    };
    const history = {
      sessions: ['2026-12-17', '2026-12-18'],
      front_call_oi: [111421, 114011],
      vix_close: [15.55, null],
    };
    expect(termSentences({ term, history })).toEqual({
      atm: 'Front expiry 23 Dec: ATM IV 81.2% · farthest expiry 30 Dec: 76.4%.',
      oi: 'All expiries: Calls 131,300 · Puts 155,300 contracts.',
      front: 'Session 18 Dec 2026: front-month Calls 114,011 contracts.',
      close: 'Last close: VIX 15.55 on 17 Dec 2026.',
    });
    const noIv = { ...term.expiries[1], expiry: '2027-03-17', atm_iv: null };
    expect(termSentences({ term: { expiries: [...term.expiries, noIv] }, history }).atm).toBe(
      'Front expiry 23 Dec: ATM IV 81.2% · farthest expiry with an IV 30 Dec: 76.4%.',
    );
    expect(termSentences(empty).atm).toBe('Front expiry —: ATM IV —.');
    expect(termSentences(empty).close).toBe('Last close: VIX — on —.');
  });

  it('prints the fraction as a percent and keeps a missing IV as a gap', () => {
    expect(atmPercent(0.812)).toBeCloseTo(81.2);
    expect(atmPercent(0)).toBe(0);
    expect(atmPercent(null)).toBeNull();
    expect(atmPercent(Number.NaN)).toBeNull();
  });

  it('reads the session dates as unix seconds in UTC', () => {
    expect(sessionSeconds(['2026-12-17', '2026-12-18'])).toEqual([
      Math.floor(Date.UTC(2026, 11, 17) / 1000),
      Math.floor(Date.UTC(2026, 11, 18) / 1000),
    ]);
  });

  it('reads the tab from the address and sends anything else to Positioning', () => {
    expect(vixTab('?view=board&board=module_vix&tab=term')).toBe('term');
    expect(vixTab('?view=board&board=module_vix&tab=positioning')).toBe('positioning');
    expect(vixTab('?view=board&board=module_vix')).toBe('positioning');
    expect(vixTab('?tab=bogus')).toBe('positioning');
  });

  it('calls a payload with a null session empty', () => {
    expect(isEmptyVix(empty)).toBe(true);
    expect(isEmptyVix({ ...empty, session: '2026-12-18' })).toBe(false);
    expect(isEmptyVix(null)).toBe(true);
  });

  it('keeps the plus sign on a positive whole count', () => {
    expect(signedCount(1200)).toBe('+1,200');
    expect(signedCount(-340)).toBe('-340');
    expect(signedCount(0)).toBe('0');
    expect(signedCount(null)).toBe('—');
  });
});

describe('category axis', () => {
  const strikes = [15, 16, 17, 17.5, 20, 25];
  it('puts an exact strike on its index and interpolates between two', () => {
    expect(categoryIndex(strikes, 17)).toBe(2);
    expect(categoryIndex(strikes, 17.39)).toBeCloseTo(2.78, 2);
    expect(categoryIndex(strikes, 22.5)).toBeCloseTo(4.5, 5);
  });
  it('draws no marker off the axis', () => {
    expect(categoryIndex(strikes, 14)).toBeNull();
    expect(categoryIndex(strikes, 30)).toBeNull();
    expect(categoryIndex([], 17)).toBeNull();
  });
  it('labels strikes and counts the x indices', () => {
    expect(strikeLabel(17)).toBe('17');
    expect(strikeLabel(17.5)).toBe('17.5');
    expect(indices(3)).toEqual([0, 1, 2]);
    expect(indices(0)).toEqual([]);
  });
});
