/** Under the Fetch/Health frame beside the universe and the fills: what v1 keeps there (`control_render.render_fetch`):
 * the IBKR gateway with its login, the stock filter of each board, the folder counts' age with their recount, and for
 * each served file the coverage, the open problems row by row and the last three runs. */
import { useEffect, useState } from 'react';

import { Chip, Notice, RawError } from '../components';
import { plainDays } from '../format/format';
import { runJob } from '../screener/refresh';
import { CONTROL_URL, pickControl, pressFilter, readLogin, type ControlPart, type Health, type StockFilter } from './files';
import { Code, Dim, Grid, Part, Unread, usePart, useReads } from './part';

function Gateway({ gateway }: { gateway: ControlPart['gateway'] }) {
  const [said, setSaid] = useState<string | null>(null);
  const login = async () => {
    // Opened on the press itself: a browser blocks a window that opens after an answer.
    const tab = window.open('', '_blank');
    if (tab === null) return setSaid('the browser blocked the new tab');
    const got = await readLogin();
    if ('error' in got) {
      tab.close();
      setSaid(got.error);
    } else {
      tab.opener = null;
      tab.location.href = got.data;
      setSaid(null);
    }
  };
  return (
    <p className="rc-fx-go" data-rc="gateway">
      <Chip label="IBKR gateway" value={gateway.state} tone={gateway.ok ? 'pos' : 'amber'} />
      <Dim>{gateway.words}</Dim>
      {gateway.login && <button type="button" className="rc-button" onClick={() => void login()}>Log in</button>}
      {said && <span className="rc-more-dim" role="status">{said}</span>}
    </p>
  );
}

function Filter({ filter }: { filter: StockFilter }) {
  const { reread } = useReads();
  const [on, setOn] = useState(filter.on);
  useEffect(() => setOn(filter.on), [filter.on]);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const press = async () => {
    setBusy(true);
    const got = await pressFilter(filter.name, !on);
    setBusy(false);
    if ('error' in got) return setSaid(got.error);
    setOn(got.data);
    setSaid(null);
    reread();
  };
  return (
    <button type="button" className="rc-fx-useg" data-rc="stock-filter" data-name={filter.name} aria-pressed={on === true} disabled={on === null || busy} onClick={() => void press()}>
      <b>{filter.label}: {on === null ? 'not known' : on ? 'on' : 'off'}</b>
      <span className="rc-fx-uw">{said ?? filter.words}</span>
    </button>
  );
}

function Folders({ walked }: { walked: string }) {
  const { reread } = useReads();
  const [said, setSaid] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const recount = async () => {
    setBusy(true);
    setSaid('Queued…');
    const ended = await runJob('storage-picture', '', 'Recount', (status) => setSaid(status === 'running' ? 'Counting…' : 'Queued…'), fetch, undefined, true);
    setBusy(false);
    setSaid(ended.ok ? 'Counted.' : ended.said);
    if (ended.ok) reread();
  };
  return (
    <p className="rc-fx-go" data-rc="folders">
      <Dim>The HDD folder counts on Database are not read live · last count: {walked}</Dim>
      <button type="button" className="rc-button" disabled={busy} title="Counts the files and bytes of the HDD raw and Parquet folders again: about half a minute, no provider call" onClick={() => void recount()}>Recount folders</button>
      {said && <span className="rc-more-dim" role="status">{said}</span>}
    </p>
  );
}

function Runs({ datasets }: { datasets: readonly Health[] }) {
  const rows = datasets.flatMap((d) => d.runs.map((r, i) => ({
    id: `${d.dataset}-${i}`,
    cells: [<Code key="d">{d.dataset}</Code>, plainDays(r.when ?? '—'), r.result ?? '—', plainDays(r.as_of ?? '—'), r.rows, r.calls, r.result === 'failed' && r.note ? <RawError key="n" words="The build did not finish">{r.note}</RawError> : r.note ?? '—'],
  })));
  if (rows.length === 0) return <p className="rc-more-dim">no run on record for any dataset of this file</p>;
  return <Grid label="The last three runs of each dataset" className="rc-more-runs" head={['Dataset', 'When', 'Result', 'As of', 'Rows', 'Calls', 'Note']} rows={rows} />;
}

