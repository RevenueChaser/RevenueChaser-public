/** Under the Fetch/Health frame (#2190; avo 13 Dec 2026 17:25 "hem dugme hemde bilgisini istiyorum"): v1's Universe
 * and fills, the information and the presses. Each dataset's Fetch, Pause and
 * schedule are Grafana's (the frame above); its coverage, open problems and last runs stand in `Control.tsx`. Fill and "Fill this range" stay off while the
 * server's switch is off (`RC_FILL_ENABLED`, avo's word), exactly as v1. The universe chosen here is kept in this
 * browser (v1's keys) and rides with each press; the server keeps no copy (#860). */
import { useEffect, useMemo, useRef, useState } from 'react';

import { Notice, RawError, SkeletonRows } from '../components';
import { readPart, whenWords } from './more';
import { useReads } from './part';
import {
  FETCH_EXTRAS_URL,
  MON,
  MONL,
  QUEUE_URL,
  addNames,
  calKey,
  cells,
  countRange,
  dayRule,
  dayState,
  estimate,
  fmt,
  hd,
  isDefault,
  nights,
  offered,
  pct,
  shareOf,
  periodState,
  pickCell,
  pickFetch,
  queueState,
  rangeBody,
  rangeOf,
  restoreApplied,
  sameApplied,
  scopeOf,
  sendRequest,
  storeApplied,
  sumWords,
  uniN,
  yesterday,
  type Applied,
  type Calendar,
  type FetchDataset,
  type FetchExtras as Extras,
  type FetchFile,
  type Level,
  type PressState,
  type Range,
  type Universe,
} from './fetchx';

const read = (k: string) => {
  try {
    return localStorage.getItem(k);
  } catch {
    return null;
  }
};

