/** Settings, Data sources (#3290): one row per kind of data, all its sources under it, and how often they give the same answer.
 * Read from the last run's counts (`GET /api/source-test`); opening the page compares nothing and calls no provider. */
import { Chip } from '../components';
import { Unread, usePart } from './part';
import './sourceTest.css';

type Source = {
  name: string;
  role: 'first' | 'fills' | 'check';
  rhythm: string | null;
  note: string | null;
  has: number | null;
  of: number | null;
  compared: number | null;
  share: number | null;
  reference: boolean;
  closest: boolean;
};
export type Kind = {
  key: string;
  name: string;
  rule: string;
  unit: string;
  state: 'agree' | 'look' | 'differ' | 'one feed' | 'not tested';
  share: number | null;
  compared: number | null;
  tested: string | null;
  why: string | null;
  says: string[];
  candidates: string[];
  sources: Source[];
};

export const SOURCE_TEST_URL = '/api/v1/proxy/api/source-test';
export const pickKinds = (body: Record<string, unknown>) => (body.ok === true && Array.isArray(body.kinds) ? (body.kinds as Kind[]) : undefined);

const ROLE: Record<Source['role'], string> = { first: 'First', fills: 'Fills gaps', check: 'Check' };
const TONE = { agree: 'pos', look: 'amber', differ: 'neg', 'one feed': 'amber', 'not tested': 'neutral' } as const;
const WORD = { agree: 'Agree', look: 'Look', differ: 'Differ', 'one feed': 'One feed', 'not tested': 'Not tested' } as const;
const STATES = ['differ', 'look', 'one feed', 'agree', 'not tested'] as const;
const count = (n: number | null) => (n === null ? '—' : n.toLocaleString('en-US'));
/** `2026-12-28` as `28 Dec`. */
const shortDay = (iso: string | null) => (iso === null ? '—' : `${Number(iso.slice(8))} ${new Date(iso).toLocaleDateString('en-US', { month: 'short', timeZone: 'UTC' })}`);   // en-GB writes "Sept"

function Meter({ value }: { value: number | null }) {
  if (value === null) return <span className="rc-more-dim">—</span>;
  // 99.96 is not "100.0%": a full bar is said only of a full match
  const shown = value === 100 ? '100' : Math.min(value, 99.9).toFixed(1);
  return (
    <span className="rc-st-meter">
      <span className="rc-st-bar"><i style={{ width: `${value}%` }} /></span>
      <b>{shown}%</b>
    </span>
  );
}

function SourceLine({ s }: { s: Source }) {
  return (
    <div className="rc-st-src" data-role={s.role}>
      <span className="rc-st-name">{s.name}</span>
      <span className="rc-st-role">{ROLE[s.role]}</span>
      <span className="rc-st-pulled">{s.rhythm ?? '—'}</span>
      <span className="rc-st-same">{s.share === null && (s.note !== null || s.reference) ? <span className="rc-more-dim">{s.note ?? 'reference'}</span> : <Meter value={s.share} />}</span>
      <span className="rc-st-num">
        {count(s.has)}
        {s.of !== null && <span className="rc-more-dim"> of {count(s.of)}</span>}
      </span>
      <span className="rc-st-gap" />
      <span className="rc-st-end">{s.closest && <Chip tone="sky" label="Closest" />}</span>
    </div>
  );
}

function KindRow({ k }: { k: Kind }) {
  const closest = k.sources.some((s) => s.closest);
  return (
    <details className="rc-st-kind" open={closest || undefined} data-kind={k.key} data-tested={k.share !== null}>
      <summary>
        <span className="rc-st-title"><b>{k.name}</b><span className="rc-more-dim">{k.rule}</span></span>
        <span className="rc-st-tags">
          {k.sources.map((s) => <span key={s.name} data-role={s.role}>{s.name}</span>)}
          {k.candidates.length > 0 && <span data-role="candidate">+{k.candidates.length} candidate{k.candidates.length > 1 ? 's' : ''}</span>}
        </span>
        <span className="rc-st-same"><Meter value={k.share} /></span>
        <span className="rc-st-num rc-st-cmp">{count(k.compared)}{k.compared !== null && <span className="rc-more-dim">{k.unit}</span>}</span>
        <span className="rc-st-num rc-st-day">{shortDay(k.tested)}</span>
        <span className="rc-st-end"><Chip tone={TONE[k.state]} label={WORD[k.state]} /></span>
      </summary>
      <div className="rc-st-body">
        {k.says.map((line) => <p key={line} className="rc-st-finding">{line}</p>)}
        {k.why !== null && <p className="rc-st-finding rc-more-dim">Last run: {k.why}</p>}
        <div className="rc-st-src rc-st-srchead">
          <span>Source</span><span>Role</span><span>Fetched</span><span>Same answer</span><span className="rc-st-num">Has</span><span /><span />
        </div>
        {k.sources.map((s) => <SourceLine key={s.name} s={s} />)}
        {k.candidates.length > 0 && <p className="rc-st-cands"><span>{k.candidates.join(', ')}</span><span>Candidate, not in this test</span></p>}
      </div>
    </details>
  );
}

export function SourceTest() {
  const state = usePart(SOURCE_TEST_URL, pickKinds);
  if (state.status !== 'ready') {
    return (
      <section className="rc-panel rc-settings-page rc-st" data-rc="settings-source-test">
        <h2 className="rc-settings-heading">Source test</h2>
        <Unread title="Source test" state={state} />
      </section>
    );
  }
  const kinds = state.data;
  return (
    <section className="rc-panel rc-settings-page rc-st" data-rc="settings-source-test">
      <div className="rc-st-head">
        <h2 className="rc-settings-heading">Source test</h2>
        <span className="rc-st-sum">
          {STATES.map((s) => ({ s, n: kinds.filter((k) => k.state === s).length })).filter(({ n }) => n > 0).map(({ s, n }) => (
            <Chip key={s} tone={TONE[s]} label={`${n} ${s}`} />
          ))}
        </span>
      </div>
      <div className="rc-st-cols"><span>Kind of data</span><span>Sources</span><span>Same answer</span><span className="rc-st-num">Compared</span><span className="rc-st-num">Tested</span><span className="rc-st-end">Result</span></div>
      {kinds.map((k) => <KindRow key={k.key} k={k} />)}
      <p className="rc-st-legend rc-more-dim">Agree: 95% or more. Look: 80 to 95%. Differ: below 80%. One feed: two names for the same numbers, so no check.</p>
    </section>
  );
}
