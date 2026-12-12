/** @vitest-environment jsdom */
import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { FilterEditor } from './editors';
import { defaults } from './filters';

describe('the Index menu', () => {
  const meta = { indexes: ['sp500', 'dow'], index_labels: { sp500: 'S&P 500', dow: 'Dow Jones' } };
  const props = { id: 'index', state: defaults(), onChange: () => undefined, meta, now: new Date(0), sectors: {}, themes: {} };

  it('shows each index with its count, as v1 does', () => {
    const { container } = render(<FilterEditor {...props} indexCounts={{ all: 1589, sp500: 142 }} />);
    expect([...container.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['All 1,589', 'S&P 500 142', 'Dow Jones 0']);
  });

  it('shows the names alone without counts', () => {
    const { container } = render(<FilterEditor {...props} />);
    expect([...container.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['All', 'S&P 500', 'Dow Jones']);
  });
});
