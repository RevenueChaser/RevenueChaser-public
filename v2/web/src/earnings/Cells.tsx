/** The cells of the Earnings Radar table in v1's words; the drawn ones keep v1's own geometry, in tokens. */
import type { ReactNode } from 'react';

import { Chip } from '../components';
import { placed, type Cell, type Level, type Said } from './data';

/** A cell's chip: its tone is the word's own, muted is the plain chip. */
const Word = ({ said }: { said: Said }) => <Chip label={said.t} tone={said.tone === 'muted' ? 'neutral' : said.tone} title={said.tip} />;
const Sub = ({ text }: { text?: string }) => (text ? <small>{text}</small> : null);

export function CellView({ cell }: { cell: Cell }): ReactNode {
  if (cell.bars !== undefined) return <PrintBars cell={cell} />;
  if (cell.chips !== undefined) return <Beats cell={cell} />;
  if (cell.line !== undefined) return <Since cell={cell} />;
  if (cell.levels !== undefined) return <GexTrack cell={cell} levels={cell.levels} />;
  if (cell.badge)
    return (
      <span className="rc-er-cell">
        <Word said={cell} />
        <Sub text={cell.sub} />
      </span>
    );
  return (
    <span className="rc-er-cell" data-tone={cell.tone} title={cell.tip}>
      <span>
        {cell.t}
        {cell.marks?.map((m) => (
          <b key={m.t} data-tone={m.tone} title={m.tip}>{` ${m.t}`}</b>
        ))}
      </span>
      {cell.fill !== undefined && (
        <i className="rc-er-meter" data-tone={cell.tone}>
          <i style={{ width: `${cell.fill}%` }} />
        </i>
      )}
      {cell.pips !== undefined && (
        <i className="rc-er-pips" data-tone={cell.lit}>
          {Array.from({ length: cell.of ?? 0 }, (_, i) => <i key={i} data-on={i < (cell.pips ?? 0)} />)}
        </i>
      )}
      <Sub text={cell.sub} />
    </span>
  );
}

/** Four bars, the oldest print left, the % under each: the return from that print to the last close; under them the
 * newest print's day where it is not the page's. */
function PrintBars({ cell }: { cell: Cell }) {
  return (
    <span className="rc-er-cell">
      <span className="rc-er-bars" title={cell.tip}>
        {cell.bars?.map((b, i) => (
          <span key={i} data-tone={b.tone} title={b.tip}>
            <i style={{ height: `${b.h}px` }} />
            <small>{b.t}</small>
          </span>
        ))}
      </span>
      <Sub text={cell.sub} />
    </span>
  );
}

function Beats({ cell }: { cell: Cell }) {
  return (
    <span className="rc-er-cell" title={cell.tip}>
      <span className="rc-er-beats">
        {cell.chips?.map((c, i) => <i key={i} data-tone={c.tone} data-cut={c.cut || undefined} data-nofile={c.nofile || undefined} title={c.tip}>{c.t}</i>)}
      </span>
      <small>
        {cell.sub} <em>{cell.tag}</em>
      </small>
    </span>
  );
}

/** The closes since the last report against the close it is measured from (the dashed line). */
function Since({ cell }: { cell: Cell }) {
  const { points, base, from, now, at, to } = cell.line as NonNullable<Cell['line']>;
  return (
    <span className="rc-er-since" data-tone={cell.tone} title={cell.tip}>
      <svg viewBox="0 6 80 33" aria-hidden="true">
        <line x1="4" x2="76" y1={base} y2={base} />
        <polyline points={points.map((p) => p.join(',')).join(' ')} />
      </svg>
      <span className="rc-er-cell">
        <span>{cell.t}</span>
        <small>{`${from} ${at}`}</small>
        <small>{to === '' ? now : `${now} ${to}`}</small>
      </span>
    </span>
  );
}

const LEVEL_TONE = { put: 'pos', magnet: 'sky', flip: 'amber', call: 'neg', spot: undefined } as const;
/** v1's levels on their true scale, each letter over its strike and held clear of its neighbour. */
function GexTrack({ cell, levels }: { cell: Cell; levels: Level[] }) {
  const at = placed(levels);
  return (
    <span className="rc-er-gex" title={cell.tip}>
      <small data-tone={cell.tone}>{cell.t}</small>
      <i className="rc-er-track">
        {levels.map((l) => <i key={l.key} data-kind={l.kind} data-tone={LEVEL_TONE[l.kind]} style={{ left: `${l.tick}%` }} />)}
      </i>
      <span className="rc-er-levels">
        {levels.map((l, i) => (
          <span key={l.key} title={l.tip} style={{ left: `${at[i]}%` }}>
            <b data-tone={LEVEL_TONE[l.kind]}>{l.key}</b>
            <span>{l.strike}</span>
            <small>{l.name}</small>
          </span>
        ))}
      </span>
    </span>
  );
}
