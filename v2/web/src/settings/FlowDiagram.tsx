/** The data-flow diagram, ported from the v1 Settings page (`module_settings/static/control.js`, design v28) as it is:
 *  the same columns, boxes, curved lines, colours and presses. A press picks a box and a second press drops it; its
 *  own lines and the boxes they reach light up and the rest fades. Same column = any of them; different columns = all
 *  must hold. ▸ opens a file's tables. A line to a board not migrated yet is dashed; a faint dashed line is a board
 *  reading another board's file. A picked board fills the info box under the diagram.
 */
import { useLayoutEffect, useRef, useState } from 'react';

import { colOf, flowGraph, noPicks, tableLabel, type Flow, type Picks } from './flow';
import { PhoneFlow } from './PhoneFlow';

const NS = 'http://www.w3.org/2000/svg';
// v1's numbers, but GMIN: v1 keeps 64 px between columns and scrolls sideways; v2's panel is narrower (left rail), so the gap may shrink to 24.
const H = 24, GAP = 6, ROW = 24, BH = 20, IN0 = 13, GH = 18, TOP = 32, PAD = 6, GMIN = 24, GMAX = 210, BW = 44;
const BODY = 'system-ui,-apple-system,"Segoe UI",Roboto,sans-serif';
const MONOF = 'ui-monospace,Menlo,Consolas,monospace';
const HEADERS = ['Source', 'SSD file · ▸ opens its tables', 'Board that reads it', 'Board file · what it writes'];
const NEEDF: Record<string, string> = {
  identity: 'spine.duckdb', prices: 'prices.duckdb', fundamentals: 'fundamentals.duckdb', ownership: 'ownership.duckdb',
  options: 'options.duckdb', macro: 'market.duckdb', market: 'market.duckdb',
};

type Pos = { x: number; y: number; w: number; h: number; cy: number; ix: number; ox: number };
type Edge = { a: string; b: string; hue: string; under: [string, string][]; planned: boolean; read: boolean };

