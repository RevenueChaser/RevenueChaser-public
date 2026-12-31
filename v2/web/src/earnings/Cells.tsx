/** The cells of the Earnings Radar table in v1's words; the drawn ones keep v1's own geometry, in tokens. */
import type { ReactNode } from 'react';

import { Chip } from '../components';
import type { Cell, Level, Said } from './data';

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
      <span className={cell.call === undefined ? undefined : 'rc-er-call'} data-call={cell.call}>
        {cell.pips === undefined ? cell.t : <Score text={cell.t} />}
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

/** "8/9": the figure large, what it is out of beside it. */
function Score({ text }: { text: string }) {
  const [figure, of] = text.split('/');
  return (
    <>
      <b className="rc-er-score">{figure}</b>
      <small>{`/${of}`}</small>
    </>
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
    <span className="rc-er-cell" data-tone={cell.tone} title={cell.tip}>
      <span className="rc-er-since">
        <svg viewBox="0 6 80 33" preserveAspectRatio="none" aria-hidden="true">
          <line x1="4" x2="76" y1={base} y2={base} />
          <polyline points={points.map((p) => p.join(',')).join(' ')} />
        </svg>
        {cell.t}
      </span>
      <small>{`${from} ${at}`}</small>
      <small>{to === '' ? now : `${now} ${to}`}</small>
    </span>
  );
}

/** The close against the gamma flip, in words; under it the levels on their true scale, red below the flip and green above it,
 * the dot the close; then the strikes the words leave out. Each level's own words stand in its tip. */
function GexTrack({ cell, levels }: { cell: Cell; levels: Level[] }) {
  const flip = levels.find((l) => l.kind === 'flip');
  const named = levels.filter((l) => l.kind === 'put' || l.kind === 'magnet' || l.kind === 'call');
  return (
    <span className="rc-er-gex" title={cell.tip}>
      <b data-tone={cell.tone}>{cell.t}</b>
      <i className="rc-er-track" data-flip={flip !== undefined || undefined}>
        {flip !== undefined && <i data-kind="below" style={{ width: `${flip.tick}%` }} />}
        {levels.map((l) => <i key={l.key} data-kind={l.kind} title={l.tip} style={{ left: `${l.tick}%` }} />)}
      </i>
      <span className="rc-er-levels">
        {named.map((l) => (
          <span key={l.key} title={l.tip}>
            <small>{l.kind}</small> {l.strike}
          </span>
        ))}
      </span>
    </span>
  );
}
