/** The Backtest board (#2325; claude-coordinator `repos/revenuechaser/board_backtest/plans/2026-12-25_0038_claude-a_backtest-
 * board-plan.md`): avo picks a rule, presses RUN and reads whether it did better than the list. The dashboard says every
 * word and number (`module_backtest/v2.py`). No company is named here, and no run is ever taken off the list of tries. */
import { useEffect, useMemo, useState } from 'react';

import { readLive } from '../board/live';
import { AppBar, ChartBlock, CommandBox, Notice, ScreenToolbar, Shell, SkeletonRows, SortableHeader, StatusLine } from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { useJobEnds } from '../components/jobs';
import { ADD_LATER } from '../components/views';
import { plainDays } from '../format/format';
import { runJob } from '../screener/refresh';
import { searchWithSort, sortFromSearch } from '../state/url';
import { chartOf, doubled, first, fresh, NEWEST, pieces, sorted, tried, type Answer, type Choice, type Condition, type Kind, type Result, type Rule, type Sort } from './data';
import './backtest.css';

const BOARD = 'module_backtest';
const LAST_DAY = '2016-12-30';
const why = (e: unknown) => (e instanceof Error ? e.message : String(e));
const runFrom = (search: string) => {
  const key = new URLSearchParams(search).get('run') ?? '';
  return /^[0-9a-f]{12}$/.test(key) ? key : null;
};
const sortOf = (search: string): Sort => {
  const asked = sortFromSearch(search);
  return asked !== null && ['at', 'gap_n', 't_n'].includes(asked.key) ? (asked as Sort) : NEWEST;
};
const replace = (search: string) => {
  if (search !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${search}${window.location.hash}`);
};

export default function BacktestScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const [turn, setTurn] = useState(0);
  const again = () => setTurn((n) => n + 1);
  useJobEnds(BOARD, again, true); // its own runs too: a run may end after this page lost sight of it
  const [d, setD] = useState<Answer | null>(null);
  const [down, setDown] = useState<string | null>(null);
  const [reading, setReading] = useState(true);
  const [open, setOpen] = useState(() => runFrom(address));
  const [result, setResult] = useState<Result | null>(null);
  const [resultDown, setResultDown] = useState<string | null>(null);
  const [rule, setRule] = useState<Rule | null>(null);
  const [sort, setSort] = useState(() => sortOf(address));
  const [running, setRunning] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setReading(true);
    readLive<Answer>('backtest/v2')
      .then((body) => {
        if (!live) return;
        setD(body);
        setDown(null);
        setRule((was) => was ?? body.tries.find((t) => t.key === runFrom(window.location.search))?.rule ?? first(body));
      })
      .catch((e: unknown) => live && setDown(why(e)))
      .finally(() => live && setReading(false));
    return () => {
      live = false;
    };
  }, [turn]);

  useEffect(() => {
    if (open === null) return;
    let live = true;
    setResultDown(null);
    readLive<Result>(`backtest/v2?run=${open}`)
      .then((body) => live && setResult(body))
      .catch((e: unknown) => live && (setResult(null), setResultDown(why(e))));
    const q = new URLSearchParams(window.location.search);
    q.set('run', open);
    replace(`?${q}`);
    return () => {
      live = false;
    };
  }, [open, turn]);

  const show = (key: string, of: Rule | null = null) => {
    setOpen(key);
    if (of !== null) setRule(of);
  };
  const press = async (chosen: Rule) => {
    setNote(null);
    setRunning('queued');
    const ended = await runJob('backtest', new URLSearchParams({ rule: JSON.stringify(chosen) }).toString(), 'Run', (status) => setRunning(status));
    if (ended.ok) {
      const body = await readLive<Answer>('backtest/v2').catch(() => null);
      const mine = body === null ? undefined : tried(chosen, body.tries);
      if (mine !== undefined) show(mine.key);
    } else setNote(ended.said);
    again();
    setRunning(null);
  };

  const status = reading ? 'loading' : down === null ? 'ready' : 'down';
  const said = running === null ? (reading ? 'Reading…' : undefined) : `This rule: ${running}…`;
  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: status === 'ready' ? 'pos' : status === 'down' ? 'neg' : 'amber', label: status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <ScreenToolbar
          name="Backtest"
          state={status}
          count={d?.tries.length ?? 0}
          scope="rules run"
          off={{ LAYOUTS: ADD_LATER, ADD: ADD_LATER, SAVE: ADD_LATER, RESET: ADD_LATER, ...(reading ? { REFRESH: 'The board is being read' } : {}) }}
          onRefused={setNote}
          onAction={(action) => {
            setNote(null);
            if (action === 'REFRESH') again();
          }}
        />
      }
      statusBar={<StatusLine rows={d?.tries.length ?? 0} running={said} build="live read" asof={LAST_DAY} />}
    >
      <div className="rc-bt" data-rc="backtest">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {down !== null && <Notice tone="neg">{`The board could not be read (${down}). Press REFRESH to try again.`}</Notice>}
        {d === null && reading && <SkeletonRows widths={['50%', '20%', '30%']} rows={8} running="Reading the board…" />}
        {d !== null && rule !== null && (
          <>
            <p className="rc-bt-quiet">{d.sub}</p>
            <RulePanel d={d} rule={rule} onChange={setRule} running={running} onRun={() => void press(rule)} onOpen={(key) => show(key)} />
            {resultDown !== null && <Notice tone="neg">{`The result could not be read (${resultDown}).`}</Notice>}
            {result !== null && open === result.key && <ResultPanel r={result} />}
            <Tries d={d} open={open} sort={sort} onSort={(next) => {
                setSort(next);
                replace(searchWithSort(window.location.search, next.key === NEWEST.key && next.direction === NEWEST.direction ? null : next));
              }} onOpen={show} />
            <details className="rc-bt-fold" data-rc="backtest-help">
              <summary>How is this worked out?</summary>
              {d.help.map((p) => <p key={p}>{p}</p>)}
              {d.check !== null && <p data-rc="backtest-check">{d.check}</p>}
            </details>
            <p className="rc-panel-footer" data-rc="panel-footer">{plainDays(d.foot)}</p>
          </>
        )}
      </div>
    </Shell>
  );
}

const Pick = ({ label, value, choices, onPick }: { label: string; value: Choice; choices: readonly Choice[]; onPick: (choice: Choice) => void }) => (
  <select className="rc-input" aria-label={label} value={String(value)} onChange={(e) => onPick(choices.find((c) => String(c) === e.target.value) ?? value)}>
    {choices.map((c) => <option key={c} value={String(c)}>{c}</option>)}
  </select>
);

/** The rule as a sentence whose changing words are pickers. */
function RulePanel({ d, rule, onChange, running, onRun, onOpen }: {
  d: Answer;
  rule: Rule;
  onChange: (rule: Rule) => void;
  running: string | null;
  onRun: () => void;
  onOpen: (key: string) => void;
}) {
  const kindOf = (c: Condition) => d.kinds.find((k) => k.kind === c.kind) as Kind;
  const put = (at: number, c: Condition) => onChange({ ...rule, buy: rule.buy.map((was, i) => (i === at ? c : was)) });
  const known = tried(rule, d.tries);
  const twice = doubled(rule);
  const names = d.kinds.map((k) => k.name);
  return (
    <section className="rc-bt-panel" data-rc="backtest-rule">
      <h2>Rule</h2>
      <ol className="rc-bt-rule">
        {rule.buy.map((c, at) => (
          <li key={at}>
            <span className="rc-bt-lead">{at === 0 ? 'Buy when' : 'and'}</span>
            <Pick label={`Condition ${at + 1}`} value={kindOf(c).name} choices={names} onPick={(name) => put(at, fresh(d.kinds.find((k) => k.name === name) as Kind))} />
            <span className="rc-bt-words">
              {pieces(kindOf(c)).map((part, i) =>
                'text' in part ? (
                  <span key={i} data-tight={part.text.startsWith('-') || undefined}>{part.text}</span>
                ) : (
                  <Pick
                    key={i}
                    label={`Condition ${at + 1}, ${part.field}`}
                    value={c[part.field]}
                    choices={kindOf(c).fields.find((f) => f.name === part.field)?.choices ?? []}
                    onPick={(choice) => put(at, { ...c, [part.field]: choice })}
                  />
                ))}
            </span>
            {rule.buy.length > 1 && (
              <button type="button" className="rc-icon-button" aria-label={`Remove condition ${at + 1}`} onClick={() => onChange({ ...rule, buy: rule.buy.filter((_, i) => i !== at) })}>×</button>
            )}
          </li>
        ))}
        <li>
          <span className="rc-bt-lead">Sell after</span>
          <span className="rc-bt-words">
            <Pick label="Days held" value={rule.hold} choices={d.holds} onPick={(days) => onChange({ ...rule, hold: Number(days) })} />
            <span>trading days</span>
          </span>
        </li>
      </ol>
      <div className="rc-bt-press">
        {rule.buy.length < d.most && (
          <button type="button" className="rc-button" onClick={() => onChange({ ...rule, buy: [...rule.buy, fresh(d.kinds.find((k) => !rule.buy.some((c) => c.kind === k.kind)) as Kind)] })}>Add a condition</button>
        )}
        {known?.current === true ? (
          <button type="button" className="rc-button" data-variant="primary" onClick={() => onOpen(known.key)}>Open its result</button>
        ) : (
          <button type="button" className="rc-button" data-variant="primary" disabled={!d.ready || twice || running !== null} onClick={onRun}>{running === null ? 'RUN' : 'Running…'}</button>
        )}
        <p className="rc-bt-quiet" data-rc="backtest-next" role="status">
          {twice ? 'The same condition stands twice.' : !d.ready ? `No rule can be run yet: ${d.why}` : (known?.gap_n ?? null) !== null ? 'This rule was tried before: it is no new try.' : d.next}
        </p>
      </div>
    </section>
  );
}

const Lines = ({ label, rows }: { label: string; rows: ReadonlyArray<readonly [string, string, string]> }) => (
  <table className="rc-bt-table rc-bt-lines" aria-label={label}>
    <tbody>
      {rows.map(([name, value, note]) => (
        <tr key={name}>
          <th scope="row">{name}</th>
          <td>{value}</td>
          <td><small>{note}</small></td>
        </tr>
      ))}
    </tbody>
  </table>
);

function ResultPanel({ r }: { r: Result }) {
  const chart = useMemo(() => (r.chart === null ? null : chartOf(r.chart)), [r]);
  return (
    <section className="rc-bt-panel" data-rc="backtest-result">
      <p className="rc-bt-word" data-tone={r.tone}>{r.word}</p>
      <p>{r.why}{r.was !== null && <small> {`(It ${r.was}.)`}</small>}</p>
      {r.summary !== null && <p data-rc="backtest-summary">{r.summary}</p>}
      <p className="rc-bt-quiet">{r.sentence}</p>
      {chart !== null && <ChartBlock body={chart} dataAsof={LAST_DAY} label="What 1 grows to, the rule and the whole list" />}
      <div className="rc-bt-two">
        {r.numbers.length > 0 && <Lines label="The gap" rows={r.numbers} />}
        <Lines label="What was counted" rows={r.counts} />
      </div>
      <p className="rc-panel-footer">{plainDays(r.foot)}</p>
    </section>
  );
}

function Tries({ d, open, sort, onSort, onOpen }: { d: Answer; open: string | null; sort: Sort; onSort: (sort: Sort) => void; onOpen: (key: string, rule: Rule | null) => void }) {
  const press = (key: string) => onSort({ key: key as Sort['key'], direction: sort.key === key && sort.direction === 'desc' ? 'asc' : 'desc' });
  return (
    <section className="rc-bt-panel" data-rc="backtest-tries">
      <h2>Rules run</h2>
      {d.tries.length === 0 ? (
        <p className="rc-bt-quiet">No rule was run yet.</p>
      ) : (
        <table className="rc-bt-table rc-bt-tries" aria-label="Rules run">
          <thead>
            <tr>
              <th scope="col">Rule</th>
              <th scope="col">Result</th>
              {([['gap_n', 'Gap a month'], ['t_n', 't'], ['at', 'Run']] as const).map(([key, label]) => (
                <th key={key} scope="col" data-end aria-sort={sort.key === key ? (sort.direction === 'desc' ? 'descending' : 'ascending') : undefined}>
                  <SortableHeader label={label} sortKey={key} current={sort} onSort={press} align="right" />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted(d.tries, sort).map((row) => (
              <tr key={row.key} data-on={row.key === open || undefined}>
                <td><button type="button" className="rc-bt-link" aria-current={row.key === open || undefined} onClick={() => onOpen(row.key, row.rule)}>{row.sentence}</button></td>
                <td><span data-tone={row.tone}>{row.word}</span>{row.was !== null && <small>{row.was}</small>}</td>
                <td data-end>{row.gap ?? '—'}</td>
                <td data-end>{row.t ?? '—'}</td>
                <td data-end>{plainDays(row.ran)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
