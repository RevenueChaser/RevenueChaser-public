/** @vitest-environment jsdom */
import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';

import { defaults } from './filters';
import { fit, LINKED_KEY, SHARED_KEY, useBoardFilters } from './filterState';

/** v1's filter memory (`core/static/rc_filters.js` `save`, `load`, `sanitize`; ledger row SH14). */
const SECTORS = { Technology: { label: 'Technology', level: 1, parent: '' } };
const THEMES = { t1: { label: 'Chips', level: 1, parent: '' } };
const TECH = { key: 'Technology', label: 'Technology', level: 1 };
const use = (board: string, themes: typeof THEMES | undefined = THEMES) => renderHook(() => useBoardFilters(board, null, SECTORS, themes)).result;
const visit = (hash = '') => window.history.replaceState(null, '', `/?view=board&sort=mcap${hash}`);

beforeEach(() => {
  window.localStorage.clear();
  visit();
});

describe('the filters are kept', () => {
  it('on every board, in this browser and in the address, without the search', () => {
    const one = use('module_a');
    act(() => one.current.change({ ...defaults(), index: 'S&P 500', q: 'nv' }));
    expect(window.location.search).toBe('?view=board&sort=mcap');
    expect(decodeURIComponent(window.location.hash)).toContain('"index":"S&P 500"');
    visit();
    const { index, q } = use('module_b').current.filters;
    expect([index, q]).toEqual(['S&P 500', '']);
  });

  it('on this board only once "Same filters on every board" is off', () => {
    const one = use('module_a');
    act(() => one.current.change({ ...defaults(), index: 'S&P 500' }));
    act(() => one.current.setLinked(false));
    act(() => one.current.change({ ...defaults(), index: 'Dow Jones' }));
    visit();
    expect(use('module_a').current.filters.index).toBe('Dow Jones');
    visit();
    expect(use('module_b').current.filters.index).toBe('all');
    expect(JSON.parse(window.localStorage.getItem(SHARED_KEY) ?? '').index).toBe('S&P 500');
  });

  it('a link wins over what this browser kept; a broken one or a broken store opens unfiltered', () => {
    window.localStorage.setItem(SHARED_KEY, JSON.stringify({ index: 'Dow Jones' }));
    visit(`#f=${encodeURIComponent(JSON.stringify({ v: 1, index: 'S&P 500' }))}`);
    expect(use('module_a').current.filters.index).toBe('S&P 500');
    window.localStorage.setItem(SHARED_KEY, '{');
    visit('#f=%7Bnope');
    expect(use('module_a').current.filters).toEqual(defaults());
  });

  it("the board's own old address gives way to a newer kept filter (back button, reload)", () => {
    const one = use('module_a');
    act(() => one.current.change({ ...defaults(), index: 'S&P 500' }));
    window.localStorage.setItem(SHARED_KEY, JSON.stringify({ index: 'Dow Jones' }));
    expect(use('module_a').current.filters.index).toBe('Dow Jones');
    expect(decodeURIComponent(window.location.hash)).toContain('"index":"Dow Jones"'); // a copied link shares what is on screen
    window.localStorage.clear(); // nothing kept: the address still opens the board as it was
    expect(use('module_a').current.filters.index).toBe('Dow Jones');
  });

  it('a link pasted into the open board is applied, and keeps the search', () => {
    const one = use('module_a');
    act(() => one.current.change({ ...defaults(), index: 'Dow Jones', q: 'nv' }));
    visit(`#f=${encodeURIComponent(JSON.stringify({ v: 1, index: 'S&P 500' }))}`);
    act(() => void window.dispatchEvent(new HashChangeEvent('hashchange')));
    expect([one.current.filters.index, one.current.filters.q]).toEqual(['S&P 500', 'nv']);
  });

  it('follows another tab while the filters are shared', () => {
    const one = use('module_a');
    const send = (index: string) => act(() => void window.dispatchEvent(new StorageEvent('storage', { key: SHARED_KEY, newValue: JSON.stringify({ index }) })));
    act(() => one.current.search('nv'));
    send('S&P 500');
    expect([one.current.filters.index, one.current.filters.q]).toEqual(['S&P 500', 'nv']);
    act(() => one.current.setLinked(false));
    send('Dow Jones');
    expect(one.current.filters.index).toBe('S&P 500');
    expect(window.localStorage.getItem(LINKED_KEY)).toBe('0');
  });
});

