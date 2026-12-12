/** @vitest-environment jsdom */
import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { FilterEditor } from './editors';
import { defaults } from './filters';

describe('the Index menu', () => {
  const meta = { indexes: ['sp500', 'dow', 'sp100'], index_labels: { sp500: 'S&P 500', dow: 'Dow Jones', sp100: 'S&P 100' } };
  const texts = (c: HTMLElement, sel: string) => [...c.querySelectorAll(sel)].map((b) => b.textContent);
  const props = { id: 'index', state: defaults(), onChange: () => undefined, meta, now: new Date(0), sectors: {}, themes: {} };

  it('is a menu, the indexes grouped under their family, each with its count (avo 12 Dec 2026)', () => {
    const { container } = render(<FilterEditor {...props} indexCounts={{ all: 1589, sp500: 142 }} />);
    expect(texts(container, '.rc-index-family')).toEqual(['S&P', 'Dow Jones']);
    expect(texts(container, '.rc-index-item')).toEqual(['All1,589', 'S&P 500142', 'S&P 1000', 'Dow Jones0']);
  });

  it('picks the chosen index and closes, and shows the names alone without counts', () => {
    let picked = '';
    let done = false;
    const { container } = render(<FilterEditor {...props} onChange={(next) => (picked = next.index)} onDone={() => (done = true)} />);
    expect(texts(container, '.rc-index-item')).toEqual(['All', 'S&P 500', 'S&P 100', 'Dow Jones']);
    fireEvent.click(container.querySelectorAll('.rc-index-item')[3]);
    expect([picked, done]).toEqual(['dow', true]);
  });
});
