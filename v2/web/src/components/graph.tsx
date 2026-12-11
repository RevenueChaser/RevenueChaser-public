/** `network-graph` (contract §9): a graph drawn at fixed positions. Its first board is Value Chain: Cytoscape.js (MIT, `v2/README.md` ADR) with the `preset` layout only (#1769, plan v7).
 *
 * Drawn at zoom 1 from `pack()`'s pixels; the canvas is the packed box's size, so the work area scrolls and the
 * canvas never pans or zooms (plan G1). No drag, no animation, no fit. Colours are the theme's tokens read with
 * `getComputedStyle` (a canvas cannot read `var()`), redrawn when the theme changes. The label is the text mark
 * (▲ supplier, ▼ customer, ● focal), so the side never rests on colour alone; a company on both sides has a dashed
 * outline (plan G3).
 */
import { useEffect, useRef } from 'react';
import type { Core, ElementDefinition } from 'cytoscape';

import { NODE_H, type Packed } from '../valuechain/pack';

/** Cytoscape puts a `<style>` into <head> unless an element with this id exists; the door's CSP (`style-src
 * 'self'`) refuses that tag, so a plain element takes the id and `components.css` carries the one rule. */
const CY_SHEET_ID = '__________cytoscape_stylesheet';

import { MARK } from '../valuechain/marks';

export { MARK };

type Colours = Record<'fg' | 'muted' | 'card' | 'card2' | 'data1' | 'data2' | 'accent', string>;

/** Only when a token reads empty (a canvas cannot take `var()`): the dark scheme's values of `theme/tokens.css`. */
const FALLBACK: Colours = {
  fg: '#D5DBE3',
  muted: '#98A2AF',
  card: '#192029',
  card2: '#1F2731',
  data1: '#4F93D2',
  data2: '#D9773F',
  accent: '#8DB8DA',
};

function colours(el: Element): Colours {
  const css = getComputedStyle(el);
  const read = (name: string, key: keyof Colours) => css.getPropertyValue(name).trim() || FALLBACK[key];
  return {
    fg: read('--fg', 'fg'),
    muted: read('--muted', 'muted'),
    card: read('--card', 'card'),
    card2: read('--card-2', 'card2'),
    data1: read('--data-1', 'data1'),
    data2: read('--data-2', 'data2'),
    accent: read('--accent', 'accent'),
  };
}

/** The elements, without colours: pure, so a test can check positions and that nothing asks for another layout. */
export function graphElements(packed: Packed, dual: ReadonlySet<string>): ElementDefinition[] {
  return [
    ...packed.nodes.map((n) => ({
      group: 'nodes' as const,
      data: { id: n.id, label: `${MARK[n.kind]} ${n.label}`, kind: n.kind, dual: dual.has(n.id) ? 1 : 0 },
      position: { x: n.x, y: n.y },
      locked: true,
      grabbable: false,
    })),
    ...packed.edges.map((e) => ({
      group: 'edges' as const,
      data: { id: e.id, source: e.source, target: e.target, relation: e.relation },
    })),
  ];
}

