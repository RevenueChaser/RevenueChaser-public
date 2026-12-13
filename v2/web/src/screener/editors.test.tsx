/** @vitest-environment jsdom */
import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { FilterEditor } from './editors';
import { defaults } from './filters';

describe('the Index menu', () => {
  const meta = { indexes: ['sp500', 'dow', 'sp100'], index_labels: { sp500: 'S&P 500', dow: 'Dow Jones', sp100: 'S&P 100' } };
  const texts = (c: HTMLElement, sel: string) => [...c.querySelectorAll(sel)].map((b) => b.textContent);
  const props = { id: 'index', state: defaults(), onChange: () => undefined, meta, now: new Date(0), sectors: {}, themes: {} };

  it('lists the families in the menu itself; a family opens in place to its indexes (avo 12 Dec 2026)', () => {
    const { container } = render(<FilterEditor {...props} indexCounts={{ all: 1589, sp500: 142, 'family:S&P': 150 }} />);
    expect(container.querySelector('select')).toBeNull();
    expect(texts(container, '.rc-index-item')).toEqual(['All1,589', 'S&P150', 'Dow Jones0']);
    fireEvent.click(container.querySelectorAll('.rc-index-item')[1]);
    expect(texts(container, '.rc-index-item')).toEqual(['All1,589', 'S&P150', 'S&P 500142', 'S&P 1000', 'Dow Jones0']);
    fireEvent.click(container.querySelectorAll('.rc-tree-caret[aria-expanded]')[0]);
    expect(texts(container, '.rc-index-item')).toEqual(['All1,589', 'S&P150', 'Dow Jones0']);
  });

  it("opens on the picked index's family; a pick sets it and closes the menu; names alone without counts", () => {
    let picked = '';
    let done = false;
    const { container } = render(
      <FilterEditor {...props} state={{ ...defaults(), index: 'dow' }} onChange={(next) => (picked = next.index)} onDone={() => (done = true)} />,
    );
    expect(texts(container, '.rc-index-item')).toEqual(['All', 'S&P', 'Dow Jones', 'Dow Jones']);
    expect(container.querySelector('[aria-current="true"]')?.textContent).toBe('Dow Jones');
    expect(container.querySelectorAll('.rc-index-item')[2].getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(container.querySelectorAll('.rc-index-item')[3]);
    expect([picked, done]).toEqual(['dow', true]);
  });
});

describe('the Sector menu', () => {
  const sectors = {
    tech: { label: 'Technology', level: 1, parent: '' },
    soft: { label: 'Software', level: 2, parent: 'tech' },
    energy: { label: 'Energy', level: 1, parent: '' },
  };
  const props = { id: 'gics', state: defaults(), onChange: () => undefined, meta: {}, now: new Date(0), sectors, themes: {} };
  const texts = (c: HTMLElement) => [...c.querySelectorAll('.rc-index-item')].map((b) => b.textContent);

  it('lists the sectors in the menu itself, no second select; a sector opens in place to its groups', () => {
    const { container } = render(<FilterEditor {...props} />);
    expect(container.querySelector('select')).toBeNull();
    expect(texts(container)).toEqual(['All sectors', 'Energy', 'Technology']);
    fireEvent.click(container.querySelector('.rc-tree-caret[aria-expanded]') as Element);
    expect(texts(container)).toEqual(['All sectors', 'Energy', 'Technology', 'Software']);
  });

  it('picks a sector at any level and closes', () => {
    let picked: unknown = null;
    let done = false;
    const { container } = render(<FilterEditor {...props} onChange={(next) => (picked = next.gics)} onDone={() => (done = true)} />);
    fireEvent.click(container.querySelectorAll('.rc-index-item')[2]);
    expect([picked, done]).toEqual([{ key: 'tech', label: 'Technology', level: 1 }, true]);
  });
});
