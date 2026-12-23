/** `network-graph` (contract §9): a graph drawn at fixed positions, in v1's Sankey look (#1796; avo 11 Dec 2026
 * 21:02 Amsterdam, "Supply chain icin V1 temaya bak, ayni grafik temasi olsun").
 *
 * Plain SVG from `pack()`'s columns and rows: each company is a thin bar with its label on the outer side, the focal
 * company a solid bar, and each link a ribbon (blue supplier, green customer, half opaque) stacked along the bars as
 * a Sankey stacks them. Unlike v1, suppliers sit left and customers right of the focal company, and ribbons run
 * supplier to customer. Fixed size, no pan or zoom, so the page keeps the wheel (plan G1). Colours are the theme's
 * tokens in `components.css`, so the theme switch needs no redraw. Labels are plain, as in v1 (avo 12 Dec, "A"):
 * the side never rests on colour alone because suppliers are left and customers right; a company on both sides has a
 * dashed outline (plan G3).
 */
import { useEffect, useMemo, useRef } from 'react';

import { sentence } from '../valuechain/links';
import { MARK } from '../valuechain/marks';
import { INSET, ROW_PITCH, type Packed } from '../valuechain/pack';

export { MARK };

/** Geometry, in CSS px: a bar's width, one ribbon's thickness, the shortest bar, the label's gap to its bar. */
export const BAR_W = 10;
// Ribbons meet as one band on the focal bar (avo 12 Dec 2026, "A"), thinner than v1's (same day, "Çizgiler daha ince").
export const RIBBON = 5;
const MIN_BAR = 10;
const LABEL_GAP = 6;
const FOCAL_LABEL_ROOM = 18;
const LABEL_HALF = 8;
const BAR_GAP = 6;
/** Half a bold letter's width, and the points read along a ribbon: only to keep the focal name clear of the ribbons. */
const LABEL_CHAR_HALF = 4.5;
const CURVE_STEPS = 48;

export type SankeyBar = {
  id: string;
  kind: 'focal' | 'supplier' | 'customer';
  dual: boolean;
  label: string;
  x: number;
  y: number;
  h: number;
  labelX: number;
  labelY: number;
  anchor: 'start' | 'end' | 'middle';
};
export type SankeyRibbon = { id: string; relation: 'supplier' | 'customer'; d: string; title: string };
export type Sankey = { bars: SankeyBar[]; ribbons: SankeyRibbon[]; width: number; height: number };

