/** The two maps v1 draws that `ChartBlock` has no shape for: the week's gamma by strike (v1's own geometry) and the closes with
 * their levels. Both are laid out in the page's own pixels, so a label is never scaled. */
import { useRef } from 'react';

import { Legend } from '../components';
import { useWidth } from '../components/width';
import { byPrice, spread, type LevelLine, type Mark, type MapChart, type WeekChart } from './data';
import { plainDays } from '../format/format';

const TOKEN: Record<Mark, string> = { '': '--muted', pos: '--pos', neg: '--neg', amber: '--amber', spot: '--data-1', flip: '--data-2' };
export const token = (tone: Mark) => TOKEN[tone];
const ink = (tone: Mark) => `var(${TOKEN[tone]})`;

const WEEK_H = 300;
export function WeekMap({ c }: { c: WeekChart }) {
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box, 600);
  const [sx, sy] = [width / c.w, WEEK_H / c.h];
  // Two labels that would meet stand on two rows, as v1's do.
  return (
    <div ref={box} data-rc="spxgamma-week">
      <svg width={width} height={WEEK_H} role="img" aria-label={c.label}>
        {c.grid.map((g) => (
          <g key={g.y}>
            <line x1={c.left * sx} x2={c.right * sx} y1={g.y * sy} y2={g.y * sy} stroke="var(--grid)" />
            <text x={c.left * sx - 6} y={g.y * sy + 4} textAnchor="end">{g.label}</text>
          </g>
        ))}
        {c.bars.map((b) => (
          <rect key={b.x} x={b.x * sx} y={b.y * sy} width={b.w * sx} height={b.h * sy} rx={1} fill={ink(b.tone)}>
            <title>{b.title}</title>
          </rect>
        ))}
        {c.ticks.map((t) => <text key={t.x} x={t.x * sx} y={WEEK_H - 8} textAnchor="middle">{t.label}</text>)}
        {c.spot !== null && <Rule x={c.spot.x * sx} from={c.top * sy} to={c.bottom * sy} label={c.spot.label} row={16} left tone="spot" />}
        {c.flip !== null && <Rule x={c.flip.x * sx} from={c.top * sy} to={c.bottom * sy} label={c.flip.label} row={32} tone="flip" />}
      </svg>
    </div>
  );
}

function Rule({ x, from, to, label, row, left = false, tone }: { x: number; from: number; to: number; label: string; row: number; left?: boolean; tone: Mark }) {
  return (
    <>
      <line x1={x} x2={x} y1={from} y2={to} stroke={ink(tone)} strokeWidth={2} strokeDasharray={left ? '4 3' : undefined} />
      <text x={x + (left ? -4 : 4)} y={row} textAnchor={left ? 'end' : 'start'} style={{ fill: ink(tone) }}>{label}</text>
    </>
  );
}

/** The letters of 11 px text, a little over. */
const LETTER = 6.2;
/** The levels on one line in price order with spot on it (#3265), red below the flip and green above it as Earnings Radar draws
 * them; names that would meet stand apart, each tied to its place on the line. */
export function PriceLine({ c }: { c: LevelLine }) {
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box, 1000);
  const levels = byPrice(c.rows);
  const missing = c.rows.filter((r) => r.at === null);
  const spots = c.spot === null ? [] : [c.spot];
  const all = [...levels.map((l) => l.at), ...spots];
  const wide = LETTER * Math.max(0, ...levels.map((l) => Math.max(l.name.length, l.note.length))) + 12;
  const [lo, hi] = [Math.min(...all), Math.max(...all)];
  const [x0, x1] = [wide / 2, width - wide / 2];
  const x = (v: number) => (hi === lo ? width / 2 : x0 + ((v - lo) / (hi - lo)) * (x1 - x0));
  const names = spread(levels.map((l) => x(l.at)), wide, x0, x1);
  const flip = c.flip === null ? null : x(c.flip);
  return (
    <div ref={box} data-rc="spxgamma-line">
      {levels.length > 0 && (
        <svg width={width} height={98} role="img" aria-label={`From the lowest price up: ${[...levels.map((l) => ({ v: l.at, t: `${l.name} ${l.value}` })), ...spots.map((v) => ({ v, t: `spot ${say(v)}` }))].sort((a, b) => a.v - b.v).map((l) => l.t).join(', ')}`}>
          <rect x={0} width={width} y={28} height={6} rx={3} fill="var(--grid)" />
          {flip !== null && <rect x={0} width={flip} y={28} height={6} rx={3} fill={ink('neg')} opacity={0.3} />}
          {flip !== null && <rect x={flip} width={Math.max(0, width - flip)} y={28} height={6} rx={3} fill={ink('pos')} opacity={0.3} />}
          {levels.map((l, i) => (
            <g key={l.name} data-at={l.at}>
              <path d={`M${x(l.at)} 24V38L${names[i]} 48`} fill="none" stroke="var(--muted)" strokeWidth={1.5} />
              <text x={names[i]} y={60} textAnchor="middle">{l.name}</text>
              <text className="rc-spx-at" x={names[i]} y={78} textAnchor="middle">{l.value}</text>
              <text x={names[i]} y={93} textAnchor="middle">{l.note}</text>
            </g>
          ))}
          {spots.map((v) => (
            <g key="spot">
              <circle cx={x(v)} cy={31} r={6} fill={ink('spot')} stroke="var(--card)" strokeWidth={2} />
              <text x={Math.min(Math.max(x(v), 34), width - 34)} y={14} textAnchor="middle" style={{ fill: ink('spot') }}>{`spot ${say(v)}`}</text>
            </g>
          ))}
        </svg>
      )}
      {missing.length > 0 && <p className="rc-spx-quiet">{missing.map((r) => `${r.label} ${r.value}`).join(' · ')}</p>}
    </div>
  );
}

