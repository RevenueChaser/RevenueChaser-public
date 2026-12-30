/** Where things stand on the rotation map and in the treemap: v1's arithmetic (`module_sector_rotation/report.py` `drawRRG`,
 * `zoomBy`; `heatmap.py` `squarify`) without its drawing. */
import type { Path, Quadrant } from './data';

/** v1's own square; the map draws itself as large as its place is. Then the margin its numbers stand in. */
export const SIDE = 600;
export const PAD = 34;
/** The zoom and the middle of what is seen, in RS units. */
export type View = { z: number; cx: number; cy: number };
export const WHOLE: View = { z: 1, cx: 100, cy: 100 };

/** Zooms round a point of the map; all the way out the middle is 100 again. */
export function zoom(view: View, by: number, at?: { x: number; y: number }): View {
  const z = Math.min(12, Math.max(1, view.z * by));
  if (z === 1) return WHOLE;
  if (at === undefined) return { ...view, z };
  return { z, cx: at.x + ((view.cx - at.x) * view.z) / z, cy: at.y + ((view.cy - at.y) * view.z) / z };
}

export type Frame = {
  x: (v: number) => number; y: (v: number) => number;
  /** The value under a place of the square. */
  at: (px: number, py: number) => { x: number; y: number };
  /** RS units to a unit of the square. */
  perUnit: number;
  fields: { quadrant: Quadrant; x: number; y: number; width: number; height: number }[];
  ticks: { x: number[]; y: number[] };
};

/** The scale that holds every path with a little room, the same both ways; the four fields and the grid under it. */
export function frame(paths: readonly Pick<Path, 'points'>[], view: View, side = SIDE): Frame {
  let reach = 1.5;
  paths.forEach((p) => p.points.forEach((q) => q !== null && (reach = Math.max(reach, Math.abs(q[0] - 100), Math.abs(q[1] - 100)))));
  const half = (Math.ceil(reach * 2) / 2 + 0.25) / view.z;
  const s = (side - 2 * PAD) / (2 * half);
  const x = (v: number) => PAD + (v - view.cx + half) * s;
  const y = (v: number) => side - PAD - (v - view.cy + half) * s;
  const far = side - PAD;
  const inside = (v: number) => Math.min(far, Math.max(PAD, v));
  const [x0, y0] = [inside(x(100)), inside(y(100))];
  const step = half > 4 ? 2 : half > 1.6 ? 1 : half > 0.7 ? 0.5 : 0.25;
  const along = (middle: number) => {
    const out: number[] = [];
    for (let v = Math.ceil((middle - half) / step) * step; v <= middle + half + 1e-9; v += step) out.push(Number(v.toFixed(2)));
    return out;
  };
  return {
    x, y, perUnit: 1 / s,
    at: (px, py) => ({ x: view.cx - half + (px - PAD) / s, y: view.cy + half - (py - PAD) / s }),
    fields: ([
      { quadrant: 'LEADING', x: x0, y: PAD, width: far - x0, height: y0 - PAD },
      { quadrant: 'WEAKENING', x: x0, y: y0, width: far - x0, height: far - y0 },
      { quadrant: 'LAGGING', x: PAD, y: y0, width: x0 - PAD, height: far - y0 },
      { quadrant: 'IMPROVING', x: PAD, y: PAD, width: x0 - PAD, height: y0 - PAD },
    ] as Frame['fields']).filter((f) => f.width > 0 && f.height > 0),
    ticks: { x: along(view.cx), y: along(view.cy) },
  };
}

/** How far a dot of a trail has faded, `age` weeks before the newest (v1 `TRAIL_MAX_R`, `TRAIL_DECAY`, `TRAIL_FLOOR_R`). */
/** Which of a path's week dots carry their day: one whose words would run into those before it says nothing. */
export function spaced(at: readonly { x: number; y: number }[]): boolean[] {
  const kept: { x: number; y: number }[] = [];
  return at.map((p) => {
    if (kept.some((q) => Math.abs(q.x - p.x) < 40 && Math.abs(q.y - p.y) < 12)) return false;
    kept.push(p);
    return true;
  });
}
export const faded = (age: number) => ({ r: Math.max(1.2, 6 * 0.55 ** age), opacity: Math.max(0.15, 0.9 * 0.55 ** age) });

