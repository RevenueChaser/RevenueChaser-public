/** The Database page's LLM writers (#1318): which writer and model each LLM job runs on, chosen here and saved
 * (avo 12 Dec 2026, "sunun aynisini istiyorum, ama provider secilebilir halini"; decisions D1-D3 A).
 *
 * v1's card, with the provider and the model each a menu; the model menu follows the provider. A writer whose key is
 * not on this box is offered greyed, named by its variable. Save sends only the jobs that moved, writer and model
 * together; a move to a paid writer asks first (D2), with the dashboard's own words, and only a confirmed second
 * press carries `confirm_paid`. Reset puts every job back on its default. A job uses its pair the next time it starts.
 * Read and written through the door's proxy (`/api/settings/llm-writers`, READ; `/save` and `/reset`, WRITE).
 */
import { useEffect, useState } from 'react';

import type { ColumnSpec, Row } from '../board/envelope';
import { Chip, Dialog, Notice, SkeletonRows } from '../components';

export type Writer = { provider: string; label: string; models: string[]; paid: boolean; available: boolean; missing: string | null; selectable?: boolean };
export type LlmJob = {
  job: string;
  label: string;
  where: string;
  provider: string;
  model: string;
  paid: boolean;
  writers?: Writer[];
  writer_key?: string;
  model_key?: string;
};
export type WritersState = { status: 'loading' } | { status: 'ready'; jobs: LlmJob[] } | { status: 'down' } | { status: 'failed'; detail: string };
/** The pair each job is set to on this page, by job id. */
export type Picks = Record<string, { provider: string; model: string }>;
export type SaveAnswer = { status: 'saved'; jobs: LlmJob[] } | { status: 'confirm'; paid: string } | { status: 'refused'; detail: string };

export const WRITERS_URL = '/api/v1/proxy/api/settings/llm-writers';
const CONFIRM = 'confirm the paid writer first';

