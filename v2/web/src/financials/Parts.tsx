/** The parts of the Financials screen: the score card and one model's blocks, in v1's order. */
import { useMemo, useState, type ReactNode } from 'react';

import type { SortDirection, Tone } from '../board/envelope';
import { Badge, Chip, DataTable, Notice } from '../components';
import { PairList } from '../components/panel';
import { peerColumns, peerRows, type Block, type Grade, type PairRow, type Remarks, type Section } from './data';

const GRADE: Record<Grade, Tone> = { healthy: 'pos', moderate: 'amber', stressed: 'neg', unknown: 'neutral' };
/** How a sub-criterion went: v1's mark and the word a screen reader says for it. */
const MARK = (passed: boolean | null): [mark: string, word: string, tone: string | undefined] =>
  passed === null ? ['?', 'unknown', undefined] : passed ? ['✓', 'met', 'pos'] : ['✗', 'not met', 'neg'];

export type Watch = { count: (ticker: string) => number; open: (ticker: string) => void };

export function QuickRemarks({ r }: { r: Remarks }) {
  return (
    <section className="rc-fin-panel" data-rc="financials-remarks">
      <header>
        <h2>Quick Remarks</h2>
        <span className="rc-fin-quiet">{r.name}</span>
        <span className="rc-fin-score">
          <b>{r.score}</b> / {r.max}
          <progress value={r.share} max={1} aria-label="Score" />
        </span>
      </header>
      <p className="rc-fin-facts">{r.facts.map((f) => <span key={f}>{f}</span>)}</p>
      {r.tags.length > 0 && <div className="rc-fin-tags">{r.tags.map((t) => <Chip key={t.text} label={t.text} tone={t.tone === '' ? 'neutral' : t.tone} />)}</div>}
      {!r.scored && <Notice>This name was not scored by an Asymmetric Growth Fetch yet.</Notice>}
      {r.signals.length > 0 && (
        <div className="rc-fin-signals">
          {r.signals.map((s) => (
            <div key={s.name}>
              <h3>
                {s.name} <span>{s.score}</span>
              </h3>
              <ul>
                {s.lines.map((line) => {
                  const [mark, word, tone] = MARK(line.passed);
                  return (
                    <li key={line.label}>
                      <span role="img" aria-label={word} data-tone={tone}>{mark}</span>
                      <span>{line.label}</span>
                      <span>
                        <b>{line.value}</b> {line.threshold}
                      </span>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function Model({ s, watch }: { s: Section; watch: Watch }) {
  return (
    <section className="rc-fin-panel" data-rc={`financials-${s.key}`}>
      <h2>{s.title}</h2>
      {s.note !== null && <Notice>{s.note}</Notice>}
      {s.blocks.length > 0 && <div className="rc-fin-blocks">{s.blocks.map((b, i) => <Part key={i} b={b} watch={watch} />)}</div>}
    </section>
  );
}

function valueOf(r: PairRow): ReactNode {
  return (
    <>
      {r.note === undefined ? r.value : <span title={r.note}>{r.value}</span>}
      {r.grade !== undefined && <Badge kind="state" tone={GRADE[r.grade]}>{r.grade}</Badge>}
    </>
  );
}

function Part({ b, watch }: { b: Block; watch: Watch }) {
  switch (b.kind) {
    case 'pairs':
      return (
        <div>
          <h3>{b.title}</h3>
          <PairList rows={b.rows.map((r) => [r.label, valueOf(r), r.strong])} />
          {b.foot !== undefined && <p className="rc-fin-quiet">{b.foot}</p>}
        </div>
      );
    case 'text':
      return <p className="rc-fin-quiet" data-wide>{b.text}</p>;
    case 'check':
      return (
        <p className="rc-fin-facts" data-wide>
          <Badge kind="state" tone={b.ok ? 'pos' : 'neg'}>{b.word}</Badge>
          {b.items.map((item) => <span key={item}>{item}</span>)}
        </p>
      );
    case 'table':
      return (
        <div data-wide>
          <h3>{b.title}</h3>
          <table className="rc-fin-table">
            <thead>
              <tr>{b.head.map((h) => <th key={h} scope="col">{h}</th>)}</tr>
            </thead>
            <tbody>
              {b.rows.map(([year, ...cells]) => (
                <tr key={year}>
                  <th scope="row">{year}</th>
                  {cells.map((text, i) => <td key={b.head[i + 1]}>{text}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case 'peers':
      return <Peers b={b} watch={watch} />;
    case 'grid':
      return <Grid b={b} />;
  }
}

function Peers({ b, watch }: { b: Extract<Block, { kind: 'peers' }>; watch: Watch }) {
  const [sort, setSort] = useState<{ key: string; direction: SortDirection } | null>(null);
  const columns = useMemo(() => peerColumns(b), [b]);
  const rows = useMemo(() => peerRows(b), [b]);
  const byTicker = useMemo(() => new Map(b.rows.map((p) => [p.ticker, p])), [b]);
  if (rows.length === 0) return <p className="rc-fin-quiet" data-wide>No peers.</p>;
  return (
    <div data-wide>
      <DataTable
        columns={columns}
        rows={rows}
        sort={sort}
        onSortChange={setSort}
        onOpenWatchLists={watch.open}
        listCount={watch.count}
        caption={b.title}
        fill
        renderCell={(column, row) => {
          const p = byTicker.get(row.id);
          if (p === undefined) return undefined;
          if (column.key !== 'ticker') return p.cells[Number(column.key)];
          return (
            <span className="rc-fin-peer">
              {p.ticker}
              {p.marks.map((m) => <Chip key={m.text} label={m.text} tone="amber" title={m.title} />)}
            </span>
          );
        }}
      />
    </div>
  );
}

function Grid({ b }: { b: Extract<Block, { kind: 'grid' }> }) {
  return (
    <div data-wide>
      <table className="rc-fin-table rc-steps">
        <caption>{b.title}</caption>
        <thead>
          <tr>
            <th scope="col">{'g \\ WACC'}</th>
            {b.wacc.map((w) => <th key={w} scope="col">{w}</th>)}
          </tr>
        </thead>
        <tbody>
          {b.cells.map((line, r) => (
            <tr key={b.growth[r]}>
              <th scope="row">{b.growth[r]}</th>
              {line.map((c, i) => {
                const base = r === b.base[0] && i === b.base[1];
                return (
                  <td key={b.wacc[i]} data-step={c.step === 0 ? undefined : c.step} data-base={base || undefined}>
                    {base && <small>base </small>}
                    {c.text}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="rc-fin-quiet">{b.rule}</p>
    </div>
  );
}
