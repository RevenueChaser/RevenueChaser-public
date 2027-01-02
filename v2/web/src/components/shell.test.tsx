/** @vitest-environment jsdom */
import { act, fireEvent, render, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { setDensity } from '../theme/density';
import { CommandBox, ScreenToolbar, Shell } from './shell';
import { forgetTickerNames } from './tickers';

/** #2187 (avo "tam bir universal design"): six controls in one order on every screen; a greyed one says why. */
describe('screen toolbar', () => {
  afterEach(() => act(() => void setDensity('normal')));

  it('writes the number of items with its thousands comma (#3452)', () => {
    const count = (n: number) => render(<ScreenToolbar name="X" state="ready" count={n} scope="" onAction={() => undefined} />).container.querySelector('.rc-toolbar-count')?.textContent;
    expect([0, 999, 3730].map(count)).toEqual(['0 items', '999 items', '3,730 items']);
  });

  it('draws the five presses and the density slider in the contract order', () => {
    const { container } = render(<ScreenToolbar name="X" state="ready" count={1} scope="" onAction={() => undefined} />);
    const bar = container.querySelector('[data-rc="screen-toolbar"]')!;
    const order = [...bar.querySelectorAll('button, [data-rc="density-slider"]')].map((el) =>
      el.getAttribute('data-rc') === 'density-slider' ? 'COMPACT' : el.textContent,
    );
    expect(order).toEqual(['LAYOUTS', 'COMPACT', 'REFRESH', 'ADD', 'SAVE', 'RESET']);
  });

  it('greys a press with its reason, keeps it in place and focusable, and reports the reason when pressed', () => {
    const onAction = vi.fn();
    const onRefused = vi.fn();
    const { getByText } = render(
      <ScreenToolbar name="X" state="ready" count={1} scope="" onAction={onAction} onRefused={onRefused} off={{ ADD: 'Not built yet' }} />,
    );
    const add = getByText('ADD') as HTMLButtonElement;
    expect(add.getAttribute('aria-disabled')).toBe('true');
    expect(add.title).toBe('Not built yet');
    expect(add.disabled).toBe(false);
    fireEvent.click(add);
    expect(onAction).not.toHaveBeenCalled();
    expect(onRefused).toHaveBeenCalledWith('Not built yet');
    fireEvent.click(getByText('REFRESH'));
    expect(onAction).toHaveBeenCalledWith('REFRESH');
  });

  it('moves the density in three steps and names the step', () => {
    const { container } = render(<ScreenToolbar name="X" state="ready" count={1} scope="" onAction={() => undefined} />);
    const range = container.querySelector<HTMLInputElement>('[data-rc="density-slider"] input')!;
    expect(range.value).toBe('1');
    expect(range.getAttribute('aria-valuetext')).toBe('Normal');
    fireEvent.change(range, { target: { value: '2' } });
    expect(document.documentElement.getAttribute('data-density')).toBe('tight');
    expect(container.querySelector('.rc-density-label')?.textContent).toBe('Tight');
  });
});

/** avo 25 Dec 2026 (C32): a ticker opens its own page from every screen. */
describe('command box', () => {
  const boards = [{ key: 'module_value_chain', name: 'Value Chain' }];
  it('takes a ticker to its own page from any screen', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ tickers: [{ ticker: 'VAL', name: 'Valaris' }] }) })));
    window.history.replaceState(null, '', '/?view=board&board=module_vix');
    const { getByRole, findByRole } = render(<CommandBox boards={boards} onPickBoard={() => undefined} />);
    const box = getByRole('combobox', { name: 'Ticker or board' });
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: 'val' } });
    await findByRole('option', { name: /Valaris/ });
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(window.location.search).toBe('?view=ticker&ticker=VAL');
    vi.unstubAllGlobals();
  });
  it('Enter on a list closed with Escape opens it again; only the next Enter takes the row', () => {
    const picked = vi.fn();
    const { container, getByRole } = render(<CommandBox boards={boards} onPickBoard={picked} />);
    const box = getByRole('combobox');
    const press = (key: string) => fireEvent.keyDown(box, { key });
    fireEvent.change(box, { target: { value: 'chain' } });
    press('Escape');
    press('Enter');
    expect(picked).not.toHaveBeenCalled();
    expect(container.querySelectorAll('[role="option"]')).toHaveLength(1);
    press('Enter');
    expect(picked).toHaveBeenCalledWith('module_value_chain');
  });
  it('offers the exact ticker first, over a board that only holds its letters; a board by its own name still leads (#2677)', async () => {
    const tickers = [{ ticker: 'VALE', name: 'Vale' }, { ticker: 'VAL', name: 'Valaris' }, { ticker: 'VIX', name: 'A fund' }];
    vi.stubGlobal('fetch', () => Promise.resolve({ ok: true, json: () => Promise.resolve({ tickers }) }));
    forgetTickerNames();
    const { container, getByRole } = render(<CommandBox boards={[...boards, { key: 'module_vix', name: 'VIX' }]} onPickBoard={() => undefined} onPickTicker={() => undefined} />);
    const rows = (text: string) => {
      fireEvent.change(getByRole('combobox'), { target: { value: text } });
      return [...container.querySelectorAll('[role="option"]')].map((row) => row.textContent);
    };
    await waitFor(() => expect(rows('val')).toEqual(['VALValaris', 'Value ChainBoard', 'VALEVale']));
    expect(rows('vix')).toEqual(['VIXBoard', 'VIXA fund']);
    vi.unstubAllGlobals();
    forgetTickerNames();
  });
});

/** avo 23 Dec 2026: v1's picture stands at the head of the rail in v2 too. */
it('draws the RevenueChaser mark first in the rail, above the boards', () => {
  const { container } = render(
    <Shell boards={[{ key: 'a', name: 'A' }]} active="a" onSelectBoard={() => undefined} appBar={null} statusBar={null}>x</Shell>,
  );
  const first = container.querySelector('[data-rc="sidebar"]')!.firstElementChild!;
  expect(first.getAttribute('data-rc')).toBe('brand');
  expect(first.querySelector('img')?.getAttribute('src')).toMatch(/brand/);
});
