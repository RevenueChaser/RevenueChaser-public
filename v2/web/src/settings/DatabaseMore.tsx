/** The Database page under the LLM writers (#2190): v1's need catalog, routes and Board inputs, each folded as v1
 * folds them (`module_settings/report.py` `_database_more`). Read-only; the request log and the automations are
 * Grafana's (Logs and Jobs RC groups), so they are not drawn here. */
import { useEffect, useState, type ReactNode } from 'react';

import { Chip, Notice, SkeletonRows } from '../components';
import {
  BOARD_INPUTS_URL,
  NEEDS_URL,
  catalogGroups,
  countWords,
  fieldValue,
  freshRule,
  lagWords,
  pickBoards,
  pickNeeds,
  readPart,
  stateNote,
  whenWords,
  type BoardCard,
  type NeedRow,
  type Needs,
  type PartState,
  type SettingField,
} from './more';

function usePart<T>(url: string, pick: (body: Record<string, unknown>) => T | undefined): PartState<T> {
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
function Part<T>({ rc, title, about, state, summary, children }: {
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

const STATE_TONE: Record<string, 'pos' | 'amber' | 'neg'> = { fresh: 'pos', stale: 'amber', missing: 'neg', unreadable: 'neg' };
const CATALOG_HEAD = ['Need', 'State', 'Newest day', 'Rows', 'Fresh if', 'Served from', 'Read by'];

function NeedLine({ row }: { row: NeedRow }) {
  const lag = lagWords(row);
  const name = (
    <span className="rc-more-cell" role="cell">
      <code className="rc-more-code">{row.need}</code>
      <span className="rc-more-dim">{row.ask_param ? `asked by ${row.ask_param}${row.ask_required ? ' (required)' : ''}` : 'asked with no argument'}</span>
    </span>
  );
  const state = (
    <span className="rc-more-cell" role="cell">
      <Chip tone={STATE_TONE[row.state] ?? 'neg'} label={row.state} />
      {lag !== null && <span className="rc-more-dim">{lag}</span>}
    </span>
  );
  if (row.error) {
    return (
      <div className="rc-more-row" role="row" data-need={row.need} data-state={row.state}>
        {name}
        {state}
        <span className="rc-more-cell rc-more-err" role="cell">{row.error}</span>
      </div>
    );
  }
  const readBy = [...row.declared.map((b) => ({ b, own: true })), ...row.planned.map((b) => ({ b, own: false }))];
  return (
    <div className="rc-more-row" role="row" data-need={row.need} data-state={row.state}>
      {name}
      {state}
      <span className="rc-more-cell" role="cell">{row.newest_day ?? '—'}</span>
      <span className="rc-more-cell rc-more-num" role="cell">
        {row.rows === null ? '—' : row.rows.toLocaleString('en-US')}
        {row.keys !== null && <span className="rc-more-dim">{row.keys.toLocaleString('en-US')} keys</span>}
      </span>
      <span className="rc-more-cell" role="cell">{freshRule(row)}</span>
      <span className="rc-more-cell" role="cell">
        <span><code className="rc-more-code">{row.kind ?? '—'}</code> · <code className="rc-more-code">{row.table ?? '—'}</code></span>
        <span className="rc-more-dim">{row.dataset ?? 'several datasets'}</span>
      </span>
      <span className="rc-more-cell rc-more-chips" role="cell">
        {readBy.length === 0 ? <span className="rc-more-dim">no board yet</span> : readBy.map(({ b, own }) => (
          <span key={`${b}-${own}`} className="rc-more-board" data-own={own} title={own ? "the board's own READS" : 'planned, not declared yet'}>{b}</span>
        ))}
      </span>
    </div>
  );
}

function Catalog({ needs }: { needs: Needs }) {
  return (
    <>
      {needs.readers_error && <Notice tone="amber" detail={needs.readers_error}>Who reads which need could not be read.</Notice>}
      {catalogGroups(needs.catalog).map((group) => (
        <details className="rc-more-group" key={group.file} open={group.open || undefined} data-rc="need-group" data-file={group.file}>
          <summary>
            <span className="rc-more-file">{group.file}</span> <span className="rc-more-dim">{countWords(group.rows)}</span>
          </summary>
          <div className="rc-more-grid rc-more-needs" role="table" aria-label={`Needs answered from ${group.file}`}>
            <div className="rc-more-row" role="row">
              {CATALOG_HEAD.map((h) => (
                <span className="rc-more-cell rc-more-th" role="columnheader" key={h}>{h}</span>
              ))}
            </div>
            {group.rows.map((row) => (
              <NeedLine key={row.need} row={row} />
            ))}
          </div>
        </details>
      ))}
      <p className="rc-more-legend">
        <span className="rc-more-board" data-own="true">board</span> the board&apos;s own READS ·{' '}
        <span className="rc-more-board" data-own="false">board</span> planned, not declared yet
      </p>
    </>
  );
}

function Routes({ needs }: { needs: Needs }) {
  return (
    <div className="rc-more-grid rc-more-routes" role="table" aria-label="The read-only routes a board asks">
      {needs.routes.map((r) => (
        <div className="rc-more-row" role="row" key={`${r.method} ${r.path}`}>
          <span className="rc-more-cell" role="cell"><span className="rc-more-verb">{r.method}</span></span>
          <span className="rc-more-cell" role="cell"><code className="rc-more-code">{r.path}</code></span>
          <span className="rc-more-cell rc-more-what" role="cell">{r.what}</span>
        </div>
      ))}
    </div>
  );
}

function Field({ field }: { field: SettingField }) {
  return (
    <div className="rc-more-row" role="row" data-setting={field.key}>
      <span className="rc-more-cell" role="cell">{field.label ?? field.key}</span>
      <span className="rc-more-cell rc-more-num" role="cell">
        {fieldValue(field)}
        {field.overridden && <span className="rc-more-dim" data-rc="setting-custom">custom (default {fieldValue(field, field.default)})</span>}
      </span>
      <span className="rc-more-cell rc-more-dim rc-more-right" role="cell">{field.range ?? ''}</span>
    </div>
  );
}

function Fields({ title, fields }: { title: string; fields: readonly SettingField[] }) {
  if (fields.length === 0) return null;
  return (
    <div className="rc-more-grid rc-more-fields" role="table" aria-label={title}>
      <div className="rc-more-row" role="row">
        <span className="rc-more-cell rc-more-th" role="columnheader">{title}</span>
        <span className="rc-more-cell rc-more-th rc-more-num" role="columnheader">Value</span>
        <span className="rc-more-cell rc-more-th rc-more-right" role="columnheader">Range</span>
      </div>
      {fields.map((f) => (
        <Field key={f.key} field={f} />
      ))}
    </div>
  );
}

function Board({ card }: { card: BoardCard }) {
  const note = stateNote(card);
  const win = Object.entries(card.window ?? {}).filter(([, v]) => v);
  const s = card.settings;
  return (
    <details className="rc-more-group" data-rc="board-input" data-board={card.key}>
      <summary>
        <span className="rc-more-board-name">{card.label}</span>
        {card.as_of && <span className="rc-more-dim"> as of {whenWords(card.as_of)}</span>}
      </summary>
      <div className="rc-more-board-body">
        {card.reads.length > 0 && (
          <div className="rc-more-grid rc-more-reads" role="table" aria-label={`What ${card.label} reads`}>
            <div className="rc-more-row" role="row">
              {['From', 'Reads', 'Table', 'File'].map((h) => (
                <span className="rc-more-cell rc-more-th" role="columnheader" key={h}>{h}</span>
              ))}
            </div>
            {card.reads.map((r, i) => (
              <div className="rc-more-row" role="row" key={i}>
                <span className="rc-more-cell" role="cell">{r.from}</span>
                <span className="rc-more-cell" role="cell">{r.name ?? '—'}{r.planned && <span className="rc-more-dim"> (planned)</span>}</span>
                <span className="rc-more-cell" role="cell"><code className="rc-more-code">{r.table ?? '—'}</code></span>
                <span className="rc-more-cell rc-more-right" role="cell">{r.to ?? <span className="rc-more-dim">{r.note}</span>}</span>
              </div>
            ))}
          </div>
        )}
        <dl className="rc-more-kv">
          <dt>Price basis</dt>
          <dd>{card.price_basis || '—'}</dd>
          {win.length > 0 && (
            <>
              <dt>Window</dt>
              <dd>{win.map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ')}</dd>
            </>
          )}
        </dl>
        {card.params.length > 0 && (
          <ul className="rc-more-params">
            {card.params.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}
        {note && <Notice tone={note.tone}>{note.text}</Notice>}
        {card.funnel_steps.length > 0 && (
          <div className="rc-more-grid rc-more-funnel" role="table" aria-label={`${card.label}: universe to scored`}>
            {card.funnel_steps.map((st, i) => (
              <div className="rc-more-row" role="row" key={i}>
                <span className="rc-more-cell" role="cell">
                  {st.kind === 'note' ? '⚠ ' : ''}
                  {st.label ?? st.key}
                  {st.by_design && <span className="rc-more-dim"> (by design)</span>}
                </span>
                <span className="rc-more-cell rc-more-num" role="cell">{st.count === null || st.count === undefined ? '—' : st.count.toLocaleString('en-US')}</span>
              </div>
            ))}
          </div>
        )}
        {s && (
          <>
            <Fields title="Inputs" fields={s.inputs ?? []} />
            <Fields title="Fine tuning" fields={s.fine ?? []} />
            {s.derived && (
              <p className="rc-more-dim">
                {s.derived.label}: <b>{String(s.derived.value ?? '—')}</b> (read-only)
              </p>
            )}
            <p className="rc-more-dim">Read-only here; a board that can change its inputs does so on its own screen.</p>
          </>
        )}
      </div>
    </details>
  );
}

export function DatabaseMore() {
  const needs = usePart(NEEDS_URL, pickNeeds);
  const boards = usePart(BOARD_INPUTS_URL, pickBoards);
  return (
    <>
      <Part rc="settings-needs" title="Need catalog" state={needs}
        about="What a board can ask the store for, the served file that answers it, and how fresh it is. The state is read with the data flow, at most a minute old. The request log is on the Logs page."
        summary={(n) => `${n.catalog.length} needs · ${['fresh', 'stale', 'missing', 'unreadable'].filter((s) => n.counts[s]).map((s) => `${n.counts[s]} ${s}`).join(' · ')}`}>
        {(n) => <Catalog needs={n} />}
      </Part>
      <Part rc="settings-routes" title="Routes" state={needs}
        about="The read-only addresses a board asks: no provider call, no write."
        summary={(n) => `${n.routes.length} routes · read-only`}>
        {(n) => <Routes needs={n} />}
      </Part>
      <Part rc="settings-board-inputs" title="Board inputs" state={boards}
        about="What each board reads and its inputs at the values its next run uses; a saved value says its default."
        summary={(b) => `${b.length} boards`}>
        {(b) => b.map((card) => <Board key={card.key} card={card} />)}
      </Part>
    </>
  );
}
