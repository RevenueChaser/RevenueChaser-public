/** @vitest-environment jsdom */
/** v1's own page script (`module_news/report.py` `_JS`, `_TQ_JS`) beside the port in `data.ts`: the clock, the place a
 * new headline takes, and the words of "News for one stock". It breaks when v1 changes. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { beforeEach, describe, expect, it } from 'vitest';

import { added, clock, dayOf, groups, metaLine, othersOf, polled, sources, stateOf, timeOf, whyNot, type Answer, type Headline, type Stored } from './data';
import sample from './news.sample.json';

const py = readFileSync(join(import.meta.dirname, '../../../../module_news/report.py'), 'utf8');
const cut = (from: string) => py.slice(py.indexOf(from) + from.length, py.indexOf('\n"""', py.indexOf(from)));
type V1 = {
  _hms: (s: number) => string;
  _addHead: (r: Headline) => void;
  tqParts: (sec: number) => { hm: string };
  tqDay: (sec: number) => string;
  tqWhy: (error: string) => string;
  tqDraw: (after: null) => void;
  TQ: { t: string | null; src: string; data: Stored | null };
};
const NAMES = ['_hms', '_addHead', 'tqParts', 'tqDay', 'tqWhy', 'tqDraw', 'TQ'];
const v1 = new Function('setInterval', 'HEAD_LIMIT', 'NEWS_SINCE', 'TQ_PICK', 'rcWatchButtons', 'ccDraw', `${cut('_JS = """')}\n${cut('_TQ_JS = r"""')}\nreturn {${NAMES.join(',')}};`)(
  () => 0, 3, 0, [], () => '', () => undefined,
) as V1;

const board = sample.board.lanes as unknown as Record<'market' | 'stocks' | 'x', { rows: Headline[] }>;
const row = (id: string, at: number, more: Partial<Headline> = {}): Headline => ({ ...board.market.rows[0], headline_id: id, published_at: at, ...more });
const ids = (selector: string) => [...document.querySelectorAll(selector)].map((li) => li.getAttribute('data-hid'));

describe("v1's clock (NE2)", () => {
  it.each([31, 59, 60, 61, 599, 3599, 3600, 3661, 86_399, 90_061])('counts %i seconds down as v1 does', (left) => {
    expect(clock(1000 + left, 1000)).toBe(v1._hms(left));
  });
  it('says "now" from thirty seconds before, as v1\'s newsTick', () => {
    expect(py).toContain("left > 30 ? _hms(left) : 'now'");
    expect([clock(1030, 1000), clock(1000, 1000), clock(900, 1000)]).toEqual(['now', 'now', 'now']);
  });
});

describe('a headline of the poll (NE4)', () => {
  beforeEach(() => {
    document.body.innerHTML = '<section><p class="empty"></p><ul id="heads-market"></ul></section><section><ul id="heads-stocks"></ul></section><section><ul id="heads-x"></ul></section>';
  });
  it('takes its place by time, once, and the list keeps its length, in the same order as v1', () => {
    const came = [row('a', 10), row('b', 30), row('c', 20), row('b', 30), row('d', 5), row('e', 40), row('f', 20), row('g', 1)];
    let ours: Headline[] = [];
    for (const r of came) {
      v1._addHead(r);
      ours = added(ours, [r], 3);
      expect(ours.map((o) => o.headline_id)).toEqual(ids('#heads-market > li'));
    }
    expect(ours.map((o) => o.headline_id)).toEqual(['e', 'b', 'f']);
  });
  it('of X stands in the group of its stock, each group with its own length', () => {
    const came = [row('a', 10, { lane: 'x', group: 'AAAA' }), row('b', 30, { lane: 'x', group: 'BBBB' }), ...[11, 12, 13].map((t) => row(`a${t}`, t, { lane: 'x', group: 'AAAA' }))];
    let ours: Headline[] = [];
    for (const r of came) {
      v1._addHead(r);
      ours = added(ours, [r], 3);
    }
    for (const g of groups(ours)) expect(g.rows.map((r) => r.headline_id)).toEqual(ids(`[data-grp="${g.key}"] li`));
    expect(groups(ours).map((g) => [g.key, g.rows.length])).toEqual([['BBBB', 1], ['AAAA', 3]]);
  });
});

describe('a headline of the live tape, in no pass yet', () => {
  const lane = (rows: Headline[]) => ({ title: '', empty: '', fresh_at: null, rows });
  const d = { since: 5, limit: 9, lanes: { market: lane([]), stocks: lane([]), x: lane([]) } } as unknown as Answer;
  const peeked = { ...row('a', 10), run_at: null };
  it('shows at once and moves neither the cursor nor the age; the next poll with it changes nothing', () => {
    const one = polled(d, [peeked]);
    expect([one.lanes.market.rows.length, one.lanes.market.fresh_at, one.since]).toEqual([1, null, 5]);
    expect(polled(one, [peeked])).toBe(one);
    const stored = polled(one, [{ ...peeked, run_at: 12 }]);
    expect([stored.lanes.market.rows.length, stored.lanes.market.fresh_at, stored.since]).toEqual([1, 12, 12]);
  });
});

describe('news for one stock, in v1 words (NE6)', () => {
  const NOW = Date.now() / 1000;
  it.each([0, 3600, 86_400, 2 * 86_400, 40 * 86_400])('names the day and the time of %i seconds ago', (ago) => {
    expect(dayOf(NOW - ago, NOW)).toBe(v1.tqDay(NOW - ago));
    expect(timeOf(NOW - ago)).toBe(v1.tqParts(NOW - ago).hm);
  });
  it.each(['the historical data farm is down', 'IBKR does not know ZZZZ', 'Gateway closed', 'no session', 'cannot connect', 'HTTP 500'])('says "%s" as v1 does', (error) => {
    expect(whyNot(error)).toBe(v1.tqWhy(error));
  });
  const NAMES = Object.keys(sample.stock) as Array<keyof typeof sample.stock>;
  it.each(NAMES)('draws the stored headlines of %s: counts, sources, state, names', (t) => {
    document.body.innerHTML = '<div id="tq-out"></div><i id="tq-sym"></i><i id="tq-watch"></i><i id="tq-meta"></i><div id="tq-chips"></div><div id="tq-state"></div><ul id="tq-rows"></ul>';
    const words = (selector: string) => [...document.querySelectorAll(selector)].map((e) => e.textContent);
    for (const d of [sample.stock[t], { ...sample.stock[t], ask: null }, { ...sample.stock[t], rows: [] }] as Stored[]) {
      Object.assign(v1.TQ, { t, src: '', data: d });
      v1.tqDraw(null);
      expect([metaLine(d)]).toEqual(words('#tq-meta'));
      expect(sources(d).map((s) => s.label)).toEqual(words('#tq-chips button'));
      expect(stateOf(d)?.text ?? '').toBe(words('#tq-state')[0]);
      expect(stateOf(d)?.bad ?? false).toBe(document.querySelector('#tq-state')?.classList.contains('err'));
      expect(d.rows.flatMap((r) => othersOf(r.tickers, t))).toEqual(words('#tq-rows .tk'));
    }
  });
});
