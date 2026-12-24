/** One part of a Settings page: its read, its three failure states and its fold, shared by every part that comes from
 * the flow cache (`/api/settings/<part>`). */
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';

import { Notice, SkeletonRows } from '../components';
import { readPart, type PartState } from './more';

/** The reads of one page: `turn` counts them, `reread` asks for the next, `said` hears the age of each answer. */
type Reads = { turn: number; reread: () => void; said: (builtAt: string | null, rebuilding: boolean, staleError: string | null) => void };
const ReadsContext = createContext<Reads>({ turn: 0, reread: () => undefined, said: () => undefined });
export const ReadsProvider = ReadsContext.Provider;
export const useReads = () => useContext(ReadsContext);

/** One part, read again at every turn of the page; the answer on screen stays until the next one is there. */
export function usePart<T>(url: string, pick: (body: Record<string, unknown>) => T | undefined, own = 0): PartState<T> {
  const [state, setState] = useState<PartState<T>>({ status: 'loading' });
  const { turn, said } = useReads();
  useEffect(() => {
    let live = true;
    void readPart(url, pick).then((next) => {
      if (!live) return;
      setState(next);
      if (next.status === 'ready' && next.builtAt !== null) said(next.builtAt, next.rebuilding, next.staleError);
    });
    return () => {
      live = false;
    };
  }, [url, pick, turn, own, said]);
  return state;
}

/** What stands in a part's place while it has nothing to show. */
export function Unread({ title, state }: { title: string; state: PartState<unknown> }) {
  if (state.status === 'loading') return <SkeletonRows widths={['30%', '20%', '30%']} rows={2} running={`Reading ${title.toLowerCase()}`} />;
  if (state.status === 'down') return <Notice tone="amber" detail="The dashboard behind the door did not answer.">Upstream down: dashboard.</Notice>;
  return state.status === 'failed' ? <Notice tone="neg" detail={state.detail}>{title} could not be read.</Notice> : null;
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
          <Unread title={title} state={state} />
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
