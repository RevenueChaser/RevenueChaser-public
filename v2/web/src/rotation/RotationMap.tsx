/** The rotation map: a dot a fund, its path over the weeks behind it, the four fields round 100 (v1 `report.py` `RRG_JS`).
 * The trail page is the same map with a dot a week that says its own numbers, and an arrow where the path is going. */
import { useEffect, useMemo, useRef, useState, type PointerEvent as Moved, type ReactNode } from 'react';

import { useWidth } from '../components/width';
import { plainDays } from '../format/format';
import { title, type Path } from './data';
import { faded, frame, PAD, plates, spaced, WHOLE, zoom, type Frame, type Plate, type View } from './geometry';

/** The corner each field's name stands in. */
const CORNER: Record<string, { right: boolean; bottom: boolean }> = {
  LEADING: { right: true, bottom: false }, WEAKENING: { right: true, bottom: true }, LAGGING: { right: false, bottom: true }, IMPROVING: { right: false, bottom: false },
};
type Tip = { x: number; y: number; lines: readonly string[] };
export type RotationMapProps = {
  paths: readonly Path[];
  /** The path followed; the one under the pointer elsewhere on the page (a table row). */
  focus: string | null;
  lit?: string | null;
  onFocus: (ticker: string) => void;
  trail?: boolean;
  label: string;
  /** What stands at the left over the map. */
  lead?: ReactNode;
};

export function RotationMap({ paths, focus, lit = null, onFocus, trail = false, label, lead }: RotationMapProps) {
  const box = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const side = Math.round(Math.min(useWidth(box, 600), 640));
  const [view, setView] = useState<View>(WHOLE);
  const [over, setOver] = useState<string | null>(null);
  const [tip, setTip] = useState<Tip | null>(null);
  const drag = useRef<{ x: number; y: number; view: View } | null>(null);
  const f = useMemo(() => frame(paths, view, side), [paths, view, side]);
  const names = useMemo(() => {
    const heads = paths.flatMap((p) => {
      const at = p.points.filter((q) => q !== null).at(-1);
      return at === undefined ? [] : [{ key: p.ticker, x: f.x(at[0]), y: f.y(at[1]), text: p.label }];
    });
    return plates(heads.filter((h) => h.x >= PAD && h.x <= side - PAD && h.y >= PAD && h.y <= side - PAD), side);
  }, [paths, f, side]);
  const now = useRef(f);
  now.current = f;

  // The wheel zooms round the pointer; React's own wheel handler cannot keep the page from scrolling with it.
  useEffect(() => {
    const el = svg.current;
    if (el === null) return;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      const at = now.current.at(e.clientX - r.left, e.clientY - r.top);
      setView((was) => zoom(was, e.deltaY < 0 ? 1.25 : 0.8, at));
    };
    el.addEventListener('wheel', wheel, { passive: false });
    return () => el.removeEventListener('wheel', wheel);
  }, []);

  function pull(e: Moved<SVGSVGElement>) {
    const from = drag.current;
    if (from === null) return;
    setView({ z: from.view.z, cx: from.view.cx - (e.clientX - from.x) * f.perUnit, cy: from.view.cy + (e.clientY - from.y) * f.perUnit });
  }

  const chosen = focus !== null && paths.some((p) => p.ticker === focus) ? focus : null;
  // On the trail page the pointer isolates a path as v1's does; on the map only a row's pointer does.
  const shown = chosen ?? lit ?? (trail ? over : null);
  const drawn = [...paths].sort((a, b) => Number(a.ticker === shown) - Number(b.ticker === shown));
  const say = (lines: readonly string[] | null | undefined) => (e: { clientX: number; clientY: number }) => lines && setTip({ x: e.clientX, y: e.clientY, lines });

  return (
    <div className="rc-ro-map" ref={box}>
      <div className="rc-ro-zoom">
        {lead}
        <span className="rc-ro-quiet">{`${paths.length} ETFs`}</span>
        <button type="button" className="rc-button" aria-label="Zoom in" onClick={() => setView((v) => zoom(v, 1.5))}>+</button>
        <button type="button" className="rc-button" aria-label="Zoom out" onClick={() => setView((v) => zoom(v, 1 / 1.5))}>−</button>
        <button type="button" className="rc-button" aria-pressed={view.z > 1} onClick={() => setView(WHOLE)}>Reset</button>
      </div>
      <svg
        ref={svg}
        width={side}
        height={side}
        viewBox={`0 0 ${side} ${side}`}
        role="group"
        aria-label={label}
        onPointerDown={(e) => {
          if (e.target instanceof Element && e.target.closest('.rc-ro-dot') !== null) return;
          drag.current = { x: e.clientX, y: e.clientY, view };
          e.currentTarget.setPointerCapture?.(e.pointerId);
        }}
        onPointerMove={pull}
        onPointerUp={() => (drag.current = null)}
        onPointerCancel={() => (drag.current = null)}
        onDoubleClick={() => setView(WHOLE)}
      >
        <clipPath id="rc-ro-clip">
          <rect x={PAD} y={PAD} width={side - 2 * PAD} height={side - 2 * PAD} />
        </clipPath>
        <Grid f={f} side={side} />
        <g clipPath="url(#rc-ro-clip)">
          {drawn.map((p) => (
            <Trace
              key={p.ticker}
              path={p}
              name={names.get(p.ticker)}
              f={f}
              on={p.ticker === shown}
              dim={shown !== null && p.ticker !== shown}
              chosen={p.ticker === chosen}
              trail={trail}
              onPress={() => onFocus(p.ticker)}
              onOver={setOver}
              say={say}
              onLeave={() => setTip(null)}
            />
          ))}
        </g>
      </svg>
      {tip !== null && (
        <div className="rc-ro-tip" role="tooltip" style={{ left: tip.x + 12, top: tip.y + 12 }}>
          {tip.lines.map((line, i) => (i === 0 ? <b key={line}>{line}</b> : <span key={line}>{line}</span>))}
        </div>
      )}
    </div>
  );
}

