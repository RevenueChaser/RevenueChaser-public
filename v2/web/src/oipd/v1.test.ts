/** v1's own page script (`module_oipd/report.py` `JS`) beside the port in `data.ts`: the same figures, tables, odds,
 * tabs and chart series for every expiry. It breaks when v1 changes. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import type { ChartBody } from '../board/envelope';
import { plainDays } from '../format/format';
import { cumulativeChart, densityChart, fanChart, figures, greeks, interp, num, odds, pct, quantiles, smileChart, tabOf, titleOf, unreliable, type Answer, type Expiry } from './data';
import sample from './oipd.sample.json';

const py = readFileSync(join(import.meta.dirname, '../../../../module_oipd/report.py'), 'utf8');
const from = py.indexOf('JS = r"""') + 9;
const script = py.slice(from, py.indexOf('"""', from));
type Trace = { x: number[]; y: number[]; name?: string };
type V1 = {
  pct: (x: number | null) => string;
  num: (x: number | null, d?: number) => string;
  interp: (xs: number[], ys: number[], x: number) => number | null;
  kpis: (e: Expiry) => string;
  quantTable: (e: Expiry) => string;
  greeksTable: (e: Expiry) => string;
  tabs: () => void;
  selectExpiry: (i: number) => void;
  fanChart: () => void;
};
/** v1's page over `d`: its functions, the boxes it writes into and the charts it hands to Plotly. */
function v1(d: Answer) {
  const boxes: Record<string, { innerHTML: string; textContent: string; value: string }> = {};
  const charts: Record<string, Trace[]> = {};
  const document = { getElementById: (id: string) => (boxes[id] ??= { innerHTML: '', textContent: '', value: '' }), querySelectorAll: () => [], documentElement: {} };
  const names = ['pct', 'num', 'interp', 'kpis', 'quantTable', 'greeksTable', 'tabs', 'selectExpiry', 'fanChart'];
  const page = new Function('PAYLOAD', 'IDX', 'rcEsc', 'document', 'window', 'getComputedStyle', 'Plotly', `${script}\nreturn {${names.join(',')}};`)(
    d, 0, String, document, { addEventListener: () => undefined }, () => ({ getPropertyValue: () => '#000000' }), { newPlot: (id: string, traces: Trace[]) => (charts[id] = traces) },
  ) as V1;
  return { ...page, boxes, charts };
}
const words = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&nbsp;', ' ').replace(/\s+/g, ' ').trim();
const text = (rows: ReadonlyArray<readonly string[]>) => rows.flat().join(' ');
const ours = sample.aldr as unknown as Answer;
const bare: Expiry = { ...ours.expiries[0], greeks: {}, mean: null, prob_below_spot: null, density_g_min_shown: null, density_flag: true, density_note: 'negative density!' };
const d: Answer = { ...ours, expiries: [...ours.expiries, bare] };