describe('what of a kept filter fits this board', () => {
  it('a sector with no names here, or a theme that is gone, is dropped and said', () => {
    const kept = { ...defaults(), gics: { key: 'Energy', label: 'Energy', level: 1 }, theme: { key: 't9', label: 'Old', level: 1 } };
    expect(fit(kept, SECTORS, THEMES)).toEqual({
      state: defaults(),
      notes: ['Saved sector “Energy” has no names on this board, so it was cleared.', 'Saved theme “Old” no longer exists, so it was cleared.'],
    });
    const fine = { ...defaults(), gics: TECH, theme: { key: '__none__', label: 'Unthemed', level: 1 } };
    expect(fit(fine, SECTORS, THEMES)).toEqual({ state: fine, notes: [] });
  });

  it('a rule chip or the search chip leaves the sector another board keeps alone (#3379)', () => {
    const energy = { key: 'Energy', label: 'Energy', level: 1 };
    window.localStorage.setItem(SHARED_KEY, JSON.stringify({ gics: energy }));
    const one = use('module_a');
    expect(one.current.filters.gics).toBeNull(); // no such name here
    act(() => one.current.change({ ...one.current.filters, rules: { rule_of_40: true } }));
    act(() => one.current.search('nv'));
    act(() => one.current.change({ ...one.current.filters, q: '' }));
    expect([one.current.filters.rules, one.current.filters.q]).toEqual([{ rule_of_40: true }, '']);
    expect(JSON.parse(window.localStorage.getItem(SHARED_KEY) ?? '').gics).toEqual(energy);
    act(() => one.current.change({ ...one.current.filters, index: 'S&P 500' })); // a shared filter is kept without it, as in v1
    expect(JSON.parse(window.localStorage.getItem(SHARED_KEY) ?? '').gics).toBeNull();
  });

  it('a theme the board cannot show yet does not filter, and stays kept for the other boards', () => {
    window.localStorage.setItem(SHARED_KEY, JSON.stringify({ theme: { key: 't1', label: 'Chips', level: 1 } }));
    const one = renderHook(() => useBoardFilters('module_a', null, SECTORS, undefined)).result;
    expect([one.current.filters.theme, one.current.notes]).toEqual([null, []]);
    act(() => one.current.change({ ...one.current.filters, index: 'S&P 500' }));
    visit();
    const { theme, index } = use('module_b').current.filters;
    expect([theme?.key, index]).toEqual(['t1', 'S&P 500']);
  });

  it('a sector the board cannot show yet stays kept too when another filter is set', () => {
    window.localStorage.setItem(SHARED_KEY, JSON.stringify({ gics: TECH }));
    const one = renderHook(() => useBoardFilters('module_a', null, undefined, THEMES)).result;
    expect([one.current.filters.gics, one.current.waiting]).toEqual([null, true]);
    act(() => one.current.change({ ...one.current.filters, index: 'S&P 500' }));
    visit();
    const { gics, index } = use('module_b').current.filters;
    expect([gics?.key, index]).toEqual(['Technology', 'S&P 500']);
    act(() => one.current.change(defaults(), true));
    expect(one.current.waiting).toBe(false);
  });

  it('"Reset all" clears a kept theme too while the theme list is still on its way', () => {
    window.localStorage.setItem(SHARED_KEY, JSON.stringify({ theme: { key: 't1', label: 'Chips', level: 1 } }));
    const hook = renderHook(({ themes }: { themes?: typeof THEMES }) => useBoardFilters('module_a', null, SECTORS, themes), { initialProps: {} });
    act(() => hook.result.current.change(defaults(), true));
    hook.rerender({ themes: THEMES });
    expect(hook.result.current.filters.theme).toBeNull();
  });
});