const H = 460;
const PAD = { top: 12, bottom: 28, left: 52 };
const LINES = 6;
const strength = (z: MapChart['zones'][number]) => (z.back !== null ? 0.16 : /flip/.test(z.name) ? 0.08 : 0.2);
const say = (v: number) => Math.round(v).toLocaleString('en-US');

/** Round values between `lo` and `hi`, at most eight of them. */
export function roundSteps(lo: number, hi: number): number[] {
  const step = [5, 10, 25, 50, 100, 250, 500].find((s) => (hi - lo) / s <= 8) ?? 1000;
  const first = Math.ceil(lo / step) * step;
  return Array.from({ length: Math.floor((hi - first) / step) + 1 }, (_, i) => first + i * step);
}

export function LevelMap({ c }: { c: MapChart }) {
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box, 1000);
  // Room for the longest label, 11 px text at about 6.4 px a letter; the levels v1 puts on one line can name three.
  const right = Math.min(width / 2, 30 + 6.4 * Math.max(16, ...c.levels.map((l) => l.label.length + 6)));
  const [x0, x1] = [PAD.left, width - right];
  const x = (i: number) => x0 + (i / Math.max(1, c.dates.length - 1)) * (x1 - x0);
  const y = (v: number) => PAD.top + ((c.hi - v) / (c.hi - c.lo)) * (H - PAD.top - PAD.bottom);
  const drawn = c.closes.flatMap((v, i) => (v === null ? [] : [{ i, v }]));
  const from = Math.max(0, c.dates.length - LINES);
  const labels = spread(c.levels.map((l) => y(l.value)), 15, PAD.top + 6, H - PAD.bottom);
  const steps = roundSteps(c.lo, c.hi);
  const every = Math.max(1, Math.ceil(c.dates.length / Math.max(2, Math.floor((x1 - x0) / 90))));
  const last = drawn.at(-1);
  return (
    <div className="rc-chart" ref={box} data-rc="spxgamma-map">
      <p className="rc-spx-quiet">{c.lines[0]}</p>
      <svg width={width} height={H} role="img" aria-label={`${c.title}: ${c.levels.map((l) => `${l.label} ${say(l.value)}`).join(', ')}`}>
        {c.zones.map((z) => {
          const left = z.back === null ? x0 : x(Math.max(0, c.dates.length - z.back));
          return <rect key={z.name} x={left} width={Math.max(0, x1 - left)} y={y(z.hi)} height={Math.max(0, y(z.lo) - y(z.hi))} fill={ink(z.tone)} opacity={strength(z)} />;
        })}
        {steps.map((v) => (
          <g key={v}>
            <line x1={x0} x2={x1} y1={y(v)} y2={y(v)} stroke="var(--grid)" />
            <text x={x0 - 6} y={y(v) + 4} textAnchor="end">{say(v)}</text>
          </g>
        ))}
        {c.dates.map((d, i) => i % every === 0 && <text key={d} x={x(i)} y={H - 8} textAnchor={i === 0 ? 'start' : 'middle'}>{plainDays(d).slice(0, -5)}</text>)}
        <polyline points={drawn.map((p) => `${x(p.i)},${y(p.v)}`).join(' ')} fill="none" stroke={ink('spot')} strokeWidth={1.6} />
        {drawn.map((p) => (
          <circle key={p.i} cx={x(p.i)} cy={y(p.v)} r={2.5} fill={ink('spot')}>
            <title>{`${plainDays(c.dates[p.i])}: ${p.v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`}</title>
          </circle>
        ))}
        {c.levels.map((l, i) => {
          const tone: Mark = /Gamma Flip \(all/.test(l.label) ? 'flip' : '';
          return (
            <g key={l.label}>
              <line x1={x(from)} x2={x1} y1={y(l.value)} y2={y(l.value)} stroke={ink(tone)} strokeWidth={tone === 'flip' ? 2 : 1.2} strokeDasharray={tone === 'flip' ? undefined : '5 4'} />
              <line x1={x1} x2={x1 + 10} y1={y(l.value)} y2={labels[i]} stroke={ink(tone)} strokeWidth={1} />
              <text x={x1 + 14} y={labels[i] + 4} style={{ fill: 'var(--fg)' }}>
                <tspan fontWeight={600}>{l.label}</tspan> {say(l.value)}
              </text>
            </g>
          );
        })}
      </svg>
      <Legend
        entries={[
          { name: 'SPX close', token: TOKEN.spot, value: last === undefined ? undefined : say(last.v) },
          ...c.zones.map((z) => ({ name: z.name, token: TOKEN[z.tone], value: z.said, strength: strength(z) * 3 })),
        ]}
      />
      <p className="rc-chart-method" data-rc="chart-method">{`${c.title}. ${c.lines[1] ?? ''}`}</p>
    </div>
  );
}
