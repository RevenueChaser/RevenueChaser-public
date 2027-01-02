/** @vitest-environment jsdom */
/** v1's own page scripts (`module_sector_rotation/report.py` `RRG_JS`, `heatmap.py` `PANEL_JS`) beside the port in `data.ts`
 * and `geometry.ts`: where the dots stand, what the grid says, the treemap's tiles and colours. It breaks when v1 changes. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { beforeEach, describe, expect, it } from 'vitest';

import {
  ABOUT, cap, dotWords, fixed, heatGroups, heatView, HOME, moved, pathsOf, pct2, ramp, shows, signed, strength, trailPaths, withExtras, type Extras, type Heat, type Main, type Place, type Trail,
} from './data';
import { plainDays } from '../format/format';
import { faded, frame, PAD, plates, spaced, squarify, WHOLE, zoom, type View } from './geometry';
import sample from './rotation.sample.json';

const source = (name: string) => readFileSync(join(import.meta.dirname, '../../../../module_sector_rotation', name), 'utf8');
const [report, heatmap] = [source('report.py'), source('heatmap.py')];
const cut = (py: string, from: string, to: string) => {
  const start = py.indexOf(from) + from.length;
  return py.slice(start, py.indexOf(to, start));
};
const board = withExtras(sample.board as unknown as Main, sample.extras as unknown as Extras, false);
const esc = (s: unknown) => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;');

type Map1 = { drawRRG: () => void; setTrail: (n: number) => void; setFocus: (t: string) => void; zoomBy: (f: number, x?: number, y?: number) => void; rrgTip: (ev: object, e: object) => void; VIEW: () => View };
/** v1's map, drawn from the same rows; its square is 600 wide while the page has no size. */
function v1Map(place: Place): Map1 {
  document.body.innerHTML = '<svg id="rrg"></svg><div id="rrg-tip"></div><i id="chart-count"></i>';
  const etfs = board.rows.filter((f) => f.points !== null).map((f) => ({ ...f, points: f.points ?? [] }));
  const js = cut(report, 'RRG_JS = r"""<script>', '</script>"""').replace('__RRG_JSON__', JSON.stringify({ etfs }));
  const names = ['drawRRG', 'setTrail', 'setFocus', 'zoomBy', 'rrgTip'];
  const inGroup = (t: string, g: string) => shows({ ticker: t, group: g }, board, { group: place.group, theme: null });
  const map = new Function('HIDDEN', 'THEME', 'THEME_ETFS', 'inGroup', 'rcEsc', `${js}\nreturn {${names.join(',')}, VIEW: () => VIEW};`)({}, place.theme ?? 'all', board.themes, inGroup, esc) as Map1;
  map.setTrail(place.weeks);
  return map;
}
it('stands each name on the map whole and clear of the others; v1 writes them all at the right of the dot (SR4)', () => {
  const dot = (key: string, x: number, y: number) => ({ key, x, y, text: key });
  expect(plates([dot('Energy', 200, 200)], 600).get('Energy')).toEqual({ x: 210, y: 204, anchor: 'start' });
  const heads = [dot('Communication Services', 540, 300), dot('Basic Materials', 300, 300), dot('Financial Services', 306, 304), dot('Utilities', 298, 309)];
  const at = plates(heads, 600);
  const boxes = heads.map(({ key }) => {
    const { x, y, anchor } = at.get(key)!;
    const [wide, left] = [key.length * 7, { start: 0, middle: 0.5, end: 1 }[anchor]];
    return [x - left * wide, y - 11, x + (1 - left) * wide, y + 3];
  });
  for (const [x0, y0, x1, y1] of boxes) expect([x0 >= PAD, y0 >= PAD, x1 <= 600 - PAD, y1 <= 600 - PAD]).toEqual([true, true, true, true]);
  boxes.forEach((a, i) => boxes.slice(i + 1).forEach((b) => expect(a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]).toBe(false)));
});
const near = (n: number) => Math.round(n * 1000) / 1000;
const attrs = (el: Element, ...names: string[]) => names.map((name) => near(Number(el.getAttribute(name))));