/** One press: its request put in the queue, then read from the queue every 15 s, 20 times at most (v1 `follow`). */
function usePress(): [PressState, (dataset: string, body: unknown) => void, boolean] {
  const [state, setState] = useState<PressState>(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  // The request being followed: a newer press, or leaving the page, ends the older chain (Grok, PR 2204).
  const live = useRef<string | null>(null);
  useEffect(
    () => () => {
      live.current = null;
      window.clearTimeout(timer.current);
    },
    [],
  );
  const follow = (id: string, left: number) => {
    if (left <= 0 || live.current !== id) return;
    timer.current = window.setTimeout(() => {
      void fetch(QUEUE_URL, { cache: 'no-store' })
        .then((r) => r.json())
        .then((q) => {
          if (live.current !== id) return;
          const s = queueState(q, id);
          setState(s.state);
          if (s.again) follow(id, left - 1);
        })
        .catch(() => follow(id, left - 1));
    }, 15000);
  };
  const press = (dataset: string, body: unknown) => {
    window.clearTimeout(timer.current);
    live.current = null;
    setBusy(true);
    void sendRequest(dataset, body).then((got) => {
      setBusy(false);
      if ('id' in got) {
        live.current = got.id;
        setState({ tone: 'q', text: `queued · request ${got.id}` });
        follow(got.id, 20);
      } else setState({ tone: 'f', text: got.error });
    });
  };
  return [state, press, busy];
}

function PressNote({ state }: { state: PressState }) {
  if (!state) return null;
  return (
    <>
      <span className="rc-fx-press" data-tone={state.tone} role="status">{state.text}</span>
      {state.raw !== undefined && <RawError words="Error text">{state.raw}</RawError>}
    </>
  );
}

// ── The universe ─────────────────────────────────────────────────────────────────────────────────────────────────

function UniverseBox({ x, applied, onApply }: { x: Extras; applied: Applied; onApply: (a: Applied) => void }) {
  const u = x.universe;
  const [draft, setDraft] = useState<Applied>(applied);
  const [typed, setTyped] = useState('');
  const [fetchState, pressFetch, fetchBusy] = usePress();
  useEffect(() => setDraft(applied), [applied]);
  const now = sumWords(u, applied.on, applied.hand);
  const d = sumWords(u, draft.on, draft.hand);
  const dn = d.n + draft.hand.length;
  const changed = !sameApplied(draft, applied);
  const anySet = offered(u).some((s) => draft.on[s.key]);
  const shades: Record<string, string> = { A: 'var(--data-1)', E: 'var(--pos)', R: 'var(--amber)' };
  const add = () => {
    setDraft({ ...draft, hand: addNames(draft.hand, typed) });
    setTyped('');
  };
  return (
    <div className="rc-fx-uni" data-rc="fx-universe">
      <div className="rc-fx-uhd">
        <span className="rc-fx-ulab">Universe · which names the next fetches and fills use</span>
        <span className="rc-fx-uval">runs on <b data-rc="fx-applied">{now.words}</b></span>
        <span className="rc-fx-uact">
          <PressNote state={fetchState} />
          <button type="button" className="rc-button" data-rc="fx-fetch-universe" disabled={fetchBusy} onClick={() => pressFetch('spine/security', undefined)}>
            Fetch the universe
          </button>
          <span className="rc-more-dim">spine/security{x.spine ? ` · ${x.spine.cadence ?? ''} · last check ${whenWords(x.spine.checked_on) ?? '—'}` : ''}</span>
        </span>
      </div>
      <div className="rc-fx-ubar" role="group" aria-label="Tier sets in the universe">
        {u.sets.map((s) =>
          s.offered ? (
            <button type="button" key={s.key} className="rc-fx-useg" data-tier={s.key} aria-pressed={!!draft.on[s.key]}
              data-diff={!!draft.on[s.key] !== !!applied.on[s.key] || undefined}
              style={{ flexGrow: Math.max(s.n ?? 0, 1), borderLeftColor: shades[s.key] ?? 'var(--data-1)' }}
              title={`${s.label} · ${s.words}`} onClick={() => setDraft({ ...draft, on: { ...draft.on, [s.key]: !draft.on[s.key] } })}>
              <b>{s.label}</b> <span className="rc-fx-un">{fmt(s.n)}</span> <span className="rc-fx-uw">{s.words}</span>
            </button>
          ) : (
            <span key={s.key} className="rc-fx-useg" data-off="true" style={{ flexGrow: Math.max(s.n ?? 0, 1) }} title={`${s.label} · ${s.words}`}>
              <b>{s.label}</b> <span className="rc-fx-un">{fmt(s.n)}</span> <span className="rc-fx-uw">not offered</span>
            </span>
          ),
        )}
      </div>
      <p className="rc-more-dim">
        <b>{u.filled === null ? 'No session in prices yet.' : `${fmt(u.filled)} names have a bar on the newest session${u.filled_session ? `, ${whenWords(u.filled_session)}` : ''}.`}</b> C and D are shown for the whole
        picture, not offered. All tiers: {fmt(u.total)} tickers on the spine{u.as_of ? ` of ${whenWords(u.as_of)}` : ''}.
      </p>
      <div className="rc-fx-inc">
        <span className="rc-more-dim">A Fetch of only some tier sets also brings each group whose chip is on (a Fetch of the whole universe brings all three anyway):</span>
        {u.include.map((g) => {
          const on = draft.include.includes(g.key);
          return (
            <button type="button" key={g.key} className="rc-fx-chip" aria-pressed={on} data-diff={on !== applied.include.includes(g.key) || undefined}
              onClick={() => setDraft({ ...draft, include: on ? draft.include.filter((k) => k !== g.key) : [...draft.include, g.key] })}>
              {g.words}
            </button>
          );
        })}
      </div>
      {changed && (
        <div className="rc-fx-draft" data-rc="fx-draft" data-empty={!dn || undefined}>
          <p>
            {!dn ? (
              <><b>No names in this draft.</b> A universe needs at least one tier set or one name; Apply stays off.</>
            ) : (
              <><b>Draft:</b> {d.words}. <b>Apply</b> makes it the universe: the next fetches and fills use {dn === 1 ? 'this' : 'these'} {fmt(dn)} {dn === 1 ? 'name' : 'names'}. Nothing stored is deleted; names already filled stay. The daily run is not changed by it.</>
            )}
          </p>
          <button type="button" className="rc-button" data-variant="primary" data-rc="fx-apply" disabled={!dn || !anySet} onClick={() => onApply(draft)}>Apply</button>
          <button type="button" className="rc-button" onClick={() => setDraft(applied)}>Undo</button>
          {!anySet && <span className="rc-more-dim">at least one tier set stays in the universe</span>}
        </div>
      )}
      <div className="rc-fx-hand">
        <label htmlFor="fx-names">Names by hand</label>
        <input id="fx-names" className="rc-input" type="text" placeholder="e.g. TSM, ASML · comma separated" autoComplete="off" value={typed}
          onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add(); } }} />
        <button type="button" className="rc-button" onClick={add}>Add</button>
        {draft.hand.map((t) => (
          <span className="rc-fx-hchip" key={t}>{t}<button type="button" aria-label={`Remove ${t}`} onClick={() => setDraft({ ...draft, hand: draft.hand.filter((y) => y !== t) })}>×</button></span>
        ))}
        {draft.hand.length > 0 ? <button type="button" className="rc-fx-link" onClick={() => setDraft({ ...draft, hand: [] })}>clear</button> : <span className="rc-more-dim">no names added</span>}
      </div>
      <p className="rc-more-dim">Apply keeps the tier sets, the groups and the names typed by hand in this browser, and every later press sends them; they are not saved on the server.</p>
      <div className="rc-fx-cards">
        <IdentityCard f={x.identity} />
        <MyUniverseCard u={x.my_universe} />
      </div>
      <Funnel u={u} />
    </div>
  );
}

