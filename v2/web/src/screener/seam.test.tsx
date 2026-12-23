/** @vitest-environment jsdom */
/** The shared screener holds nothing of one board (Swing plan F16; board-move plan step 0a).
 *
 * The first half is a rule over the source, not over a list of boards: a shared file may import from this folder only
 * the shared files and the two registries, so any board's file named there fails, whatever it is called. The second half
 * draws an invented board through its own small kit and looks for a sentence that is not its own.
 */
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';

import { act, render, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { Envelope } from '../board/envelope';
import { SCREENER_BOARDS } from '../components/boards';
import type { FromWorker } from '../hub/messages';
import { DATA_KITS } from './boards';
import { barFilters, defaults, type RuleChips } from './filters';
import type { DataKit, ScreenKit } from './kit';
import { SCREEN_KITS } from './kits';
import { Screener } from './ScreenerScreen';
import { screenerText, selectScreener } from './select';

const SHARED = ['ScreenerScreen.tsx', 'select.ts', 'filters.ts', 'filterState.ts', 'refresh.ts', 'editors.tsx', 'kit.ts', 'watch.tsx', 'ScreensRail.tsx'];
const MAY_IMPORT = new Set([...SHARED.map((f) => f.replace(/\.tsx?$/, '')), 'boards', 'kits']);
const HERE = join(process.cwd(), 'src/screener');
const source = (file: string) => readFileSync(join(HERE, file), 'utf8');
/** Every relative import in any form (`from`, bare, dynamic; either quote), as a path. */
const relative = (text: string) => [...text.matchAll(/(?:from|import)\s*\(?\s*['"](\.[^'"]*)['"]/g)].map((m) => m[1]);

/** The files the worker loads, by following its imports; a type-only import is erased and loads nothing. */
function workerFiles(): string[] {
  const seen = new Set<string>();
  const queue = [join(HERE, '../hub/worker.ts')];
  for (let file = queue.pop(); file !== undefined; file = queue.pop()) {
    if (seen.has(file)) continue;
    seen.add(file);
    const text = readFileSync(file, 'utf8').replace(/import type [^;]*;/g, '');
    for (const spec of relative(text)) {
      const base = join(dirname(file), spec);
      const found = [base, `${base}.ts`, `${base}.tsx`, join(base, 'index.ts')].find((p) => /\.\w+$/.test(p) && existsSync(p));
      // A miss would end the walk without a word, and "the worker loads no React" would pass on the files it did read.
      if (found === undefined) throw new Error(`${file} imports ${spec}, which is no file here`);
      queue.push(found);
    }
  }
  return [...seen];
}

describe('the shared screener files', () => {
  it.each(SHARED)('%s imports no board file', (file) => {
    const local = relative(source(file)).map((spec) => join(HERE, spec)).filter((p) => dirname(p) === HERE).map((p) => p.slice(HERE.length + 1));
    expect(local.filter((name) => !MAY_IMPORT.has(name))).toEqual([]);
  });

  it.each(SHARED)('%s holds no board key', (file) => {
    expect(source(file).match(/module_\w+/g) ?? []).toEqual([]);
  });

  it('the worker loads a kit and no React', () => {
    const files = workerFiles();
    expect(files).toContain(join(HERE, 'fundSelect.ts'));
    expect(files.filter((f) => f.endsWith('.tsx') || /import (?!type )[^;]*['"]react/.test(readFileSync(f, 'utf8')))).toEqual([]);
  });

  it('every board the web draws has both halves of its kit, and no other board has one', () => {
    expect(Object.keys(DATA_KITS)).toEqual([...SCREENER_BOARDS]);
    expect(Object.keys(SCREEN_KITS)).toEqual([...SCREENER_BOARDS]);
  });
});

/** An invented board: one list with a price, no rule chips, no sliders. */
const DATA: DataKit = {
  moves: ['day', 'week'],
  detail: {},
  marks: [],
  railKeys: ['ticker', 'stop'],
  pools: {},
  rowCells: (row) => ({ risk: Number(row.price) - Number(row.stop) }),
  factOf: (row) => ({ ticker: String(row.ticker), name: '', index: [], market_cap: null, theme_ids: [], earnings_date: null, rules: {} }),
};
const SCREEN: ScreenKit = {
  refresh: 'module_other',
  rules: null,
  wide: [],
  loading: 'other loading',
  noMatch: 'other no match',
  noFilterMatch: 'other no filter match',
  noRun: '',
  didNotLoad: (detail) => `other down ${detail}`,
  noData: () => null,
  outdated: () => null,
  sideLists: {},
  poolButton: () => '',
  cellText: screenerText,
  renderCell: () => undefined,
  scan: () => <p>other scan</p>,
  about: () => <p>other about</p>,
  rail: () => <p>other rail</p>,
  footer: () => 'other footer',
};
const ENVELOPE = {
  layout: {
    title: 'Other board', scope: 'all', source: 'test',
    panels: [{ id: 'main', title: 'Setups', body: { kind: 'table', rows: [], rowsFrom: 'rows', columns: [
      { key: 'ticker', label: 'Ticker', kind: 'text' }, { key: 'price', label: 'Price', kind: 'price' }, { key: 'risk', label: 'Risk', kind: 'number' }] } }],
  },
  data: { rows: [{ ticker: 'AAA', price: 10, day: 0.01, week: 0.02, stop: 7, d1: 9, w1: 9, turnaround: true }] },
} as unknown as Envelope;

describe("a board's own rule chips", () => {
  it('carry their own name and what is ticked at open', () => {
    const rules: RuleChips = { label: 'Methods', about: 'help', chips: [{ key: 'one', label: 'One', ticked: true }, { key: 'two', label: 'Two' }] };
    expect(defaults(rules).rules).toEqual({ one: true, two: false });
    expect(barFilters(defaults(rules), {}, new Date(0), rules)[0]).toMatchObject({ id: 'rules', label: 'Methods', value: 'One', on: true });
  });
});

describe('a second board through its own kit', () => {
  afterEach(() => vi.unstubAllGlobals());

  it("its rows hold its own cells and its own price moves, none of Fundamentals'", () => {
    const view = selectScreener(ENVELOPE, 0, DATA)!;
    const body = view.panels[0].body as { rows: Array<{ cells: Record<string, unknown> }> };
    expect(body.rows[0].cells).toEqual({ ticker: 'AAA', price: { price: 10, d1: 1, w1: 2 }, risk: 3, sector: null });
    expect(view.rails.main).toEqual({ AAA: { ticker: 'AAA', stop: 7 } });
  });

  it('reads its rows out of a packed payload through its own unpack', () => {
    const packed = { ...ENVELOPE, data: 'AAA,10,7' } as unknown as Envelope;
    const unpack = (data: unknown) => {
      const [ticker, price, stop] = String(data).split(',');
      return { rows: [{ ticker, price: Number(price), stop: Number(stop) }] };
    };
    const view = selectScreener(packed, 0, { ...DATA, unpack })!;
    expect((view.panels[0].body as { rows: Array<{ cells: Record<string, unknown> }> }).rows[0].cells.risk).toBe(3);
    expect(view.rails.main).toEqual({ AAA: { ticker: 'AAA', stop: 7 } });
    expect(Object.keys(view.facts.main)).toEqual(['AAA']);
  });

  it('draws its own sentences, no Rules tab or filter, and no Fundamentals sentence', async () => {
    let worker: { onmessage: ((event: MessageEvent<FromWorker>) => void) | null } | null = null;
    vi.stubGlobal('Worker', class {
      onmessage = null;
      constructor() {
        worker = this;
      }
      postMessage() {}
      terminate() {}
    });
    vi.stubGlobal('fetch', () => Promise.resolve({ ok: true, json: () => Promise.resolve({ lists: [] }) } as Response));
    const { container } = render(<Screener board="module_other" kit={SCREEN} />);
    expect(container.textContent).toContain('other loading');
    const message = { kind: 'ready', board: 'module_other', runId: 'r', asof: null, views: { screener: selectScreener(ENVELOPE, 0, DATA) },
      fetchMs: 1, parseMs: 1, selectMs: 1, doorMs: 1, wireBytes: 1, jsonBytes: 1 } as FromWorker;
    act(() => worker!.onmessage!({ data: message } as MessageEvent<FromWorker>));
    await waitFor(() => expect(container.textContent).toContain('other footer'));
    const screen = container.querySelector('[data-rc="screener"]')!.textContent!;
    for (const own of ['other scan', 'other about', 'AAA', 'Market cap']) expect(screen).toContain(own);
    expect(screen).not.toMatch(/Rule of 40|Quality|Momentum|Fundamentals|DISTORTED|turnaround|Rules/i);
    expect([...container.querySelectorAll('button')].map((b) => b.textContent)).not.toContain('Rules');
  });
});
