/** @vitest-environment jsdom */
/** #3290: the Data sources page says what the run counted, and says "not tested" where it counted nothing. */
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';

import { SourceTest, pickKinds, type Kind } from './SourceTest';

const source = { role: 'first', rhythm: 'Daily', note: null, has: null, of: null, compared: null, share: null, reference: false, closest: false } as const;
const kind: Kind = {
  key: 'earnings_calendar', name: 'Earnings calendar', rule: 'same day as the 8-K', unit: 'earnings releases', state: 'differ', share: 39.3,
  compared: 61, tested: '2026-09-03', why: null, says: ['Nasdaq passes this test more often than Finnhub, the first source.'], candidates: ['TradingView'],
  sources: [{ ...source, name: 'Finnhub', has: 36, of: 61, compared: 61, share: 39.3 }, { ...source, name: 'Nasdaq', role: 'check', share: 62.3, closest: true }],
};
const untested: Kind = { ...kind, key: 'prices', name: 'Daily prices', state: 'not tested', share: null, compared: null, tested: null, why: 'never run', says: [], candidates: [], sources: [{ ...source, name: 'Compustat' }] };

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test('an answer that is not ok is no list', () => {
  expect(pickKinds({ ok: false, kinds: [] })).toBeUndefined();
  expect(pickKinds({ ok: true })).toBeUndefined();
});

test('a kind shows its share, its day and the source that is closer; an untested one shows dashes', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ ok: true, ran: null, kinds: [kind, untested] }))));
  const { container } = render(<SourceTest />);
  await waitFor(() => expect(container.querySelector('[data-kind="earnings_calendar"]')).not.toBeNull());
  const row = container.querySelector('[data-kind="earnings_calendar"]')!;
  expect(row.querySelector('summary')!.textContent).toContain('39.3%');
  expect(row.querySelector('summary')!.textContent).toContain('3 Sep');
  expect(row.hasAttribute('open')).toBe(true);
  expect(screen.getByText('Nasdaq passes this test more often than Finnhub, the first source.')).toBeTruthy();
  const quiet = container.querySelector('[data-kind="prices"]')!;
  expect(quiet.querySelector('.rc-st-meter')).toBeNull();
  expect(quiet.textContent).toContain('never run');
});

test('almost all is never written as all', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ ok: true, kinds: [{ ...kind, share: 99.98 }] }))));
  const { container } = render(<SourceTest />);
  await waitFor(() => expect(container.querySelector('summary .rc-st-meter b')?.textContent).toBe('99.9%'));
});