type Dict = Record<string, unknown>;
const num = (v: unknown) => (v === null || v === undefined ? '—' : typeof v === 'number' ? fmt(v) : String(v));
const when = (v: unknown) => (typeof v === 'string' ? whenWords(v) : null) ?? num(v);
const list = (v: unknown) => (Array.isArray(v) ? (v as Dict[]) : []);

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="rc-more-row" role="row">
      <span className="rc-more-cell" role="cell">{k}</span>
      <span className="rc-more-cell rc-more-num" role="cell">{v}</span>
    </div>
  );
}

function IdentityCard({ f }: { f: Dict | null }) {
  if (!f) return null;
  const us = (f.universe_source ?? {}) as Dict;
  const steps = list(f.steps);
  return (
    <div className="rc-fx-card" data-rc="fx-identity">
      <h3>Identity</h3>
      <p className="rc-more-dim">From the SEC file to the names the boards screen, and how many of them carry each identifier. Spine as of {when(f.as_of)}.</p>
      <div className="rc-more-grid rc-fx-kv" role="table" aria-label="Identity">
        <Row k="Boards read" v={us.reason ? `the spine, no names yet: ${String(us.reason)}` : 'the spine'} />
        {steps.map((st, i) => {
          const out = st.out_of as number | null | undefined;
          return <Row key={i} k={String(st.label ?? '')} v={`${num(st.count)}${out !== null && out !== undefined ? ` of ${num(out)}${shareOf(st.count, out)}` : ''}`} />;
        })}
        {steps.length === 0 && <Row k="Steps" v={num(f.note ?? 'not measured')} />}
      </div>
      {list(f.drops).length > 0 && (
        <details><summary>Where the others drop out</summary>
          <div className="rc-more-grid rc-fx-kv" role="table">{list(f.drops).map((d, i) => <Row key={i} k={String(d.label ?? '')} v={num(d.count)} />)}</div>
        </details>
      )}
      {!!f.indexes && Object.keys(f.indexes as Dict).length > 0 && (
        <details><summary>Members per index</summary>
          <div className="rc-more-grid rc-fx-kv" role="table">{Object.entries(f.indexes as Dict).map(([k, n]) => <Row key={k} k={k} v={num(n)} />)}</div>
        </details>
      )}
      <details><summary>Open build issues ({num(f.issues_open ?? 0)})</summary>
        {list(f.issue_kinds).length > 0 ? (
          <>
            <div className="rc-more-grid rc-fx-kv" role="table">{list(f.issue_kinds).map((k, i) => <Row key={i} k={String(k.kind ?? '')} v={num(k.count)} />)}</div>
            <ul className="rc-more-params">{list(f.issues).map((it, i) => <li key={i}>{num(it.kind)} · {num(it.key)}: {num(it.detail)} <span className="rc-more-dim">({when(it.found_on)})</span></li>)}</ul>
          </>
        ) : <p className="rc-more-dim">None open.</p>}
      </details>
    </div>
  );
}

