/** The big option trades of the ten sessions before one report, under "Moves around earnings" (#2963, part 5): bullish dollars up,
 * bearish dollars down, short-dated and LEAPS apart. One report at a time: a sum over reports beside their average move would read as
 * a signal, and that was never tested. */
import { useState, type PointerEvent } from 'react';

import { Legend } from '../components';
import { compact } from '../format/format';
import { dayOf, type OptionDay, type OptionDays } from './around';

const GROUPS = [['short', 'Short-dated'], ['leaps', 'LEAPS']] as const;
const [W, H, ROW, HALF] = [320, 128, 57, 19];
const dollars = (v: number) => (v === 0 ? '$0' : compact(v, '$'));

export function OptionDaysStrip({ flow, unlisted, past }: { flow: readonly OptionDays[]; unlisted: readonly string[]; past: readonly string[] }) {
  const [picked, setPicked] = useState('');
  const held = flow.filter((r) => past.includes(r.day));
  const report = held.find((r) => r.day === picked) ?? held[0];
  const missing = past.filter((day) => !held.some((r) => r.day === day)).length;
  return (
    <div className="rc-er-flow" data-rc="earnings-option-days">
      {report === undefined ? <p className="rc-er-quiet">{unread(past.length, past.filter((day) => unlisted.includes(day)).length)}</p> : (
        <>
          <label>
            Big option trades before the report of
            <select className="rc-input" value={report.day} onChange={(e) => setPicked(e.target.value)}>
              {held.map((r) => <option key={r.day} value={r.day}>{dayOf(r.day)}</option>)}
            </select>
          </label>
          <Strip key={report.day} report={report} />
          <Legend
            entries={[
              { name: 'Bullish', token: '--pos' }, { name: 'Bearish', token: '--neg' },
              ...(report.places.some((p) => p.why === '' && (p.short === null || p.leaps === null)) ? [{ name: 'Nothing counted', token: '--muted' }] : []),
              ...(report.places.some((p) => p.why !== '') ? [{ name: 'Not read', token: '--muted', strength: 0.3 }] : []),
            ]}
          />
          {missing > 0 && <p className="rc-er-quiet">{`${missing} of these ${past.length} reports ha${missing === 1 ? 's' : 've'} no option days that could be read.`}</p>}
          {report.places.every((p) => p.short === null) && <p className="rc-er-quiet">No short-dated trade was counted: nothing was large enough, or no expected move is stored for this report.</p>}
          <p className="rc-er-quiet">
            Trades of at least 10 contracts and $10,000 with a clear side. Bullish: calls bought, puts sold. Bearish: puts bought, calls
            sold. Two-leg trades count by their direction. Short-dated: up to 45 days after the report, strikes near the price. LEAPS:
            183 days or more, strikes from half to twice the price. Bought or sold is read from the quote; a second source said
            otherwise in about 1 of 4 checks.
          </p>
        </>
      )}
    </div>
  );
}

/** Why no report has option days. The stored file ends at some day: a newer report was never asked, and nothing is said of its options. */
const unread = (all: number, unlisted: number): string => (unlisted === 0 ? 'No option days could be read for these reports.'
  : unlisted === all ? 'No listed options were found before these reports.'
    : `No listed options were found before ${unlisted} of these ${all} reports. For the rest, no option days are stored.`);

function Strip({ report }: { report: OptionDays }) {
  const { places } = report;
  const [at, setAt] = useState<number | null>(null);
  const wide = W / places.length;
  const point = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    setAt(Math.min(places.length - 1, Math.max(0, Math.floor(((e.clientX - box.left) / box.width) * places.length))));
  };
  const newest = places.reduce((last, p, i) => (p.why === '' ? i : last), 0);
  const shown = places[at ?? newest];
  return (
    <figure>
      <svg
        viewBox={`0 0 ${W} ${H}`} role="img" onPointerMove={point} onPointerDown={point} onPointerLeave={() => setAt(null)}
        aria-label={`Big option trades of each session before the report of ${dayOf(report.day)}. ${places.map(said).join('. ')}.`}
      >
        {GROUPS.map(([group, name], row) => {
          const zero = 14 + row * ROW + HALF;
          // each row on its own scale, said beside it: one LEAPS trade would flatten every short-dated bar
          const most = Math.max(0, ...places.flatMap((p) => p[group] ?? []));
          return (
            <g key={group} data-group={group}>
              <text x={0} y={zero - HALF - 4} data-name="true">{name}</text>
              {most > 0 && <text x={W} y={zero - HALF - 4} textAnchor="end">{`full height ${dollars(most)}`}</text>}
              <line x1={0} x2={W} y1={zero} y2={zero} data-zero="true" />
              {places.map((p, i) => {
                const pair = p[group];
                if (p.why !== '') return <rect key={p.day} x={i * wide + 2} y={zero - HALF} width={wide - 4} height={2 * HALF} data-unread="true" />;
                if (pair === null) return <circle key={p.day} cx={(i + 0.5) * wide} cy={zero} r={2} />;
                return pair.map((v, down) => {
                  const high = v === 0 ? 0 : Math.max(1, (v / most) * HALF);
                  return <rect key={`${p.day}-${down}`} x={i * wide + 4} y={down ? zero : zero - high} width={wide - 8} height={high} data-side={down ? 'down' : 'up'} />;
                });
              })}
            </g>
          );
        })}
        {at !== null && <rect x={at * wide + 1} y={12} width={wide - 2} height={ROW + 2 * HALF + 4} data-at="true" />}
        <text x={0} y={H - 3}>{dayOf(places[0].day).slice(0, -5)}</text>
        <text x={W} y={H - 3} textAnchor="end">{dayOf(places[places.length - 1].day).slice(0, -5)}</text>
      </svg>
      <figcaption>
        <b>{dayOf(shown.day)}</b>
        {shown.why !== '' ? <span>{`Not read: ${shown.why}`}</span> : GROUPS.map(([group, name]) => <span key={group}>{`${name}: ${sides(shown[group])}`}</span>)}
      </figcaption>
    </figure>
  );
}

const sides = (pair: [number, number] | null): string => (pair === null ? 'nothing counted' : `${dollars(pair[0])} bullish, ${dollars(pair[1])} bearish`);
const said = (p: OptionDay): string => `${dayOf(p.day)}: ${p.why !== '' ? `not read, ${p.why}` : GROUPS.map(([group, name]) => `${name} ${sides(p[group])}`).join(', ')}`;