/** Draws `D` into `svg` and keeps it drawn; returns the undo. `onPicks` hears every change of the picks. */
function draw(svg: SVGSVGElement, D: Flow, onPicks: (picks: Picks) => void): { clear: () => void; stop: () => void } {
  const wrap = svg.parentElement!;
  const cv = document.createElement('canvas').getContext('2d');
  const tw = (t: string, f?: string) => {
    if (!cv) return Math.ceil(t.length * 7);
    cv.font = f ?? `11.5px ${BODY}`;
    return Math.ceil(cv.measureText(t).width);
  };
  const hw = (t: string) => {
    if (!cv) return Math.ceil(t.length * 8);
    cv.font = `700 9.5px ${BODY}`;
    return Math.ceil(cv.measureText(t.toUpperCase()).width + t.length * 0.76);
  };

  const G = flowGraph(D);
  const boardFiles = D.boardFiles ?? [];
  const HUE: Record<string, string | undefined> = {};
  const BFC: Record<string, string | undefined> = {};
  for (const f of boardFiles) BFC[f.name] = f.color;
  for (const f of D.files) HUE[f.name] = f.line;
  const SRC: Record<string, string | undefined> = {};
  for (const g of D.sourceGroups) for (const it of g.items) SRC[`${g.group}|${it.name}`] = it.color;
  const open: Record<string, boolean> = {};
  let picks = noPicks();
  const srcW1 = new Map<string, number>();
  const bdW1 = new Map<string, number>();
  const srcLabel = (s: Flow['sourceGroups'][number]['items'][number]) => s.name + (s.plan ? ' · plan' : '');

  function el(name: string, attrs: Record<string, string | number | null | undefined>, parent?: Element) {
    const n = document.createElementNS(NS, name);
    for (const k of Object.keys(attrs)) {
      if (attrs[k] == null) continue;
      // the door's CSP (style-src 'self') drops a style attribute; the same text through the CSSOM is allowed
      if (k === 'style') n.style.cssText = String(attrs[k]);
      else n.setAttribute(k, String(attrs[k]));
    }
    parent?.appendChild(n);
    return n;
  }
  function text(parent: Element, x: number, y: number, s: string, cls?: string) {
    const t = el('text', { x, y, class: cls }, parent);
    t.textContent = s;
    return t;
  }

  function layout(width: number) {
    let srcW = 0, fileW = 0, bdW = 0, bfW = 0;
    for (const g of D.sourceGroups) {
      srcW = Math.max(srcW, hw(g.group));
      for (const s of g.items) {
        const w = tw(srcLabel(s), `600 12px ${BODY}`) + (s.icon ? 35 : 20);
        srcW1.set(`${g.group}|${s.name}`, w);
        srcW = Math.max(srcW, IN0 + w);
      }
    }
    srcW += 4;
    for (const f of D.files) {
      fileW = Math.max(fileW, 24 + tw(f.name, `600 11px ${MONOF}`) + 12 + BW + 4);
      for (const t of f.tables) fileW = Math.max(fileW, 18 + 10 + tw(tableLabel(t), `11px ${MONOF}`) + 10);
      if (f.note) fileW = Math.max(fileW, tw(f.note, `10.5px ${BODY}`) + 8);
    }
    for (const f of boardFiles) bfW = Math.max(bfW, 20 + tw(f.name, `600 11px ${MONOF}`) + 12);
    for (const g of D.boardGroups) {
      bdW = Math.max(bdW, hw(g.group));
      for (const b of g.boards) {
        const w = tw(b.name, `600 12px ${BODY}`) + 20;
        bdW1.set(b.name, w);
        bdW = Math.max(bdW, IN0 + w);
      }
    }
    bdW += 4;
    const gaps = boardFiles.length ? 3 : 2;
    const gap = Math.max(GMIN, Math.min(GMAX, Math.floor((width - 2 * PAD - srcW - fileW - bdW - bfW) / gaps)));
    const X = { src: PAD, file: PAD + srcW + gap, bd: 0, bf: 0 };
    X.bd = X.file + fileW + gap;
    X.bf = X.bd + bdW + gap;
    const pos: Record<string, Pos> = {};
    const groups: { x: number; y: number; name: string; rows: number[] }[] = [];
    let y = TOP;
    for (const g of D.sourceGroups) {
      const gr = { x: X.src, y, name: g.group, rows: [] as number[] };
      y += GH;
      for (const s of g.items) {
        const w = srcW1.get(`${g.group}|${s.name}`)!;
        pos[`src:${g.group}|${s.name}`] = { x: X.src, y, h: ROW, cy: y + ROW / 2, w, ix: X.src, ox: X.src + IN0 + w };
        gr.rows.push(y + ROW / 2);
        y += ROW;
      }
      groups.push(gr);
      y += 7;
    }
    let bottom = y;
    y = TOP;
    for (const f of D.files) {
      pos[`file:${f.name}`] = { x: X.file, y, w: fileW, h: H, cy: y + H / 2, ix: X.file, ox: X.file + fileW };
      y += H + GAP + (f.note ? 14 : 0);
      if (open[f.name]) {
        for (const t of f.tables) {
          pos[`tab:${t}`] = { x: X.file + 18, y, w: fileW - 18, h: 20, cy: y + 10, ix: X.file + 18, ox: X.file + fileW };
          y += 24;
        }
        y += 4;
      }
    }
    bottom = Math.max(bottom, y);
    y = TOP;
    for (const g of D.boardGroups) {
      const gr = { x: X.bd, y, name: g.group, rows: [] as number[] };
      y += GH;
      for (const b of g.boards) {
        const w = bdW1.get(b.name)!;
        pos[`bd:${b.name}`] = { x: X.bd, y, h: ROW, cy: y + ROW / 2, w, ix: X.bd + IN0, ox: X.bd + IN0 + w };
        gr.rows.push(y + ROW / 2);
        y += ROW;
      }
      groups.push(gr);
      y += 7;
    }
    bottom = Math.max(bottom, y);
    y = TOP;
    for (const f of boardFiles) {
      pos[`bf:${f.name}`] = { x: X.bf, y, w: bfW, h: H, cy: y + H / 2, ix: X.bf, ox: X.bf + bfW };
      y += H + GAP;
    }
    bottom = Math.max(bottom, y);
    const right = boardFiles.length ? X.bf + bfW : X.bd + bdW;
    return { pos, groups, X, width: Math.ceil(right + PAD), height: bottom + 6 };
  }

  function edges(): Edge[] {
    const out: Record<string, Edge> = {};
    const list: Edge[] = [];
    const add = (a: string, b: string, hue: string, la: string, lb: string, planned = false, read = false) => {
      const k = `${a}>${b}`;
      if (!out[k]) {
        out[k] = { a, b, hue, under: [], planned: true, read };
        list.push(out[k]);
      }
      out[k].under.push([la, lb]);
      if (!planned) out[k].planned = false;
    };
    for (const e of D.edges.srcTab) {
      const f = G.fileOf[e[1]];
      add(`src:${e[0]}`, open[f] ? `tab:${e[1]}` : `file:${f}`, (D.srcLines && SRC[e[0]]) || '#8a9a6a', `src:${e[0]}`, `tab:${e[1]}`);
    }
    for (const e of D.edges.tabBoard ?? []) {
      const f = G.fileOf[e[0]];
      add(open[f] ? `tab:${e[0]}` : `file:${f}`, `bd:${e[1]}`, HUE[f] ?? '#98a0ad', `tab:${e[0]}`, `bd:${e[1]}`, e[2] === 'planned', e[2] === 'read');
    }
    for (const e of D.edges.fileBoard ?? []) add(`file:${e[0]}`, `bd:${e[1]}`, HUE[e[0]] ?? '#98a0ad', `file:${e[0]}`, `bd:${e[1]}`);
    for (const e of D.edges.boardOwn ?? []) add(`bd:${e[0]}`, `bf:${e[1]}`, BFC[e[1]] ?? '#9aa3b2', `bd:${e[0]}`, `bf:${e[1]}`);
    for (const e of D.edges.boardRead ?? []) add(`bd:${e[0]}`, `bf:${e[1]}`, BFC[e[1]] ?? '#9aa3b2', `bd:${e[0]}`, `bf:${e[1]}`, true, true);
    return list;
  }

  const readers: Record<string, 1> = {};
  for (const e of D.edges.tabBoard ?? []) readers[e[1]] = 1;
  const under = new WeakMap<Element, [string, string][]>();

  function render() {
    const L = layout(wrap.clientWidth || 1500);
    const pos = L.pos;
    svg.replaceChildren();
    svg.setAttribute('viewBox', `0 0 ${L.width} ${L.height}`);
    // a drawing wider than its panel (long names, a narrow screen) is scaled down whole, but never below
    // a size its names can be read at: on a phone the panel scrolls sideways instead
    const room = wrap.clientWidth || L.width;
    const scale = Math.max(0.7, Math.min(1, room / L.width));
    svg.setAttribute('width', String(Math.floor(L.width * scale)));
    svg.setAttribute('height', String(Math.ceil(L.height * scale)));
    const headers = D.headers ?? HEADERS;
    [L.X.src, L.X.file, L.X.bd, L.X.bf].forEach((x, i) => {
      if (headers[i]) text(svg, x, 16, headers[i], 'fh');
    });

    const gl = el('g', { class: 'tlines' }, svg);
    for (const g of L.groups) {
      text(svg, g.x, g.y + 12, g.name, 'grph');
      const last = g.rows[g.rows.length - 1];
      el('path', { class: 'tline', d: `M${g.x + 5},${g.y + 16} V${last}${g.rows.map((r) => ` M${g.x + 5},${r} H${g.x + 11}`).join('')}` }, gl);
    }

    const ge = el('g', { class: 'flow-edges' }, svg);
    for (const e of edges()) {
      const A = pos[e.a], B = pos[e.b];
      if (!A || !B) continue;
      const x1 = A.ox, y1 = A.cy, x2 = B.ix, y2 = B.cy, mx = (x1 + x2) / 2;
      const p = el('path', {
        class: `flow-edge${e.planned ? ' planned' : ''}${e.read ? ' read' : ''}`, stroke: e.hue,
        'stroke-dasharray': e.read ? '3 4' : e.planned ? '5 4' : null,
        d: `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`,
      }, ge);
      under.set(p, e.under);
    }

    const node = (id: string, label: string, cls: string) =>
      el('g', { class: `flow-node ${cls}`, tabindex: 0, role: 'button', 'aria-pressed': 'false', 'data-node': id, 'aria-label': label }, svg);
    for (const g of D.sourceGroups) {
      for (const s of g.items) {
        const id = `src:${g.group}|${s.name}`, p = pos[id];
        const what = Array.isArray(s.what) ? s.what.join(', ') : s.what;
        const n = node(id, `${s.name}, ${g.group}${what ? `, ${what}` : ''}${s.plan ? ', in the plan, not built' : ''}: press to pick`, `src${s.plan ? ' plan' : ''}`);
        el('rect', { class: 'sbox', x: p.x + IN0, y: p.cy - BH / 2, width: p.w, height: BH, rx: 5, style: s.plan || !s.color ? null : `fill:${s.color}` }, n);
        if (s.icon) el('path', { class: 'ico', d: s.icon, transform: `translate(${p.x + IN0 + 6},${p.cy - 7}) scale(.5833)` }, n);
        text(n, p.x + IN0 + (s.icon ? 26 : 10), p.cy + 4, srcLabel(s), 'bt');
      }
    }
    for (const f of D.files) {
      const p = pos[`file:${f.name}`], h = f.health, st = h.state;
      const n = node(`file:${f.name}`, `${f.name}${f.old ? ', the old store, being cut' : ''}: press to pick`, `file${open[f.name] ? ' isopen' : ''}${f.old ? ' old' : ''}`);
      el('rect', { class: 'box', x: p.x, y: p.y, width: p.w, height: p.h, rx: 6, style: f.line ? `stroke:${f.line}` : null, 'stroke-dasharray': f.old ? '4 3' : null }, n);
      text(n, p.x + 22, p.cy + 4, f.name, 'mono');
      if (f.note) text(svg, p.x + 4, p.y + p.h + 11, f.note, 'fnote');
      if (f.tables.length) {
        const tg = el('g', {
          class: 'flow-tog', tabindex: 0, role: 'button', 'aria-expanded': open[f.name] ? 'true' : 'false', 'data-file': f.name,
          'aria-label': `${open[f.name] ? 'Close' : 'Open'} the ${f.tables.length} tables of ${f.name}`,
        }, n);
        el('rect', { class: 'hit', x: p.x + 1, y: p.y + 1, width: 19, height: p.h - 2, rx: 5 }, tg);
        text(tg, p.x + 7, p.cy + 4, open[f.name] ? '▾' : '▸', 'car');
      }
      const fill = st === 'ok' ? '#1a7f37' : st === 'warn' ? '#9a6700' : st === 'old' ? '#b42318' : '#6b7280';
      const label = h.label ?? `${h.fresh}/${h.total}`;
      const hb = el('g', {
        class: 'flow-hb', tabindex: 0, role: 'button', 'data-state': st, 'data-file': f.name, 'aria-pressed': 'false',
        'aria-label': `Health of ${f.name}: ${h.label ?? `${h.fresh} of ${h.total} fresh`}. Press to pick this file`,
      }, n);
      el('rect', { x: p.x + p.w - BW - 4, y: p.y + 3, width: BW, height: p.h - 6, rx: 5, style: `fill:${fill}` }, hb);
      text(hb, p.x + p.w - BW / 2 - 4, p.cy + 4, label, 'hbt').setAttribute('text-anchor', 'middle');
      if (!open[f.name]) continue;
      f.tables.forEach((t, i) => {
        const q = pos[`tab:${t}`], m = node(`tab:${t}`, `Table ${tableLabel(t)} in ${f.name}: press to pick`, 'tab');
        el('rect', { x: q.x, y: q.y, width: q.w, height: q.h, rx: 5, style: `fill:${f.tables_color?.[i] || '#6b7280'}` }, m);
        text(m, q.x + 9, q.cy + 4, tableLabel(t), 'mono');
      });
    }
    for (const g of D.boardGroups) {
      for (const b of g.boards) {
        const id = `bd:${b.name}`, p = pos[id], on = !!readers[b.name];
        const n = node(id, `${b.name}, ${g.group}${on ? '' : ', reads none of these files yet'}: press to pick`, `bd${on ? '' : ' off'}`);
        el('rect', { class: 'bbox', x: p.x + IN0, y: p.cy - BH / 2, width: p.w, height: BH, rx: 5, style: on && b.color ? `fill:${b.color}` : null }, n);
        text(n, p.x + IN0 + 10, p.cy + 4, b.name, 'bt');
      }
    }
    for (const f of boardFiles) {
      const p = pos[`bf:${f.name}`];
      const n = node(`bf:${f.name}`, `${f.name}, ${f.owner ? `written by ${f.owner}` : 'written by a job, not a board'}, ${f.tables.length} tables: ${f.tables.join(', ')}: press to pick`, 'bf');
      el('rect', { class: 'box', x: p.x, y: p.y, width: p.w, height: p.h, rx: 6, style: f.color ? `stroke:${f.color}` : null }, n);
      el('rect', { class: 'bfdot', x: p.x + 6, y: p.cy - 4, width: 8, height: 8, rx: 2, style: f.color ? `fill:${f.color}` : null }, n);
      el('title', {}, n).textContent = f.tables.join(', ') || 'no table yet';
      text(n, p.x + 20, p.cy + 4, f.name, 'mono');
    }
    paint();
  }

  function paint() {
    const L = G.lit(picks);
    svg.querySelectorAll('.flow-node').forEach((n) => {
      const id = n.getAttribute('data-node')!;
      n.classList.toggle('dim', !!L && !L[id]);
      n.setAttribute('aria-pressed', picks[colOf(id)][id] ? 'true' : 'false');
    });
    svg.querySelectorAll('.flow-hb').forEach((b) => b.setAttribute('aria-pressed', picks.file[`file:${b.getAttribute('data-file')}`] ? 'true' : 'false'));
    svg.querySelectorAll('.flow-edge').forEach((p) => {
      const on = !!L && (under.get(p) ?? []).some((u) => L[u[0]] && L[u[1]]);
      p.classList.toggle('flow-on', on);
      p.classList.toggle('flow-dim', !!L && !on);
    });
    onPicks(picks);
  }

  function hit(e: Event) {
    const t = (e.target as Element).closest('.flow-tog, .flow-hb, .flow-node');
    if (!t) return;
    if (t.classList.contains('flow-tog')) {
      const f = t.getAttribute('data-file')!;
      open[f] = !open[f];
      if (!open[f]) for (const x of G.tablesOf[f] ?? []) delete picks.file[`tab:${x}`];
      render();
      const again = Array.from(svg.querySelectorAll<SVGGElement>('.flow-tog')).find((g) => g.getAttribute('data-file') === f);
      again?.focus();
      return;
    }
    const id = t.classList.contains('flow-hb') ? `file:${t.getAttribute('data-file')}` : t.getAttribute('data-node')!;
    const c = colOf(id);
    if (picks[c][id]) delete picks[c][id];
    else picks[c][id] = 1;
    paint();
  }
  const key = (e: KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      e.stopPropagation();
      hit(e);
    }
  };
  let rt: ReturnType<typeof setTimeout> | undefined;
  const resize = () => {
    clearTimeout(rt);
    rt = setTimeout(render, 150);
  };
  svg.addEventListener('click', hit);
  svg.addEventListener('keydown', key);
  window.addEventListener('resize', resize);
  render();
  return {
    clear: () => {
      picks = noPicks();
      paint();
    },
    stop: () => {
      clearTimeout(rt);
      svg.removeEventListener('click', hit);
      svg.removeEventListener('keydown', key);
      window.removeEventListener('resize', resize);
    },
  };
}