describe("v1's map (SR4)", () => {
  const PLACES: Place[] = [HOME, { ...HOME, weeks: 4 }, { ...HOME, weeks: 13 }, { ...HOME, group: 'theme' }, { ...HOME, group: 'industry' }, { ...HOME, theme: 'Machines & Robots' }];
  it.each(PLACES)('puts every dot, line and number of the grid where v1 does: %o', (place) => {
    const map = v1Map(place);
    const paths = pathsOf(board, place);
    const svg = document.querySelector('#rrg')!;
    for (const [by, at] of [[1, undefined], [2, { x: 100.4, y: 99.8 }], [1.25, { x: 99.6, y: 100.2 }], [0.8, undefined], [40, undefined], [0.01, undefined]] as const) {
      map.zoomBy(by, at?.x, at?.y);
      // The port follows v1's own view, so one step off does not hide the next.
      const f = frame(paths, map.VIEW());
      const dots = [...svg.querySelectorAll('g.rrg-dot')].map((g) => [g.getAttribute('data-ticker'), ...attrs(g.querySelectorAll('circle')[1], 'cx', 'cy')]);
      expect(paths.map((p) => p.points.at(-1)!).map((p, i) => [paths[i].ticker, near(f.x(p[0])), near(f.y(p[1]))])).toEqual(dots);
      expect(dots.length).toBeGreaterThan(0);
      const lines = paths.reduce((n, p) => n + p.points.filter((q) => q !== null).length - 1, 0);
      expect(svg.querySelectorAll('g[clip-path] > line').length).toBe(lines);
      expect([...svg.querySelectorAll('text.tick')].map((t) => t.textContent)).toEqual([...f.ticks.x, ...f.ticks.y].map(String));
      expect(f.fields.map((q) => [q.x, q.y, q.width, q.height].map(near))).toEqual([...svg.querySelectorAll('rect[opacity=".06"]')].map((r) => attrs(r, 'x', 'y', 'width', 'height')));
      expect(document.querySelector('#chart-count')?.textContent).toBe(`${paths.length} ETFs`);
    }
  });
  it('zooms as v1 does, step after step, and is whole again at 1', () => {
    const map = v1Map(HOME);
    let ours = WHOLE;
    for (const [by, at] of [[1.5, undefined], [1.25, { x: 101, y: 99 }], [8, { x: 100.2, y: 100.1 }], [0.8, { x: 98, y: 100 }], [1 / 1.5, undefined], [0.001, undefined]] as const) {
      map.zoomBy(by, at?.x, at?.y);
      ours = zoom(ours, by, at);
      expect(ours).toEqual({ ...map.VIEW() });
    }
    expect(ours).toEqual(WHOLE);
  });
  it('gives back the value under a place', () => {
    const f = frame(pathsOf(board, HOME), { z: 2, cx: 100.5, cy: 99.5 });
    const at = f.at(f.x(100.25), f.y(99.75));
    expect([near(at.x), near(at.y)]).toEqual([100.25, 99.75]);
  });
  it("says of a dot what v1's tooltip says, the band's hold too", () => {
    const map = v1Map(HOME);
    const funds = board.rows.filter((f) => f.points !== null && f.points.at(-1) !== null);
    for (const f of [...funds, { ...funds[0], weeks_at_least: true }]) {
      map.rrgTip({ clientX: 0, clientY: 0 }, f);
      const tip = document.querySelector('#rrg-tip')!.innerHTML.split('<br>').map((part) => Object.assign(document.createElement('i'), { innerHTML: part }).textContent!.replace(/[+-]0\.0%/g, '0.0%'));
      expect(dotWords(f)).toEqual(tip);
    }
    expect(dotWords({ ...funds[0], rs_1m: -0.03, rs_3m: 0.03 }).join()).toContain('4w 0.0% · 12w 0.0%');
    expect(funds.some((f) => f.differs !== '')).toBe(true);
    expect(dotWords({ ...funds[0], weeks_at_least: true }).join()).toContain(`for at least ${funds[0].weeks_in_quadrant} wk`);
  });
  it("dates the focused path's weeks", () => {
    const map = v1Map(HOME);
    const [first] = pathsOf(board, HOME);
    map.setFocus(first.ticker);
    expect([...document.querySelectorAll('text.wlabel')].map((t) => t.textContent)).toEqual(first.points.slice(0, -1).flatMap((p) => (p === null ? [] : [p[2].slice(5)])));
  });
});

