/** One name of the Earnings Radar, opened beside the table: v1's drawer. The rule behind the action, the market structure,
 * the reported quarters, and every column of the table with the words v1 shows under the pointer. */
import type { ReactNode } from 'react';

import type { ChartBody } from '../board/envelope';
import { ChartBlock, Legend, SegmentedControl, SymbolTile } from '../components';
import { Around } from './Around';
import { CellView } from './Cells';
import { reach, reportOf, ticks, type Card, type Column, type Name, type Page, type Quarter, type Window } from './data';
import { told } from './words';

type Props = { d: Page; name: Name; window: Window; onWindow: (w: Window) => void; lists: (t: string) => number; onLists: (t: string) => void };

export function NameRail({ d, name, window, onWindow, lists, onLists }: Props) {
  const { card, cells } = name;
  const report = reportOf(name);
  return (
    <div className="rc-er-rail" data-rc="earnings-rail">
      <header>
        <SymbolTile ticker={name.ticker} lists={lists(name.ticker)} onOpen={() => onLists(name.ticker)} />
        <p>{`${name.name} · ${[cells.price?.t ?? '—', cells.price?.sub].filter(Boolean).join(' ')} · ${report.day} · ${report.by}`}</p>
      </header>
      <Part title="Decision — which rule produced this action">
        <ul className="rc-er-tiles">
          {card.tiles.map((t) => (
            <li key={t.label}>
              <small>{t.label}</small>
              <b data-tone={t.tone}>{t.value}</b>
              <small>{t.note}</small>
            </li>
          ))}
        </ul>
        <ul className="rc-er-rules">
          {card.rules.map((r) => (
            <li key={r.rule} data-tone={r.tone || undefined}>
              <b>{r.rule}</b>
              <span>
                {r.tone !== '' && <i data-tone={r.tone}>{r.tone === 'pos' ? '✓ ' : '✗ '}</i>}
                {r.why}
                {r.role !== '' && <small>{r.role}</small>}
              </span>
            </li>
          ))}
        </ul>
        <details>
          <summary>Show radar</summary>
          <RuleRadar axes={card.radar} />
        </details>
      </Part>
      <Part title="Market structure">
        {card.structure.length === 0 ? (
          <p className="rc-er-quiet">No structure data.</p>
        ) : (
          <dl className="rc-er-pairs">
            {card.structure.map((r) => (
              <div key={r.k}>
                <dt>{r.k}</dt>
                <dd data-tone={r.tone}>{r.v}</dd>
              </div>
            ))}
          </dl>
        )}
      </Part>
      <Part title="Charts" tool={<SegmentedControl label="History" options={['4Q', '8Q']} selected={`${window}Q`} onSelect={(v) => onWindow(v === '4Q' ? '4' : '8')} />}>
        <Around ticker={name.ticker} window={window} turn={d} />
        <Charts card={card} window={window} />
      </Part>
      <Part title="All columns">
        <Columns d={d} name={name} />
      </Part>
    </div>
  );
}

function Part({ title, tool, children }: { title: string; tool?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title}>
      <h3>
        {title}
        {tool}
      </h3>
      {children}
    </section>
  );
}

const SIZE = 200;
/** An axis per rule that returned data: the middle is -100, the ring half way out 0, the edge +100. The rules above carry the
 * same numbers as text. */
export function RuleRadar({ axes }: { axes: Card['radar'] }) {
  if (axes.length === 0) return <p className="rc-er-quiet">no rule data</p>;
  const [c, r] = [SIZE / 2, 68];
  const at = (i: number, v: number) => {
    const a = -Math.PI / 2 + (i * 2 * Math.PI) / axes.length;
    return [c + r * (0.5 + 0.5 * v) * Math.cos(a), c + r * (0.5 + 0.5 * v) * Math.sin(a)] as const;
  };
  return (
    <>
      <svg className="rc-er-radar" viewBox={`-80 0 ${SIZE + 160} ${SIZE}`} role="img" aria-label={axes.map((a) => a.label).join(', ')}>
        {[0.25, 0.5, 0.75, 1].map((f) => <circle key={f} cx={c} cy={c} r={r * f} data-zero={f === 0.5 || undefined} />)}
        {axes.map((a, i) => <line key={a.label} x1={c} y1={c} x2={at(i, 1)[0]} y2={at(i, 1)[1]} />)}
        <polygon points={axes.map((a, i) => at(i, a.v).join(',')).join(' ')} />
        {axes.map((a, i) => {
          const [x, y] = at(i, 1.25);
          return (
            <g key={a.label}>
              <circle cx={at(i, a.v)[0]} cy={at(i, a.v)[1]} r="3" data-tone={a.v > 0 ? 'pos' : a.v < 0 ? 'neg' : 'muted'} />
              <text x={x} y={y + 4} textAnchor={x < c - 8 ? 'end' : x > c + 8 ? 'start' : 'middle'}>{a.label}</text>
            </g>
          );
        })}
      </svg>
      <p className="rc-er-quiet">center = negative · middle ring = neutral · outer = positive</p>
    </>
  );
}