/** `a` with a `share` of `b` as one solid hex, so the test hook reports the fill the label really sits on. */
export function tint(a: string, b: string, share: number): string {
  const rgb = (h: string) => (/^#[0-9a-f]{6}$/i.test(h) ? [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)) : null);
  const x = rgb(a);
  const y = rgb(b);
  if (x === null || y === null) return a;
  return `#${x.map((v, i) => Math.round(v * (1 - share) + y[i] * share).toString(16).padStart(2, '0')).join('')}`;
}

function stylesheet(c: Colours, nodeW: number) {
  return [
    {
      selector: 'node',
      style: {
        shape: 'round-rectangle',
        width: nodeW,
        height: NODE_H,
        'background-color': c.card2,
        'border-width': 1.5,
        'border-color': c.muted,
        label: 'data(label)',
        color: c.fg,
        'font-family': 'Inter, system-ui, sans-serif',
        'font-size': 12.5,
        'text-valign': 'center',
        'text-halign': 'center',
      },
    },
    // Plan G3: each column has its fill, a light tint of its data colour under the theme's text colour.
    { selector: 'node[kind = "supplier"]', style: { 'border-color': c.data1, 'background-color': tint(c.card2, c.data1, 0.18) } },
    { selector: 'node[kind = "customer"]', style: { 'border-color': c.data2, 'background-color': tint(c.card2, c.data2, 0.18) } },
    { selector: 'node[kind = "focal"]', style: { 'border-color': c.accent, 'border-width': 2.5, 'font-weight': 600 } },
    { selector: 'node[dual = 1]', style: { 'border-style': 'dashed' } },
    {
      selector: 'edge',
      style: {
        width: 1.5,
        'curve-style': 'bezier',
        'target-arrow-shape': 'triangle',
        'arrow-scale': 0.8,
        opacity: 0.7,
      },
    },
    { selector: 'edge[relation = "supplier"]', style: { 'line-color': c.data1, 'target-arrow-color': c.data1 } },
    { selector: 'edge[relation = "customer"]', style: { 'line-color': c.data2, 'target-arrow-color': c.data2 } },
    // Split by element: `width` is a stroke on an edge but the box width on a node.
    { selector: 'edge.rc-on', style: { opacity: 1, width: 3 } },
    { selector: 'node.rc-on', style: { opacity: 1, 'border-width': 3 } },
  ];
}

export type NetworkGraphProps = {
  packed: Packed;
  dual: ReadonlySet<string>;
  /** The edge whose evidence row is open, or null. */
  selectedEdge: string | null;
  onEdge: (id: string) => void;
  onNode: (id: string) => void;
  /** Called once the graph has painted (plan G5 V3: the second animation frame after `ready`). */
  onDrawn?: () => void;
};

function highlight(core: Core, edgeId: string | null) {
  core.elements('.rc-on').removeClass('rc-on');
  if (edgeId === null) return;
  const edge = core.getElementById(edgeId);
  edge.addClass('rc-on');
  edge.connectedNodes().addClass('rc-on');
}

export function NetworkGraph({ packed, dual, selectedEdge, onEdge, onNode, onDrawn }: NetworkGraphProps) {
  const box = useRef<HTMLDivElement>(null);
  const cy = useRef<Core | null>(null);
  const handlers = useRef({ onEdge, onNode, onDrawn });
  handlers.current = { onEdge, onNode, onDrawn };
  const selected = useRef(selectedEdge);
  selected.current = selectedEdge;

  useEffect(() => {
    const el = box.current;
    if (el === null) return;
    if (document.getElementById(CY_SHEET_ID) === null) {
      const marker = document.createElement('meta');
      marker.id = CY_SHEET_ID;
      document.head.prepend(marker);
    }
    let gone = false;
    let core: Core | null = null;
    let themeWatch: MutationObserver | null = null;
    void import('cytoscape').then(({ default: cytoscape }) => {
      if (gone) return;
      core = cytoscape({
        container: el,
        elements: graphElements(packed, dual),
        layout: { name: 'preset', fit: false, animate: false },
        style: stylesheet(colours(el), packed.nodeW) as never,
        zoom: 1,
        pan: { x: 0, y: 0 },
        userZoomingEnabled: false,
        userPanningEnabled: false,
        boxSelectionEnabled: false,
        autoungrabify: true,
        autounselectify: true,
      });
      cy.current = core;
      highlight(core, selected.current);
      core.on('tap', 'edge', (e) => handlers.current.onEdge(e.target.id()));
      core.on('tap', 'node', (e) => handlers.current.onNode(e.target.id()));
      core.ready(() => {
        requestAnimationFrame(() => requestAnimationFrame(() => !gone && handlers.current.onDrawn?.()));
      });
      // The theme switch sets `data-theme` on <html>: read the tokens again.
      themeWatch = new MutationObserver(() => core?.style(stylesheet(colours(el), packed.nodeW) as never));
      themeWatch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
      // Test hook (plan G5 V6, V7): label boxes and resolved colours, read by Playwright.
      (el as HTMLElement & { rcGraph?: unknown }).rcGraph = {
        labelBoxes: () => core?.nodes().map((n) => ({ id: n.id(), ...n.renderedBoundingBox({ includeLabels: true }) })),
        nodeColours: () =>
          core?.nodes().map((n) => ({ id: n.id(), fg: n.style('color'), bg: n.style('background-color') })),
      };
    });
    return () => {
      gone = true;
      themeWatch?.disconnect();
      core?.destroy();
      cy.current = null;
    };
  }, [packed, dual]);

  useEffect(() => {
    if (cy.current !== null) highlight(cy.current, selectedEdge);
  }, [selectedEdge]);

  return (
    <div
      ref={box}
      className="rc-vc-graph"
      data-rc="vc-graph"
      role="group"
      aria-label="Supply chain graph: suppliers on the left, customers on the right"
      style={{ width: packed.width, height: packed.height }}
    />
  );
}

export default NetworkGraph;