describe("v1's table heads and numbers (SR5)", () => {
  it('keeps the words of every head', () => {
    for (const about of Object.values(ABOUT)) expect(report).toContain(about);
  });
  it.each([[2.25, '2.2'], [2.75, '2.8'], [-0.25, '-0.2'], [-0.75, '-0.8'], [1.15, '1.1'], [100.25, '100.2'], [0, '0.0'], [12.34, '12.3']])('rounds %f as Python does', (v, text) => {
    expect(fixed(v, 1)).toBe(text);
  });
  it('rounds two digits too, and gives a move that reads as zero no sign', () => {
    expect([fixed(1.125, 2), fixed(1.375, 2), fixed(61.5, 2), signed(0), signed(-0.03), signed(-1.25), signed(null)]).toEqual(['1.12', '1.38', '61.50', '0.0%', '0.0%', '-1.2%', '—']);
  });
});

describe("v1's trail page (SR10)", () => {
  const trail = sample.trail as unknown as Trail;
  it('has a dot a week, each with its own words, and leaves a hidden fund out', () => {
    const paths = trailPaths(trail, board, HOME, new Set(['SEAA']));
    expect(paths.map((p) => p.ticker)).not.toContain('SEAA');
    const all = trailPaths(trail, board, HOME, new Set());
    expect(all.length).toBe(paths.length + 1);
    const weeks = trail.weeks.filter((w) => w.week >= trail.start! && w.week <= trail.end!);
    for (const p of all) {
      expect(p.points.length).toBe(weeks.length);
      p.points.forEach((q, i) => {
        if (q === null) return expect(p.stops?.[i]).toBeNull();
        expect(q[2]).toBe(weeks[i].week);
        expect(p.stops?.[i]?.[1]).toContain(`${plainDays(weeks[i].day)} (${weeks[i].label})`);
      });
    }
  });
  it('says the day of a week only where its words have room', () => {
    expect(spaced([{ x: 0, y: 0 }, { x: 20, y: 5 }, { x: 45, y: 5 }, { x: 46, y: 30 }])).toEqual([true, false, true, true]);
  });
  it("shrinks the weeks behind by v1's numbers", () => {
    const [max, decay, floor] = ['TRAIL_MAX_R', 'TRAIL_DECAY', 'TRAIL_FLOOR_R'].map((name) => Number(new RegExp(`^${name} = (.*)$`, 'm').exec(report)?.[1]));
    for (const age of [0, 1, 3, 12]) expect(faded(age)).toEqual({ r: Math.max(floor, max * decay ** age), opacity: Math.max(0.15, 0.9 * decay ** age) });
  });
});

