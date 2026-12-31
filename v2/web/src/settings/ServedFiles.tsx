/** The Database page's file parts, v1's `control_render` on the same model: Serving builds, one fold a served file (its
 * journey from the source to the SSD file, its tables with example rows, the boards that read it) and the board files.
 * Nothing here starts a job; an example read is one SELECT on the live file. */
import { useState } from 'react';

import { Chip } from '../components';
import { plainDays } from '../format/format';
import { FILES_URL, cellWords, pickFiles, readSample, structure, type Build, type FileTable, type Reader, type Sample, type ServedFile, type Step } from './files';
import { Code, Dim, Grid, Part, usePart } from './part';

const list = (names: readonly string[]) => (names.length === 0 ? '—' : names.join(', '));

function Builds({ rows }: { rows: readonly Build[] }) {
  return (
    <Grid label="Serving builds" className="rc-more-builds" head={['File', 'Mode', 'Last build', 'Parquet', 'Last audit round', 'Keys owed']}
      rows={rows.map((b) => ({
        id: b.file,
        cells: [
          <Code key="f">{b.file}</Code>,
          <span key="m">{b.mode}{b.mode_note && <Dim> · {b.mode_note}</Dim>}</span>,
          plainDays(b.built ?? '—'),
          b.parquet,
          <span key="a">{b.audit}{b.audit_found && <> · <span data-tone={b.differs ? 'amber' : 'pos'}>{b.audit_found}</span></>}{b.audit_at && <Dim> · {plainDays(b.audit_at)}</Dim>}</span>,
          b.owed === null ? '—' : <span key="o" data-tone="amber">{b.owed}</span>,
        ],
      }))} />
  );
}

/** Source → HDD raw → HDD Parquet → SSD file, a line a build step. */
function Journey({ steps }: { steps: readonly Step[] }) {
  return (
    <Grid label="From the source to the file" className="rc-more-journey" head={['Step', 'From', 'HDD raw', 'HDD Parquet', 'Build', 'Writes']}
      rows={steps.map((s) => ({
        id: s.dataset,
        cells: [
          <span key="s" className="rc-more-stack"><span>{s.step}. {s.label}</span><Code>{s.dataset}</Code><Dim>{s.state} · {s.role_words}</Dim></span>,
          <span key="f" className="rc-more-stack">
            <span>{s.sources.length > 0 ? s.sources.join(', ') : s.from.length > 0 ? s.from.map((o) => `step ${o.step}`).join(', ') : '—'}</span>
            {s.limits && <Dim>{s.limits}</Dim>}
          </span>,
          s.raw,
          s.parquet,
          <span key="b" className="rc-more-stack"><span>{s.cadence || '—'}</span>{s.next && <Dim>{s.next}</Dim>}<Dim>checked {s.checked} · source as of {s.source_as_of}</Dim></span>,
          s.tables.length === 0 ? '—' : <Code key="t">{list(s.tables)}</Code>,
        ],
      }))} />
  );
}

function Readers({ boards }: { boards: readonly Reader[] }) {
  return (
    <Grid label="The boards that read it" className="rc-more-readers" head={['Board', 'Tables', 'Needs', 'Writes', 'Also reads']}
      rows={boards.map((r) => ({
        id: r.board,
        cells: [
          <span key="b" className="rc-more-stack"><span>{r.board}{r.planned && <Dim> (planned)</Dim>}</span><Dim>{r.group}</Dim></span>,
          <Code key="t">{list(r.tables)}</Code>,
          <Code key="n">{list(r.needs)}</Code>,
          r.writes === null ? '—' : <Code key="w">{r.writes}</Code>,
          r.also_reads.length === 0 ? '—' : <Code key="a">{list(r.also_reads)}</Code>,
        ],
      }))} />
  );
}

