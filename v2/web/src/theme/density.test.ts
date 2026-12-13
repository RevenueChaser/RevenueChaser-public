/** @vitest-environment jsdom */
import { afterEach, describe, expect, it } from 'vitest';

import { applyStoredDensity, DENSITY_KEY, densityOf, ROW_PX, setDensity } from './density';

/** #2187 (avo "1A", "6A"): three steps, Normal by default, kept per browser as the absence of the key. */
describe('row density', () => {
  afterEach(() => setDensity('normal'));

  it('reads anything but wide or tight as Normal', () => {
    expect(densityOf(null)).toBe('normal');
    expect(densityOf('compact')).toBe('normal');
    expect(densityOf('tight')).toBe('tight');
  });

  it('sets the attribute for Wide and Tight and removes it and the key for Normal', () => {
    setDensity('tight');
    expect(document.documentElement.getAttribute('data-density')).toBe('tight');
    expect(window.localStorage.getItem(DENSITY_KEY)).toBe('tight');
    setDensity('normal');
    expect(document.documentElement.hasAttribute('data-density')).toBe(false);
    expect(window.localStorage.getItem(DENSITY_KEY)).toBeNull();
  });

  it('comes back after a reload from what was stored', () => {
    window.localStorage.setItem(DENSITY_KEY, 'wide');
    expect(applyStoredDensity()).toBe('wide');
    expect(document.documentElement.getAttribute('data-density')).toBe('wide');
  });

  it('keeps the row heights of the token file', () => {
    expect(ROW_PX).toEqual({ wide: 44, normal: 36, tight: 28 });
  });
});