const RULES: Record<string, string> = { stock: 'Stocks, by the rules', etf_aum: 'ETFs, by AUM', etf_adv: 'ETFs, by dollar volume', job_list: 'ETFs, on a list the jobs read', manual: 'Added by hand' };

function MyUniverseCard({ u }: { u: Dict | null }) {
  if (!u) return null;
  const text = (u.rule_text ?? {}) as Dict;
  const manual = (u.manual ?? {}) as Dict;
  const lines = ['add', 'remove'].flatMap((side) => list(manual[side]).map((r) => `${side} ${num(r.ticker)}: ${num(r.reason ?? 'no reason given')}`));
  const kinds = (u.kinds ?? {}) as Dict;
  return (
    <div className="rc-fx-card" data-rc="fx-my-universe">
      <h3>Our universe</h3>
      {u.built ? (
        <div className="rc-more-grid rc-fx-kv" role="table" aria-label="Our universe">
          <Row k="Stocks" v={num(kinds.stock ?? 0)} />
          <Row k="ETFs" v={num(kinds.etf ?? 0)} />
          <Row k="Trusts" v={num(kinds.trust ?? 0)} />
          <Row k="On the list" v={num(u.total ?? 0)} />
          {Object.entries((u.rules ?? {}) as Dict).map(([k, n]) => <Row key={k} k={RULES[k] ?? k} v={num(n)} />)}
          <Row k="Day" v={when(u.last_change)} />
          <Row k="Entered" v={num(u.entered ?? 0)} />
          <Row k="Left" v={num(u.left ?? 0)} />
        </div>
      ) : <p className="rc-more-dim">The spine has not built the list yet. The rules the next build will apply:</p>}
      <div className="rc-more-grid rc-fx-kv" role="table" aria-label="The rules">
        <Row k="Stocks" v={num(text.stocks)} />
        <Row k="ETFs" v={num(text.etfs)} />
        <Row k="Delisted" v={num(text.delisted)} />
      </div>
      <details><summary>Added or removed by hand ({lines.length})</summary>
        {lines.length ? <ul className="rc-more-params">{lines.map((l) => <li key={l}>{l}</li>)}</ul> : <p className="rc-more-dim">None.</p>}
      </details>
    </div>
  );
}

function Funnel({ u }: { u: Universe }) {
  const f = u.funnel;
  if (!f) return null;
  const last = (s?: { n?: number | null }[]) => (s && s.length ? s[s.length - 1].n : null);
  const col = (title: string, steps: { step?: string; n?: number | null; drops?: string | null }[] = []) => (
    <div className="rc-fx-fcol">
      <h4>{title}</h4>
      <div className="rc-more-grid rc-fx-kv" role="table" aria-label={title}>
        {steps.map((s, i) => (
          <div className="rc-more-row" role="row" key={i}>
            <span className="rc-more-cell" role="cell">{s.step}<span className="rc-more-dim">{s.drops ?? ''}</span></span>
            <span className="rc-more-cell rc-more-num" role="cell">{s.n === null || s.n === undefined ? 'not counted' : fmt(s.n)}</span>
          </div>
        ))}
      </div>
    </div>
  );
  const ns = last(f.stocks);
  const ne = last(f.etfs);
  return (
    <div className="rc-fx-funnel" data-rc="fx-funnel">
      <h4>How the list comes down to {ns === null || ns === undefined ? 'not counted' : fmt(ns)} stocks and {ne === null || ne === undefined ? 'not counted' : fmt(ne)} ETFs and trusts</h4>
      {/* The card above counts trusts apart from ETFs; this column holds both (#2269 UXV2B-F4). */}
      <div className="rc-fx-fcols">{col('Stocks', f.stocks)}{col('ETFs and trusts', f.etfs)}</div>
      {f.added !== null && f.added !== undefined && <p className="rc-more-dim">added by hand: {typeof f.added === 'string' ? f.added : fmt(f.added)}</p>}
    </div>
  );
}