describe("v1's stock heatmap (SR7)", () => {
  const heat = sample.heatmap.map as unknown as Heat;
  const SIZE = { w: 1000, h: 640 };
  beforeEach(() => {
    document.body.innerHTML = cut(heatmap, 'PANEL_HTML = """', '"""');
    const map = document.querySelector('#hm-map')!;
    Object.defineProperty(map, 'clientWidth', { value: SIZE.w });
    Object.defineProperty(map, 'clientHeight', { value: SIZE.h });
    const js = cut(heatmap, 'PANEL_JS = r"""<script>', '</script>"""').replace('__HEATMAP_JSON__', JSON.stringify(heat));
    new Function('rcEsc', js)(esc);
    (window as unknown as { hmInit: () => void }).hmInit();
  });
  const press = (selector: string) => document.querySelector<HTMLElement>(selector)!.click();
  const words = (selector: string) => [...document.querySelectorAll(selector)].map((e) => e.textContent!.trim());
  /** The box and the colour as v1 wrote them. */
  const drawn = (el: Element) => {
    const style = el.getAttribute('style') ?? '';
    const tone = /--(pos|neg)\) (\d+)%/.exec(style);
    return { box: ['left', 'top', 'width', 'height'].map((side) => Math.round(Number(new RegExp(`${side}:(-?[\\d.e-]+)px`).exec(style)?.[1]) * 100) / 100), tone: tone === null ? null : `${tone[1]} ${tone[2]}` };
  };
  const box = (b: { x: number; y: number; w: number; h: number }) => [b.x, b.y, b.w, b.h].map((n) => Math.round(n * 100) / 100);

  const same = (place: Place, open: string | null) => {
    const v = heatView(heat, place, open);
    const sectors = squarify(heatGroups(v), { x: 0, y: 0, ...SIZE });
    expect([...document.querySelectorAll('.hm-sec')].map((e) => drawn(e).box)).toEqual(sectors.map(box));
    const heads = sectors.filter((g) => g.h > 40 && g.w > 60);
    expect(words('.hm-sech')).toEqual(heads.map((g) => `${g.name}${open === null ? ' ›' : ''} ${pct2(g.avg)}`));
    const tiles = sectors.flatMap((g) => {
      const head = g.h > 40 && g.w > 60 ? 24 : 0;
      return squarify(g.members.map((stock) => ({ v: stock[4], stock })), { x: 1, y: head, w: g.w - 2, h: g.h - head - 1 });
    });
    const tone = (value: number | null) => {
      const s = strength(value, v.stop);
      return s === null ? null : `${s.tone} ${s.share}`;
    };
    expect([...document.querySelectorAll('.hm-tile')].map((e) => [e.getAttribute('data-t'), e.getAttribute('aria-label'), drawn(e)])).toEqual(
      tiles.map((t) => [t.stock[0], `${t.stock[0]} ${t.stock[1]}, ${pct2(moved(t.stock, v.period))}`, { box: box(t), tone: tone(moved(t.stock, v.period)) }]),
    );
    expect(tiles.length).toBeGreaterThan(2);
    const legend = ramp(v, place.scale, heat.periods);
    expect([words('#hm-ramp span'), words('#hm-scale')]).toEqual([legend.steps.map((s) => s.text), [legend.words]]);
    return v;
  };

  it('lays the same tiles in the same colours, for every period and both scales', () => {
    heat.periods.forEach((period, i) => {
      press(`[data-p="${i}"]`);
      press('[data-s="fixed"]');
      same({ ...HOME, period }, null);
      press('[data-s="spread"]');
      same({ ...HOME, period, scale: 'By spread' }, null);
    });
  });
  it('opens one sector by its industries, and another universe', () => {
    press('.hm-sech[data-sec]');
    const open = document.querySelector('#hm-crumb b')!.textContent;
    same(HOME, open);
    const select = document.querySelector<HTMLSelectElement>('#hm-uni')!;
    select.value = '1';
    select.dispatchEvent(new Event('change'));
    same({ ...HOME, universe: heat.universes[1].id }, null);
  });
  it('writes a size and a move as v1 does', () => {
    press('.hm-tile[data-t]');
    const ticker = document.querySelector('.hm-tile[data-t]')!.getAttribute('data-t');
    const s = heat.stocks.find((x) => x[0] === ticker)!;
    expect(words('#hm-pick .meta')).toEqual([`${s[2]} › ${s[3]} · ${cap(s[4])}`]);
    expect([cap(2300), cap(12.4), cap(0.25), pct2(0), pct2(-1.2), pct2(null)]).toEqual(['$2.30T', '$12B', '$250M', '0.00%', '−1.20%', '—']);
  });
});
