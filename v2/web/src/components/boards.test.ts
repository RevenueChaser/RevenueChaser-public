/** @vitest-environment jsdom */
import { describe, expect, it } from 'vitest';

import { openBoard, openTicker, shownBoard, tickerHref } from './boards';

describe('opening a board from the rail', () => {
  it('reads the board an address shows: the root is Fundamentals, the dashboard is Welcome', () => {
    expect(shownBoard('')).toBe('module_fundamentals');
    expect(shownBoard('?view=dashboard')).toBe('dashboard');
    expect(shownBoard('?view=board&board=module_value_chain&sort=x:desc')).toBe('module_value_chain');
    expect(shownBoard('?view=board&board=module_vix')).toBe('module_vix');
    expect(shownBoard('?view=board&board=module_comovement&level=1')).toBe('module_comovement');
    expect(shownBoard('?view=board&board=module_relatedness&focal=AAA')).toBe('module_relatedness');
    expect(shownBoard('?view=board&board=module_sec_13f&empty=1')).toBe('module_sec_13f');
    expect(shownBoard('?view=settings')).toBe('');
    expect(shownBoard('?view=watchlists&list=core')).toBe('module_watchlists');
    // What App draws, not what the address names: no view is the screener, and it draws only screener boards.
    expect(shownBoard('?board=module_value_chain')).toBe('module_fundamentals');
    expect(shownBoard('?board=module_vix')).toBe('module_fundamentals');
    expect(shownBoard('?view=board&board=dashboard')).toBe('module_fundamentals');
  });

  it('leaves the address alone for the board already shown, sort included; another board gets its own address', () => {
    window.history.replaceState(null, '', '/?view=board&board=module_fundamentals&sort=ro40:desc');
    const depth = window.history.length;
    openBoard('module_fundamentals');
    expect([window.location.search, window.history.length]).toEqual(['?view=board&board=module_fundamentals&sort=ro40:desc', depth]);
    openBoard('module_value_chain');
    expect([window.location.search, window.history.length]).toEqual(['?view=board&board=module_value_chain', depth + 1]);
  });

  it('gives a company its own page, which no board of the rail is', () => {
    openTicker('BRK.B');
    expect(window.location.search).toBe('?view=ticker&ticker=BRK.B');
    expect(shownBoard(window.location.search)).toBe('');
    expect(tickerHref('A&B')).toBe('?view=ticker&ticker=A%26B');
  });
});