// ── The Backfill calendar ────────────────────────────────────────────────────────────────────────────────────────

const WORDS: Record<string, string> = { filled: 'filled', partly: 'partly filled', missing: 'missing', notoff: 'not offered by the provider', nosess: 'no session', future: 'not yet' };

function CalendarBox({ x, c, applied, startSet, onClose }: { x: Extras; c: Calendar; applied: Applied; startSet: string | null; onClose: () => void }) {
  const u = x.universe;
  const today = x.today;
  const [level, setLevel] = useState<Level>({ at: 'y' });
  const [range, setRange] = useState<Range>({ a: null, b: null, aEnd: null });
  const [groups, setGroups] = useState<Record<string, boolean>>(() =>
    Object.fromEntries((c.sets ?? []).map((s) => [s.k, startSet ? s.k === startSet : !!applied.on[s.k]])),
  );
  useEffect(() => {
    if (startSet) setGroups(Object.fromEntries((c.sets ?? []).map((s) => [s.k, s.k === startSet])));
  }, [startSet, c.sets]);
  const [state, press, busy] = usePress();
  const names = uniN(u, applied.on);
  const yest = yesterday(today);
  const T = countRange(c, today, c.from, yest, applied.on, names);
  const rg = rangeOf(c, today, range);
  const P = rg.lo <= rg.hi ? countRange(c, today, rg.lo, rg.hi, applied.on, names) : { offered: 0, filled: 0, partly: 0, missing: 0, notoff: 0 };
  const todo = P.missing + P.partly;
  const sets = (c.sets ?? []).filter((s) => groups[s.k]);
  const ready = x.fill_enabled && rg.picked && rg.done && todo > 0 && (!c.groups || sets.length > 0);
  const end = range.b || range.aEnd;
  return (
    <div className="rc-fx-cal" data-rc="fx-calendar" data-dataset={c.dataset}>
      <div className="rc-fx-calhd">
        <span>Backfill calendar · <code className="rc-more-code">{c.dataset}</code> · {c.provider}</span>
        <button type="button" className="rc-button" onClick={onClose}>Close</button>
      </div>
      <p className="rc-more-dim">{c.first}. Press a cell to pick the start of the range, another to pick its end; ▸ on a cell opens its months or days.</p>
      <div className="rc-fx-calctl">
        <nav className="rc-fx-crumb" aria-label="Calendar level">
          <button type="button" aria-current={level.at === 'y' || undefined} onClick={() => setLevel({ at: 'y' })}>All years</button>
          {level.at !== 'y' && <><span>›</span><button type="button" aria-current={level.at === 'm' || undefined} onClick={() => setLevel({ at: 'm', y: level.y })}>{level.y}</button></>}
          {level.at === 'd' && <><span>›</span><button type="button" aria-current>{MONL[level.m]}</button></>}
        </nav>
        {range.a && <button type="button" className="rc-fx-chip" onClick={() => setRange({ a: null, b: null, aEnd: null })}>Clear the range</button>}
      </div>
      {c.groups && (
        <div className="rc-fx-inc" role="group" aria-label="Which names to fill">
          <span className="rc-more-dim">Which names</span>
          {(c.sets ?? []).map((s) => (
            <button type="button" key={s.k} className="rc-fx-chip" aria-pressed={!!groups[s.k]} onClick={() => setGroups({ ...groups, [s.k]: !groups[s.k] })}>
              {s.label} <span className="rc-more-dim">{fmt(s.n)}</span>
            </button>
          ))}
          <span className="rc-more-dim">C and D are not offered · the universe&apos;s sets are ticked at first</span>
        </div>
      )}
      <div className="rc-fx-calgrid" data-level={level.at}>
        {level.at === 'd' && ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((w) => <span className="rc-fx-wd" key={w}>{w}</span>)}
        {cells(c, today, level).map((cell, i) => {
          if (cell.blank) return <span key={i} />;
          let st: string;
          let sub = '';
          let bar: { f: number; p: number } | null = null;
          if (cell.kind === 'd') st = dayState(c, today, cell.a, applied.on, names);
          else {
            const n = countRange(c, today, cell.a, cell.b, applied.on, names);
            st = periodState(n);
            if (n.offered) {
              sub = `${Math.floor(pct(n.filled, n.offered))}%`;
              bar = { f: pct(n.filled, n.offered), p: pct(n.partly, n.offered) };
            } else if (st === 'notoff') sub = 'not offered';
          }
          const inr = !!range.a && !!end && cell.b >= range.a && cell.a <= end;
          const label = `${cell.lab}${cell.kind === 'd' && level.at === 'd' ? ` ${MON[level.m]} ${level.y}` : ''}: ${bar ? `${sub} filled` : WORDS[st]}`;
          const dis = cell.kind === 'd' && (st === 'nosess' || st === 'future');
          return (
            <span className="rc-fx-calcell" key={cell.a}>
              <button type="button" className="rc-fx-day" data-state={st} data-in={inr || undefined} aria-label={label} disabled={dis}
                onClick={() => setRange(pickCell(range, cell.a, cell.b))}>
                <span>{cell.lab}</span>
                {sub && <span className="rc-more-dim">{sub}</span>}
                {bar && <span className="rc-fx-mb"><i className="f" style={{ width: `${bar.f}%` }} /><i className="p" style={{ width: `${bar.p}%` }} /></span>}
              </button>
              {cell.kind !== 'd' && (
                <button type="button" className="rc-fx-dn" aria-label={`Open ${cell.lab}: its ${cell.kind === 'y' ? 'months' : 'days'}`}
                  onClick={() => setLevel(cell.kind === 'y' ? { at: 'm', y: cell.y as number } : { at: 'd', y: (level as { y: number }).y, m: cell.m as number })}>▸</button>
              )}
            </span>
          );
        })}
      </div>
      <div className="rc-fx-legend">
        {['filled', 'partly', 'missing', 'notoff', 'nosess'].map((s) => <span key={s} className="rc-fx-lg" data-state={s}>{WORDS[s]}</span>)}
        <span className="rc-more-dim">{dayRule(c)}</span>
      </div>
      <div className="rc-fx-target">
        <b>Target</b> {hd(c.from)} → {hd(yest)} · {fmt(T.offered)} weekdays · {pct(T.filled, T.offered)}% filled · {pct(T.partly, T.offered)}% partly · {pct(T.missing, T.offered)}% missing
        <span className="rc-fx-mb rc-fx-mbwide" role="img" aria-label={`${pct(T.filled, T.offered)}% of the target filled`}>
          <i className="f" style={{ width: `${pct(T.filled, T.offered)}%` }} /><i className="p" style={{ width: `${pct(T.partly, T.offered)}%` }} />
        </span>
      </div>
      <div className="rc-fx-plan">
        {c.groups ? (
          <>
            <b>What a fill would fetch</b> · {rg.picked ? `${hd(rg.lo)} → ${hd(rg.hi)}${rg.done ? '' : ' · press another cell to set the end'}` : `no range picked: the whole history, ${hd(rg.lo)} → ${hd(rg.hi)}`} · {fmt(P.offered)} weekdays a name, {fmt(todo)} of them not filled
            {sets.length ? (
              <ul className="rc-more-params">
                {sets.map((s) => {
                  const e = estimate(c, P.offered, s.n);
                  return <li key={s.k}><b>{s.label}</b> · {fmt(s.n)} names · ≈{fmt(e.calls)} {c.provider} calls · {nights(c, e.calls)}</li>;
                })}
              </ul>
            ) : <p className="rc-more-dim">tick at least one set above</p>}
          </>
        ) : (
          <>
            {rg.picked && <><b>Picked</b> {hd(rg.lo)} → {hd(rg.hi)}{rg.done ? '' : ' · press another cell to set the end'}<br /></>}
            {todo ? `${fmt(todo)} sessions to fetch · ≈ ${fmt(estimate(c, todo, 0).calls)} calls: ${estimate(c, todo, 0).how} · ${nights(c, estimate(c, todo, 0).calls)}` : 'nothing to fetch in this range'}
          </>
        )}
        <span className="rc-more-dim"> an estimate, not a measurement</span>
      </div>
      <div className="rc-fx-go">
        <PressNote state={state} />
        <button type="button" className="rc-button" data-variant="primary" data-rc="fx-fill-range" disabled={!ready || busy}
          onClick={() => {
            if (!ready) return; // v1 Cal.run's own guard, beside the disabled button
            press(c.dataset, rangeBody(u, c, applied, groups, rg.lo, rg.hi));
          }}>
          Fill this range{c.groups ? ` · ${sets.length} of ${(c.sets ?? []).length} sets` : ''}
        </button>
        <span className="rc-more-dim">{x.fill_enabled ? 'puts one request in the queue for the range and the sets' : x.fill_off_why}</span>
      </div>
    </div>
  );
}

