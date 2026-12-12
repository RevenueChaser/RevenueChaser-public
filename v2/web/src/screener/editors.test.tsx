/** @vitest-environment jsdom */
import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { FilterEditor } from './editors';
import { defaults } from './filters';

describe('the Index menu', () => {
  const meta = { indexes: ['sp500', 'dow', 'sp100'], index_labels: { sp500: 'S&P 500', dow: 'Dow Jones', sp100: 'S&P 100' } };
  const texts = (c: HTMLElement, sel: string) => [...c.querySelectorAll(sel)].map((b) => b.textContent);
  const props = { id: 'index', state: defaults(), onChange: () => undefined, meta, now: new Date(0), sectors: {}, themes: {} };

  it('shows the families first; a family opens its indexes as a submenu (avo 12 Dec 2026)', () => {
    const { container } = render(<FilterEditor {...props} indexCounts={{ all: 1589, sp500: 142, 'family:S&P': 150 }} />);
    expect(texts(container, '.rc-index-folder')).toEqual(['S&P150▸', 'Dow Jones0▸']);
    expect(texts(container, '.rc-index-item')).toEqual(['All1,589']);
    fireEvent.click(container.querySelectorAll('.rc-index-folder')[0]);
    expect(texts(container, '.rc-index-sub .rc-index-item')).toEqual(['S&P 500142', 'S&P 1000']);
    fireEvent.mouseEnter(container.querySelectorAll('.rc-index-fam')[1]);
    expect(texts(container, '.rc-index-sub .rc-index-item')).toEqual(['Dow Jones0']);
  });

  it('a pick in a submenu sets the index and closes the menu; names alone without counts', () => {
    let picked = '';
    let done = false;
    const { container } = render(<FilterEditor {...props} onChange={(next) => (picked = next.index)} onDone={() => (done = true)} />);
    fireEvent.click(container.querySelectorAll('.rc-index-folder')[1]);
    expect(texts(container, '.rc-index-sub .rc-index-item')).toEqual(['Dow Jones']);
    fireEvent.click(container.querySelector('.rc-index-sub .rc-index-item') as Element);
    expect([picked, done]).toEqual(['dow', true]);
  });
});