function Grid({ f, side }: { f: Frame; side: number }) {
  const far = side - PAD;
  const inside = (v: number) => v >= PAD && v <= far;
  return (
    <>
      {f.fields.map((q) => {
        const { right, bottom } = CORNER[q.quadrant];
        return (
          <g key={q.quadrant} className="rc-ro-field" data-quadrant={q.quadrant}>
            <rect x={q.x} y={q.y} width={q.width} height={q.height} />
            <text x={right ? far - 8 : PAD + 8} y={bottom ? far - 8 : PAD + 18} textAnchor={right ? 'end' : 'start'}>{title(q.quadrant)}</text>
          </g>
        );
      })}
      <g className="rc-ro-grid">
        {f.ticks.x.map((v) => (
          <g key={v}>
            <line x1={f.x(v)} x2={f.x(v)} y1={PAD} y2={far} data-middle={v === 100} />
            <text x={f.x(v)} y={far + 14} textAnchor="middle">{v}</text>
          </g>
        ))}
        {f.ticks.y.map((v) => (
          <g key={v}>
            <line x1={PAD} x2={far} y1={f.y(v)} y2={f.y(v)} data-middle={v === 100} />
            <text x={PAD - 6} y={f.y(v) + 3} textAnchor="end">{v}</text>
          </g>
        ))}
        {/* Zoomed in, 100 can lie between two lines of the grid. */}
        {!f.ticks.x.includes(100) && inside(f.x(100)) && <line x1={f.x(100)} x2={f.x(100)} y1={PAD} y2={far} data-middle="true" />}
        {!f.ticks.y.includes(100) && inside(f.y(100)) && <line x1={PAD} x2={far} y1={f.y(100)} y2={f.y(100)} data-middle="true" />}
        <text x={far} y={side - 4} textAnchor="end">RS-Ratio →</text>
        <text x={8} y={PAD - 12}>↑ RS-Momentum</text>
      </g>
    </>
  );
}

