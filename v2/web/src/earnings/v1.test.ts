/** @vitest-environment jsdom */
/** v1's own page script (`module_earnings_radar/report.py` `DETAIL_JS`) beside what this screen shows, on the same invented
 * page: the rows its chips keep and their counts, the order of a header press, and every word of its drawer. It breaks when
 * v1 changes. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import { defaults } from '../screener/filters';
import type { Sort } from '../state/url';
import { CHIPS, groupsOf, itemsOf, keeps, ordered, pressed, ticks, type Card, type Page } from './data';
import file from './earnings.sample.json';
import v1File from './earnings.v1.json';

const blank = (html: string) => {
  const doc = document.implementation.createHTMLDocument('');
  doc.body.innerHTML = html;
  return doc;
};
const page = file.page as unknown as Page;
const names = (page.sections ?? []).flatMap((s) => s.rows);
const py = readFileSync(join(import.meta.dirname, '../../../../module_earnings_radar/report.py'), 'utf8');
const from = py.indexOf('var CUR_DETAIL');
const script = py.slice(from, py.indexOf('</script>', from));
const NOW = new Date('2026-12-24T12:30:00Z');
const PANELS = ['dr-decision', 'dr-structure'];

type V1 = {
  STATE: { q: string; filters: Record<string, boolean> };
  CUR_DETAIL: { ticker: string | null; period: number };
  applyFilters: () => void;
  visibleRows: () => Element[];
  sortColumn: (key: string, th: Element) => void;
  renderDecision: () => void;
  getDetailQuarters: () => unknown[];
  renderPriceMetrics: (q: unknown[]) => string;
  renderEpsMetrics: (q: unknown[]) => string;
  renderRevenueMetrics: (q: unknown[]) => string;
  yAxisLabels: (lo: number, hi: number, n: number) => number[];
};
/** The page v1's script runs on: its sections and rows with their attributes, and the drawer's two panels. */
function v1(sections: Array<Array<Record<string, string>>> = v1File.sections as Array<Array<Record<string, string>>>) {
  const doc = blank(PANELS.map((id) => `<div id="${id}"></div>`).join(''));
  for (const rows of sections) {
    const box = doc.createElement('div');
    box.className = 'section';
    box.innerHTML = '<span class="n"></span><table><thead><tr><th></th></tr></thead><tbody></tbody></table>';
    rows.forEach((attrs, i) => {
      const tr = doc.createElement('tr');
      for (const [k, v] of Object.entries(attrs)) tr.setAttribute(k, v);
      tr.setAttribute('data-idx', `${i}`);
      box.querySelector('tbody')?.appendChild(tr);
    });
    doc.body.appendChild(box);
  }
  const out = ['STATE', 'CUR_DETAIL', 'applyFilters', 'visibleRows', 'sortColumn', 'renderDecision', 'getDetailQuarters', 'renderPriceMetrics', 'renderEpsMetrics', 'renderRevenueMetrics', 'yAxisLabels'];
  const window = { addEventListener: () => undefined };
  const esc = (s: unknown) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const run = new Function('document', 'window', 'DETAIL_DATA', 'DECISION_DATA', 'rcEsc', `${script}\nreturn {${out.join(',')}};`)(doc, window, v1File.detail, v1File.decision, esc) as V1;
  return { ...run, document: doc };
}
const order = (doc: Document) => [...doc.querySelectorAll<HTMLElement>('tr[data-ticker]')].filter((r) => r.style.display !== 'none').map((r) => r.dataset.ticker);
const text = (el: Element | null | undefined) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim();
const pairs = (html: string) =>
  [...blank(html).querySelectorAll('span')].filter((s) => s.querySelector('b')).map((s) => [text(s.querySelector('b')).replace(/:$/, ''), text(s).slice(text(s.querySelector('b')).length).trim()]);
const TONE: Record<string, string> = { '#3fb950': 'pos', '#f85149': 'neg', '#d2991d': 'amber', '#8b949e': 'muted' };
const rgb = (hex: string) => `rgb(${[1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(', ')})`;
const toneOf = (el: HTMLElement) => Object.entries(TONE).find(([hex]) => rgb(hex) === el.style.color || hex === el.style.color)?.[1];

describe('the chips and the search', () => {
  const picks = [...CHIPS.chips.map((c) => [c.key]), ['score6', 'wl'], ['bull', 'liq'], []];
  const CASES = picks.flatMap((on) => ['', 'zq', 'for', 'zqbb', 'nothing'].map((q) => [on.join('+') || 'no chip', q, on] as const));
  it.each(CASES)('%s, "%s": the same rows and the same counts (ER4)', (_, q, on) => {
    const was = v1();
    was.STATE.q = q;
    was.STATE.filters = Object.fromEntries(on.map((k) => [k, true]));
    was.applyFilters();
    const F = { ...defaults(CHIPS), q };
    F.rules = { ...F.rules, ...Object.fromEntries(on.map((k) => [k, true])) };
    const shown = itemsOf(page).filter((i) => keeps(i, F, NOW));
    expect(shown.map((i) => i.name.ticker)).toEqual(order(was.document));
    const counts = [...was.document.querySelectorAll('.n')].map((n) => (n.textContent ?? '').replace(/[()]/g, ''));
    expect(groupsOf(page, shown, on.length > 0 || q !== '').map((g) => g.count)).toEqual(counts);
  });
});