// ── One served file's datasets ───────────────────────────────────────────────────────────────────────────────────

function FillCellButton({ x, d, cell, applied, onOpen }: { x: Extras; d: FetchDataset; cell: { key: string; label: string; n: number | null; picked: boolean }; applied: Applied; onOpen: (set: string) => void }) {
  const [state, press, busy] = usePress();
  const words = applied.on[cell.key] ? 'in the universe' : 'not in the universe';
  if (d.fill.calendar) {
    return (
      <button type="button" className="rc-fx-fc" aria-label={`${cell.label}: ${words}. Press to open the Backfill calendar with this set ticked`} onClick={() => onOpen(cell.key)}>
        <b>{cell.label}</b><span>{words}</span><span className="rc-more-dim">{fmt(cell.n)} names</span><span className="rc-fx-pk">Pick days ▸</span>
      </button>
    );
  }
  return (
    <span className="rc-fx-fcwrap">
      <button type="button" className="rc-fx-fc" data-rc="fx-fill" disabled={!x.fill_enabled || busy} aria-label={`${cell.label}: ${words}. Fill this set`}
        onClick={() => {
          if (!x.fill_enabled) return; // v1 fill()'s own guard, beside the disabled button
          press(d.dataset, scopeOf(x.universe, { [cell.key]: true }, applied));
        }}>
        <b>{cell.label}</b><span>{words}</span><span className="rc-more-dim">{fmt(cell.n)} names</span>
      </button>
      <PressNote state={state} />
    </span>
  );
}