export async function readWriters(get: typeof fetch = fetch): Promise<WritersState> {
  try {
    const response = await get(WRITERS_URL, { cache: 'no-store' });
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

/** Every job at the pair it runs with now. */
export function picksOf(jobs: readonly LlmJob[]): Picks {
  return Object.fromEntries(jobs.map((job) => [job.job, { provider: job.provider, model: job.model }]));
}

/** A job moved to `provider`: its model becomes that writer's first, or stays when that writer has it. */
export function pickProvider(job: LlmJob, provider: string, now: { model: string }): { provider: string; model: string } {
  const models = job.writers?.find((w) => w.provider === provider)?.models ?? [];
  return { provider, model: models.includes(now.model) ? now.model : (models[0] ?? now.model) };
}

/** What a Save sends: each moved job's writer and model together, by the keys the dashboard named. */
export function changesFor(jobs: readonly LlmJob[], picks: Picks): Record<string, string> {
  const out: Record<string, string> = {};
  for (const job of jobs) {
    const pick = picks[job.job];
    if (!pick || !job.writer_key || !job.model_key || (pick.provider === job.provider && pick.model === job.model)) continue;
    out[job.writer_key] = pick.provider;
    out[job.model_key] = pick.model;
  }
  return out;
}

/** Save (`changes`) or Reset (`null`). A paid move refused only for want of the confirm comes back as `confirm`,
 * with the dashboard's own text; any other refusal is `refused` with every reason. */
export async function saveWriters(changes: Record<string, string> | null, confirm: boolean, get: typeof fetch = fetch): Promise<SaveAnswer> {
  try {
    const response = await get(`${WRITERS_URL}/${changes === null ? 'reset' : 'save'}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-RC-Panel': 'v2' },
      body: JSON.stringify(changes === null ? {} : { changes, confirm_paid: confirm }),
    });
    let body: { ok?: boolean; jobs?: LlmJob[]; errors?: string[]; error?: string; paid?: string | null } = {};
    try {
      body = (await response.json()) as typeof body;
    } catch {
      /* the status line says it */
    }
    if (response.ok && body.ok && body.jobs) return { status: 'saved', jobs: body.jobs };
    const errors = body.errors ?? [];
    if (!confirm && body.paid && errors.length > 0 && errors.every((e) => e.startsWith(CONFIRM))) return { status: 'confirm', paid: body.paid };
    return { status: 'refused', detail: `Not saved: ${errors.join('; ') || body.error || `HTTP ${response.status}`}` };
  } catch (error) {
    return { status: 'refused', detail: `Not saved: ${error instanceof Error ? error.message : String(error)}` };
  }
}

/** Greyed in the menu: a writer without its key here, or one the job refuses (a paid writer for news reading). The
 * pair a job runs with now stays offered, so the menu can show it. */
export function writerGreyed(w: Writer, job: LlmJob): boolean {
  return !(w.selectable ?? w.available) && w.provider !== job.provider;
}

function WriterRow({ job, pick, busy, onPick }: { job: LlmJob; pick: { provider: string; model: string }; busy: boolean; onPick: (p: { provider: string; model: string }) => void }) {
  const writers = job.writers ?? [];
  const chosen = writers.find((w) => w.provider === pick.provider);
  const moved = pick.provider !== job.provider || pick.model !== job.model;
  return (
    <div className="rc-plain-row" role="row" data-rc="llm-job" data-moved={moved || undefined}>
      <span className="rc-plain-cell" role="cell" data-kind="text" data-label="Job">{job.label}</span>
      <span className="rc-plain-cell" role="cell" data-kind="text" data-label="Where">{job.where}</span>
      <span className="rc-plain-cell" role="cell" data-kind="text" data-label="Provider">
        <select className="rc-input" aria-label={`${job.label}: provider`} value={pick.provider} disabled={busy || writers.length === 0}
          onChange={(e) => onPick(pickProvider(job, e.target.value, pick))}>
          {writers.map((w) => (
            <option key={w.provider} value={w.provider} disabled={writerGreyed(w, job)}>
              {w.label}{w.missing ? ` (needs ${w.missing})` : w.selectable === false ? ' (not for this job)' : ''}
            </option>
          ))}
        </select>
      </span>
      <span className="rc-plain-cell" role="cell" data-kind="text" data-label="Model">
        <select className="rc-input" aria-label={`${job.label}: model`} value={pick.model} disabled={busy || !chosen}
          onChange={(e) => onPick({ provider: pick.provider, model: e.target.value })}>
          {(chosen?.models ?? [pick.model]).map((m) => <option key={m} value={m}>{m}</option>)}
        </select>
      </span>
      <span className="rc-plain-cell" role="cell" data-kind="text" data-label="Fee">{(chosen?.paid ?? job.paid) ? 'paid · off-peak' : 'no fee'}</span>
    </div>
  );
}

export function LlmWriters() {
  const [state, setState] = useState<WritersState>({ status: 'loading' });
  const [picks, setPicks] = useState<Picks>({});
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [ask, setAsk] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    void readWriters().then((next) => {
      if (!live) return;
      setState(next);
      if (next.status === 'ready') setPicks(picksOf(next.jobs));
    });
    return () => {
      live = false;
    };
  }, []);
  const jobs = state.status === 'ready' ? state.jobs : [];
  const changes = changesFor(jobs, picks);
  const pending = new Set(jobs.filter((job) => job.writer_key && job.writer_key in changes).map((job) => job.job)).size;
  const paid = jobs.filter((job) => job.paid);

  const go = (c: Record<string, string> | null, confirm: boolean) => {
    setBusy(true);
    setNote(null);
    setAsk(null);
    void saveWriters(c, confirm).then((a) => {
      setBusy(false);
      if (a.status === 'saved') {
        setState({ status: 'ready', jobs: a.jobs });
        setPicks(picksOf(a.jobs));
        setNote('Saved: each job uses its pair the next time it starts.');
      } else if (a.status === 'confirm') setAsk(a.paid);
      else setNote(a.detail);
    });
  };

  return (
    <section className="rc-panel rc-settings-page" data-rc="settings-llm">
      <h2 className="rc-settings-heading">LLM writers</h2>
      <p className="rc-setting-about">One writer per job. A saved pair is used the next time the job starts; a run already going keeps its pair.</p>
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
            <div className="rc-plain-table" role="table" aria-label="LLM jobs and the writer each runs on"
              style={{ gridTemplateColumns: 'minmax(0, auto) minmax(0, auto) max-content max-content minmax(0, auto)' }}>
              <div className="rc-plain-row" role="row">
                {WRITER_COLUMNS.map((column) => (
                  <span className="rc-plain-head" role="columnheader" data-kind="text" key={column.key}>{column.label}</span>
                ))}
              </div>
              {jobs.map((job) => (
                <WriterRow key={job.job} job={job} pick={picks[job.job] ?? { provider: job.provider, model: job.model }} busy={busy}
                  onPick={(p) => setPicks({ ...picks, [job.job]: p })} />
              ))}
            </div>
            <div className="rc-filter-bar rc-threshold-bar" data-rc="llm-save">
              <span data-rc="llm-save-state">{pending === 0 ? 'Every job runs on the pair shown' : `${pending} job${pending === 1 ? '' : 's'} moved, not saved`}</span>
              <button type="button" className="rc-button" data-rc="llm-save-press" disabled={busy || pending === 0} onClick={() => go(changes, false)}>Save</button>
              <button type="button" className="rc-button" data-rc="llm-undo" disabled={busy || pending === 0} onClick={() => setPicks(picksOf(jobs))}>Undo</button>
              <button type="button" className="rc-button" data-rc="llm-reset" disabled={busy} onClick={() => go(null, false)}>Reset to defaults</button>
            </div>
            {note !== null && <p className="rc-scan-settings-note" data-rc="llm-note">{note}</p>}
          </>
        )}
      </div>
      {ask !== null && (
        <Dialog
          title="Move to a paid writer?"
          onDismiss={() => setAsk(null)}
          actions={
            <>
              <button type="button" className="rc-button" onClick={() => setAsk(null)}>Cancel</button>
              <button type="button" className="rc-button" data-variant="primary" data-rc="llm-confirm-paid" onClick={() => go(changes, true)}>Save, paid</button>
            </>
          }
        >
          <p>{ask}</p>
        </Dialog>
      )}
    </section>
  );
}
