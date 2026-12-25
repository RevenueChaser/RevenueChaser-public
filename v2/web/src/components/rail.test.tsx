/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { V2_BOARDS } from './boards';
import { RAIL_KEY, Rail, railGroups } from './rail';

const header = (name: string) => screen.getByRole('button', { name });
const isOpen = (name: string) => header(name).closest('.rc-sidebar-group')!.getAttribute('data-open') === 'true';
const draw = (active: string, onSelect = vi.fn()) => render(<Rail boards={V2_BOARDS} active={active} onSelect={onSelect} />);

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

/** SH2, avo 23 Dec 2026 23:46: "v1 deki click to expand klasor duzenini unutma". */
describe('the rail in v1 groups (SH2)', () => {
  it("holds v1's groups in v1's order, every board in one", () => {
    const groups = railGroups(V2_BOARDS);
    expect(groups.map((group) => group.name)).toEqual(['Home', 'Research', 'Classification', 'Screeners', 'Ownership', 'Ops']);
    expect(groups.map((group) => group.boards.map((board) => board.name))).toEqual([
      ['Welcome', 'Watch lists', 'Portfolio'],
      ['News', 'Earnings Radar', 'SPX Gamma', 'Implied Probability', 'Financials', 'Credit Report', 'VIX', 'Backtest'],
      ['Co-movement', 'Value Chain', 'Relatedness'],
      ['Sector Rotation', 'Asymmetric Growth', 'Swing Potential', 'Fundamentals', 'Lifecycle', 'Chart Setups'],
      ['SEC 13F', 'LEAPS'],
      ['Alerts', 'Settings'],
    ]);
  });

  it('opens and closes a group by its name, and the next visit finds it closed', () => {
    const first = draw('dashboard');
    expect(isOpen('Screeners')).toBe(true);
    fireEvent.click(header('Screeners'));
    expect(isOpen('Screeners')).toBe(false);
    expect(header('Screeners').getAttribute('aria-expanded')).toBe('false');
    expect(isOpen('Classification')).toBe(true);
    first.unmount();

    draw('dashboard');
    expect(isOpen('Screeners')).toBe(false);
    fireEvent.click(header('Screeners'));
    expect(isOpen('Screeners')).toBe(true);
    expect(window.localStorage.getItem(RAIL_KEY)).toBe('[]');
  });

  it("opens the group of the board arrived at, as v1 does; that group can still be closed", () => {
    window.localStorage.setItem(RAIL_KEY, '["Home","Screeners"]');
    const { rerender } = draw('module_value_chain');
    expect(isOpen('Screeners')).toBe(false);
    rerender(<Rail boards={V2_BOARDS} active="module_fundamentals" onSelect={vi.fn()} />);
    expect(isOpen('Screeners')).toBe(true);
    expect(window.localStorage.getItem(RAIL_KEY)).toBe('["Home"]');
    fireEvent.click(header('Screeners'));
    expect(isOpen('Screeners')).toBe(false);
  });

  it('draws a board without a group bare, and a kept value that is no list closes nothing', () => {
    window.localStorage.setItem(RAIL_KEY, '{"Home":1}');
    const onSelect = vi.fn();
    render(<Rail boards={[...V2_BOARDS, { key: 'x', name: 'Extra' }]} active="x" onSelect={onSelect} />);
    expect(isOpen('Home')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Extra' }));
    expect(onSelect).toHaveBeenCalledWith('x');
  });
});
