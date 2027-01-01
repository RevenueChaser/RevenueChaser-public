/** The price from four weeks before to four weeks after each of the last reports, their average, the coming report's own line and
 * the move the options price for it (C47). Read from the stores when a name is opened; past moves only, and no score reads them. */
import { useEffect, useState, type PointerEvent } from 'react';

import { readLive } from '../board/live';
import { Legend, SegmentedControl } from '../components';
import {
  dayOf, drawn, epsWords, lastOf, pathOf, percent, points, rowNotes, scale, toneOf, whenOf, type Around as Answer, type Basis, type Line,
} from './around';
import type { Window } from './data';
import { OptionDaysStrip } from './OptionDays';

const OWN = 'Own';
const SECTOR = 'vs sector';

/** `turn` changes when the board was read again: the lines then come again too. */
export function Around({ ticker, window, turn }: { ticker: string; window: Window; turn: unknown }) {
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [failed, setFailed] = useState('');
  useEffect(() => {
    let live = true;
    setFailed('');
    readLive<Answer>(`earnings/v2/around?ticker=${encodeURIComponent(ticker)}`)
      .then((a) => live && setAnswer(a))
      .catch((e: unknown) => live && setFailed(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [ticker, turn]);
  return (
    <div className="rc-er-around" data-rc="earnings-around">
      <h4>Moves around earnings</h4>
      {failed !== '' ? (
        <p className="rc-er-quiet">{`Moves around earnings could not be read: ${failed}.`}</p>
      ) : answer === null ? (
        <p className="rc-er-quiet">Reading the stored prices…</p>
      ) : answer.reports.length === 0 ? (
        <p className="rc-er-quiet">{answer.none}</p>
      ) : (
        <Panel a={answer} window={window} />
      )}
    </div>
  );
}

function Panel({ a, window }: { a: Answer; window: Window }) {
  const [picked, setBasis] = useState<Basis>('own');
  const [split, setSplit] = useState(false);
  const basis = a.sector === null ? 'own' : picked;
  const d = drawn(a, window, basis, split);
  const short = d.means.filter((m) => m.line === null);
  const averaged = d.past.filter((r) => r.counts && r[basis] !== null && r[basis].line !== null);
  const met = averaged.filter((r) => r.eps !== null && r.eps === r.est).length;
  const wide = averaged.filter((r) => !r.known).length;
  const least = split ? a.side_needs : a.needs;
  const count = (n: number) => `${n} report${n === 1 ? '' : 's'}`;
  return (
    <>
      <div className="rc-er-around-tools">
        <SegmentedControl
          label="Move" options={[OWN, SECTOR]} selected={basis === 'own' ? OWN : SECTOR} onSelect={(v) => setBasis(v === OWN ? 'own' : 'rel')}
          off={a.sector === null ? { [SECTOR]: 'No sector fund can be read for this company.' } : {}}
        />
        <SegmentedControl label="Average" options={['All', 'Beat or not']} selected={split ? 'Beat or not' : 'All'} onSelect={(v) => setSplit(v !== 'All')} />
      </div>
      <Chart a={a} d={d} basis={basis} />
      <Legend
        entries={[
          ...d.means.filter((m) => m.line !== null).map((m) => ({ name: m.name, token: m.token, value: `${count(m.n)}${m.key === 'not' && met > 0 ? `, ${met} met` : ''}` })),
          ...(d.lead.line === null ? [] : [{ name: d.lead.name, token: '--bright' }]),
          ...(d.others.length === 0 ? [] : [{ name: 'Each past report', token: '--muted', strength: 0.5 }]),
          ...(basis === 'own' && a.implied !== null ? [{ name: `Options priced ±${(a.implied.pct * 100).toFixed(1)}%`, token: '--data-2', strength: 0.5 }] : []),
        ]}
      />
      {wide > 0 && <p className="rc-er-quiet" data-tone="amber">{`Hour not known for ${wide} of ${count(averaged.length)}: their +1d holds two sessions, the report day and the next.`}</p>}
      {d.averages.mean[a.before.length] !== null && <p>{sentence(a, d, basis)}</p>}
      {short.map((m) => <p key={m.key} className="rc-er-quiet">{`${m.name}: ${count(m.n)}, an average needs ${least}.`}</p>)}
      {a.why !== '' && <p className="rc-er-quiet">{a.why}</p>}
      {a.flow !== null && (a.flow.failed
        ? <p className="rc-er-quiet">The option days could not be read. Refresh the board to try again.</p>
        : <OptionDaysStrip flow={a.flow.reports} unlisted={a.flow.unlisted === true} past={d.past.map((r) => r.day)} />)}
      <Table a={a} d={d} basis={basis} />
      <p className="rc-er-quiet">
        {basis === 'rel' && a.sector !== null && `The company's move minus the move of ${a.sector.fund} (${a.sector.name}) over the same days. `}
        Each line starts at 0 four weeks before its report. Splits are taken out, dividends are not.
        {a.asof !== null && ` Prices to ${dayOf(a.asof)}.`}
        {basis === 'own' && a.implied !== null && ' The shaded move is for the report alone, as far down as up.'}
      </p>
      <p className="rc-er-quiet">Past moves only. No weight in the score.</p>
    </>
  );
}

type Drawn = ReturnType<typeof drawn>;

/** The table's first and last figure after the report, in words. */
function sentence(a: Answer, d: Drawn, basis: Basis): string {
  const { mean, rose } = d.averages;
  const said = ([['one day', a.before.length], ['four weeks', mean.length - 1]] as const)
    .flatMap(([when, i]) => (mean[i] === null ? [] : [`${when} later ${rose[i][0]} of ${rose[i][1]} stood higher, ${percent(mean[i])} on average`]));
  return `${basis === 'own' ? 'After the report' : 'Against the sector after the report'}: ${said.join('; ')}.`;
}

const [W, H, LEFT, RIGHT, TOP, FOOT] = [320, 200, 42, 48, 14, 18];

function Chart({ a, d, basis }: { a: Answer; d: Drawn; basis: Basis }) {
  const [at, setAt] = useState<number | null>(null);
  const zero = a.days.indexOf(0);
  const end = a.days.length - 1;
  const priced = basis === 'own' ? a.implied : null;
  const lines = [...d.others, d.lead.line, ...d.means.map((m) => m.line)].filter((l): l is Line => l !== null);
  if (lines.length === 0) return <p className="rc-er-quiet">No line can be drawn: the stored prices do not reach four weeks before a report.</p>;
  const { lo, hi, ticks } = scale([...lines.flat().filter((v): v is number => v !== null), ...(priced === null ? [] : [priced.up, priced.down])]);
  const x = (i: number) => LEFT + (i / end) * (W - LEFT - RIGHT);
  const y = (v: number) => TOP + ((hi - v) / (hi - lo)) * (H - TOP - FOOT);
  const path = (line: Line, from?: number, to?: number) => pathOf(line, x, y, from, to);
  const point = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const i = Math.round((((e.clientX - box.left) / box.width) * W - LEFT) / ((W - LEFT - RIGHT) / end));
    setAt(Math.min(end, Math.max(0, i)));
  };
  const labels = apart(d.means.flatMap((m) => {
    const last = m.line === null ? -1 : lastOf(m.line);
    return m.line === null || last < 0 ? [] : [{ key: m.key, x: x(last) + 4, y: y(m.line[last] as number) + 4, said: percent(m.line[last]) }];
  }));
  const shown = at ?? end;
  const said = [...d.means.filter((m) => m.line !== null).map((m) => ({ name: m.name, line: m.line as Line })), ...(d.lead.line === null ? [] : [{ name: d.lead.name.replace(/,.*/, ''), line: d.lead.line }])];
  // the priced move is told from the last untouched close, or the newest one while the report is still to come
  const level = priced === null ? 0 : (1 + priced.up) / (1 + priced.pct) - 1;
  return (
    <figure>
      <svg
        viewBox={`0 0 ${W} ${H}`} role="img" onPointerMove={point} onPointerDown={point} onPointerLeave={() => setAt(null)}
        aria-label={`Price from four weeks before to four weeks after ${d.past.length} reports. ${d.means.map((m) => `${m.name}: ${m.line === null ? 'no average' : percent(m.line[end])}`).join('. ')}.`}
      >
        {ticks.map((v) => (
          <g key={v}>
            <line x1={LEFT} x2={x(end)} y1={y(v)} y2={y(v)} data-zero={v === 0 || undefined} />
            <text x={LEFT - 5} y={y(v) + 4} textAnchor="end">{`${v > 0 ? '+' : ''}${Number((v * 100).toFixed(1))}%`}</text>
          </g>
        ))}
        {[-20, -10, 10, 20].map((n) => <text key={n} x={x(a.days.indexOf(n))} y={H - 4} textAnchor="middle">{column(n)}</text>)}
        <text x={x(zero)} y={H - 4} textAnchor="middle">Report</text>
        {priced !== null && (
          <g data-priced="true">
            <polygon points={`${x(zero)},${y(level)} ${x(zero + 1)},${y(priced.up)} ${x(end)},${y(priced.up)} ${x(end)},${y(priced.down)} ${x(zero + 1)},${y(priced.down)}`} />
            {[priced.up, priced.down].map((v) => <path key={v} d={`M${x(zero)} ${y(level)}L${x(zero + 1)} ${y(v)}L${x(end)} ${y(v)}`} />)}
          </g>
        )}
        <line x1={x(zero)} x2={x(zero)} y1={TOP} y2={H - FOOT} data-report="true" />
        {d.others.map((line, i) => <path key={i} d={path(line)} data-line="past" />)}
        {d.means.map((m) => m.line !== null && (
          <g key={m.key} data-line={m.key}>
            <path d={path(m.line, 0, m.partial === null ? end : m.partial - 1)} />
            {m.partial !== null && <path d={path(m.line, m.partial - 1)} data-partial="true" />}
          </g>
        ))}
        {d.lead.line !== null && <path d={path(d.lead.line)} data-line="lead" />}
        {labels.map((l) => <text key={l.key} x={l.x} y={l.y} data-end="true">{l.said}</text>)}
        {at !== null && <line x1={x(at)} x2={x(at)} y1={TOP} y2={H - FOOT} data-at="true" />}
      </svg>
      <figcaption>
        <b>{`Since the start · ${whenOf(a.days[shown])}`}</b>
        {said.filter((s) => s.line[shown] !== null).map((s) => <span key={s.name}>{`${s.name} ${percent(s.line[shown])}`}</span>)}
      </figcaption>
    </figure>
  );
}

/** Two end figures closer than a line of text are moved away from each other. */
function apart<T extends { y: number }>(labels: T[]): T[] {
  const [a, b] = labels;
  if (b === undefined || Math.abs(a.y - b.y) >= 12) return labels;
  const [middle, up] = [(a.y + b.y) / 2, a.y <= b.y ? -6 : 6];
  return [{ ...a, y: middle + up }, { ...b, y: middle - up }];
}

const column = (n: number) => `${n < 0 ? '-' : '+'}${n === 1 ? '1d' : `${Math.abs(n) / 5}w`}`;

function Table({ a, d, basis }: { a: Answer; d: Drawn; basis: Basis }) {
  const columns = [...a.before, ...a.after];
  const missing = columns.map(() => null);
  const figures = (line: Line) => line.map((v, i) => <td key={i} data-tone={toneOf(v)} data-after={i === a.before.length || undefined}>{points(v)}</td>);
  return (
    <table className="rc-er-table" aria-label="Moves around each report">
      {d.past.slice(0, -1).some((r) => r.cut) && <caption>Below the amber line the EPS numbers are of another kind than above it.</caption>}
      <thead>
        <tr>
          <th colSpan={a.before.length} scope="colgroup">% to the report</th>
          <th colSpan={a.after.length} scope="colgroup" data-after="true">% since the report</th>
        </tr>
        <tr>{columns.map((n) => <th key={n} scope="col" data-after={n === a.after[0] || undefined}>{column(n)}</th>)}</tr>
      </thead>
      <tbody data-sum="true">
        <tr><th colSpan={columns.length} scope="rowgroup">{`Average of ${d.averages.all.n}, and how many ${basis === 'own' ? 'rose' : 'did better'}`}</th></tr>
        <tr>{figures(d.averages.mean)}</tr>
        <tr>{d.averages.rose.map(([up, n], i) => <td key={i} data-after={i === a.before.length || undefined}><small>{n === 0 ? '—' : `${up} of ${n}`}</small></td>)}</tr>
      </tbody>
      {d.past.map((r, i) => (
        <tbody key={r.day} data-cut={(r.cut && i < d.past.length - 1) || undefined}>
          <tr>
            <th colSpan={columns.length} scope="rowgroup">
              {`${dayOf(r.day)} · `}
              <i data-tone={r.beat === true ? 'pos' : r.beat === false && r.eps !== r.est ? 'neg' : undefined}>{epsWords(r)}</i>
              {rowNotes(r).map((n) => <small key={n}>{n}</small>)}
            </th>
          </tr>
          <tr>{figures(r[basis]?.moves ?? missing)}</tr>
        </tbody>
      ))}
    </table>
  );
}
