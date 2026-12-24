/** @vitest-environment jsdom */
/** v1's own page script (`module_welcome/report.py` `_JS` `sessionClock`) beside the port in `data.ts`, minute by minute
 * around every change. It breaks when v1 changes. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { afterEach, expect, it, vi } from 'vitest';

import { sessionClock } from './data';

const py = readFileSync(join(import.meta.dirname, '../../../../module_welcome/report.py'), 'utf8');
const start = py.indexOf('_JS = """') + '_JS = """'.length;
const script = py.slice(py.indexOf('function _amsHM', start), py.indexOf('function headsPoll', start));

/** Two real New York sessions, a Friday (early close at 13:00) and the Monday after it. */
const at = (iso: string) => Date.parse(iso) / 1000;
const SESSIONS: Array<[number, number]> = [
  [at('2026-11-27T14:30:00Z'), at('2026-11-27T18:00:00Z')],
  [at('2026-11-30T14:30:00Z'), at('2026-11-30T21:00:00Z')],
];
const v1 = (now: number, sessions = SESSIONS) => {
  document.body.innerHTML = '<span id="clock"></span>';
  vi.setSystemTime(now * 1000);
  new Function('SESSIONS', 'setInterval', script)(sessions, () => 0);
  const el = document.getElementById('clock') as HTMLElement;
  return { state: el.getAttribute('data-state'), text: el.textContent };
};

afterEach(() => vi.useRealTimers());

it("says v1's words before, at and after every open and close (WE2)", () => {
  vi.useFakeTimers();
  const seen = new Set<string>();
  for (const change of [...SESSIONS.flat(), SESSIONS[0][0] - 5.5 * 3600, SESSIONS[1][0] - 5.5 * 3600]) {
    for (const off of [-3600, -61, -30, -1, 0, 1, 30, 61, 3600]) {
      const mine = sessionClock(SESSIONS, change + off);
      expect(mine, new Date((change + off) * 1000).toISOString()).toEqual(v1(change + off));
      seen.add(mine.state);
    }
  }
  expect([...seen].sort()).toEqual(['closed', 'open', 'pre']);
  expect(sessionClock(SESSIONS, SESSIONS[0][0] - 3600)).toEqual({ state: 'pre', text: 'Pre-market · 1 h 0 min to the open 15:30' });
});

it('says so when the page holds no session', () => {
  vi.useFakeTimers();
  expect(sessionClock([], SESSIONS[0][0])).toEqual(v1(SESSIONS[0][0], []));
});