describe("v1's numbers", () => {
  const old = v1(d);
  it.each([null, 0, 0.0004, 0.5, 0.99951, 1, 3.14159, 103.425, 5210.5])('writes %s as v1 does', (v) => {
    expect(pct(v)).toBe(words(old.pct(v)));
    for (const digits of [0, 2, 3, 4]) expect(num(v, digits)).toBe(words(old.num(v, digits)));
    expect(num(v)).toBe(words(old.num(v)));
  });

  const EXPIRIES = d.expiries.map((e, i) => [e.date, i] as const);
  it.each(EXPIRIES)('the figures, quantiles and Greeks of %s (%i) (IP4, IP7)', (_, i) => {
    const e = d.expiries[i];
    // v1's codes (`P(S<spot)`) are words here, so the labels differ; the values are the same, in the same order,
    // and so is the line under each but `vs spot`, which is said in words.
    expect(figures(e, d.spot).map((f) => f.value)).toEqual([...old.kpis(e).matchAll(/class="v [^>]*>([^<]*)</g)].map((m) => words(m[1])));
    expect(figures(e, d.spot).map((f) => f.line.replace('from the share price', 'vs spot'))).toEqual([...old.kpis(e).matchAll(/font-weight:400">([^<]*)</g)].map((m) => words(m[1])));
    const note = unreliable(e);
    expect(text([...quantiles(e), ...(note === null ? [] : [[note]])])).toBe(words(old.quantTable(e)));
    expect(text(greeks(e) ?? [['No ATM Greeks.']])).toBe(words(old.greeksTable(e)));
  });

  it('colours the two moves and the fit, never a chance, and none of a flagged expiry but its reason', () => {
    for (const e of d.expiries.filter((x) => !x.density_flag))
      expect(figures(e, d.spot).map((f) => f.tone)).toEqual(['accent', undefined, undefined, undefined, 'pos', 'neg', undefined, 'pos']);
    expect(old.kpis(bare).match(/ muted"/g)).toHaveLength(7);
    expect(figures(bare, d.spot).map((f) => f.tone)).toEqual([undefined, undefined, undefined, undefined, undefined, undefined, undefined, 'neg']);
  });

  /** v1's line of odds in this screen's words. */
  const inWords = (line: string) => {
    const bound = { '=': '', below: 'under ', above: 'over ' } as const;
    return line.replace(/^P\(S < (.+?)\) (=|below|above) (.+?) · P\(S > .+?\) (=|below|above) (.+)$/, (_, x: string, lt: keyof typeof bound, low: string, gt: keyof typeof bound, high: string) => `Below ${x}: ${bound[lt]}${low} · above ${x}: ${bound[gt]}${high}`);
  };
  it('names each expiry by its day, and reads the odds of a typed price off the same line (IP4, IP6)', () => {
    expect(tabOf({ ...d.expiries[0], date: '2026-12-31', dte: 9 })).toBe('31 Dec · 9d');
    d.expiries.forEach((e, i) => {
      for (const x of ['', 'abc', '1', '80', '103.42', '110.5', '9999']) {
        old.boxes.qx = { innerHTML: '', textContent: '', value: x === '' ? 'x' : x };
        old.selectExpiry(i);
        expect(titleOf(e)).toBe(plainDays(old.boxes['exp-title'].textContent));
        expect(odds(e, x)).toBe(inWords(words(old.boxes.qout.innerHTML)));
      }
    });
    expect(interp([], [], 1)).toBe(old.interp([], [], 1));
    const e = d.expiries[0]; // a price past the curve has a bound, not a figure (#3064)
    expect(odds(e, '1')).toMatch(/^Below 1: under [\d.]+% · above 1: over [\d.]+%$/);
    expect(odds(e, '9999')).toMatch(/^Below 9999: over [\d.]+% · above 9999: under [\d.]+%$/);
    expect(odds(e, String(e.curve.S[0]))).not.toMatch(/under|over/);
  });
});

describe("v1's charts, one y-axis each (IP3, IP5)", () => {
  const old = v1(d);
  it('the fan: the same median, share price and band edges over the same days', () => {
    old.fanChart();
    const [p95, p05, p75, p25, median, spot] = old.charts.fan;
    const chart = fanChart(d.fan!, d.spot);
    expect(chart.t).toEqual(median.x);
    expect(chart.series.map((s) => 'c' in s && s.c)).toEqual([median.y, median.x.map(() => spot.y[0])]);
    expect(chart.bands).toEqual([{ name: p05.name, low: p05.y, high: p95.y }, { name: p25.name, low: p25.y, high: p75.y }]);
    expect(fanChart(d.fan!, null).series).toHaveLength(1);
  });

  it('the density, the cumulative line and the smile hold v1 values at v1 places', () => {
    d.expiries.forEach((e, i) => {
      old.selectExpiry(i);
      const [pdf, cdf] = old.charts.dist;
      // A curve stands in two parts where it runs past the quoted strikes; together they are v1's one line.
      const whole = (c: ChartBody) => c.t!.map((_, j) => c.series.map((s) => ('c' in s ? s.c[j] : null)).find((v) => v !== null));
      expect([densityChart(e), cumulativeChart(e)].map((c) => [c.t, whole(c)])).toEqual([[pdf.x, pdf.y], [cdf.x, cdf.y]]);
      const [market, fit] = old.charts.smile;
      const smile = smileChart(e);
      const points = (at: number) => {
        const s = smile.series[at];
        return smile.t!.map((k, j) => [k, 'c' in s ? s.c[j] : null] as const).filter(([, v]) => v !== null);
      };
      expect(points(0)).toEqual(fit.x.map((k, j) => [k, fit.y[j] * 100]));
      expect(points(1)).toEqual(market.x.map((k, j) => [k, market.y[j] * 100]).sort((a, b) => a[0] - b[0]));
    });
  });
});

describe('a curve past the quoted strikes (#2773)', () => {
  const e: Expiry = { ...ours.expiries[0], curve: { S: [1, 2, 3, 4, 5, 6], pdf: [9, 1, 2, 3, 2, 1], cdf: [0, 0.1, 0.2, 0.6, 0.8, 1] } };
  const drawn = (quoted: [number, number]) =>
    densityChart({ ...e, quoted }).series.map((s) => [s.name, 'partialFrom' in s && s.partialFrom !== undefined, 'c' in s && s.c]);

  it('is a dashed series of its own that starts on the last quoted point, at either end or both', () => {
    expect(drawn([3, 5])).toEqual([['PDF', false, [null, null, 2, 3, 2, null]], ['PDF past the quotes', true, [9, 1, 2, null, 2, 1]]]);
    expect(drawn([2, 9])).toEqual([['PDF', false, [null, 1, 2, 3, 2, 1]], ['PDF past the quotes', true, [9, 1, null, null, null, null]]]);
    expect(drawn([0, 5])).toEqual([['PDF', false, [9, 1, 2, 3, 2, null]], ['PDF past the quotes', true, [null, null, null, null, 2, 1]]]);
    const said = 'Dashed: outside the quoted strikes used, 3 to 5, where the curve is an estimate.';
    for (const c of [densityChart, cumulativeChart]) expect(c({ ...e, quoted: [3, 5] }).method).toContain(said);
  });

  it('is one line where the quotes hold all of it, or an older server names none', () => {
    expect(drawn([1, 6])).toEqual([['PDF', false, e.curve.pdf]]);
    expect(densityChart({ ...e, quoted: undefined }).series).toHaveLength(1);
    expect(densityChart({ ...e, quoted: [1, 6] }).method).not.toContain('Dashed');
  });
});