/** Pure: bars and ribbon paths from the packed layout. A self-link draws no ribbon (its row is in the evidence). */
export function sankey(packed: Packed, dual: ReadonlySet<string>): Sankey {
  const half = packed.nodeW / 2;
  const left = (n: Packed['nodes'][number]) => n.col < 0 || (n.col === 0 && n.kind === 'supplier');
  const barX = new Map(
    packed.nodes.map((n) => [n.id, n.kind === 'focal' ? n.x - BAR_W / 2 : left(n) ? n.x + half - BAR_W : n.x - half]),
  );
  // Ports: each ribbon leaves a bar on the side that faces its other end, ordered by that end's height.
  const ports = new Map<string, { edge: string; other: string }[]>();
  const live = packed.edges.filter((e) => e.source !== e.target);
  const byId = new Map(packed.nodes.map((n) => [n.id, n]));
  // The sides a ribbon uses: facing each other, or both on the inner side when the two share a column (a hop-2
  // link between two hop-1 companies), so it never runs back through a bar.
  const sides = (e: Packed['edges'][number]): ['l' | 'r', 'l' | 'r'] => {
    const sx = barX.get(e.source) as number;
    const tx = barX.get(e.target) as number;
    if (sx === tx) {
      const inner = left(byId.get(e.source) as Packed['nodes'][number]) ? 'r' : 'l';
      return [inner, inner];
    }
    return tx > sx ? ['r', 'l'] : ['l', 'r'];
  };
  for (const e of live) {
    const [a, b] = sides(e);
    const add = (key: string, other: string) => ports.set(key, [...(ports.get(key) ?? []), { edge: e.id, other }]);
    add(`${e.source}|${a}`, e.target);
    add(`${e.target}|${b}`, e.source);
  }
  const count = (id: string, side: 'l' | 'r') => ports.get(`${id}|${side}`)?.length ?? 0;
  const height = (id: string) => Math.max(MIN_BAR, RIBBON * Math.max(count(id, 'l'), count(id, 'r')));

  // Bars are taller than one row where many ribbons meet: in each column, keep the packed order and move the bars
  // away from the row nearest the focal company until no bar or label touches the next one.
  const focal = packed.nodes.find((n) => n.kind === 'focal');
  const focalY = focal?.y ?? 0;
  const up = (n: Packed['nodes'][number]) => Math.max(height(n.id) / 2, LABEL_HALF) + (n.kind === 'focal' ? FOCAL_LABEL_ROOM : 0);
  const down = (n: Packed['nodes'][number]) => Math.max(height(n.id) / 2, LABEL_HALF);
  const centre = new Map<string, number>();
  const columns = new Map<number, Packed['nodes']>();
  for (const n of packed.nodes) columns.set(n.col, [...(columns.get(n.col) ?? []), n]);
  for (const list of columns.values()) {
    list.sort((a, b) => a.y - b.y);
    const anchor = list.reduce((best, n, i) => (Math.abs(n.y - focalY) < Math.abs(list[best].y - focalY) ? i : best), 0);
    const y = list.map((n) => n.y);
    for (let i = anchor + 1; i < list.length; i++) y[i] = Math.max(y[i], y[i - 1] + Math.max(ROW_PITCH, down(list[i - 1]) + up(list[i]) + BAR_GAP));
    for (let i = anchor - 1; i >= 0; i--) y[i] = Math.min(y[i], y[i + 1] - Math.max(ROW_PITCH, down(list[i]) + up(list[i + 1]) + BAR_GAP));
    list.forEach((n, i) => centre.set(n.id, y[i]));
  }

  // Ports in the order of their other ends' final heights, so ribbons cross as little as the columns allow.
  for (const list of ports.values()) list.sort((a, b) => (centre.get(a.other) as number) - (centre.get(b.other) as number));

  const bars: SankeyBar[] = packed.nodes.map((n) => {
    const h = height(n.id);
    const x = barX.get(n.id) as number;
    const y = (centre.get(n.id) as number) - h / 2;
    const base = { id: n.id, kind: n.kind, dual: dual.has(n.id), label: n.label, x, y, h };
    if (n.kind === 'focal') return { ...base, labelX: n.x, labelY: y - FOCAL_LABEL_ROOM / 2, anchor: 'middle' };
    return left(n)
      ? { ...base, labelX: x - LABEL_GAP, labelY: y + h / 2, anchor: 'end' }
      : { ...base, labelX: x + BAR_W + LABEL_GAP, labelY: y + h / 2, anchor: 'start' };
  });

  const bar = new Map(bars.map((b) => [b.id, b]));
  const portY = (id: string, side: 'l' | 'r', edge: string) => {
    const list = ports.get(`${id}|${side}`) ?? [];
    const b = bar.get(id) as SankeyBar;
    return b.y + (b.h - list.length * RIBBON) / 2 + list.findIndex((p) => p.edge === edge) * RIBBON + RIBBON / 2;
  };
  const curves = live.map((e) => {
    const s = bar.get(e.source) as SankeyBar;
    const t = bar.get(e.target) as SankeyBar;
    const [a, b] = sides(e);
    const x1 = a === 'r' ? s.x + BAR_W : s.x;
    const x2 = b === 'r' ? t.x + BAR_W : t.x;
    const y1 = portY(e.source, a, e.id);
    const y2 = portY(e.target, b, e.id);
    // Same column: a loop out on the inner side; else the usual S between the two.
    const c1 = a === b ? x1 + (a === 'r' ? 40 : -40) : (x1 + x2) / 2;
    return { e, x1, y1, c1, x2, y2 };
  });

  // A label is taller than a one-ribbon bar: both count.
  const reach = (b: SankeyBar) => Math.max(b.h / 2, LABEL_HALF);
  // The focal name stands above every ribbon that comes down to its bar (VD9), and under a company above it.
  const own = bars.find((b) => b.kind === 'focal');
  if (own !== undefined) {
    const half = own.label.length * LABEL_CHAR_HALF + LABEL_GAP;
    for (const { e, x1, y1, c1, x2, y2 } of curves) {
      if (e.source !== own.id && e.target !== own.id) continue;
      for (let i = 0; i <= CURVE_STEPS; i++) {
        const t = i / CURVE_STEPS;
        const mid = 3 * t * (1 - t);
        const x = x1 * (1 - t) ** 3 + c1 * mid + x2 * t ** 3;
        const y = y1 * (1 - t) ** 2 * (1 + 2 * t) + y2 * t ** 2 * (3 - 2 * t);
        if (Math.abs(x - own.labelX) <= half) own.labelY = Math.min(own.labelY, y - RIBBON / 2 - LABEL_HALF);
      }
    }
    const over = bars.filter((b) => byId.get(b.id)?.col === 0 && b.y < own.y).map((b) => b.y + b.h / 2 + reach(b) + LABEL_HALF);
    own.labelY = Math.max(own.labelY, ...over);
  }

  // Fit the box to what is drawn: the focal label above its bar, a tall bar past the packed rows.
  const top = Math.min(...bars.map((b) => Math.min(b.y + b.h / 2 - reach(b), b.labelY - LABEL_HALF)));
  const shift = Math.max(0, INSET - top);
  for (const b of bars) {
    b.y += shift;
    b.labelY += shift;
  }
  const ribbons: SankeyRibbon[] = curves.map(({ e, x1, y1, c1, x2, y2 }) => ({
    id: e.id,
    relation: e.relation,
    d: `M${x1},${y1 + shift}C${c1},${y1 + shift} ${c1},${y2 + shift} ${x2},${y2 + shift}`,
    title: sentence(e.link),
  }));

  const bottom = Math.max(...bars.map((b) => b.y + b.h / 2 + reach(b)));
  return { bars, ribbons, width: packed.width, height: Math.max(packed.height + shift, Math.ceil(bottom + INSET)) };
}

