/** One row of the SEC 13F board opened: v1's detail panel, its chart window and its list of filer breaks. */
import { useMemo, useState } from 'react';

import { ChartBlock, Dialog, Notice, SymbolTile } from '../components';
import { panelsOf, quarterLines, statsOf, type Detail, type FullRow, type Head } from './data';
import { Extras, List, Section } from './Extras';
import type { DetailState } from './load';

export const BREAKS_NOTE = "These filers are left out of the flow. Newest first; shares on today's basis.";

/** The quarters whose filer flow breaks, each with its lines and the largest filers under them. */
export function Breaks({ breaks }: { breaks: FullRow[4] }) {
  return (
    <ol className="rc-13f-breaks">
      {breaks.map(([quarter, lines]) => (
        <li key={quarter}>
          <b>{quarter}</b>
          <ul>
            {lines.map(([line, filers]) => (
              <li key={line}>
                {line}
                {filers.length > 0 && <ul>{filers.map((f) => <li key={f}>{f}</li>)}</ul>}
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ol>
  );
}

/** What stands in place of a detail that is not there. */
export function NotReady({ ticker, got, onRetry }: { ticker: string; got: Exclude<DetailState, { status: 'ready' }>; onRetry: () => void }) {
  if (got.status === 'loading') return <p className="rc-13f-quiet" role="status">{`Loading ${ticker}…`}</p>;
  if (got.status === 'none') return <Notice>{`${ticker} is not on this board: no 13F filer reported it.`}</Notice>;
  return (
    <Notice tone="neg">
      {`${ticker} did not load (${got.detail}). `}
      <button type="button" className="rc-button" onClick={onRetry}>
        Try again
      </button>
    </Notice>
  );
}

export function TickerRail({ ticker, detail, cols, head, asof, lists, onWatch }: { ticker: string; asof: string | null; detail: Detail; cols: readonly string[]; head: Head; lists: number; onWatch: () => void }) {
  const [window, setWindow] = useState(false);
  const [, name, sector, , breaks] = detail.row;
  const { period, stats } = useMemo(() => statsOf(detail, cols, head), [detail, cols, head]);
  const quarters = useMemo(() => quarterLines(detail, cols, head), [detail, cols, head]);
  const panels = useMemo(() => panelsOf(ticker, detail.series, head.arriving_mark), [ticker, detail, head]);
  const small = [panels[0], panels[panels.length - 1]];
  return (
    <div className="rc-13f-rail" data-rc="13f-detail">
      <p className="rc-13f-who">
        <SymbolTile ticker={ticker} lists={lists} onOpen={onWatch} />
        <span>
          {name}
          <small>{sector}</small>
        </span>
      </p>
      <Section title={period === '' ? 'Snapshot' : `Snapshot ${period}`}>
        <dl className="rc-13f-stats">
          {stats.map((s) => (
            <div key={s.key}>
              <dt>{s.label}</dt>
              <dd data-tone={s.tone}>{s.text}</dd>
              {s.note !== '' && <dd className="rc-13f-quiet">{s.note}</dd>}
            </div>
          ))}
        </dl>
      </Section>
      {detail.corrected?.map((c) => (
        <Section key={c.title} title={c.title} note={c.note}>
          <List head={['Filer', 'As filed', 'Used']} rows={c.rows.map(([filer, filed, of, used]) => [{ main: filer }, { main: filed, sub: of }, { main: used }])} />
        </Section>
      ))}
      {detail.series.labels.length === 0 ? (
        <p>No series data.</p>
      ) : (
        <>
          {small.map((p, i) => (
            <Section key={p.title} title={i === 0 ? 'Shares, today’s basis' : p.title}>
              <ChartBlock body={p.body} dataAsof={asof} height={150} label={`${ticker}: ${p.title}`} />
            </Section>
          ))}
          <button type="button" className="rc-button" onClick={() => setWindow(true)}>
            Expand the charts
          </button>
        </>
      )}
      <Section title="Shares per quarter">
        <dl className="rc-13f-stats">
          {quarters.map((q) => (
            <div key={q.label}>
              <dt>{q.label}</dt>
              <dd data-tone={q.tone}>{q.change}</dd>
              <dd className="rc-13f-quiet">{q.shares}</dd>
            </div>
          ))}
        </dl>
      </Section>
      {breaks.length > 0 && (
        <Section title="⚠ Where the filer flow breaks" note={BREAKS_NOTE}>
          <Breaks breaks={breaks} />
        </Section>
      )}
      <Extras key={ticker} ticker={ticker} />
      {window && (
        <Dialog
          title={ticker}
          onDismiss={() => setWindow(false)}
          actions={
            <button type="button" className="rc-button" autoFocus onClick={() => setWindow(false)}>
              Close
            </button>
          }
        >
          <div className="rc-13f-charts" data-rc="13f-charts">
            {panels.map((p) => (
              <Section key={p.title} title={p.title}>
                <ChartBlock body={p.body} dataAsof={asof} height={170} label={`${ticker}: ${p.title}, large`} />
              </Section>
            ))}
          </div>
        </Dialog>
      )}
    </div>
  );
}
