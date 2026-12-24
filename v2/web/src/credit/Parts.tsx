/** The parts of the Credit Report screen, in v1's order and v1's words. */
import { useMemo, type ReactNode } from 'react';

import { ChartBlock, Notice, Tile } from '../components';
import { barsOf, type AiDebt, type OwnDebt, type Section, type Trend, type Words } from './data';

type Column = { label: string; end?: boolean };

/** A plain table of words: the first column left, the others as `end` says; the rows are never sorted, as in v1. */
function WordTable({ label, head, rows, className }: { label: string; head: readonly Column[]; rows: ReadonlyArray<{ id: string; cells: readonly ReactNode[] }>; className: string }) {
  return (
    <table className={`rc-cr-table ${className}`} aria-label={label}>
      <thead>
        <tr>{head.map((h) => <th key={h.label} scope="col" data-end={h.end || undefined}>{h.label}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((r) => <tr key={r.id}>{r.cells.map((c, i) => <td key={i} data-end={head[i].end || undefined}>{c}</td>)}</tr>)}
      </tbody>
    </table>
  );
}

export function TrendTable({ t }: { t: Trend }) {
  if (t.rows.length === 0) return null;
  return (
    <section className="rc-cr-panel" data-rc="credit-trend">
      <h2>{t.title}</h2>
      <table className="rc-cr-table rc-cr-trend" aria-label={t.title}>
        <thead>
          <tr>
            <th scope="col">By report date</th>
            {t.weeks.map((w) => <th key={w.date} scope="col" title={w.date} data-on={w.shown || undefined} aria-current={w.shown || undefined}>{w.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {t.rows.map((r) => (
            <tr key={r.name}>
              <th scope="row">{r.name} <small>{r.unit}</small></th>
              {r.cells.map((c, i) => (
                <td key={t.weeks[i].date} title={c?.title} data-on={t.weeks[i].shown || undefined} data-bad={c?.bad || undefined}>{c === null ? '—' : c.value}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

const SECTION: readonly Column[] = [{ label: 'Item' }, { label: 'Column' }, { label: 'Value', end: true }, { label: 'As of', end: true }, { label: 'Page', end: true }];

export function ReportSection({ s }: { s: Section }) {
  return (
    <section className="rc-cr-panel" data-rc="credit-section">
      <h2>{s.title}</h2>
      {s.empty !== '' && <Notice>{s.empty}</Notice>}
      {s.rows.length > 0 && (
        <WordTable
          label={s.title}
          className="rc-cr-cells"
          head={SECTION}
          rows={s.rows.map((r, i) => ({
            id: String(i),
            cells: [
              r.item,
              r.col,
              r.bad ? <span className="rc-cr-bad">{r.value}</span> : <span title={r.title === '' ? undefined : r.title}>{r.value}{r.unit !== '' && <small> {r.unit}</small>}</span>,
              <small key="d">{r.asof}</small>,
              <small key="p">{r.page}</small>,
            ],
          }))}
        />
      )}
    </section>
  );
}

const Tiles = ({ tiles, label }: { tiles: readonly Words[]; label: string }) => (
  <div className="rc-cr-tiles" role="group" aria-label={label}>
    {tiles.map(([name, value, note]) => <Tile key={name} label={name} value={value} comparison={note === '' ? undefined : note} />)}
  </div>
);

/** A figure with the line v1 writes under it. */
const Two = ({ value, note, tone }: { value: string; note: string; tone?: string }) => (
  <span className="rc-cr-two">
    {value}
    {note !== '' && <small data-tone={tone}>{note}</small>}
  </span>
);

const BORROWERS: readonly Column[] = [
  { label: 'Borrower' }, { label: 'Kind' }, { label: 'Held · q/q', end: true }, { label: 'Straight', end: true }, { label: 'Convertible', end: true }, { label: 'Funds', end: true }, { label: 'Typical rate', end: true },
];

export function AiDebtPart({ d }: { d: AiDebt }) {
  // The same bars are the same chart: a fold or another week does not draw it again.
  const chart = useMemo(() => (d.bars === undefined || d.bars.length === 0 ? null : barsOf(d.bars, d.legend ?? [])), [d.bars, d.legend]);
  return (
    <section className="rc-cr-panel" data-rc="credit-ai-debt">
      <h2>{d.title}</h2>
      {d.message !== '' && <Notice>{d.message}</Notice>}
      {d.line !== undefined && <p className="rc-cr-quiet">{d.line}</p>}
      {d.tiles !== undefined && <Tiles tiles={d.tiles} label={d.title} />}
      {chart !== null && <ChartBlock body={chart} dataAsof={null} height={200} label="Held by data set and kind" />}
      {d.kinds !== undefined && <Tiles tiles={d.kinds} label="Kinds of borrower" />}
      {d.rows !== undefined && (
        <WordTable
          label="Borrowers"
          className="rc-cr-borrowers"
          head={BORROWERS}
          rows={d.rows.map((r, i) => ({
            id: String(i),
            cells: [<Two key="n" value={r.name} note={r.of} />, r.kind, <Two key="h" value={r.held} note={r.change} tone={r.tone} />, r.straight, r.convertible, r.funds, r.rate],
          }))}
        />
      )}
      {d.source !== undefined && (
        <p className="rc-cr-quiet" data-rc="credit-source">
          {d.source[0]}<a href={d.source[1]} target="_blank" rel="noreferrer">TickerInside</a>{d.source[2]}
        </p>
      )}
    </section>
  );
}

const COMPANIES: readonly Column[] = [
  { label: 'Ticker' }, { label: 'Held · q/q', end: true }, { label: 'Total debt', end: true }, { label: "Funds' share", end: true }, { label: 'Convertible (flagged)', end: true }, { label: 'Via a parent', end: true }, { label: 'Funds', end: true },
];

export function OwnDebtPart({ d, open, onOpen }: { d: OwnDebt; open: boolean; onOpen: (open: boolean) => void }) {
  const rows = d.rows ?? [];
  const first = d.open ?? rows.length;
  return (
    <section className="rc-cr-panel" data-rc="credit-own-debt">
      <h2>{d.title}</h2>
      {d.message !== '' && <Notice>{d.message}</Notice>}
      {d.line !== undefined && <p className="rc-cr-quiet">{d.line}</p>}
      {d.tiles !== undefined && <Tiles tiles={d.tiles} label={d.title} />}
      {rows.length > 0 && (
        <WordTable
          label="Companies"
          className="rc-cr-companies"
          head={COMPANIES}
          rows={(open ? rows : rows.slice(0, first)).map((r) => ({
            id: r.ticker,
            cells: [
              <b key="t">{r.ticker}</b>,
              <Two key="h" value={r.held} note={r.change} tone={r.tone} />,
              <span key="d" title={r.why === '' ? undefined : r.why}><Two value={r.debt} note={r.debt_note} tone={r.partial ? 'amber' : undefined} /></span>,
              <Two key="s" value={r.share} note={r.share_note} tone="amber" />,
              r.convertible,
              r.via,
              r.funds,
            ],
          }))}
        />
      )}
      {rows.length > first && (
        <button type="button" className="rc-button" aria-expanded={open} onClick={() => onOpen(!open)}>
          {open ? `Show the first ${first}` : `Show ${rows.length - first} more, by value held`}
        </button>
      )}
      {d.no_debts !== undefined && d.no_debts !== '' && <Notice>{d.no_debts}</Notice>}
      {d.more !== undefined && d.more !== '' && <p className="rc-cr-quiet">{d.more}</p>}
      {d.note !== undefined && <p className="rc-cr-quiet">{d.note}</p>}
    </section>
  );
}
