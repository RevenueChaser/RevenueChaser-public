/** The Database page's LLM writers (#1318): which writer and model each LLM job runs on, chosen here and saved
 * (avo 12 Dec 2026, "sunun aynisini istiyorum, ama provider secilebilir halini"; decisions D1-D3 A).
 *
 * v1's card, with the provider and the model each a menu; the model menu follows the provider. A writer whose key is
 * not on this box is offered greyed, named by its variable. Save sends only the jobs that moved, writer and model
 * together; a move to a paid writer asks first (D2), with the dashboard's own words, and only a confirmed second
 * press carries `confirm_paid`. Reset puts every job back on its default. A job uses its pair the next time it starts.
 *
 * A second pair beside it is the job's backup, asked while the main one is busy or fails (avo 28 Dec 2026, "Ikincil model
 * secilebilsin"): another provider than the main one, none by default. A job that takes none says why.
 * Read and written through the door's proxy (`/api/settings/llm-writers`, READ; `/save` and `/reset`, WRITE).
 */
import { useEffect, useState } from 'react';

import type { ColumnSpec } from '../board/envelope';
import { Dialog, Notice, SkeletonRows } from '../components';
import { readPart } from './more';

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
  backup_provider?: string;
  backup_model?: string;
  /** The writers this job's backup may be, by provider. */
  backup_writers?: string[];
  backup_writer_key?: string;
  backup_model_key?: string;
  /** Why the job takes no backup; empty when it takes one. */
  no_backup?: string;
};
export type WritersState = { status: 'loading' } | { status: 'ready'; jobs: LlmJob[] } | { status: 'down' } | { status: 'failed'; detail: string };
/** The two pairs a job is set to on this page; `backup` and `backupModel` are `none` without a backup. */
export type Pick = { provider: string; model: string; backup: string; backupModel: string };
/** By job id. */
export type Picks = Record<string, Pick>;
export type SaveAnswer = { status: 'saved'; jobs: LlmJob[] } | { status: 'confirm'; paid: string } | { status: 'refused'; detail: string };

export const WRITERS_URL = '/api/v1/proxy/api/settings/llm-writers';
/** The dashboard's word for no backup, as the provider and as the model (`core/llm_jobs.py`). */
export const NO_BACKUP = 'none';
const CONFIRM = 'confirm the paid writer first';

export async function readWriters(get: typeof fetch = fetch): Promise<WritersState> {
  const read = await readPart(WRITERS_URL, (body) => body.jobs as LlmJob[] | undefined, get);
  return read.status === 'ready' ? { status: 'ready', jobs: read.data } : read;
}

export const WRITER_COLUMNS: readonly ColumnSpec[] = [
  { key: 'job', label: 'Job', kind: 'text' },
  { key: 'main', label: 'Main', kind: 'text' },
  { key: 'backup', label: 'Backup', kind: 'text' },
  { key: 'fee', label: 'Fee', kind: 'text' },
];

/** The DeepSeek API is the one writer held to off-peak hours. */
export function feeWords(paid: boolean, provider: string): string {
  if (!paid) return 'no fee';
  return provider === 'deepseek' ? 'paid · off-peak' : 'paid';
}

function pickOf(job: LlmJob): Pick {
  return { provider: job.provider, model: job.model, backup: job.backup_provider ?? NO_BACKUP, backupModel: job.backup_model ?? NO_BACKUP };
}

/** Every job at the pairs it runs with now. */
export function picksOf(jobs: readonly LlmJob[]): Picks {
  return Object.fromEntries(jobs.map((job) => [job.job, pickOf(job)]));
}

const modelsOf = (job: LlmJob, provider: string): string[] => job.writers?.find((w) => w.provider === provider)?.models ?? [];

/** A job moved to `provider`: its model becomes that writer's first, or stays when that writer has it. A backup on that same
 * provider goes, because a writer cannot stand in for itself. */
export function pickProvider(job: LlmJob, provider: string, now: Pick): Pick {
  const models = modelsOf(job, provider);
  const model = models.includes(now.model) ? now.model : (models[0] ?? now.model);
  return { ...now, provider, model, ...(now.backup === provider ? { backup: NO_BACKUP, backupModel: NO_BACKUP } : {}) };
}

