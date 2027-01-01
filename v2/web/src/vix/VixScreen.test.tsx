/** @vitest-environment jsdom */
import { render, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import sample from '../../tests/fixtures/vix-sample.json';
import VixScreen from './VixScreen';

afterEach(() => vi.unstubAllGlobals());

it('the ATM IV legend gives no value: its last point is the farthest expiry, and the sentence names both (#3452)', async () => {
  window.history.replaceState(null, '', '/?view=board&board=module_vix&tab=term');
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    const body = url.endsWith('/boards/module_vix') ? sample : { ok: true, lists: [], views: {} };
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(structuredClone(body)) } as Response);
  }));
  const { container } = render(<VixScreen />);
  const said = () => container.querySelector('[data-rc="vix-term-atm-sentence"]')?.textContent;
  await waitFor(() => expect(said()).toBe('Front expiry 23 Dec: ATM IV 81.2% · farthest expiry 17 Mar: 75.2%.'));
  expect(container.querySelector('[aria-label="ATM implied volatility by expiry"] [data-rc="legend"]')?.textContent).toBe('ATM IV');
});
