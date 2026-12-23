/** @vitest-environment jsdom */
import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { ScreenState } from '../components/views';
import { defaults } from './filters';
import { criteriaOf, ScreensRail } from './ScreensRail';

const NOW = new Date('2026-12-23T10:00:00Z');
const criteria = (state: ScreenState | null) => criteriaOf(state, { rules: null }, {}, NOW, 'Quality-growth');
const LARGE: ScreenState = { tab: 'Quality-growth', filters: { ...defaults(), mc: { b: ['large'], min: null, max: null } }, query: '', thresholds: { ps: 3 } };

describe('the saved screens beside the table (#2388)', () => {
  it('says a screen in words, and Default as none', () => {
    expect(criteria(LARGE)).toEqual(['Market cap: Large', 'Own thresholds']);
    expect(criteria(null)).toEqual([]);
    expect(criteria({ tab: 'Turnaround', filters: 7 })).toEqual(['Turnaround']);
  });

  it('marks the picked screen with the row count, and says when its filters were changed', () => {
    const pick = vi.fn();
    const views = { names: ['Big'], saved: { Big: { v: 1 as const, screen: LARGE } }, active: 'Big', pick };
    const { getByRole, queryByText, rerender } = render(<ScreensRail views={views} criteria={criteria} now={LARGE} count={42} />);
    const big = getByRole('button', { name: /Big/ });
    expect(big.getAttribute('aria-pressed')).toBe('true');
    expect(big.textContent).toContain('42');
    expect(queryByText('Changed, not saved')).toBeNull();
    fireEvent.click(getByRole('button', { name: /Default/ }));
    expect(pick).toHaveBeenLastCalledWith('Default');
    rerender(<ScreensRail views={views} criteria={criteria} now={{ ...LARGE, thresholds: { ps: 4 } }} count={40} />);
    expect(queryByText('Changed, not saved')).not.toBeNull();
    rerender(<ScreensRail views={views} criteria={criteria} now={{ ...LARGE, query: 'nv' }} count={3} />);
    expect(queryByText('Changed, not saved')).not.toBeNull();
    expect(getByRole('button', { name: /Big/ }).textContent).toContain('Search: “nv”');
  });
});
