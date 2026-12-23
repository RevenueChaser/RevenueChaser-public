/** V8 and V10 (plan v7): the pack's positions on the plan's fixtures, and the shard hash against the job's. */
import { describe, expect, it } from 'vitest';

import { BAR_W, RIBBON, sankey } from '../components/graph';
import { chartOf, rankLinks, type Link } from './links';
import { EDGE_ROOM, INSET, NODE_H, NODE_PAD_X, ROW_PITCH, graphPartKey, pack } from './pack';

const W = 100; // every label measures 100 px here
const measure = () => W;
const NODE_W = W + 2 * NODE_PAD_X;
const GAP = NODE_W + EDGE_ROOM;

function link(p: Partial<Link> & Pick<Link, 'src' | 'dst'>): Link {
  return { dst_ticker: p.dst, relation: 'customer', snippet: '', share_pct: null, hop: 1, incoming: false, ...p };
}

describe('graphPartKey (V10)', () => {
  it('matches module_value_chain/layout.graph_part_key', () => {
    // Pins printed by `layout.graph_part_key` on 11 Dec 2026.
    const pins: Record<string, string> = { AMZN: 'graph-bf', GOOGL: 'graph-27', ASM: 'graph-00', 'BRK-B': 'graph-f5', A: 'graph-cc', NVDA: 'graph-d6' };
    for (const [t, key] of Object.entries(pins)) expect(graphPartKey(t, 'graph-', 256)).toBe(key);
    expect(graphPartKey('amzn', 'graph-', 256)).toBe('graph-bf');
  });
});

