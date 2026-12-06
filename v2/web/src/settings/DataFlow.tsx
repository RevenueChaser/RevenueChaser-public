/** The Database page's storage data flow (#1318, S3): three columns, and a press lights what a node is tied to. */
import { useEffect, useMemo, useState, type ReactNode } from 'react';

import { Notice, SkeletonRows } from '../components';
import { age, amsterdamTime, parseAsof } from '../format/format';
import { boardId, fileId, linked, readFlow, sourceId, type Flow, type FlowState } from './flow';

function Node({ id, picked, lit, onPick, title, about }: { id: string; picked: string | null; lit: Set<string> | null; onPick: (id: string) => void; title: string; about?: string }) {
  return (
    <button
      type="button"
      className="rc-flow-node"
      aria-pressed={picked === id}
      data-dim={lit !== null && !lit.has(id)}
      onClick={() => onPick(id)}
    >
      <span className="rc-flow-node-title">{title}</span>
      {about !== undefined && about !== '' && <span className="rc-flow-node-about">{about}</span>}
    </button>
  );
}

function Column({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rc-flow-column" role="group" aria-label={title}>
      <h3 className="rc-settings-heading">{title}</h3>
      <div className="rc-flow-nodes">{children}</div>
    </div>
  );
}

function Columns({ flow }: { flow: Flow }) {
  const [picked, setPicked] = useState<string | null>(null);
  const lit = useMemo(() => (picked === null ? null : linked(flow, picked)), [flow, picked]);
  const pick = (id: string) => setPicked((current) => (current === id ? null : id));
  const node = { picked, lit, onPick: pick };
  return (
    <div className="rc-flow-columns">
      <Column title="Sources">
        {flow.sourceGroups.map((group) => (
          <div key={group.group}>
            <div className="rc-flow-group">{group.group}</div>
            {group.items.map((item) => <Node key={item.name} id={sourceId(group.group, item.name)} title={item.name} about={item.what} {...node} />)}
          </div>
        ))}
      </Column>
      <Column title="Served files">
        {flow.files.map((file) => (
          <Node key={file.name} id={fileId(file.name)} title={file.name} about={`${file.tables.length} tables · ${file.health.fresh}/${file.health.total} fresh${file.note ? ` · ${file.note}` : ''}`} {...node} />
        ))}
      </Column>
      <Column title="Boards">
        {flow.boardGroups.map((group) => (
          <div key={group.group}>
            <div className="rc-flow-group">{group.group}</div>
            {group.boards.map((board) => <Node key={board.name} id={boardId(board.name)} title={board.name} {...node} />)}
          </div>
        ))}
      </Column>
    </div>
  );
}

export function DataFlow() {
  const [state, setState] = useState<FlowState>({ status: 'loading' });
  useEffect(() => {
    let live = true;
    void readFlow().then((next) => live && setState(next));
    return () => {
      live = false;
    };
  }, []);

  return (
    <section className="rc-panel rc-settings-page" data-rc="settings-flow">
      <h2 className="rc-settings-heading">Data flow: storage</h2>
      <p className="rc-setting-about">Which source fills which served file, and which boards read it. Press a box to light what it is tied to.</p>
      <div className="rc-flow-body">
        {state.status === 'loading' && <SkeletonRows widths={['30%', '30%', '30%']} rows={8} running="Reading the data flow" />}
        {state.status === 'down' && <Notice tone="amber" detail={state.detail}>Upstream down: dashboard.</Notice>}
        {state.status === 'failed' && <Notice tone="neg" detail={state.detail}>The data flow could not be read.</Notice>}
        {state.status === 'ready' && <Columns flow={state.flow} />}
      </div>
      {state.status === 'ready' && (
        <p className="rc-setting-about" data-rc="flow-age">
          Data age: built {amsterdamTime(parseAsof(state.builtAt))} Amsterdam, {age(parseAsof(state.builtAt), Date.now())}.
          {state.staleError !== null && ` Stale: the last rebuild failed (${state.staleError}).`}
        </p>
      )}
    </section>
  );
}