function DatasetHealth({ d }: { d: Health }) {
  const share = d.coverage?.share ?? null;
  return (
    <div className="rc-more-dsline" data-rc="dataset-health" data-dataset={d.dataset}>
      <Code>{d.dataset}</Code>
      {d.coverage === null ? <Dim>no coverage measured</Dim> : (
        <span className="rc-more-cov" data-tone={d.coverage.ok === null ? 'neutral' : d.coverage.ok ? 'pos' : 'amber'}>
          {share !== null && <span className="rc-more-bar" role="img" aria-label={`coverage ${Math.round(share * 100)} percent`}><i style={{ width: `${Math.min(100, Math.max(0, share * 100))}%` }} /></span>}
          {d.coverage.text}
        </span>
      )}
      {d.open > 0 ? (
        <details>
          <summary>Open problems <b>{d.open.toLocaleString('en-US')}</b></summary>
          <ol className="rc-more-problems">
            {d.issues.map((i, n) => <li key={n}><Code>{i.kind}</Code> {plainDays(i.detail)} <Dim>{i.key} · since {i.since}</Dim></li>)}
            {d.open > d.issues.length && <li className="rc-more-dim">… {(d.open - d.issues.length).toLocaleString('en-US')} more in build_issues</li>}
          </ol>
        </details>
      ) : <Dim>no open problem</Dim>}
    </div>
  );
}

export function Control() {
  const state = usePart(CONTROL_URL, pickControl);
  const data = state.status === 'ready' ? state.data : null;
  return (
    <>
      {data && data.errors.length > 0 && <Errors errors={data.errors} />}
      <section className="rc-panel rc-settings-page" data-rc="settings-control">
        <h2 className="rc-settings-heading">Gateway, folders and stock filter</h2>
        {data === null ? <Unread title="Gateway, folders and stock filter" state={state} /> : (<>
          <Gateway gateway={data.gateway} />
          <Folders walked={data.walked} />
          <h3 className="rc-more-sub">Stock filter</h3>
          <p className="rc-setting-about rc-flow-about">
            Per board, off until you turn it on. Hides small, illiquid stocks: a stock is shown when its market cap is at least $50M or its 20-day
            average dollar volume is at least $1M, and stays until both fall under $40M / $0.8M. ETFs and trusts are never hidden.
          </p>
          <div className="rc-fx-filters" role="group" aria-label="Stock filter switches">
            {data.filters.map((f) => <Filter key={f.name} filter={f} />)}
          </div>
        </>)}
      </section>
      <Part rc="settings-health" title="Coverage, open problems and last runs" state={state}
        about="For each served file: how much of what it should hold it holds, the rows with a problem, and the last three runs of each dataset."
        summary={(c) => `${c.files.reduce((n, f) => n + f.open, 0).toLocaleString('en-US')} open problems in ${c.files.length} files`}>
        {(c) => c.files.map((f) => (
          <details className="rc-more-group" data-rc="file-health" data-file={f.name} key={f.name}>
            <summary><span className="rc-more-file">{f.name}</span> <Dim>{f.datasets.length} {f.datasets.length === 1 ? 'dataset' : 'datasets'} · {f.open.toLocaleString('en-US')} open</Dim></summary>
            <div className="rc-more-board-body">
              {f.datasets.map((d) => <DatasetHealth key={d.dataset} d={d} />)}
              <Runs datasets={f.datasets} />
            </div>
          </details>
        ))}
      </Part>
    </>
  );
}

/** v1's "Some queries failed": the reads behind this page that raised, each with its place and its line. */
export function Errors({ errors }: { errors: ControlPart['errors'] }) {
  return (
    <div data-rc="settings-errors">
      <Notice tone="neg">Some queries failed</Notice>
      <ul className="rc-more-errors">
        {errors.map((e) => <li key={`${e.table} ${e.where}`}><RawError words={`${e.table} could not be read`}>{`${e.where}: ${e.error}`}</RawError></li>)}
      </ul>
    </div>
  );
}
