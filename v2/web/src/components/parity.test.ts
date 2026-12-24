import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import parity from '../../../parity.json';
import * as components from './index';

/** The rule step 8's proof of done states: "Every renderer in the contract's component list exists, and nothing
 * outside it was added."
 *
 * It is written over **source behaviour**, not over a list kept in this file: the names come from
 * `v2/parity.json`, which `v2/tests/test_design_contract.py` already pins to the contract's §9 table. So a
 * component the contract names and the barrel does not export fails here, on any base — which is what
 * `red-on-base` needs, since a test that only read its own allowlist would pass on the base source
 * (RevenueChaser-public #1213).
 */
const WEB_NAMES = parity.components.map((component) => component.web);

/** The app's own source by its path under the package folder; `android_in` names a file and a function of it. */
const APP_DIR = join(import.meta.dirname, '../../../android/app/src/main/java/com/revenuechaser/v2');
const APP = new Map(
  readdirSync(APP_DIR, { recursive: true, encoding: 'utf8' })
    .filter((path) => path.endsWith('.kt'))
    .map((path) => [path, readFileSync(join(APP_DIR, path), 'utf8')]),
);

describe('the component list of design contract §9', () => {
  it('reads the parity file the contract pins', () => {
    expect(parity.contract).toBe('v2/design/CONTRACT.md');
    expect(WEB_NAMES.length).toBeGreaterThanOrEqual(30);
  });

  it('exports every component the contract names', () => {
    const exported = new Set(Object.keys(components));
    expect(WEB_NAMES.filter((name) => !exported.has(name))).toEqual([]);
  });

  it('exports each of them as a function, not as a type or a constant', () => {
    const bag = components as unknown as Record<string, unknown>;
    expect(WEB_NAMES.filter((name) => typeof bag[name] !== 'function')).toEqual([]);
  });

  it('claims `built` in the parity file only where the barrel really exports it', () => {
    const exported = new Set(Object.keys(components));
    const lying = parity.components
      .filter((component) => component.web_status === 'built' && !exported.has(component.web))
      .map((component) => component.id);
    expect(lying).toEqual([]);
  });

  it('says `built` for every component this step delivered, so the file is not stale', () => {
    const planned = parity.components.filter((component) => component.web_status !== 'built').map((c) => c.id);
    expect(planned).toEqual([]);
  });

  it('says of each row where the phone has it, or what it still lacks', () => {
    const unsaid = parity.components
      .filter((c) => (c.android_status === 'built' ? !('android_in' in c) : c.android_status !== 'planned' || !('android_note' in c) || 'android_in' in c))
      .map((c) => c.id);
    expect(unsaid).toEqual([]);
  });

  it('claims `built` on the phone only where the app has the function and calls it', () => {
    const lying = parity.components.flatMap((c) => {
      if (!('android_in' in c) || c.android_in === undefined) return [];
      const [file, name] = c.android_in.split('::');
      const has = new RegExp(`\\bfun (<\\w+> )?${name}\\(`).test(APP.get(file) ?? '');
      const called = [...APP.values()].some((text) => new RegExp(`(?<!fun |fun <\\w+> )\\b${name}\\s*[({]`).test(text));
      return has && called ? [] : [`${c.id}: ${c.android_in}`];
    });
    expect(lying).toEqual([]);
  });

  it('calls no row planned that the app has under the contract\'s own name', () => {
    const app = [...APP.values()].join('\n');
    const stale = parity.components.filter((c) => c.android_status === 'planned' && new RegExp(`\\bfun ${c.android}\\(`).test(app)).map((c) => c.id);
    expect(stale).toEqual([]);
  });
});
