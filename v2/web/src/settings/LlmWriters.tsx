/** The Database page's LLM writers (#1318, S5): which writer and model each LLM job runs on, and whether it costs.
 *
 * Read-only, as on the v1 page (the store that held a saved choice went with #860). Read through the door's proxy
 * (`/api/settings/llm-writers`, a READ route); it moves to the hub when the hub has a query for such a read.
 */
import { useEffect, useState } from 'react';

import type { ColumnSpec, Row } from '../board/envelope';
import { Chip, Notice, SkeletonRows } from '../components';
import { PlainTable } from './PlainTable';

export type LlmJob = { job: string; label: string; where: string; provider: string; model: string; paid: boolean };
export type WritersState = { status: 'loading' } | { status: 'ready'; jobs: LlmJob[] } | { status: 'down' } | { status: 'failed'; detail: string };

export async function readWriters(get: typeof fetch = fetch): Promise<WritersState> {
  try {
    const response = await get('/api/v1/proxy/api/settings/llm-writers', { cache: 'no-store' });
    if (response.status === 504) return { status: 'down' };
    const body = (await response.json()) as { jobs?: LlmJob[]; error?: string };
    if (!response.ok || body.jobs === undefined) return { status: 'failed', detail: body.error ?? `HTTP ${response.status}` };
    return { status: 'ready', jobs: body.jobs };
  } catch {
    return { status: 'down' };
  }
}

export const WRITER_COLUMNS: readonly ColumnSpec[] = [
  { key: 'job', label: 'Job', kind: 'text' },
  { key: 'where', label: 'Where', kind: 'text' },
  { key: 'provider', label: 'Provider', kind: 'text' },
  { key: 'model', label: 'Model', kind: 'text' },
  { key: 'fee', label: 'Fee', kind: 'text' },
];

export function writerRows(jobs: readonly LlmJob[]): Row[] {
  return jobs.map((job) => ({
    id: job.job,
    cells: { job: job.label, where: job.where, provider: job.provider, model: job.model, fee: job.paid ? 'paid · off-peak' : 'no fee' },
  }));
}

export function LlmWriters() {
  const [state, setState] = useState<WritersState>({ status: 'loading' });
  useEffect(() => {
    let live = true;
    void readWriters().then((next) => live && setState(next));
    return () => {
      live = false;
    };
  }, []);
  const paid = state.status === 'ready' ? state.jobs.filter((job) => job.paid) : [];

  return (
    <section className="rc-panel rc-settings-page" data-rc="settings-llm">
      <h2 className="rc-settings-heading">LLM writers</h2>
      <p className="rc-setting-about">One writer per job. The next run of a job uses its pair. These are the defaults; they cannot be changed here yet.</p>
      <div className="rc-llm-body">
        {state.status === 'loading' && <SkeletonRows widths={['24%', '20%', '16%', '20%', '10%']} rows={6} running="Reading the LLM writers" />}
        {state.status === 'down' && <Notice tone="amber" detail="The dashboard behind the door did not answer.">Upstream down: dashboard.</Notice>}
        {state.status === 'failed' && <Notice tone="neg" detail={state.detail}>The LLM writers could not be read.</Notice>}
        {state.status === 'ready' && (
          <>
            <div className="rc-lookup-identity">
              {paid.length === 0 ? (
                <Chip label="Paid writers" value="none" />
              ) : (
                <Chip tone="amber" label={`${paid.length} on a paid writer`} value={paid.map((job) => job.label).join(', ')} />
              )}
            </div>
            <PlainTable columns={WRITER_COLUMNS} rows={writerRows(state.jobs)} caption="LLM jobs and the writer each runs on" />
          </>
        )}
      </div>
    </section>
  );
}
