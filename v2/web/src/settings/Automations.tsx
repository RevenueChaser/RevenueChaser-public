/** The scheduled tasks (v1's Automations): a line a task, its command, conditions and log behind the fold. Read only: on the
 * server each one runs from its own timer, and v1 offers no button for such a task; its switch is on the Jobs board. */
import { useEffect, useState } from 'react';

import { Chip } from '../components';
import { AUTOMATIONS_URL, clockWords, pickAutomations, resultTone, stampWords, stateOf, type Automation } from './files';
import { Code, Dim, Part, usePart } from './part';

function Row({ row }: { row: Automation }) {
  const [state, tone] = stateOf(row);
  const result = row.result_text && row.result_text !== '—' ? row.result_text : null;
  return (
    <details className="rc-more-group" data-rc="automation" data-name={row.name}>
      <summary>
        <span className="rc-more-board-name">{row.label}</span> <Code>{row.name}</Code> <Dim>{clockWords(row)}</Dim>
        <Chip label={state} tone={tone} />
        {result && <Chip label="last result" value={result} tone={resultTone(row)} />}
        {row.next_run && <Dim>next run {stampWords(row.next_run)}</Dim>}
      </summary>
      <dl className="rc-more-kv">
        <dt>What it does</dt><dd>{row.description}</dd>
        <dt>Command</dt><dd><Code>{row.command}</Code></dd>
        <dt>Schedule</dt><dd>{row.schedule}</dd>
        <dt>Run conditions</dt><dd>{row.settings}</dd>
        {row.managed && row.unit && <><dt>Run by</dt><dd>the server timer <Code>{row.unit}.timer</Code>; switch it on the Grafana Jobs board</dd></>}
        {row.offpeak_gated && <><dt>Off-peak only</dt><dd>it defers itself outside the peak hours</dd></>}
        {(row.tables_written ?? []).length > 0 && <><dt>Store tables it writes</dt><dd><Code>{(row.tables_written ?? []).join(', ')}</Code></dd></>}
        <dt>Last run</dt>
        <dd>{stampWords(row.last_run) || 'not recorded'} · next run {stampWords(row.next_run) || 'not known'} · missed runs {row.missed_runs ?? 0} · last success {row.last_success_age ?? '—'}</dd>
        <dt>Log file</dt><dd><Code>{row.log_path}</Code>{(row.log_tail ?? []).length > 0 && <pre className="rc-more-log">{(row.log_tail ?? []).join('\n')}</pre>}</dd>
      </dl>
    </details>
  );
}

export function Automations() {
  const [look, setLook] = useState(0);
  const state = usePart(AUTOMATIONS_URL, pickAutomations, look);
  // A running task is looked at again every 5 s, as on v1; an idle list is read once.
  const running = state.status === 'ready' && state.data.rows.some((r) => r.state === 'running');
  useEffect(() => {
    if (!running) return undefined;
    const timer = window.setTimeout(() => setLook(look + 1), 5_000);
    return () => window.clearTimeout(timer);
  }, [running, look]);
  return (
    <Part rc="settings-automations" title="Automations" state={state}
      about="The scheduled tasks RevenueChaser owns, with their state read live from the server's timers. Press a line for what it does, its command, its conditions and its log."
      summary={(a) => `${a.rows.length} tasks · ${a.rows.filter((r) => r.state === 'enabled' || r.state === 'running').length} on`}>
      {(a) => (
        <>
          {!a.available && <p className="rc-more-dim">No scheduler is connected on this host, so the tasks cannot be read.</p>}
          {a.rows.length === 0 ? <p className="rc-more-dim">No scheduled tasks are registered.</p> : a.rows.map((r) => <Row key={r.name} row={r} />)}
        </>
      )}
    </Part>
  );
}