/** A job given `provider` as its backup (with that writer's first model), or none. */
export function pickBackup(job: LlmJob, provider: string, now: Pick): Pick {
  const model = provider === NO_BACKUP ? undefined : modelsOf(job, provider)[0];
  return { ...now, backup: model ? provider : NO_BACKUP, backupModel: model ?? NO_BACKUP };
}

/** What a Save sends: each moved pair's writer and model together, by the keys the dashboard named. */
export function changesFor(jobs: readonly LlmJob[], picks: Picks): Record<string, string> {
  const out: Record<string, string> = {};
  for (const job of jobs) {
    const pick = picks[job.job];
    if (!pick) continue;
    const now = pickOf(job);
    if (job.writer_key && job.model_key && (pick.provider !== now.provider || pick.model !== now.model)) {
      out[job.writer_key] = pick.provider;
      out[job.model_key] = pick.model;
    }
    if (job.backup_writer_key && job.backup_model_key && (pick.backup !== now.backup || pick.backupModel !== now.backupModel)) {
      out[job.backup_writer_key] = pick.backup;
      out[job.backup_model_key] = pick.backupModel;
    }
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

/** The writer's name in a menu 98 px wide: "DeepSeek API (paid, off-peak)" is DeepSeek there; the fee has its own column. */
const shortName = (w: Writer): string => w.label.split(' ')[0] || w.provider;

/** The backup menu's writers: those the dashboard offers for this job, without the one that is its main writer here. */
export function backupChoices(job: LlmJob, pick: Pick): Writer[] {
  return (job.writers ?? []).filter((w) => w.provider !== pick.provider && ((job.backup_writers ?? []).includes(w.provider) || w.provider === job.backup_provider));
}

function WriterRow({ job, pick, busy, onPick }: { job: LlmJob; pick: Pick; busy: boolean; onPick: (p: Pick) => void }) {
  const writers = job.writers ?? [];
  const chosen = writers.find((w) => w.provider === pick.provider);
  const second = writers.find((w) => w.provider === pick.backup);
  const moved = Object.keys(changesFor([job], { [job.job]: pick })).length > 0;
  return (
    <div className="rc-plain-row" role="row" data-rc="llm-job" data-moved={moved || undefined}>
      <span className="rc-plain-cell" role="cell" data-kind="text" data-label="Job"><span>{job.label}<small>{job.where}</small></span></span>
      <span className="rc-plain-cell" role="cell" data-kind="text" data-label="Main">
        <span className="rc-llm-pair">
          <select className="rc-input" aria-label={`${job.label}: provider`} value={pick.provider} disabled={busy || writers.length === 0}
            onChange={(e) => onPick(pickProvider(job, e.target.value, pick))}>
            {writers.length === 0 && <option value={pick.provider}>{pick.provider}</option>}
            {writers.map((w) => (
              <option key={w.provider} value={w.provider} disabled={writerGreyed(w, job)}>
                {shortName(w)}{w.missing ? ` (needs ${w.missing})` : w.selectable === false && w.provider !== job.provider ? ' (not for this job)' : ''}
              </option>
            ))}
          </select>
          <select className="rc-input" data-part="main-model" aria-label={`${job.label}: model`} value={pick.model} disabled={busy || !chosen}
            onChange={(e) => onPick({ ...pick, model: e.target.value })}>
            {(chosen?.models ?? [pick.model]).map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
        </span>
      </span>
      <span className="rc-plain-cell" role="cell" data-kind="text" data-label="Backup">
        <span className="rc-llm-pair">
          {job.no_backup || !job.backup_writer_key ? (
            <span className="rc-llm-none">none{job.no_backup ? ` · ${job.no_backup}` : ''}</span>
          ) : (
            <>
              <select className="rc-input" aria-label={`${job.label}: backup provider`} value={pick.backup} disabled={busy}
                onChange={(e) => onPick(pickBackup(job, e.target.value, pick))}>
                <option value={NO_BACKUP}>None</option>
                {backupChoices(job, pick).map((w) => <option key={w.provider} value={w.provider}>{shortName(w)}</option>)}
              </select>
              {second && (
                <select className="rc-input" data-part="backup-model" aria-label={`${job.label}: backup model`} value={pick.backupModel} disabled={busy}
                  onChange={(e) => onPick({ ...pick, backupModel: e.target.value })}>
                  {second.models.map((m) => <option key={m} value={m}>{m}</option>)}
                </select>
              )}
            </>
          )}
        </span>
      </span>
      <span className="rc-plain-cell" role="cell" data-kind="text" data-label="Fee">
        <span>{feeWords(chosen?.paid ?? job.paid, pick.provider)}{second?.paid && <small>backup {feeWords(true, pick.backup)}</small>}</span>
      </span>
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
  const movedKeys = (keys: (string | undefined)[]) => keys.some((key) => key !== undefined && key in changes);
  const pending = jobs.filter((job) => movedKeys([job.writer_key, job.backup_writer_key])).length;
  /** The confirm is about a backup alone when no job's main pair moved. */
  const onlyBackup = !jobs.some((job) => movedKeys([job.writer_key]));

  const go = (c: Record<string, string> | null, confirm: boolean) => {
    setBusy(true);
    setNote(null);
    setAsk(null);
    void saveWriters(c, confirm).then((a) => {
      setBusy(false);
      if (a.status === 'saved') {
        setState({ status: 'ready', jobs: a.jobs });
        setPicks(picksOf(a.jobs));
        setNote('Saved: each job uses its models the next time it starts.');
      } else if (a.status === 'confirm') setAsk(a.paid);
      else setNote(a.detail);
    });
  };

  return (
    <section className="rc-panel rc-settings-page" data-rc="settings-llm">
      <h2 className="rc-settings-heading">LLM writers</h2>
      <p className="rc-setting-about rc-llm-about">
        One main and one backup model per job, used from the next time the job starts. The backup starts when the main one is busy or fails; SEC reads wait while it is busy and use
        the backup only when it fails. Every paid backup stops at the day cap and the DeepSeek API runs off-peak only; then the job waits for its main model.
      </p>
      <div className="rc-llm-body">
        {state.status === 'loading' && <SkeletonRows widths={['24%', '36%', '28%', '10%']} rows={6} running="Reading the LLM writers" />}
        {state.status === 'down' && <Notice tone="amber" detail="The dashboard behind the door did not answer.">Upstream down: dashboard.</Notice>}
        {state.status === 'failed' && <Notice tone="neg" detail={state.detail}>The LLM writers could not be read.</Notice>}
        {state.status === 'ready' && (
          <>
            <div className="rc-plain-table rc-llm-table" role="table" aria-label="LLM jobs, the writer each runs on and its backup"
              style={{ gridTemplateColumns: 'max-content max-content minmax(308px, max-content) max-content' }} /* room for both backup menus: a pick moves no column */>
              <div className="rc-plain-row" role="row">
                {WRITER_COLUMNS.map((column) => (
                  <span className="rc-plain-head" role="columnheader" data-kind="text" key={column.key}>{column.label}</span>
                ))}
              </div>
              {jobs.map((job) => (
                <WriterRow key={job.job} job={job} pick={picks[job.job] ?? pickOf(job)} busy={busy}
                  onPick={(p) => setPicks({ ...picks, [job.job]: p })} />
              ))}
            </div>
            <div className="rc-filter-bar rc-threshold-bar" data-rc="llm-save">
              <span data-rc="llm-save-state">{pending === 0 ? 'Every job runs on the models shown' : `${pending} job${pending === 1 ? '' : 's'} moved, not saved`}</span>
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
          title={onlyBackup ? 'Use a paid backup?' : 'Move to a paid writer?'}
          onDismiss={() => setAsk(null)}
          actions={
            <>
              <button type="button" className="rc-button" onClick={() => setAsk(null)}>Cancel</button>
              <button type="button" className="rc-button" data-variant="primary" data-rc="llm-confirm-paid" onClick={() => go(changes, true)}>{onlyBackup ? 'Save, paid backup' : 'Save, paid'}</button>
            </>
          }
        >
          <p>{ask}</p>
        </Dialog>
      )}
    </section>
  );
}