function DatasetBox({ x, d, applied }: { x: Extras; d: FetchDataset; applied: Applied }) {
  const [cal, setCal] = useState<{ open: boolean; set: string | null }>({ open: false, set: null });
  const c = x.calendars[calKey(d.dataset)];
  const off = x.fill_enabled ? '' : ` · off: ${x.fill_off_why ?? ''}`;
  return (
    <div className="rc-fx-ds" data-rc="fx-dataset" data-dataset={d.dataset}>
      <div className="rc-fx-dsname"><code className="rc-more-code">{d.dataset}</code>{d.providers.length > 0 && <span className="rc-more-dim"> · {d.providers.join(', ')}</span>}</div>
      {d.fill.cells.length > 0 ? (
        <>
          <p className="rc-more-dim"><b>Fill by tier set</b> {d.fill.calendar ? 'a press opens the Backfill calendar with that set ticked: pick the days there' : 'a press fills that set of names'}{off}</p>
          <div className="rc-fx-fcells">
            {d.fill.cells.map((cell) => <FillCellButton key={cell.key} x={x} d={d} cell={cell} applied={applied} onOpen={(set) => setCal({ open: true, set })} />)}
          </div>
        </>
      ) : d.fill.why && <p className="rc-more-dim">No tier choice: {d.fill.why}</p>}
      {d.calendar && c && (
        <button type="button" className="rc-button" aria-expanded={cal.open} onClick={() => setCal({ open: !cal.open, set: null })}>Backfill… <span className="rc-more-dim">calendar</span></button>
      )}
      {cal.open && c && <CalendarBox x={x} c={c} applied={applied} startSet={cal.set} onClose={() => setCal({ open: false, set: null })} />}
    </div>
  );
}