it("v1 opens its folded section when the search finds a name in it, and its keys pass a folded one by (#2822)", () => {
  const was = v1();
  const box = was.document.querySelector('.section') as Element;
  const fold = was.document.createElement('details');
  fold.className = 'section';
  fold.append(...box.childNodes);
  box.replaceWith(fold);
  const ticker = fold.querySelector('tr[data-ticker]')?.getAttribute('data-ticker') as string;
  const walked = () => was.visibleRows().map((r) => r.getAttribute('data-ticker'));
  was.applyFilters();
  expect([fold.open, walked().includes(ticker)]).toEqual([false, false]);
  was.STATE.q = 'nothing';
  was.applyFilters();
  expect(fold.open).toBe(false);
  was.STATE.q = ticker.toLowerCase();
  was.applyFilters();
  expect([fold.open, walked()]).toEqual([true, [ticker]]);
  was.STATE.q = '';
  was.applyFilters();
  expect(fold.open).toBe(false);
});

describe('a header press', () => {
  // One section with every row, so an order can show; v1 reads a date as its year alone, so its two date columns are apart.
  const all = [v1File.sections.flat() as Array<Record<string, string>>];
  const one = itemsOf(page).map((i) => ({ ...i, row: { ...i.row, group: 's0' } }));
  const keys = (page.columns ?? []).filter((c) => c.sort !== '' && !['date', 'tradeby'].includes(c.sort));
  const KEYS = keys.map((c) => [c.label, c] as const);
  it.each(KEYS)("%s: down, up, and back to the page's order as v1 (ER6y)", (_, c) => {
    const was = v1(all);
    let sort: Sort | null = null;
    for (const direction of ['desc', 'asc', 'desc'] as const) {
      was.sortColumn(c.sort, was.document.querySelector('th') as Element);
      sort = pressed(sort, { key: c.id, direction });
      expect(ordered(one, sort).map((i) => i.name.ticker)).toEqual(order(was.document));
    }
    expect(sort).toBeNull();
  });

  it('v2 sorts a date by its day, where v1 left the rows as they were (ER6y)', () => {
    const was = v1(all);
    const before = order(was.document);
    was.sortColumn('date', was.document.querySelector('th') as Element);
    expect(order(was.document)).toEqual(before);
    expect(ordered(one, { key: 'datetime', direction: 'desc' })[0].name.sort.date).toBe('2026-12-28');
  });
});

describe('the drawer', () => {
  const CARDS = names.map((n) => [n.ticker, n.card] as const);
  it.each(CARDS)('%s: the tiles, the rules, the structure and the figures (ER7, ER8)', (ticker, card: Card) => {
    const was = v1();
    was.CUR_DETAIL.ticker = ticker;
    was.renderDecision();
    const doc = was.document;
    const tiles = [...doc.querySelectorAll('.dcard')].map((c) => {
      const [value, note] = [...c.querySelectorAll<HTMLElement>('.dv')];
      return { label: text(c.querySelector('.dl')), value: text(value), tone: toneOf(value), note: text(note) };
    });
    expect(card.tiles).toEqual(tiles);
    const rules = [...doc.querySelectorAll('.rcard')].map((r) => ({
      rule: text(r.querySelector('.rname')),
      role: text(r.querySelector('.rrole')),
      tone: r.classList.contains('pos') ? 'pos' : r.classList.contains('neg') ? 'neg' : '',
      why: text(r.querySelector('.rwhy')).replace(/^[✓✗] /, ''),
    }));
    expect(card.rules).toEqual(rules);
    expect(card.radar.map((a) => a.label)).toEqual([...doc.querySelectorAll('#dr-web svg text')].map(text));
    expect(card.structure.map((r) => [r.k, r.v])).toEqual([...doc.querySelectorAll('.struct-row')].map((r) => [text(r.querySelector('b')), text(r.querySelector('span'))]));
    for (const period of [4, 8] as const) {
      was.CUR_DETAIL.period = period;
      const quarters = was.getDetailQuarters();
      const figures = card.figures[`${period}`];
      // v1 reads a last quarter whose revenue is still awaited as 0 and prints -100.0%.
      const awaited = card.quarters.at(-1)?.revenue_actual === null && card.quarters.at(-1)?.revenue_est !== null;
      const revenue = pairs(was.renderRevenueMetrics(quarters)).map(([k, v]) => (awaited && k === 'Growth vs prev Q' ? [k, v === '-100.0%' ? 'N/A' : 'not v1'] : [k, v]));
      expect(figures).toEqual({ move: pairs(was.renderPriceMetrics(quarters)), eps: pairs(was.renderEpsMetrics(quarters)), revenue });
    }
  });

  it.each([
    ['the quarter before', [['Q3 2026', '2026-11-05', 100], ['Q4 2026', '2027-02-20', 110]], '+10.0%'],
    ['no revenue in the quarter before', [['Q1 2026', '2026-05-05', 100], ['Q2 2026', '2026-08-05', null], ['Q3 2026', '2026-11-05', 110]], 'N/A'],
    ['no row for the quarter before', [['Q1 2026', '2026-05-05', 100], ['Q3 2026', '2026-11-05', 110]], 'N/A'],
    ['a 52-week year that skips a label', [['Q4 2022', '2023-02-08', 100], ['Q2 2023', '2023-05-10', 110]], '+10.0%'],
  ] as const)('v1 compares revenue with the quarter just before or not at all: %s (#2852)', (_, rows, said) => {
    const quarters = rows.map(([q, date, revenue_actual]) => ({ q, date, revenue_actual, revenue_est: null }));
    expect(Object.fromEntries(pairs(v1().renderRevenueMetrics(quarters)))['Growth vs prev Q']).toBe(said);
  });

  it.each([1.15, 7.3, 14.4, 23, 61])('the move chart has the steps of v1 at ±%s (ER8)', (max) => {
    expect(ticks(max).map((v) => v.toFixed(6))).toEqual(v1().yAxisLabels(-max, max, 5).map((v) => (v === 0 ? 0 : v).toFixed(6)));
  });
});