const Said = ({ figures }: { figures: Array<[string, string]> }) => (
  <p className="rc-er-figures">
    {figures.map(([k, v]) => (
      <span key={k}>
        <b>{k}:</b> {v}
      </span>
    ))}
  </p>
);

function Charts({ card, window }: { card: Card; window: Window }) {
  const quarters = card.quarters.slice(-Number(window));
  const figures = card.figures[window];
  const chart = (yLabel: string, method: string, series: Array<[string, Array<number | null>]>, more: Partial<ChartBody>): ChartBody => ({
    kind: 'chart', xKind: 'value', yLabel, method, t: quarters.map((_, i) => i), categories: quarters.map((q) => q.q),
    series: series.map(([name, c]) => ({ name, c, ...(more.mark === 'bars' ? {} : { mark: name === 'Consensus' ? ('levels' as const) : ('points' as const) }) })), ...more,
  });
  const estimated = quarters.some((q) => q.revenue_est !== null);
  const revenues = quarters.filter((q) => q.revenue_actual !== null).length;
  const none = <p className="rc-er-quiet">No completed earnings history.</p>;
  return (
    <>
      <h4>Revenue</h4>
      {figures.revenue.length === 0 && card.noRevenue !== undefined ? (
        <p className="rc-er-quiet">{card.noRevenue}</p>
      ) : figures.revenue.length === 0 ? (
        <>
          <p className="rc-er-quiet">No revenue data available.</p>
          <p className="rc-er-quiet">Actual revenue only — no consensus data available.</p>
        </>
      ) : (
        <>
          {revenues === 1 && !estimated ? <p className="rc-er-quiet">Revenue is stored for one quarter only: no chart.</p> : <ChartBlock
            label="Revenue by quarter" height={150} dataAsof={null}
            body={chart('Revenue ($)', 'Reported revenue of each quarter.', [['Actual', quarters.map((q) => q.revenue_actual)], ...(estimated ? [['Consensus', quarters.map((q) => q.revenue_est)] as [string, Array<number | null>]] : [])], { mark: 'bars', compactTicks: true, legend: 'names' })}
          />}
          <Said figures={figures.revenue} />
        </>
      )}
      <h4>EPS</h4>
      {quarters.length === 0 ? none : (
        <ChartBlock
          label="EPS against consensus by quarter" height={150} dataAsof={null}
          body={chart('EPS ($)', 'Reported EPS of each quarter against the consensus before it.', [['Actual', quarters.map((q) => q.eps_actual)], ['Consensus', quarters.map((q) => q.eps_est)]], { legend: 'last' })}
        />
      )}
      <Said figures={figures.eps} />
      <h4>Report move (%)</h4>
      {quarters.length === 0 ? none : <MoveChart quarters={quarters} />}
      <Said figures={figures.move} />
      {quarters.length > 0 && <table className="rc-er-table">
        <thead>
          <tr>{['Quarter', 'EPS / est', 'Surprise', 'Move / implied', 'Revenue'].map((h) => <th key={h} scope="col">{h}</th>)}</tr>
        </thead>
        <tbody>
          {[...quarters].reverse().map((q, i) => (
            <tr key={i}>
              <th scope="row">
                {q.q}
                <small>{told(q.date)}</small>
              </th>
              <td>
                {q.words.eps}
                <small>{q.words.est}</small>
              </td>
              <td data-tone={q.eps_actual === null || q.eps_est === null || q.eps_actual === q.eps_est ? undefined : q.eps_actual > q.eps_est ? 'pos' : 'neg'}>{q.words.surprise}</td>
              <td>
                <span data-tone={q.actual === null || q.actual === 0 ? undefined : q.actual > 0 ? 'pos' : 'neg'}>{whole(q.words.actual)}</span>
                <small>{q.words.implied}</small>
              </td>
              <td>{q.words.revenue}</td>
            </tr>
          ))}
        </tbody>
      </table>}
    </>
  );
}