function FileGroup({ x, f, applied }: { x: Extras; f: FetchFile; applied: Applied }) {
  const fills = f.datasets.filter((d) => d.fill.cells.length > 0 || d.calendar).length;
  return (
    <details className="rc-more-group" data-rc="fx-file" data-file={f.name}>
      <summary>
        <span className="rc-more-file">{f.name}</span>
        <span className="rc-more-dim">{f.datasets.length} {f.datasets.length === 1 ? 'dataset' : 'datasets'} · {fills} with a Fill or a Backfill</span>
      </summary>
      <div className="rc-fx-dsgrid">
        {f.datasets.map((d) => <DatasetBox key={d.dataset} x={x} d={d} applied={applied} />)}
      </div>
    </details>
  );
}

export function FetchExtras() {
  const { turn } = useReads();
  const [state, setState] = useState<{ status: 'loading' } | { status: 'ready'; data: Extras } | { status: 'down' } | { status: 'failed'; detail: string }>({ status: 'loading' });
  useEffect(() => {
    let live = true;
    void readPart(FETCH_EXTRAS_URL, pickFetch).then((s) => live && setState(s.status === 'ready' ? { status: 'ready', data: s.data } : s));
    return () => {
      live = false;
    };
  }, [turn]);
  const x = state.status === 'ready' ? state.data : null;
  const start = useMemo(() => (x ? restoreApplied(x.universe, read) : null), [x]);
  const [applied, setApplied] = useState<Applied | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const now = applied ?? start;
  const apply = (a: Applied) => {
    if (!x) return;
    try {
      storeApplied(x.universe, a, (k, v) => localStorage.setItem(k, v));
      setNote(null);
    } catch {
      setNote('Applied for this page only: this browser does not keep it');
    }
    setApplied(a);
  };
  return (
    <section className="rc-panel rc-settings-page" data-rc="settings-fetch-extras">
      <h2 className="rc-settings-heading">Universe and fills</h2>
      <p className="rc-setting-about rc-flow-about">
        Each dataset&apos;s Fetch, Pause and schedule are in the board above. Here: the universe the next presses use, and the
        Fill and Backfill of the datasets that have one.
        {x && !x.fill_enabled && <> Fill: {x.fill_off_why}.</>}
      </p>
      {state.status === 'loading' && <SkeletonRows widths={['40%', '30%', '20%']} rows={4} running="Reading the universe and the fills" />}
      {state.status === 'down' && <Notice tone="amber" detail="The dashboard behind the door did not answer.">Upstream down: dashboard.</Notice>}
      {state.status === 'failed' && <Notice tone="neg" detail={state.detail}>The universe and the fills could not be read.</Notice>}
      {x && now && (
        <>
          {note && <Notice tone="amber">{note}</Notice>}
          <UniverseBox x={x} applied={now} onApply={apply} />
          {x.files.map((f) => <FileGroup key={f.name} x={x} f={f} applied={now} />)}
          {isDefault(x.universe, now) ? null : <p className="rc-more-dim" data-rc="fx-not-default">The universe applied in this browser is not the daily run&apos;s: a Fill sends its scope.</p>}
        </>
      )}
    </section>
  );
}