/** What a picked board reads, needs and writes: v1's info box. */
function BoardInfo({ flow, boards }: { flow: Flow; boards: string[] }) {
  const G = flowGraph(flow);
  const hue = new Map(flow.files.map((f) => [f.name, f.line]));
  const bfc = new Map((flow.boardFiles ?? []).map((f) => [f.name, f.color]));
  const chip = (cls: string, label: string, color?: string) => <span key={label} className={cls} style={color ? { background: color } : undefined}>{label}</span>;
  return (
    <div className="rc-bdinfo" aria-live="polite">
      {boards.map((n) => {
        const info = flow.boardInfo?.[n] ?? {};
        const group = flow.boardGroups.find((g) => g.boards.some((b) => b.name === n));
        const read = new Set((G.IN[`bd:${n}`] ?? []).map((x) => (x.startsWith('tab:') ? G.fileOf[x.slice(4)] : x.slice(5))));
        const files = flow.files.map((f) => f.name).filter((f) => read.has(f));
        const mine = (flow.edges.boardOwn ?? []).filter((e) => e[0] === n).map((e) => e[1]);
        const also = (flow.edges.boardRead ?? []).filter((e) => e[0] === n).map((e) => e[1]);
        return (
          <div className="rc-bdi" key={n}>
            <div className="rc-bdih">
              {chip('rc-bch', n, group?.boards.find((b) => b.name === n)?.color ?? '#6d7585')}
              <span className="rc-bd-dim">{group?.group ?? ''}</span>
            </div>
            <div className="rc-bdir"><span className="rc-bd-key">reads these files</span><span>{files.length ? files.map((f) => chip('rc-bfile', f, hue.get(f) ?? '#8b9098')) : <span className="rc-bd-dim">none of these files</span>}</span></div>
            <div className="rc-bdir"><span className="rc-bd-key">needs · from the catalog</span><span>{info.needs?.length ? info.needs.map((x) => chip('rc-nch', x, hue.get(NEEDF[x.split('.')[0]] ?? '') ?? '#6e7681')) : <span className="rc-bd-dim">{info.note ?? 'no data need'}</span>}</span></div>
            <div className="rc-bdir">
              <span className="rc-bd-key">writes · board file</span>
              <span>
                {mine.length ? mine.map((f) => chip('rc-bfile', f, bfc.get(f) ?? '#6d7585')) : <span className="rc-bd-dim">no file of its own</span>}
                {also.length > 0 && <><span className="rc-bd-dim"> · also reads </span>{also.map((f) => <span key={f} className="rc-bfile rc-bread" style={{ borderColor: bfc.get(f) }}>{f}</span>)}</>}
              </span>
            </div>
            <div className="rc-bdir"><span className="rc-bd-key">record</span><span>{info.declared ? 'declared in the board (READS): measured' : 'planned: the board is not migrated yet'}</span></div>
          </div>
        );
      })}
    </div>
  );
}

