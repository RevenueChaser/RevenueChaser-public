/** @vitest-environment jsdom */
import { beforeEach, describe, expect, it } from 'vitest';

import { DEFAULT_PROFILE, loadActive, loadProfiles, matching, saveActive, saveProfiles, thresholdsOf } from './profiles';
import { SLIDER_START } from './fundSelect';

describe('threshold profiles (avo 11 Dec 2026)', () => {
  beforeEach(() => window.localStorage.clear());

  it('Default is the scan\'s thresholds and is never stored', () => {
    expect(thresholdsOf(DEFAULT_PROFILE, loadProfiles())).toEqual(SLIDER_START);
    saveProfiles({ [DEFAULT_PROFILE]: { ...SLIDER_START, ro40: 60 } });
    expect(loadProfiles()).toEqual({});
  });

  it('a saved profile comes back, and the one in use is remembered', () => {
    saveProfiles({ Strict: { ...SLIDER_START, ro40: 60 } });
    saveActive('Strict');
    const profiles = loadProfiles();
    expect(loadActive(profiles)).toBe('Strict');
    expect(thresholdsOf('Strict', profiles).ro40).toBe(60);
    expect(matching({ ...SLIDER_START, ro40: 60 }, 'Strict', profiles)).toBe(true);
    expect(matching(SLIDER_START, 'Strict', profiles)).toBe(false);
  });

  it('an out-of-range or unknown stored value falls back to the scan\'s, and a gone profile to Default', () => {
    window.localStorage.setItem('rc.fund.threshold-profiles.v1', JSON.stringify({ Odd: { ro40: 9999, rs_6m: 'x', bogus: 1 } }));
    expect(loadProfiles().Odd).toEqual(SLIDER_START);
    saveActive('Gone');
    expect(loadActive(loadProfiles())).toBe(DEFAULT_PROFILE);
  });
});
