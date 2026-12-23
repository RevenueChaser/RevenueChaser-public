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
    const { container } = render(<FilterEditor {...props} counts={{ all: 1589, sp500: 142, 'family:S&P': 150 }} />);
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
    expect(texts(container)).toEqual(['All sectors', 'Energysector', 'Technologysector']);
    fireEvent.click(container.querySelector('.rc-tree-caret[aria-expanded]') as Element);
    expect(texts(container)).toEqual(['All sectors', 'Energysector', 'Technologysector', 'Softwareindustry group']);
  });

  it('picks a sector at any level and closes', () => {
    let picked: unknown = null;
    let done = false;
    const { container } = render(<FilterEditor {...props} onChange={(next) => (picked = next.gics)} onDone={() => (done = true)} />);
    fireEvent.click(container.querySelectorAll('.rc-index-item')[2]);
    expect([picked, done]).toEqual([{ key: 'tech', label: 'Technology', level: 1 }, true]);
  });

  it('greys a sector no name is in, and a press on it does nothing; a picked one stays pressable (v1)', () => {
    let picks = 0;
    const { container, rerender } = render(<FilterEditor {...props} counts={{ all: 3, tech: 3 }} onChange={() => (picks += 1)} />);
    const energy = () => container.querySelector('[data-key="energy"]') as HTMLElement;
    expect([energy().textContent, energy().getAttribute('aria-disabled')]).toEqual(['Energysector0', 'true']);
    fireEvent.click(energy());
    expect(picks).toBe(0);
    rerender(<FilterEditor {...props} state={{ ...defaults(), gics: { key: 'energy', label: 'Energy', level: 1 } }} counts={{ all: 3, tech: 3 }} />);
    expect(energy().getAttribute('aria-disabled')).toBeNull();
  });

  it('finds a group by name and shows the sector over it', () => {
    const { container, getByRole } = render(<FilterEditor {...props} />);
    fireEvent.change(getByRole('searchbox', { name: 'Search sectors and industries' }), { target: { value: 'soft' } });
    expect(texts(container)).toEqual(['All sectors', 'Technologysector', 'Softwareindustry group']);
  });

  it('walks by arrow keys: down from the box, right opens, left goes to the sector above and closes it (v1)', () => {
    const { container, getByRole } = render(<FilterEditor {...props} />);
    const at = () => (document.activeElement as HTMLElement).dataset.key ?? document.activeElement?.tagName;
    const press = (key: string) => fireEvent.keyDown(document.activeElement as Element, { key });
    getByRole('searchbox').focus();
    press('ArrowDown'); // All sectors
    press('ArrowDown'); // Energy
    press('ArrowDown');
    expect(at()).toBe('tech');
    press('ArrowRight');
    press('ArrowDown');
    expect(at()).toBe('soft');
    press('ArrowLeft');
    expect(at()).toBe('tech');
    press('ArrowLeft');
    expect(texts(container)).toHaveLength(3);
    press('ArrowUp');
    press('ArrowUp');
    press('ArrowUp');
    expect(at()).toBe('INPUT');
  });
});

describe('the Market cap and Earnings menus', () => {
  const props = { state: defaults(), onChange: () => undefined, now: new Date(2026, 11, 10, 12), sectors: {}, themes: {} };
  const labels = (c: HTMLElement) => [...c.querySelectorAll('label')].map((l) => l.textContent);

  it("counts each size, and says why one under the board's floor is off (v1)", () => {
    const { container } = render(<FilterEditor {...props} id="mc" meta={{ floor_mc: 2e9 }} counts={{ all: 9, mid: 4 }} />);
    expect(labels(container)).toEqual([
      "Micro < $300Mbelow this board's $2.0B floor",
      "Small $300M – 2Bbelow this board's $2.0B floor",
      'Mid $2B – 10B4',
      'Large $10B – 200B0',
      'Mega > $200B0',
    ]);
    expect([...container.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')].map((i) => i.disabled)).toEqual([true, true, false, false, false]);
  });

  it('counts each earnings week', () => {
    const { container } = render(<FilterEditor {...props} id="earnings" meta={{}} counts={{ all: 9, '0': 2, unknown: 1 }} />);
    expect(labels(container).map((l) => l?.replace(/ · .*\)/, ' ').trim())).toEqual(['Any date9', 'This week 2', 'In 1 wk 0', 'In 2 wk 0', 'In 3 wk 0', 'In 4+ weeks 0', 'Date unknown1']);
  });
});
