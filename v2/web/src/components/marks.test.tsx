/** @vitest-environment jsdom */
import { act, fireEvent, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { SymbolTile } from './cells';
import { loadMarks } from './marks';

const answer = (body: unknown) => vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body))));

afterEach(() => vi.unstubAllGlobals());

describe("the tile draws the company's own mark where we hold one (contract §9.1, #1858)", () => {
  it('swaps the monogram for the mark when the list arrives, and back when the file fails', async () => {
    const { container } = render(<><SymbolTile ticker="AAA" /><SymbolTile ticker="BBB" /></>);
    expect(container.querySelector('img')).toBeNull();
    answer({ AAA: 'v1' });
    await act(loadMarks);
    const images = container.querySelectorAll('img');
    expect([...images].map((img) => img.getAttribute('src'))).toEqual(['/api/v1/marks/AAA?v=v1']);
    expect(container.querySelector('.rc-symbol-letters')?.textContent).toBe('BB');
    fireEvent.error(images[0] as HTMLElement);
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('.rc-symbol-letters')?.textContent).toBe('AA');
  });

  it('asks for a mark only when its row comes near the screen (#2814)', async () => {
    answer({ AAA: 'v1' });
    await act(loadMarks);
    const { container } = render(<SymbolTile ticker="AAA" />);
    expect(container.querySelector('img')?.getAttribute('loading')).toBe('lazy');
  });

  it('finds the mark of a share class written with a dot', async () => {
    answer({ 'BRK-B': 'v1' });
    await act(loadMarks);
    const { container } = render(<SymbolTile ticker="BRK.B" />);
    expect(container.querySelector('img')?.getAttribute('src')).toBe('/api/v1/marks/BRK-B?v=v1');
  });

  it('keeps every monogram when the door does not answer', async () => {
    answer({});
    await act(loadMarks);
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new Error('down'))));
    await act(loadMarks);
    const { container } = render(<SymbolTile ticker="AAA" />);
    expect(container.querySelector('img')).toBeNull();
  });
});
