/** @vitest-environment jsdom */
import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { FilterEditor } from './editors';
import { defaults } from './filters';

describe('the Index menu', () => {
  const meta = { indexes: ['sp500', 'dow', 'sp100'], index_labels: { sp500: 'S&P 500', dow: 'Dow Jones', sp100: 'S&P 100' } };
  const texts = (c: HTMLElement, sel: string) => [...c.querySelectorAll(sel)].map((b) => b.textContent);
  const props = { id: 'index', state: defaults(), onChange: () => undefined, meta, now: new Date(0), sectors: {}, themes: {} };

  it('is one select, the indexes grouped under their family, each with its count (avo 12 Dec 2026)', () => {
    const { container } = render(<FilterEditor {...props} indexCounts={{ all: 1589, sp500: 142 }} />);
    expect(container.querySelectorAll('select')).toHaveLength(1);
    expect(texts(container, 'optgroup').length).toBe(2);
    expect([...container.querySelectorAll('optgroup')].map((g) => g.getAttribute('label'))).toEqual(['S&P', 'Dow Jones']);
    expect(texts(container, 'option')).toEqual(['All (1,589)', 'S&P 500 (142)', 'S&P 100 (0)', 'Dow Jones (0)']);
  });

  it('picks the chosen index, and shows the names alone without counts', () => {
    let picked = '';
    const { container } = render(<FilterEditor {...props} onChange={(next) => (picked = next.index)} />);
    expect(texts(container, 'option')).toEqual(['All', 'S&P 500', 'S&P 100', 'Dow Jones']);
    fireEvent.change(container.querySelector('select') as HTMLSelectElement, { target: { value: 'dow' } });
    expect(picked).toBe('dow');
  });
});
