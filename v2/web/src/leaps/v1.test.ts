/** v1's own page script (`module_leaps/board.py` `_JS`) beside the port in `data.ts`: the same rows in the same order,
 * the same counts and the same words, for every pick. It breaks when v1 changes. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import type { Row } from '../board/envelope';
import { sortValue } from '../components/table';
import { compareValues } from '../format/format';
import type { Sort } from '../state/url';
import { ANY, barOf, columnsOf, flagsOf, HOME, int, listed, money, pct, PRODUCTS, share, signed, sortOf, tableRow, textOf, whys, whyOf, type Contract, type Place, type Print, type Session } from './data';
import sample from './leaps.sample.json';
import cardsOfV1 from './leaps.v1.json';

const py = readFileSync(join(import.meta.dirname, '../../../../module_leaps/board.py'), 'utf8');
const script = py.slice(py.indexOf('_JS = r"""') + 10, py.indexOf('function lpDraw(){'));
type V1Row = Contract & Print & { calls: number; n: number };
type V1 = {
  LP: { view: string; product: string; side: string; sort: string; q: string; list: string; lev: boolean; min: number };
  LP_NOTES: Record<string, [string, string, string]>;
  lpMoney: (v: number | null) => string;
  lpInt: (v: number | null) => string;
  lpSigned: (v: number | null) => string;
  lpPct: (v: number | null) => string;
  lpShare: (v: number) => string;
  lpBar: (v: number) => string;
  lpVisible: () => V1Row[];
  lpNames: (rows: V1Row[]) => V1Row[];
  lpSorted: (rows: V1Row[]) => V1Row[];
  lpCard: (r: V1Row) => string;
  lpNameCard: (r: V1Row) => string;
  lpPrintCard: (r: V1Row) => string;
};
const LISTS = [{ id: 'core', tickers: ['AAPL', 'SPY'] }, { id: 'funds', tickers: ['TQQQ'] }];
function v1(d: Session): V1 {
  const names = ['LP', 'LP_NOTES', 'lpMoney', 'lpInt', 'lpSigned', 'lpPct', 'lpShare', 'lpBar', 'lpVisible', 'lpNames', 'lpSorted', 'lpCard', 'lpNameCard', 'lpPrintCard'];
  const lists = LISTS.map((l) => ({ id: l.id, has: Object.fromEntries(l.tickers.map((t) => [t, 1])) }));
  return new Function('LP_DATA', 'PAGE_ROWS', 'RC_WATCH', 'rcEsc', 'rcWatchButtons', `${script}\nreturn {${names.join(',')}};`)(d, 100, { lists }, String, () => '') as V1;
}
const ours = (text: string) => text.replaceAll('–', '—');
const words = (html: string) => ours(html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' '));
const SESSIONS: Array<[string, Session]> = [
  ['IBKR', sample.newest as Session],
  ['ThetaData', { ...(sample.newest as Session), source: 'thetadata' }],
  ['Unusual Whales', sample.uw as Session],
  // #3063: a contract whose own day has no open interest
  ['ThetaData without open interest that day', { ...(sample.newest as Session), source: 'thetadata', rows: (sample.newest as Session).rows.map((r) => (r.st === 'stale' ? { ...r, oi: null } : r)) }],
];

describe("v1's number forms", () => {
  const { lpMoney, lpInt, lpSigned, lpPct, lpShare, lpBar } = v1(sample.newest as Session);
  it.each([null, 0, 1, -1, 0.004, -0.004, 0.5, 1.5, -2.25, 999, 999.5, 1000, 51000, 999_499, 999_950, 1_000_000, 4_250_000, -4_250_000, 1_250_000_000])('writes %s as v1 does', (v) => {
    expect(money(v)).toBe(ours(lpMoney(v)));
    expect(int(v)).toBe(ours(lpInt(v)));
    expect(signed(v)).toBe(ours(lpSigned(v)));
    expect(pct(v)).toBe(ours(lpPct(v)));
    if (v === null) return;
    expect(share(v)).toBe(lpShare(v));
    expect(`left:${barOf(v).left}%;width:${barOf(v).width}%`).toBe(lpBar(v));
  });
});

it("the phone's test reads v1's own cards: print leaps.v1.json again when v1's page or the sample changes", () => {
  for (const { session, pick, cards } of cardsOfV1.picks as Array<{ session: 'newest' | 'uw'; pick: { tab?: string; product?: string; side?: string; list?: string; leveraged?: boolean; query?: string; floor?: number; sort?: string }; cards: string[] }>) {
    const d = sample[session] as Session;
    const old = v1(d);
    const { tab = 'contracts', product = 'stocks', side = 'all', list = '', leveraged: lev = false, query: q = '', floor: min = d.print_default } = pick;
    const sort = pick.sort === 'chg' ? 'change' : pick.sort === 'vol' || session !== 'uw' ? 'volume' : 'premium';
    Object.assign(old.LP, { view: tab, product, side, list, lev, q, min, sort });
    const rows = old.lpVisible();
    const drawn = old.lpSorted(tab === 'names' ? old.lpNames(rows) : rows).map(tab === 'names' ? old.lpNameCard : tab === 'prints' ? old.lpPrintCard : old.lpCard);
    expect(drawn.map((html) => words(html).trim()), JSON.stringify([session, pick])).toEqual(cards);
  }
});

describe.each(SESSIONS)('a session of %s', (_, d) => {
  const old = v1(d);
  it("gives v1's sentences for a row with no share (LE4)", () => {
    const mine = Object.fromEntries(Object.entries(whys(d.source)).map(([key, w]) => [key, [w.warn ? 'warn' : '', w.long, w.short]]));
    expect(mine).toEqual(old.LP_NOTES);
  });

  /** Every pick of view, product, side, list, leveraged and search, and both of v1's sorts beside its default. */
  const places: Place[] = [];
  for (const tab of ['Contracts', 'Names', 'Prints'] as const)
    for (const [product] of PRODUCTS)
      for (const side of ['all', 'C', 'P'] as const)
        for (const list of [null, ANY, 'core'])
          for (const leveraged of [false, true]) for (const query of ['', 'S', 'TQQQ']) places.push({ ...HOME, tab, product, side, list, leveraged, query, floor: 100_000 });
  const asked: Array<[string | null, Sort | null]> = [[null, null], ['volume', { key: 'vol', direction: 'desc' }], ['change', { key: 'chg', direction: 'desc' }]];

  it("lists v1's rows in v1's order, with v1's words (LE2, LE3)", () => {
    let seen = 0;
    for (const place of places) {
      const l = listed(d, place, LISTS);
      if (l.moved) continue; // v1 moves in its draw, not in these functions: data.test.ts has that case
      Object.assign(old.LP, { view: place.tab.toLowerCase(), product: l.product, side: place.side, list: place.list === ANY ? '*' : (place.list ?? ''), lev: place.leveraged, q: place.query, min: 100_000 });
      const visible = old.lpVisible();
      const theirs = place.tab === 'Names' ? old.lpNames(visible) : visible;
      const rows = l.rows.map((r, i) => tableRow(l, r, i, d));
      for (const [name, by] of asked) {
        if (place.tab === 'Prints' && by !== null) continue; // v1 has one order for prints
        old.LP.sort = name ?? (d.source === 'uw' ? 'premium' : 'volume');
        const sort = sortOf(d, place.tab, by);
        const mine = rows.map((row, i): [Row, number] => [row, i]).sort(([a], [b]) => compareValues(sortValue(a, sort.key), sortValue(b, sort.key), sort.direction));
        const key = (r: V1Row) => `${r.t} ${place.tab === 'Names' ? r.n : r.con}`;
        const drawn = old.lpSorted(theirs);
        expect(mine.map(([, i]) => key(l.rows[i] as unknown as V1Row)), JSON.stringify([place, by])).toEqual(drawn.map(key));
        if (by !== null) continue;
        mine.forEach(([row, i], at) => {
          const r = l.rows[i];
          const card = words((l.view === 'Names' ? old.lpNameCard : l.view === 'Prints' ? old.lpPrintCard : old.lpCard)(drawn[at]));
          const said = columnsOf(d, l.view).flatMap((c) => {
            if (c.key === 'flags') return flagsOf(l, r).map((f) => f.text);
            if (c.key === 'share' && whyOf(r as Contract, d.source) !== null) return [whyOf(r as Contract, d.source)?.short ?? ''];
            return [textOf(c.key, row.cells[c.key]), ...(c.detailKey === undefined ? [] : [String(row.cells[c.detailKey] ?? '')])];
          });
          // v1 marks a move that was not read, or did not match, with one `?`.
          for (const text of said) expect(card).toContain(text === 'not read' || text === 'stale' ? '?' : text);
          seen += 1;
        });
      }
    }
    expect(seen).toBeGreaterThan(20);
  });
});