export type Plate = { x: number; y: number; anchor: 'start' | 'middle' | 'end' };
/** Where each dot's name stands: at its right as in v1, else at the first side where it is whole and covers no other name
 * or dot. A name with no such side keeps the first one where it is whole. */
export function plates(heads: readonly { key: string; x: number; y: number; text: string }[], side: number): Map<string, Plate> {
  type Area = [x0: number, y0: number, x1: number, y1: number];
  const meets = (a: Area, b: Area) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
  const taken: { key: string; area: Area }[] = heads.map((h) => ({ key: h.key, area: [h.x - 6, h.y - 6, h.x + 6, h.y + 6] }));
  const out = new Map<string, Plate>();
  for (const h of heads) {
    const wide = h.text.length * 7;             // a little over the widest names at 12 px, bold
    const spots: Plate[] = [
      ...[4, 16, -8].flatMap((dy): Plate[] => [{ x: h.x + 10, y: h.y + dy, anchor: 'start' }, { x: h.x - 10, y: h.y + dy, anchor: 'end' }]),
      { x: h.x, y: h.y + 22, anchor: 'middle' }, { x: h.x, y: h.y - 14, anchor: 'middle' },
    ];
    const area = (p: Plate): Area => {
      const x0 = p.anchor === 'start' ? p.x : p.anchor === 'end' ? p.x - wide : p.x - wide / 2;
      return [x0, p.y - 11, x0 + wide, p.y + 3];
    };
    const whole = spots.filter((p) => ((a) => a[0] >= PAD && a[2] <= side - PAD && a[1] >= PAD && a[3] <= side - PAD)(area(p)));
    const spot = whole.find((p) => taken.every((t) => t.key === h.key || !meets(area(p), t.area))) ?? whole[0] ?? spots[0];
    out.set(h.key, spot);
    taken.push({ key: '', area: area(spot) });
  }
  return out;
}

export type Box = { x: number; y: number; w: number; h: number };
/** The squarified treemap: each item's box in `r`, its area its share of the whole; the largest first. */
export function squarify<T extends { v: number }>(all: readonly T[], r: Box): (T & Box)[] {
  const items = all.filter((i) => i.v > 0).sort((a, b) => b.v - a.v);
  const total = items.reduce((sum, i) => sum + i.v, 0);
  if (total === 0 || r.w <= 0 || r.h <= 0) return [];
  const k = (r.w * r.h) / total;
  const out: (T & Box)[] = [];
  let { x, y, w, h } = r;
  const area = (row: readonly T[]) => row.reduce((sum, i) => sum + i.v * k, 0);
  const worst = (row: readonly T[], side: number) => {
    const s = area(row);
    const sizes = row.map((i) => i.v * k);
    return Math.max((side * side * Math.max(...sizes)) / (s * s), (s * s) / (side * side * Math.min(...sizes)));
  };
  const lay = (row: readonly T[]) => {
    const s = area(row);
    if (w >= h) {
      const cw = s / h;
      let cy = y;
      row.forEach((i) => {
        const ih = (i.v * k) / cw;
        out.push({ ...i, x, y: cy, w: cw, h: ih });
        cy += ih;
      });
      x += cw;
      w -= cw;
    } else {
      const ch = s / w;
      let cx = x;
      row.forEach((i) => {
        const iw = (i.v * k) / ch;
        out.push({ ...i, x: cx, y, w: iw, h: ch });
        cx += iw;
      });
      y += ch;
      h -= ch;
    }
  };
  let row: T[] = [];
  items.forEach((i) => {
    const side = Math.min(w, h);
    if (row.length === 0 || worst([...row, i], side) <= worst(row, side)) row.push(i);
    else {
      lay(row);
      row = [i];
    }
  });
  if (row.length > 0) lay(row);
  return out;
}