describe('pack (V8)', () => {
  it('puts suppliers left, customers right, the focal company at row 0, every box inside the inset', () => {
    const chart = [
      link({ src: 'S1', dst: 'F', relation: 'customer', focal_relation: 'supplier', incoming: true, share_pct: 9 }),
      link({ src: 'S2', dst: 'F', relation: 'customer', focal_relation: 'supplier', incoming: true }),
      link({ src: 'S3', dst: 'F', relation: 'customer', focal_relation: 'supplier', incoming: true }),
      link({ src: 'F', dst: 'C1', relation: 'customer' }),
    ];
    const p = pack(chart, 'F', {}, measure);
    const at = Object.fromEntries(p.nodes.map((n) => [n.id, n]));
    expect([at.F.col, at.F.row]).toEqual([0, 0]);
    expect([at.S1.col, at.S1.row, at.S2.row, at.S3.row]).toEqual([-1, 0, -1, 1]);
    expect([at.C1.col, at.C1.row]).toEqual([1, 0]);
    // Pixels: the left column's boxes start at the inset, the top row's too.
    expect(at.S2.x - NODE_W / 2).toBe(INSET);
    expect(at.S2.y - NODE_H / 2).toBe(INSET);
    expect(at.F.x - at.S1.x).toBe(GAP);
    expect(at.S3.y - at.S1.y).toBe(ROW_PITCH);
    expect(p.width).toBe(2 * INSET + NODE_W + 2 * GAP);
    expect(p.height).toBe(2 * INSET + NODE_H + 2 * ROW_PITCH);
    for (const n of p.nodes) {
      expect(n.x - NODE_W / 2).toBeGreaterThanOrEqual(INSET);
      expect(n.y - NODE_H / 2).toBeGreaterThanOrEqual(INSET);
    }
  });

  it('a 35/5 company: 35 rows on the left, centred on the focal row, no row twice', () => {
    const links: Link[] = [];
    for (let i = 0; i < 200; i++) links.push(link({ src: `S${i}`, dst: 'F', relation: 'customer', focal_relation: 'supplier', incoming: true }));
    for (let i = 0; i < 5; i++) links.push(link({ src: 'F', dst: `C${i}` }));
    const { links: chart } = chartOf(rankLinks(links));
    const p = pack(chart, 'F', {}, measure);
    const left = p.nodes.filter((n) => n.col === -1);
    expect(left).toHaveLength(35);
    expect(new Set(left.map((n) => n.row)).size).toBe(35);
    expect(Math.min(...left.map((n) => n.row))).toBe(-17);
    expect(Math.max(...left.map((n) => n.row))).toBe(17);
    expect(p.height).toBe(2 * INSET + NODE_H + 34 * ROW_PITCH);
  });

  it('a dual-role company sits on the side of its kept link; hop 2 goes one column further', () => {
    const chart = [
      link({ src: 'D', dst: 'F', relation: 'customer', focal_relation: 'supplier', incoming: true }),
      link({ src: 'F', dst: 'C' }),
      link({ src: 'C', dst: 'CC', hop: 2, relation: 'customer' }),
      link({ src: 'C', dst: 'CS', hop: 2, relation: 'supplier' }),
    ];
    const p = pack(chart, 'F', {}, measure);
    const at = Object.fromEntries(p.nodes.map((n) => [n.id, n]));
    expect(at.D.col).toBe(-1);
    expect(at.CC.col).toBe(2);
    expect(at.CS.col).toBe(0);
    expect(at.CS.row).toBe(-1); // the focal column's others alternate around the focal company
    expect(at.CS.kind).toBe('supplier'); // in the focal column, it keeps the side it joined from
    // Arrows run supplier to customer: C names CS as its supplier, so the edge is CS -> C.
    expect(p.edges.map((e) => `${e.source}>${e.target}`)).toEqual(['D>F', 'F>C', 'C>CC', 'CS>C']);
  });

  it('a hop-2 link whose parent was capped away takes only the column the job stored, never its row', () => {
    const chart = [link({ src: 'F', dst: 'C' }), link({ src: 'P', dst: 'Q', hop: 2, relation: 'supplier' })];
    const neg = pack(chart, 'F', { P: { x: -1, y: 57 } }, measure);
    const at = Object.fromEntries(neg.nodes.map((n) => [n.id, n]));
    expect([at.P.col, at.P.row]).toEqual([-1, 0]);
    expect(at.Q.col).toBe(-2);
    for (const n of neg.nodes) expect(n.x).toBeGreaterThan(0);
    // No stored column: one step from the focal company on the link's side.
    const none = Object.fromEntries(pack(chart, 'F', {}, measure).nodes.map((n) => [n.id, n]));
    expect([none.P.col, none.Q.col]).toEqual([-1, -2]);
  });

  it('a self-link is a loop on the focal company and throws nothing', () => {
    const p = pack([link({ src: 'F', dst: 'F' })], 'F', {}, measure);
    expect(p.nodes).toHaveLength(1);
    expect(p.edges).toEqual([expect.objectContaining({ source: 'F', target: 'F' })]);
  });

  it('draws v1\'s Sankey: a ribbon from the focal bar to a customer bar, the label on the outer side', () => {
    const p = pack([link({ src: 'F', dst: 'C.1 Co., Ltd' })], 'F', {}, measure);
    const g = sankey(p, new Set(['C.1 Co., Ltd']));
    const at = Object.fromEntries(g.bars.map((b) => [b.id, b]));
    expect(at['C.1 Co., Ltd']).toMatchObject({ dual: true, label: 'C.1 Co., Ltd', anchor: 'start' });
    expect(at.F).toMatchObject({ kind: 'focal', anchor: 'middle' });
    expect(at['C.1 Co., Ltd'].x).toBeGreaterThan(at.F.x + BAR_W);
    expect(g.ribbons).toEqual([expect.objectContaining({ id: 'e0', relation: 'customer' })]);
    expect(g.ribbons[0].d.startsWith(`M${at.F.x + BAR_W},`)).toBe(true);
  });

  it('stacks the ribbons along the focal bar in the order of their other ends, none on another', () => {
    const chart = [0, 1, 2].map((i) => link({ src: `S${i}`, dst: 'F', relation: 'customer', focal_relation: 'supplier', incoming: true }));
    const g = sankey(pack(chart, 'F', {}, measure), new Set());
    const focal = g.bars.find((b) => b.id === 'F') as (typeof g.bars)[number];
    expect(focal.h).toBe(3 * RIBBON);
    const ends = g.ribbons.map((r) => Number(r.d.split(' ').at(-1)?.split(',')[1]));
    const starts = g.ribbons.map((r) => Number(r.d.slice(1).split('C')[0].split(',')[1]));
    // Sorted by the supplier's height, one ribbon apart, inside the bar.
    const order = [...starts.keys()].sort((a, b) => starts[a] - starts[b]);
    expect(order.map((i) => ends[i])).toEqual([...ends].sort((a, b) => a - b));
    expect(new Set(ends).size).toBe(3);
    for (const y of ends) expect(y > focal.y && y < focal.y + focal.h).toBe(true);
  });

  it('keeps a company in the focal column clear of the tall focal bar, and everything inside the box', () => {
    const chart = [
      ...Array.from({ length: 12 }, (_, i) => link({ src: `S${i}`, dst: 'F', relation: 'customer', focal_relation: 'supplier', incoming: true })),
      link({ src: 'F', dst: 'C' }),
      link({ src: 'C', dst: 'CS', hop: 2, relation: 'supplier' }),
    ];
    const g = sankey(pack(chart, 'F', {}, measure), new Set());
    const at = Object.fromEntries(g.bars.map((b) => [b.id, b]));
    const apart = at.CS.y + at.CS.h <= at.F.y || at.CS.y >= at.F.y + at.F.h;
    expect(apart).toBe(true);
    for (const b of g.bars) expect(b.y >= 0 && b.y + b.h <= g.height).toBe(true);
    expect(at.F.labelY - 9).toBeGreaterThanOrEqual(0);
  });

  it('a link between two companies of one column loops out on the inner side, never through a bar', () => {
    const chart = [
      link({ src: 'S1', dst: 'F', relation: 'customer', focal_relation: 'supplier', incoming: true }),
      link({ src: 'S2', dst: 'F', relation: 'customer', focal_relation: 'supplier', incoming: true }),
      link({ src: 'S1', dst: 'S2', hop: 2, relation: 'supplier' }),
    ];
    const g = sankey(pack(chart, 'F', {}, measure), new Set());
    const s1 = g.bars.find((b) => b.id === 'S1') as (typeof g.bars)[number];
    const loop = g.ribbons[2].d.match(/-?[\d.]+/g)?.map(Number) as number[];
    // M x1,y1 C c,y1 c,y2 x2,y2: both ends on S1's and S2's inner (right) edge, the bend further right.
    expect(loop[0]).toBe(s1.x + BAR_W);
    expect(loop[6]).toBe(s1.x + BAR_W);
    expect(loop[2]).toBeGreaterThan(loop[0]);
  });

  it('keeps the focal name above the ribbons that come down to its bar, and a name off its dashed outline (VD9)', () => {
    const chart = [
      ...Array.from({ length: 35 }, (_, i) => link({ src: `S${i}`, dst: 'FOCAL', relation: 'customer', focal_relation: 'supplier', incoming: true })),
      link({ src: 'FOCAL', dst: 'C' }),
    ];
    const g = sankey(pack(chart, 'FOCAL', {}, measure), new Set(['C']));
    const at = Object.fromEntries(g.bars.map((b) => [b.id, b]));
    // A small company's name keeps v1's place, 9 px over the bar; a hub's goes up past its ribbons.
    const small = sankey(pack(chart.slice(35), 'FOCAL', {}, measure), new Set()).bars.find((b) => b.id === 'FOCAL') as (typeof g.bars)[number];
    expect(small.y - small.labelY).toBeGreaterThanOrEqual(9);
    expect(at.FOCAL.y - at.FOCAL.labelY).toBeGreaterThan(small.y - small.labelY);
    expect(at.C.labelX - (at.C.x + BAR_W)).toBe(6);
  });

  it('a self-link draws no ribbon and throws nothing', () => {
    expect(sankey(pack([link({ src: 'F', dst: 'F' })], 'F', {}, measure), new Set()).ribbons).toEqual([]);
  });
});
