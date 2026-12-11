/** V8 and V10 (plan v7): the pack's positions on the plan's fixtures, and the shard hash against the job's. */
import { describe, expect, it } from 'vitest';

import { graphElements, tint } from '../components/graph';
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

  it('asks Cytoscape for no layout: the elements carry their positions and cannot be dragged', () => {
    const p = pack([link({ src: 'F', dst: 'C.1 Co., Ltd' })], 'F', {}, measure);
    const els = graphElements(p, new Set(['C.1 Co., Ltd']));
    const node = els.find((e) => e.data.id === 'C.1 Co., Ltd');
    expect(node).toMatchObject({ locked: true, grabbable: false, data: { dual: 1, label: '▼ C.1 Co., Ltd' } });
    expect(node?.position).toEqual({ x: expect.any(Number), y: expect.any(Number) });
    expect(els.filter((e) => e.group === 'edges')).toEqual([expect.objectContaining({ data: expect.objectContaining({ id: 'e0' }) })]);
  });

  it('tints a fill to one solid colour, and leaves a colour it cannot read alone', () => {
    expect(tint('#000000', '#ffffff', 0.5)).toBe('#808080');
    expect(tint('#1F2731', '#4F93D2', 0)).toBe('#1f2731');
    expect(tint('rgb(1,2,3)', '#ffffff', 0.5)).toBe('rgb(1,2,3)');
  });
});
