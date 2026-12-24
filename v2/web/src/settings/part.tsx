/** One part of a Settings page: its read, its three failure states and its fold, shared by every part that comes from
 * the flow cache (`/api/settings/<part>`). */
import { useEffect, useState, type ReactNode } from 'react';

import { Notice, SkeletonRows } from '../components';
import { readPart, type PartState } from './more';

export function usePart<T>(url: string, pick: (body: Record<string, unknown>) => T | undefined): PartState<T> {
  const [state, setState] = useState<PartState<T>>({ status: 'loading' });
  useEffect(() => {
    let live = true;
    void readPart(url, pick).then((next) => live && setState(next));
    return () => {
      live = false;
    };
  }, [url, pick]);
  return state;
}

/** One folded part: its heading and count on one line, the body behind it; the read states in its place. */
export function Part<T>({ rc, title, about, state, summary, children }: {
  rc: string;
  title: string;
  about: string;
  state: PartState<T>;
  summary: (data: T) => ReactNode;
  children: (data: T) => ReactNode;
}) {
  return (
    <section className="rc-panel rc-settings-page" data-rc={rc}>
      {state.status === 'ready' ? (
        <details className="rc-more">
          <summary className="rc-more-head">
            <h2 className="rc-settings-heading">{title}</h2>
            <span className="rc-more-count" data-rc="more-count">{summary(state.data)}</span>
          </summary>
          <p className="rc-setting-about rc-flow-about">{about}</p>
          {children(state.data)}
        </details>
      ) : (
        <>
          <h2 className="rc-settings-heading">{title}</h2>
          {state.status === 'loading' && <SkeletonRows widths={['30%', '20%', '30%']} rows={2} running={`Reading ${title.toLowerCase()}`} />}
          {state.status === 'down' && <Notice tone="amber" detail="The dashboard behind the door did not answer.">Upstream down: dashboard.</Notice>}
          {state.status === 'failed' && <Notice tone="neg" detail={state.detail}>{title} could not be read.</Notice>}
        </>
      )}
    </section>
  );
}

/** A table of words with fixed tracks: the first cell left, the middle ones centred, the last right (DESIGN.md §4). */
export function Grid({ label, className, head, rows }: { label: string; className: string; head: readonly string[]; rows: readonly { id: string; cells: readonly ReactNode[] }[] }) {
  return (
    <div className={`rc-more-grid ${className}`} role="table" aria-label={label}>
      <div className="rc-more-row" role="row">
        {head.map((h) => (
          <span className="rc-more-cell rc-more-th" role="columnheader" key={h}>{h}</span>
        ))}
      </div>
      {rows.map((row) => (
        <div className="rc-more-row" role="row" key={row.id} data-row={row.id}>
          {row.cells.map((cell, i) => (
            <span className="rc-more-cell" role="cell" key={i}>{cell}</span>
          ))}
        </div>
      ))}
    </div>
  );
}

export const Dim = ({ children }: { children: ReactNode }) => <span className="rc-more-dim">{children}</span>;
export const Code = ({ children }: { children: ReactNode }) => <code className="rc-more-code">{children}</code>;
