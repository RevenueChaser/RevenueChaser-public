/** The Database page's two data flows (#1318): v1's diagram as it is for storage, and the same drawing for the board DuckDBs. */
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { Notice, SkeletonRows } from '../components';
import { age, amsterdamTime, parseAsof } from '../format/format';
import { FlowDiagram } from './FlowDiagram';
import { boardFlow, readFlow, type FlowState } from './flow';
import { useReads } from './part';

/** `fit`: the box takes the drawn diagram's own height once it is read (a short diagram leaves no empty box); a
 *  file's opened tables then scroll inside it. Without `fit` the box keeps the page's fixed height (R4). */
function FlowPanel({ rc, title, about, state, fit = false, children }: { rc: string; title: string; about: string; state: FlowState; fit?: boolean; children: ReactNode }) {
  const inner = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState<number | null>(null);
  const ready = state.status === 'ready';
  useLayoutEffect(() => {
    if (fit && ready && inner.current) setHeight(inner.current.scrollHeight);
  }, [fit, ready]);
  return (
    <section className="rc-panel rc-settings-page" data-rc={rc}>
      <h2 className="rc-settings-heading">{title}</h2>
      <p className="rc-setting-about rc-flow-about">{about}</p>
      {state.status === 'ready' && (
        <p className="rc-setting-about rc-flow-about" data-rc="flow-age">
          Data age: built {amsterdamTime(parseAsof(state.builtAt))} Amsterdam, {age(parseAsof(state.builtAt), Date.now())}.
          {state.staleError !== null && ` Stale: the last rebuild failed (${state.staleError}).`}
        </p>
      )}
      <div className="rc-flow-body" style={height === null ? undefined : { height }}>
        {state.status === 'loading' && <SkeletonRows widths={['30%', '30%', '30%']} rows={8} running="Reading the data flow" />}
        {state.status === 'down' && <Notice tone="amber" detail={state.detail}>Upstream down: dashboard.</Notice>}
        {state.status === 'failed' && <Notice tone="neg" detail={state.detail}>The data flow could not be read.</Notice>}
        {state.status === 'ready' && <div ref={inner}>{children}</div>}
      </div>
    </section>
  );
}

/** Both flows of the Database page, from one read of `/api/settings/flow`. */
export function DataFlow() {
  const [state, setState] = useState<FlowState>({ status: 'loading' });
  const { turn } = useReads();
  useEffect(() => {
    let live = true;
    void readFlow().then((next) => live && setState(next));
    return () => {
      live = false;
    };
  }, [turn]);
  const flow = state.status === 'ready' ? state.flow : null;
  const cards = state.status === 'ready' ? state.cards : null;
  const boards = useMemo(() => (flow && cards ? boardFlow(flow, cards) : null), [flow, cards]);

  return (
    <>
      <FlowPanel rc="settings-flow" title="Data flow: storage" state={state} about="source → SSD file → board → board file · a press lights its lines · ▸ opens a file's tables · a board says what it reads and writes · a faint dashed line is a board reading another board's file">
        {flow && <FlowDiagram flow={flow} title="Where the data comes from, which file holds it, which board reads it and which file the board writes" info />}
      </FlowPanel>
      <FlowPanel rc="settings-board-flow" title="Data flow: board DuckDBs" state={state} about="store DuckDB and provider call → board DuckDB → board · what each board DuckDB is made from · a press lights its lines · ▸ opens a file's tables · the badge is the file's size on disk · a faint dashed line is a board reading another board's file · the provider calls are read from the board's code, not from a call log" fit>
        {boards && <FlowDiagram flow={boards} title="Which store DuckDB files and provider calls each board DuckDB file is made from, its tables, and its boards" />}
      </FlowPanel>
    </>
  );
}