export type NetworkGraphProps = {
  packed: Packed;
  dual: ReadonlySet<string>;
  /** A second line for a company's hover: the funds' mark of a private one, as in v1. */
  marks?: ReadonlyMap<string, string>;
  /** The edge whose evidence row is open, or null. */
  selectedEdge: string | null;
  onEdge: (id: string) => void;
  onNode: (id: string) => void;
  /** Called once the graph has painted (plan G5 V3: the second animation frame after it is in the page). */
  onDrawn?: () => void;
};

export function NetworkGraph({ packed, dual, marks, selectedEdge, onEdge, onNode, onDrawn }: NetworkGraphProps) {
  const g = useMemo(() => sankey(packed, dual), [packed, dual]);
  const svg = useRef<SVGSVGElement>(null);
  const drawn = useRef(onDrawn);
  drawn.current = onDrawn;

  useEffect(() => {
    let gone = false;
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => !gone && drawn.current?.());
    });
    const el = svg.current;
    // Test hook (plan G5 V6, V7): each company's label and bar box, and the label colour on the panel's fill.
    if (el !== null)
      (el as SVGSVGElement & { rcGraph?: unknown }).rcGraph = {
        labelBoxes: () =>
          [...el.querySelectorAll<SVGGElement>('g[data-node]')].map((n) => {
            const b = n.getBBox();
            return { id: n.dataset.node, x1: b.x, y1: b.y, x2: b.x + b.width, y2: b.y + b.height };
          }),
        nodeColours: () =>
          [...el.querySelectorAll<SVGGElement>('g[data-node]')].map((n) => ({
            id: n.dataset.node,
            fg: getComputedStyle(n.querySelector('text') as Element).fill,
            bg: getComputedStyle(el).backgroundColor,
          })),
      };
    return () => {
      gone = true;
      cancelAnimationFrame(frame);
    };
  }, [g]);

  const on = new Set<string>();
  const picked = packed.edges.find((e) => e.id === selectedEdge);
  if (picked) on.add(picked.source).add(picked.target);

  return (
    <svg
      ref={svg}
      className="rc-vc-graph"
      data-rc="vc-graph"
      role="group"
      aria-label="Supply chain graph: suppliers on the left, customers on the right"
      width={g.width}
      height={g.height}
      viewBox={`0 0 ${g.width} ${g.height}`}
    >
      {g.ribbons.map((r) => (
        <path
          key={r.id}
          d={r.d}
          data-rel={r.relation}
          data-on={r.id === selectedEdge ? 'true' : 'false'}
          strokeWidth={RIBBON}
          onClick={() => onEdge(r.id)}
        >
          <title>{r.title}</title>
        </path>
      ))}
      {g.bars.map((b) => (
        <g
          key={b.id}
          data-node={b.id}
          data-kind={b.kind}
          data-dual={b.dual ? 'true' : 'false'}
          data-on={on.has(b.id) ? 'true' : 'false'}
          onClick={() => onNode(b.id)}
        >
          <title>{[b.id, marks?.get(b.id)].filter(Boolean).join('\n')}</title>
          <rect x={b.x} y={b.y} width={BAR_W} height={b.h} rx={2} />
          <text x={b.labelX} y={b.labelY} textAnchor={b.anchor} dominantBaseline="central">
            {b.label}
          </text>
        </g>
      ))}
    </svg>
  );
}

export default NetworkGraph;
