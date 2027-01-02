/** The stored statements of the company as charts, over the models (#3543). */
import { useMemo, useState } from 'react';

import { ChartBlock } from '../components';
import { SegmentedControl } from '../components/primitives';
import { statementChart, statementTable, type History, type Statements } from './data';

const VIEWS = { Annual: 'annual', Quarterly: 'quarterly' } as const;
type View = keyof typeof VIEWS;

export function StatementCharts({ d, ticker }: { d: History; ticker: string }) {
  const [asked, setAsked] = useState<View>('Annual');
  const held = (Object.keys(VIEWS) as View[]).filter((v) => d[VIEWS[v]] !== null);
  if (held.length === 0) return null;
  const view = held.includes(asked) ? asked : held[0];
  return (
    <section className="rc-fin-panel" data-rc="financials-history">
      <header>
        <h2>Statements</h2>
        <SegmentedControl label="Period" options={held} selected={view} onSelect={(v) => setAsked(v as View)} />
      </header>
      <Charts key={view} d={d[VIEWS[view]] as Statements} ticker={ticker} />
    </section>
  );
}

function Charts({ d, ticker }: { d: Statements; ticker: string }) {
  const charts = useMemo(() => d.charts.map((c) => ({ c, body: statementChart(d, c) })), [d]);
  const table = useMemo(() => statementTable(d), [d]);
  const { bridge } = d;
  return (
    <>
      {d.lead !== null && <p className="rc-fin-lead">{d.lead}</p>}
      <div className="rc-fin-blocks">
        {charts.map(({ c, body }) => (
          <div key={c.key}>
            <h3>{c.title} <span>{c.unit === 'usd' ? 'US dollars' : '% of revenue'}</span></h3>
            <ChartBlock body={body} dataAsof={null} label={`${ticker}: ${c.title}`} height={200} />
          </div>
        ))}
        {bridge !== null && (
          <div data-wide>
            <h3>{bridge.title}</h3>
            <table className="rc-fin-bridge">
              <thead><tr><th scope="col">Line</th><th scope="col" aria-hidden="true" /><th scope="col">Amount</th><th scope="col">Of revenue</th></tr></thead>
              <tbody>
                {bridge.rows.map((r) => (
                  <tr key={r.label} data-whole={r.whole || undefined}>
                    <th scope="row">{r.label}</th>
                    <td aria-hidden="true">
                      {bridge.zero > 0 && <b style={{ left: `${bridge.zero * 100}%` }} />}
                      <i data-step={r.whole ? undefined : r.to < r.from ? 'down' : 'up'} style={{ left: `${Math.min(r.from, r.to) * 100}%`, width: `${Math.abs(r.to - r.from) * 100}%` }} />
                    </td>
                    <td>{r.text}</td>
                    <td>{r.share}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {d.notes.map((note) => <p key={note} className="rc-fin-quiet">{note}</p>)}
      <details className="rc-fin-help">
        <summary>Every figure as a table, dollars in millions</summary>
        <table className="rc-fin-table" data-wrap aria-label="Every figure of the charts">
          <thead><tr><th scope="col">Period</th>{table.head.map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
          <tbody>{table.rows.map(([label, ...cells]) => <tr key={label}><th scope="row">{label}</th>{cells.map((text, i) => <td key={table.head[i]}>{text}</td>)}</tr>)}</tbody>
        </table>
      </details>
    </>
  );
}
