/** The two full-width cards of the ticker page that look back (`history.ts`). */
import { useMemo, useState } from 'react';

import { ChartBlock, Notice, Tile } from '../components';
import { CardShell } from './cards';
import { priced, type Answer, type Missing } from './data';
import { monthsOf, MONTHS, targetChart, targetsOf, type Months, type Targets } from './history';

const ACTIONS_FIRST = 8;
/** The analysts' price targets; a company without any is one line at the foot of the page. */
export function TargetCard({ d, price, ticker, nowMs }: { d: Targets | Missing; price: Answer['price']; ticker: string; nowMs: number }) {
  const [whole, setWhole] = useState(false);
  const got = d.state === 'data' ? (d as Targets) : null;
  const p = priced(price) ? price : null;
  const body = useMemo(() => (got === null || p === null ? null : targetChart(got, p)), [got, p]);
  if (d.state === 'absent') return null;
  const drawn = got === null ? null : targetsOf(got, p?.last ?? null, nowMs);
  return (
    <CardShell board="targets" name="Price targets" scope="last 12 months" footer={{ source: got?.source ?? 'Yahoo Finance, analyst actions', asof: got?.as_of ?? null, nowMs, build: 'live read' }}>
      {drawn === null ? <Notice tone="neg">{d.words}</Notice> : (
        <>
          <div className="rc-tk-four">{drawn.tiles.map(([label, value, note]) => <Tile key={label} label={label} value={value} comparison={note === '' ? undefined : note} />)}</div>
          <div className="rc-tk-targets">
            {body !== null && <ChartBlock body={body} dataAsof={p?.session ?? null} label={`${ticker} closes and price targets, 12 months`} height={280} />}
            <div>
              <table className="rc-tk-actions" aria-label="Analyst actions">
                <thead><tr><th scope="col">Date</th><th scope="col">Firm</th><th scope="col">Rating</th><th scope="col">Target</th></tr></thead>
                <tbody>
                  {drawn.rows.slice(0, whole ? undefined : ACTIONS_FIRST).map((r, i) => (
                    <tr key={i}>
                      <td>{r.day}</td>
                      <th scope="row">{r.firm}</th>
                      <td>{r.grade}{r.change !== '' && <small data-tone={r.tone}>{r.change}</small>}</td>
                      <td>{r.target}{r.prior !== '' && <small>{r.prior}</small>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {drawn.rows.length > ACTIONS_FIRST && <button type="button" className="rc-button" onClick={() => setWhole(!whole)}>{whole ? `Show the newest ${ACTIONS_FIRST}` : `Show all ${drawn.rows.length}`}</button>}
            </div>
          </div>
          {drawn.notes.map((note) => <p key={note} className="rc-tk-quiet">{note}</p>)}
        </>
      )}
    </CardShell>
  );
}

const YEARS_FIRST = 10;
/** The return of each calendar month, a year in each row. */
export function MonthCard({ d, nowMs }: { d: Months | Missing; nowMs: number }) {
  const [whole, setWhole] = useState(false);
  if (d.state === 'absent') return null;
  const got = d.state === 'data' ? (d as Months) : null;
  const drawn = got === null ? null : monthsOf(got);
  return (
    <CardShell board="months" name="Return by month" scope="every stored year" footer={{ source: got?.source ?? 'Stored daily bars', asof: got?.as_of ?? null, nowMs, build: 'live read' }}>
      {drawn === null ? <Notice tone="neg">{d.words}</Notice> : (
        <>
          <table className="rc-tk-months rc-steps" aria-label="Return by month, percent">
            <thead><tr><th scope="col">Year</th>{MONTHS.map((m) => <th key={m} scope="col">{m}</th>)}<th scope="col">Whole year</th></tr></thead>
            <tbody>
              {drawn.summary.map((r) => <tr key={r.label} data-sum><th scope="row">{r.label}</th>{r.cells.map((text, i) => <td key={MONTHS[i]}>{text}</td>)}<td /></tr>)}
              {drawn.years.slice(0, whole ? undefined : YEARS_FIRST).map((y) => (
                <tr key={y.year}><th scope="row">{y.year}</th>{y.cells.map((c, i) => <td key={MONTHS[i]} data-step={c.step === 0 ? undefined : c.step}>{c.text}</td>)}<td>{y.total}</td></tr>
              ))}
            </tbody>
          </table>
          {drawn.years.length > YEARS_FIRST && <button type="button" className="rc-button" onClick={() => setWhole(!whole)}>{whole ? `Show the newest ${YEARS_FIRST} years` : `Show all ${drawn.years.length} years`}</button>}
          <p className="rc-tk-quiet">{drawn.rule}</p>
          {drawn.notes.map((note) => <p key={note} className="rc-tk-quiet">{note}</p>)}
        </>
      )}
    </CardShell>
  );
}