export function FlowDiagram({ flow, title, info = false }: { flow: Flow; title: string; info?: boolean }) {
  const svg = useRef<SVGSVGElement>(null);
  const drawn = useRef<{ clear: () => void } | null>(null);
  const [picks, setPicks] = useState<Picks>(noPicks);
  // a layout effect: the panel above measures the drawn diagram in its own
  useLayoutEffect(() => {
    const d = draw(svg.current!, flow, (next) => setPicks({ src: { ...next.src }, file: { ...next.file }, bd: { ...next.bd }, bf: { ...next.bf } }));
    drawn.current = d;
    return d.stop;
  }, [flow]);
  const count = Object.values(picks).reduce((n, column) => n + Object.keys(column).length, 0);
  const boards = Object.keys(picks.bd).map((id) => id.slice(3));
  return (
    <>
      <div className="rc-flowwrap">
        <svg ref={svg} className="rc-flowsvg" role="group" aria-label={title} />
      </div>
      <div className="rc-flowlegend">
        <button type="button" className="rc-flow-clear" disabled={count === 0} onClick={() => drawn.current?.clear()}>Clear picks{count ? ` (${count})` : ''}</button>
        <b>Colour:</b>
        {flow.files.filter((f) => f.line).map((f) => <span key={f.name}><i style={{ background: f.line }} />{f.name}</span>)}
        <span className="rc-bd-dim">dashed: planned · faint dashed: reads another board's file</span>
        <span className="rc-bd-dim">Source icons: Tabler Icons (MIT licence).</span>
      </div>
      {info && boards.length > 0 && <BoardInfo flow={flow} boards={boards} />}
      <PhoneFlow flow={flow} title={title} />
    </>
  );
}
