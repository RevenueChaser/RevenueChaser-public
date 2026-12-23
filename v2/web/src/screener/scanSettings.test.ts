import { describe, expect, it } from 'vitest';

import { changesFor, fmtStop, nearestStop, press, type Saved, saveState, SETTINGS_URL, stopsFor } from './scanSettings';
import { keysFrom, movedSliders, SLIDER_START, slidersFrom } from './fundSelect';

const row = (key: string, value: number, overridden = false) => ({ key, label: key, kind: 'float', value, default: value, overridden, lo: 0, hi: 1e9, choices: null });
const SCAN = { RO40_MIN: 40, GROWTH_MIN: 0.2, ROIC_MIN: 0.15, GM_MIN: 0.3, ND_EBITDA_MAX: 3, DIST_52W_MAX: 0.25, RS_6M_MIN: 0 };
const saved = (over: Record<string, number> = {}): Saved => ({
  settings: Object.entries({ ...SCAN, MIN_PRICE: 5, OPERATING_ONLY: 1, CUT_FINANCIALS: 1, ...over }).map(([k, v]) => row(k, v, k in over)),
  history: [],
});

describe('saved scan settings', () => {
  it('reads the scan thresholds as sliders and writes them back on the config scale', () => {
    const at = slidersFrom({ ...SCAN, RO40_MIN: 50, DIST_52W_MAX: 0.2 });
    expect(at.ro40).toBe(50);
    expect(at.near_52w_high).toBe(0.8);
    expect(slidersFrom(undefined)).toEqual(SLIDER_START);
    expect(keysFrom(SLIDER_START)).toEqual(SCAN);
    expect(movedSliders(at, at)).toEqual([]);
    expect(movedSliders(SLIDER_START, at)).toEqual(['ro40', 'near_52w_high']);
  });

  it('saves only what differs from the saved values, sliders and filters alike', () => {
    expect(changesFor(SLIDER_START, { MIN_PRICE: 5, CUT_FINANCIALS: 1 }, saved())).toEqual({});
    const at = { ...SLIDER_START, gross_margin: 0.45, near_52w_high: 0.85 };
    expect(changesFor(at, { MIN_PRICE: 10, CUT_FINANCIALS: 0 }, saved())).toEqual({ GM_MIN: 0.45, DIST_52W_MAX: 0.15, MIN_PRICE: 10, CUT_FINANCIALS: 0 });
  });

  it('a slider left at the scan is no change, so a pending Save stays saved after a reload (#2175 M3)', () => {
    const scan = SLIDER_START;
    const pending = saved({ RO40_MIN: 35 });
    expect(changesFor(scan, { MIN_PRICE: 5, CUT_FINANCIALS: 1 }, pending, scan)).toEqual({});
    expect(changesFor({ ...scan, ro40: 45 }, { MIN_PRICE: 5, CUT_FINANCIALS: 1 }, pending, scan)).toEqual({ RO40_MIN: 45 });
    expect(changesFor(scan, { MIN_PRICE: 5, CUT_FINANCIALS: 1 }, pending)).toEqual({ RO40_MIN: 40 });
  });

  it('names the three states: not saved, saved for the next scan, what the scan used', () => {
    expect(saveState(2, saved(), SLIDER_START)).toBe('moved');
    expect(saveState(0, saved({ RO40_MIN: 50 }), SLIDER_START)).toBe('next');
    expect(saveState(0, saved({ RO40_MIN: 50 }), { ...SLIDER_START, ro40: 50 })).toBe('same');
    // #2176 L16: a floor or a sector cut saved after the scan is not what the scan used.
    const floor: Saved = { settings: [{ ...row('MIN_PRICE', 10, true), default: 5 }, { ...row('CUT_FINANCIALS', 1), default: 1 }], history: [] };
    expect(saveState(0, floor, SLIDER_START, {})).toBe('next');
    expect(saveState(0, floor, SLIDER_START, { MIN_PRICE: 10 })).toBe('same');
    expect(saveState(0, floor, SLIDER_START, { MIN_PRICE: 10, CUT_FINANCIALS: 0 })).toBe('next');
    expect(saveState(0, floor, SLIDER_START)).toBe('same');
  });

  it('presses Save and Defaults through the door with the panel header, and says why a refusal failed', async () => {
    const calls: Array<[string, RequestInit | undefined]> = [];
    const ok = (async (url: string, init?: RequestInit) => {
      calls.push([url, init]);
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    }) as unknown as typeof fetch;
    expect(await press({ RO40_MIN: 50 }, ok)).toBeNull();
    expect(await press(null, ok)).toBeNull();
    expect(calls.map((c) => c[0])).toEqual([`${SETTINGS_URL}/save`, `${SETTINGS_URL}/reset`]);
    expect((calls[0][1]?.headers as Record<string, string>)['X-RC-Panel']).toBe('v2');
    expect(JSON.parse(String(calls[0][1]?.body))).toEqual({ changes: { RO40_MIN: 50 } });
    const refused = (async () => new Response(JSON.stringify({ ok: false, errors: ['RO40_MIN must be between 0 and 200'] }), { status: 400 })) as unknown as typeof fetch;
    expect(await press({ RO40_MIN: 500 }, refused)).toBe('Not saved: RO40_MIN must be between 0 and 200');
  });
});

describe('the price and dollar-volume sliders', () => {
  it('step over fixed stops inside the setting\'s bounds', () => {
    expect(stopsFor('MIN_PRICE', 0, 100)).toEqual([0, 1, 2, 3, 5, 7.5, 10, 15, 20, 30, 50, 100]);
    expect(stopsFor('MIN_PRICE', 1, 20)).toEqual([1, 2, 3, 5, 7.5, 10, 15, 20]);
  });

  it('put an off-scale saved value on its nearest stop', () => {
    const stops = stopsFor('MIN_DOLLAR_VOLUME', 0, 50e6);
    expect(stops[nearestStop(stops, 250_000)]).toBe(250_000);
    expect(stops[nearestStop(stops, 300_000)]).toBe(250_000);
  });

  it('say the value in dollars', () => {
    expect(fmtStop('MIN_PRICE', 7.5)).toBe('$7.5');
    expect(fmtStop('MIN_DOLLAR_VOLUME', 250_000)).toBe('$250K');
    expect(fmtStop('MIN_DOLLAR_VOLUME', 1e6)).toBe('$1M');
  });
});
