/** Where each company of one Value Chain graph sits (#1769 step 2, plan v7 step 5 and section 8 G2-G3).
 *
 * The browser never runs a force layout: `pack` places the chart's links in columns (focal 0, suppliers -1,
 * customers +1, a second hop one column further out) and rows (chart order, strongest nearest row 0, alternating
 * above and below), then turns grid units into pixels from the measured label width. The job's stored positions
 * give a hop-2 parent's **column only**, when that parent has no kept hop-1 link; their rows are never read, because
 * they place the full graph and the chart draws the capped subset. Pure: same input, same output.
 */
import { focalRelation, nodeLabel, type Link } from './links';

const SIDE: Record<string, number> = { supplier: -1, customer: 1 };

/** Geometry, in CSS px (plan G2). */
export const NODE_PAD_X = 8;
export const NODE_H = 22;
export const ROW_PITCH = 28;
export const EDGE_ROOM = 48;
export const INSET = 12;

export type PackedNode = {
  id: string;
  label: string;
  col: number;
  row: number;
  /** Centre, in px, every node box at least INSET from the top-left corner. */
  x: number;
  y: number;
  kind: 'focal' | 'supplier' | 'customer';
};
export type PackedEdge = { id: string; source: string; target: string; relation: 'supplier' | 'customer'; link: Link };
export type Packed = { nodes: PackedNode[]; edges: PackedEdge[]; nodeW: number; width: number; height: number };

/** Row `i` of a column: 0, -1, +1, -2, +2 … (the focal column starts at -1: row 0 is the focal company's). */
function rowAt(i: number, focalColumn: boolean): number {
  const k = focalColumn ? i + 1 : i;
  if (k === 0) return 0;
  const step = Math.ceil(k / 2);
  return k % 2 === 1 ? -step : step;
}

/** `measure(text)` is the label's rendered width in px (a canvas `measureText` after `document.fonts.ready`). */
export function pack(
  chart: readonly Link[],
  focal: string,
  stored: Readonly<Record<string, { x: number; y?: number }>>,
  measure: (text: string) => number,
): Packed {
  const column = new Map<string, number>([[focal, 0]]);
  // The side each node joined from: a hop-2 node can land in the focal column (a customer's supplier).
  const sideOf = new Map<string, number>();
  const place = (node: string, col: number, side = col) => {
    if (!column.has(node)) column.set(node, col);
    if (!sideOf.has(node)) sideOf.set(node, side);
  };
  // Hop 1 first, as the chart reads them, so a hop-2 parent that has its own hop-1 link takes that column.
  for (const l of chart) {
    if (l.hop !== 1) continue;
    const node = l.incoming ? l.src : l.dst;
    const side = SIDE[focalRelation(l)];
    if (side !== undefined) place(node, side);
  }
  for (const l of chart) {
    if (l.hop === 1) continue;
    const side = SIDE[l.relation] ?? 1;
    if (!column.has(l.src)) {
      // The parent's kept hop-1 link was capped away: its column from the job, else one step from the focal.
      const x = stored[l.src]?.x;
      place(l.src, typeof x === 'number' && Number.isFinite(x) && x !== 0 ? Math.round(x) : side);
    }
    place(l.dst, (column.get(l.src) as number) + side, side);
  }
  // A hop-1 link whose relation is neither side, or a node only reachable that way: next to the focal company.
  for (const l of chart) {
    for (const n of [l.src, l.dst]) place(n, 1);
  }

  const perColumn = new Map<number, string[]>();
  for (const [node, col] of column) {
    if (node === focal) continue;
    const list = perColumn.get(col) ?? [];
    list.push(node);
    perColumn.set(col, list);
  }
  const row = new Map<string, number>([[focal, 0]]);
  for (const [col, nodes] of perColumn) nodes.forEach((n, i) => row.set(n, rowAt(i, col === 0)));

  const labels = new Map([...column.keys()].map((n) => [n, nodeLabel(n)]));
  const nodeW = Math.ceil(Math.max(...[...labels.values()].map((t) => measure(t)))) + 2 * NODE_PAD_X;
  const gap = nodeW + EDGE_ROOM;
  const cols = [...column.values()];
  const rows = [...row.values()];
  const minCol = Math.min(...cols);
  const minRow = Math.min(...rows);
  const nodes: PackedNode[] = [...column].map(([id, col]) => {
    const r = row.get(id) as number;
    return {
      id,
      label: labels.get(id) as string,
      col,
      row: r,
      x: INSET + nodeW / 2 + (col - minCol) * gap,
      y: INSET + NODE_H / 2 + (r - minRow) * ROW_PITCH,
      kind: id === focal ? 'focal' : (col || (sideOf.get(id) as number)) < 0 ? 'supplier' : 'customer',
    };
  });
  const edges: PackedEdge[] = chart.map((l, i) => ({
    id: `e${i}`,
    // Arrows follow the goods, supplier to customer, as the legend reads; `relation` is what dst is to src.
    source: l.relation === 'supplier' ? l.dst : l.src,
    target: l.relation === 'supplier' ? l.src : l.dst,
    relation: focalRelation(l) === 'supplier' ? 'supplier' : 'customer',
    link: l,
  }));
  return {
    nodes,
    edges,
    nodeW,
    width: 2 * INSET + nodeW + (Math.max(...cols) - minCol) * gap,
    height: 2 * INSET + NODE_H + (Math.max(...rows) - minRow) * ROW_PITCH,
  };
}

/** The part that holds a ticker's graph: 32-bit FNV-1a of its UTF-8 bytes mod `shards`, two lowercase hex digits
 * (`module_value_chain/layout.graph_shard`). The job hashes the upper-case ticker. */
export function graphPartKey(ticker: string, prefix: string, shards: number): string {
  return `${prefix}${(fnv1a32(ticker.toUpperCase()) % shards).toString(16).padStart(2, '0')}`;
}

/** 32-bit FNV-1a of the text's UTF-8 bytes, as the jobs hash it (`module_sec_13f/v2_split.fnv1a32`). */
export function fnv1a32(text: string): number {
  let h = 0x811c9dc5;
  for (const byte of new TextEncoder().encode(text)) h = Math.imul(h ^ byte, 0x01000193) >>> 0;
  return h;
}