/** "+4.2% (two-day)": the line breaks between the two, never inside one (#2852). */
const whole = (words: string) => words.split(' ').flatMap((w, i) => [i === 0 ? '' : ' ', <i key={i}>{w}</i>]);

const [W, H, LEFT, TOP, FOOT] = [320, 140, 40, 8, 18];
/** The move on the report's day against the move the options implied before it: a dot on a dashed ± band, ringed where the move
 * was larger. */
export function MoveChart({ quarters }: { quarters: readonly Quarter[] }) {
  const max = reach(quarters);
  const high = H - TOP - FOOT;
  const y = (v: number) => TOP + high / 2 - (v / max) * (high / 2);
  const wide = (W - LEFT - 4) / quarters.length;
  return (
    <figure className="rc-er-move">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={quarters.map((q) => `${q.q}: actual ${q.words.actual}, implied ${q.words.implied}`).join('; ')}>
        {ticks(max).map((v) => (
          <g key={v}>
            <line x1={LEFT} x2={W - 4} y1={y(v)} y2={y(v)} data-zero={v === 0 || undefined} />
            <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">{`${v > 0 ? '+' : ''}${v.toFixed(0)}%`}</text>
          </g>
        ))}
        {quarters.map((q, i) => {
          const x = LEFT + (i + 0.5) * wide;
          const over = q.actual !== null && q.implied !== null && Math.abs(q.actual) > Math.abs(q.implied);
          const tone = q.actual === null || q.actual === 0 ? 'muted' : q.actual > 0 ? 'pos' : 'neg';
          return (
            <g key={i}>
              {q.implied !== null && <rect x={x - 7} width="14" y={y(q.implied)} height={y(-q.implied) - y(q.implied)} rx="7" />}
              {q.actual !== null && <circle cx={x} cy={y(q.actual)} r="3.5" data-tone={tone} />}
              {over && <circle cx={x} cy={y(q.actual as number)} r="6" data-tone={tone} data-ring="true" />}
              {(quarters.length <= 4 || i % 2 === 0) && <text x={x} y={H - 4} textAnchor="middle">{q.q}</text>}
            </g>
          );
        })}
      </svg>
      <Legend entries={[{ name: 'Actual, up', token: '--pos' }, { name: 'Actual, down', token: '--neg' }, { name: 'Implied ± (dashed)', token: '--muted' }]} />
      <p className="rc-er-quiet">A ring: the actual move exceeded the implied one.</p>
    </figure>
  );
}

function Columns({ d, name }: { d: Page; name: Name }) {
  const inGroup = (group: string): Column[] => (d.columns ?? []).filter((c) => c.group === group);
  return (
    <>
      {Object.entries(d.groups ?? {}).map(([group, title]) => (
        <div key={group}>
          <h4>{title}</h4>
          <dl className="rc-er-pairs">
            {inGroup(group).map((c) => {
              const cell = name.cells[c.id];
              return (
                <div key={c.id}>
                  <dt>{c.label}</dt>
                  <dd>
                    <CellView cell={cell} />
                    {tipsOf(name, c.id).map((t) => <small key={t} className="rc-er-tip">{t}</small>)}
                  </dd>
                </div>
              );
            })}
          </dl>
        </div>
      ))}
    </>
  );
}

/** What v1 shows under the pointer on a cell and on its parts, once each. */
export function tipsOf(name: Name, id: string): string[] {
  const cell = name.cells[id];
  const parts = [cell, ...(cell.marks ?? []), ...(cell.bars ?? []), ...(cell.chips ?? []), ...(cell.levels ?? [])];
  return [...new Set(parts.flatMap((p) => (p.tip ? [p.tip] : [])))];
}
