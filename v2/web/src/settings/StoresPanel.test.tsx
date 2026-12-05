/** @vitest-environment jsdom */
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { SAMPLE_AUTOMATIONS, SAMPLE_KINDS } from './fixture';
import { StoresPanel } from './StoresPanel';
import { storeRows } from './stores';

describe('StoresPanel', () => {
  const rows = storeRows(SAMPLE_KINDS, SAMPLE_AUTOMATIONS);

  it('draws a header and one row per DuckDB, each with the same six cells', () => {
    render(<StoresPanel rows={rows} asof="sample" />);
    const drawn = screen.getAllByRole('row');
    expect(drawn).toHaveLength(rows.length + 1);
    expect(screen.getAllByRole('columnheader').map((cell) => cell.textContent)).toEqual([
      'DuckDB', 'Fetch', 'Build', 'Order', 'Last run', 'On',
    ]);
    for (const row of drawn.slice(1)) expect(row.querySelectorAll('[role="cell"]')).toHaveLength(6);
  });

  it('draws a switch only where the board may press one, and a dash elsewhere', () => {
    render(<StoresPanel rows={rows} asof="sample" />);
    expect(screen.getAllByRole('switch')).toHaveLength(rows.filter((row) => row.on !== null).length);
    expect(screen.getByLabelText('market.duckdb on').getAttribute('aria-checked')).toBe('true');
  });

  it('marks a running build so it does not read as finished', () => {
    const { container } = render(<StoresPanel rows={rows} asof="sample" />);
    const ownership = container.querySelector('[data-kind="ownership"] .rc-stores-last');
    expect(ownership?.getAttribute('data-tone')).toBe('running');
    expect(ownership?.textContent).toBe('running since 5 Dec 14:01');
  });
});