/** One table: a line a column, five example rows beside it, read when the fold opens and again on the press. */
function Table({ file, table }: { file: string; table: ReturnType<typeof structure>[number] }) {
  const [sample, setSample] = useState<Sample | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const live = table.sampled && table.built;
  const read = async (kept: boolean) => {
    setBusy(true);
    const got = await readSample(table.name, kept);
    setBusy(false);
    if ('error' in got) return setSaid(got.error);
    setSample(got.data);
    const clock = new Date().toLocaleTimeString('en-GB', { timeZone: 'Europe/Amsterdam', hour: '2-digit', minute: '2-digit' });
    setSaid(kept ? null : `read again at ${clock} · ${got.data.rows.length} rows · no provider call`);
  };
  const rows = sample?.rows ?? [];
  const cell = (column: string, row: readonly unknown[]) => cellWords(row[sample?.columns.indexOf(column) ?? -1]);
  return (
    <details className="rc-more-group" data-rc="file-table" data-table={table.name} onToggle={(e) => e.currentTarget.open && live && sample === null && !busy && void read(true)}>
      <summary><Code>{table.name}</Code> <Dim>{table.columns.length} columns{table.sampled ? ' · example rows' : ''}</Dim></summary>
      {live && (
        <p className="rc-fx-go">
          <button type="button" className="rc-button" disabled={busy} onClick={() => void read(false)}>Refresh the example rows</button>
          <span className="rc-more-dim" role="status">{said ?? `reads 5 rows of ${file} · no provider call`}</span>
        </p>
      )}
      {table.sampled && !table.built && <p className="rc-more-dim">the file is not built yet: these are the columns the code declares</p>}
      <div className="rc-more-scroll">
        <div className="rc-more-grid rc-more-columns" role="table" aria-label={`Columns of ${table.name}`} style={{ gridTemplateColumns: rows.length === 0 ? '240px 160px minmax(0, 1fr)' : `minmax(150px, 1fr) 90px 130px${' minmax(110px, 1fr)'.repeat(rows.length)}` }}>
          <div className="rc-more-row" role="row">
            {['Column', 'Type', 'From', ...rows.map((_, i) => `Row ${i + 1}`)].map((h) => <span className="rc-more-cell rc-more-th" role="columnheader" key={h}>{h}</span>)}
          </div>
          {table.columns.map((c) => (
            <div className="rc-more-row" role="row" key={c.name}>
              <span className="rc-more-cell" role="cell"><Code>{c.name}</Code></span>
              <span className="rc-more-cell rc-more-dim" role="cell">{c.type}</span>
              <span className="rc-more-cell" role="cell">{c.from ?? '—'}</span>
              {rows.map((row, i) => <span className="rc-more-cell rc-more-ex" role="cell" key={i} title={cell(c.name, row)}><span>{cell(c.name, row)}</span></span>)}
            </div>
          ))}
        </div>
      </div>
      {table.notes.map((n) => <p className="rc-more-dim" key={n}>{n}</p>)}
    </details>
  );
}

function Tables({ tables }: { tables: readonly FileTable[] }) {
  return tables.map((t) => (
    <div className="rc-more-tcols" key={t.name}>
      <Code>{t.name}</Code>
      <span className="rc-more-dim">{t.columns.map(([name, type]) => `${name} ${type}`).join(' · ')}</span>
    </div>
  ));
}

function File({ file }: { file: ServedFile }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="rc-more-group" data-rc="served-file" data-file={file.name} onToggle={(e) => e.target === e.currentTarget && setOpen(e.currentTarget.open)}>
      <summary><span className="rc-more-file">{file.name}</span> <Dim>{file.words} · {file.readers.line}</Dim></summary>
      {open && (
        <div className="rc-more-board-body">
          <p className="rc-more-dim">file <Code>{file.path}</Code> · raw <Code>{file.roots.raw}</Code> · Parquet <Code>{file.roots.parquet}</Code> · folder counts {file.walked}</p>
          {file.steps.length > 0 && <Journey steps={file.steps} />}
          <h3 className="rc-more-sub">Boards that read it</h3>
          {file.readers.boards.length === 0 ? <p className="rc-more-dim">no board reads it yet</p> : <Readers boards={file.readers.boards} />}
          <h3 className="rc-more-sub">Tables</h3>
          {structure(file).map((t) => <Table key={t.name} file={file.name} table={t} />)}
        </div>
      )}
    </details>
  );
}

export function ServedFiles() {
  const state = usePart(FILES_URL, pickFiles);
  return (
    <>
      <Part rc="settings-builds" title="Serving builds" state={state}
        about="How each served file got its last build: on a copy of the live file or built whole, the audit's last round, and the keys still owed a rebuild."
        summary={(f) => `${f.builds.live} · ${f.builds.owed}`}>
        {(f) => (f.builds.rows.length === 0 ? <p className="rc-more-dim">no served file has been built yet</p> : <Builds rows={f.builds.rows} />)}
      </Part>
      <Part rc="settings-files" title="Served files" state={state}
        about="Each file from its source to the SSD: the build steps, the boards that read it, and its tables with a few example rows."
        summary={(f) => `${f.files.length} files`}>
        {(f) => f.files.map((file) => <File key={file.name} file={file} />)}
      </Part>
      <Part rc="settings-board-files" title="Board files" state={state}
        about="The file each board writes for itself, its tables and columns, and the boards that also read it."
        summary={(f) => f.board_files.line}>
        {(f) => f.board_files.files.map((b) => (
          <details className="rc-more-group" data-rc="board-file" data-file={b.name} key={b.name}>
            <summary><span className="rc-more-file">{b.name}</span> <Dim>{b.words}</Dim></summary>
            <div className="rc-more-board-body">
              <p className="rc-more-dim">path <Code>{b.path}</Code>{b.also.length > 0 && <> · Also read by {b.also.map((name) => <Chip key={name} label={name} />)}</>}</p>
              <Tables tables={b.tables} />
            </div>
          </details>
        ))}
      </Part>
    </>
  );
}
