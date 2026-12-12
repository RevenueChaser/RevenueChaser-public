/** @vitest-environment jsdom */
import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { FilterEditor } from './editors';
import { defaults } from './filters';

describe('the Index menu', () => {
  const meta = { indexes: ['sp500', 'dow', 'sp100'], index_labels: { sp500: 'S&P 500', dow: 'Dow Jones', sp100: 'S&P 100' } };
  const texts = (c: HTMLElement, sel: string) => [...c.querySelectorAll(sel)].map((b) => b.textContent);
  const props = { id: 'index', state: defaults(), onChange: () => undefined, meta, now: new Date(0), sectors: {}, themes: {} };

  it('groups the indexes by family and shows each with its count, as v1 does', () => {
    const { container } = render(<FilterEditor {...props} indexCounts={{ all: 1589, sp500: 142 }} />);
    expect(texts(container, '.rc-index-family')).toEqual(['S&P›', 'Dow Jones›']);
    expect(texts(container, '.rc-index-list .rc-index-item')).toEqual(['S&P 500142', 'S&P 1000']);
    fireEvent.click(container.querySelectorAll('.rc-index-family')[1]);
    expect(texts(container, '.rc-index-list .rc-index-item')).toEqual(['Dow Jones0']);
    expect(texts(container, '.rc-index-families .rc-index-item')).toEqual(['All1,589']);
  });

  it('opens on the family of the picked index and shows the names alone without counts', () => {
    const { container } = render(<FilterEditor {...props} state={{ ...defaults(), index: 'dow' }} />);
    expect(texts(container, '.rc-index-list .rc-index-item')).toEqual(['Dow Jones']);
  });
});
