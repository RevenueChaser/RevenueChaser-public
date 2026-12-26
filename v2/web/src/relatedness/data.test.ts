/** Relatedness against v1's own page: `relatedness.sample.json` `v1` is what that page printed for the same invented run. */
import { describe, expect, it } from 'vitest';

import type { Value } from '../board/envelope';
import sample from './relatedness.sample.json';
import {
  allStale, BY_SCORE, classLine, columnsOf, figureText, headOf, HORIZONS, marksOf, moreText, namesOf, partKey, peerRows, peersIn, searchWith, viewFrom, type RelData, type RelHead,
} from './data';

const data = sample.data as unknown as RelData;
const head = sample.head as unknown as RelHead;
const names = namesOf(data);
const by = new Map(names.map((n) => [n.ticker, n]));
const everyStale = allStale(names);
type Snap = { title: string[]; line: string; body: string[][] };
const v1 = sample.v1 as unknown as { first: Snap; all: Snap; focals: Record<string, Snap> };
const FOCALS = Object.keys(v1.focals);
const partOf = (ticker: string) => (sample.parts as Record<string, unknown>)[partKey(ticker, data.peers_shards)];
const peersOf = (ticker: string) => peersIn({ data: partOf(ticker) }, ticker);

/** One company's rows in v1's words, from the board's own cells. */
function said(ticker: string, limit: number): string[][] {
  const peers = peersOf(ticker);
  const cells = Object.fromEntries(columnsOf(head.beyond_h).map((c) => [c.key, c]));
  return peerRows(peers, BY_SCORE, limit).map((row) => {
    const text = (key: string) => figureText(cells[key], row.cells[key] as Value);
    const moves = HORIZONS.filter((h) => text(`d${h}`) !== '—').map((h) => `${h}d ${text(`d${h}`)}`);
    const line = `move  ${moves.join('   ')}${text('beyond') === '—' ? '' : `     beyond SPY ${text('beyond')} (${head.beyond_h}d)`}`;
    return [
      row.id,
      String(row.cells.peer).slice(row.id.length + 1),
      ...marksOf(by.get(row.id), head.writer, everyStale).map((m) => m.label),
      `${text('score')} · p${text('percentile').replace(/\.0$/, '')}${text('n_shared') === '—' ? '' : ` · ${text('n_shared')} shared`}`,
      ...(moves.length ? [line] : []),
      ...(peers.find((p) => p.peer === row.id)?.shared ?? []),
    ];
  });
}

describe("the board says what v1's page says", () => {
  it('the ten open rows and the button, then all of them (RE5, RE6)', () => {
    const open = said('ALDR', head.visible_peers);
    open[9].push(moreText(12, 10));
    expect(open).toEqual(v1.first.body);
    expect(said('ALDR', Infinity)).toEqual(v1.all.body);
  });

  it.each(FOCALS)('the company %s: its title, badges, line and peers (RE4, RE8)', (ticker) => {
    const n = by.get(ticker)!;
    const snap = v1.focals[ticker];
    expect([`Most related to ${ticker}`, `— ${n.name}`, ...marksOf(n, head.writer, everyStale).map((m) => m.label)]).toEqual(snap.title);
    expect(classLine(n)).toBe(snap.line);
    const rows = said(ticker, Infinity);
    expect(rows.length ? rows : [['No peers.']]).toEqual(snap.body);
  });
});

describe('the rules v1 keeps in its script', () => {
  it('finds the part of a company as the job names it', () => {
    for (const [ticker, key] of Object.entries(sample.keys)) expect(partKey(ticker, 512)).toBe(key);
  });

  it('gives the sparse rows back whole: the index list, the sector path, the main writer (RE3)', () => {
    expect(by.get('BRIO')).toMatchObject({ index: ['S&P 500', 'Russell 1000'], gics: ['Financial Services', 'Credit Services', '402020', '40202010'], writer: 'studio/reader-2', stale: true });
    expect(by.get('MOSS')?.market_cap).toBeNull();
    expect(by.get('DUNE')?.writer).toBe('desk/writer-1');
  });

  it('"stale" on every company is said once, not on each (RE4, RE8)', () => {
    const old = names.map((n) => ({ ...n, stale: true }));
    expect(allStale(old)).toBe(true);
    expect(marksOf(old[0], head.writer, true)).toEqual([]);
    expect(allStale(names)).toBe(false);
  });

  it('sorts the whole list before the fold, and a missing value last both ways', () => {
    const peers = peersOf('ALDR');
    const order = (key: string, direction: 'asc' | 'desc', limit = 12) => peerRows(peers, { key, direction }, limit).map((r) => r.id);
    expect(order('d5', 'desc', 2)).toEqual(['MOSS', 'LARK']);
    expect(order('beyond', 'desc').slice(-2)).toEqual(['FENN', 'GLYN']);
    expect(order('beyond', 'asc').slice(-2)).toEqual(['FENN', 'GLYN']);
  });

  it('reads and writes the company and the open fold in the address, beside what is there', () => {
    const search = searchWith('?view=board&board=module_relatedness&sort=d5', { focal: 'HOLT-B', all: true });
    expect(search).toBe('?view=board&board=module_relatedness&sort=d5&focal=HOLT-B&all=1');
    expect(viewFrom(search)).toEqual({ focal: 'HOLT-B', all: true });
    expect(searchWith(search, { focal: 'ALDR', all: false })).toBe('?view=board&board=module_relatedness&sort=d5&focal=ALDR');
  });

  it('a head that is not one is none', () => {
    expect(headOf({ data: head })).toBe(head);
    for (const bad of [null, {}, { data: null }, { data: { tiles: [] } }]) expect(headOf(bad)).toBeNull();
  });
});