type TraceProps = {
  path: Path; name: Plate | undefined; f: Frame; on: boolean; dim: boolean; chosen: boolean; trail: boolean;
  onPress: () => void; onOver: (ticker: string | null) => void; say: (lines: readonly string[] | null | undefined) => (e: { clientX: number; clientY: number }) => void; onLeave: () => void;
};
/** Longer than this between two points is a week without a stored session: the line is dashed there. */
const WEEK_MS = 7 * 86_400_000;
/** One fund: its path, the dots of the weeks behind, the newest dot with its name. */
function Trace({ path, name, f, on, dim, chosen, trail, onPress, onOver, say, onLeave }: TraceProps) {
  const at = path.points.flatMap((p, i) => (p === null ? [] : [{ x: f.x(p[0]), y: f.y(p[1]), week: p[2], i }]));
  const head = at[at.length - 1];
  if (head === undefined) return null;
  const last = path.points.length - 1;
  const said = spaced(at);
  const before = at[at.length - 2];
  const heading = before === undefined ? 0 : (Math.atan2(head.y - before.y, head.x - before.x) * 180) / Math.PI;
  return (
    <g className="rc-ro-path" data-quadrant={path.quadrant} data-on={on} opacity={dim ? 0.15 : 1} onPointerEnter={() => onOver(path.ticker)} onPointerLeave={() => onOver(null)}>
      {at.slice(1).map((p, i) => (
        <line key={p.week} x1={at[i].x} y1={at[i].y} x2={p.x} y2={p.y} strokeDasharray={Date.parse(p.week) - Date.parse(at[i].week) > WEEK_MS ? '3 5' : undefined} strokeWidth={on ? 2.5 : 1.6} opacity={on ? 1 : trail ? 0.35 : (0.25 + (0.75 * (i + 1)) / (at.length - 1)) * 0.8} />
      ))}
      {at.slice(0, -1).map((p) => {
        const old = faded(last - p.i);
        return <circle key={p.week} cx={p.x} cy={p.y} r={trail ? old.r : on ? 3.5 : 2.2} opacity={trail ? old.opacity : on ? 0.9 : 0.5} onPointerMove={say(path.stops?.[p.i] ?? [`${path.ticker}, week of ${plainDays(p.week)}`])} onPointerLeave={onLeave} />;
      })}
      {on && at.slice(0, -1).map((p, i) => said[i] && <text key={p.week} className="rc-ro-week" x={p.x + 6} y={p.y - 5}>{plainDays(p.week).slice(0, -5)}</text>)}
      {trail && before !== undefined && <path className="rc-ro-arrow" d="M9 -4L17 0L9 4Z" transform={`translate(${head.x} ${head.y}) rotate(${heading})`} />}
      <g
        className="rc-ro-dot"
        role="button"
        tabIndex={0}
        aria-pressed={chosen}
        aria-label={path.note.join('. ')}
        onClick={onPress}
        onKeyDown={(e) => {
          if (e.key !== 'Enter' && e.key !== ' ') return;
          e.preventDefault();
          onPress();
        }}
        onPointerMove={say(path.note)}
        onPointerLeave={onLeave}
        onFocus={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          say(path.note)({ clientX: r.right, clientY: r.bottom });
        }}
        onBlur={onLeave}
      >
        <circle className="rc-ro-hit" cx={head.x} cy={head.y} r={14} />
        <circle cx={head.x} cy={head.y} r={on ? 8 : 6.5} />
        {path.differs !== '' && <circle className="rc-ro-ring" cx={head.x} cy={head.y} r={on ? 12 : 10.5} />}
        <text x={name?.x ?? head.x + 10} y={name?.y ?? head.y + 4} textAnchor={name?.anchor}>{path.label}</text>
      </g>
    </g>
  );
}
