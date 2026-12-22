/** Fundamentals' parts around the table (plan step 5): the SCAN panel (W2), problems first (W3), the "About these
 * figures" fold (W4), the detail rail's fixed sections (W14, W15) and the footer line (W19). Texts: `fund.ts`. */
import { useEffect, useState, type ReactNode } from 'react';

import type { ColumnSpec, PriceCell, Row } from '../board/envelope';
import { Banner, Chip, PriceStack } from '../components';
import { isMissing, MISSING } from '../format/format';
import {
  ALL_GOOD_TEXT,
  AUDIT_TITLE,
  COUNTRIES_NOTE,
  DISCLAIMER,
  EVENT_TITLE,
  FILING_NOTES_TEXT,
  PRICE_LINE,
  RAIL_SECTIONS,
  RULE_LINES,
  SUB_LINE,
  WEAK_TITLE,
  auditLines,
  compustatTip,
  countriesSub,
  countrySummary,
  eventLine,
  fmtVal,
  funnelRows,
  geoMark,
  geoTip,
  helpText,
  money,
  problems,
  provenance,
  qualityAsOf,
  regime,
  ruleMark,
  scanTiles,
  statementsLine,
  summaryProse,
} from './fund';
import { cellTone, COMMODITY, COMMODITY_TITLE, covers, EXITS, type Funnel, gateChip, GATES, gateVerdict, fyReasonLine, latestQuarterLine, MATRIX_RULES, periodAge, rulesCoverage, SLIDERS, type Slider } from './fundSelect';
import { move } from './select';
import { DEFAULT_PROFILE, loadActive, loadProfiles, matching, saveActive, saveProfiles, thresholdsOf } from './profiles';
import {
  changesFor,
  FILTER_KEYS,
  fmtSetting,
  fmtStop,
  KEY_NAMES,
  loadSaved,
  nearestStop,
  press,
  type Saved,
  savedValues,
  saveState,
  type SettingRow,
  SLIDER_NAMES,
  stopsFor,
  SWITCHES,
} from './scanSettings';

type Obj = Record<string, unknown>;
type Rule = { label?: unknown; threshold?: unknown; actual?: unknown; unit?: unknown; passed?: boolean | null };
type Gate = { name?: unknown; passed?: boolean; score?: unknown; rules?: Rule[] };

/** The SCAN strip (avo 10 Dec 2026: "more compact for upper panels, similar to Fincept"): one thin line, title,
 * v1's two counts, the regime chip, then the problems as one note at the line's end (opens to every banner) or the
 * one "all good" line (W2, W3). A count's v1 comparison text is its title. */
export function ScanPanel({ head }: { head: Obj | null }) {
  const r = regime(head?.regime ?? (head?.summary as Obj | undefined)?.regime);
  const lines = problems(head);
  const more = lines.length > 1 ? ` +${lines.length - 1} more` : '';
  return (
    <section className="rc-scan-strip" data-rc="scan" aria-label="Scan">
      <span className="rc-panel-tick" data-tone={lines.length ? 'amber' : 'neutral'} aria-hidden="true" />
      <h2 className="rc-panel-title">SCAN</h2>
      {scanTiles(head).map((t) => (
        <span key={t.label} className="rc-scan-item" data-rc="scan-item" title={t.comparison}>
          <span className="rc-scan-label">{t.label}</span> <span className="rc-scan-value">{t.value}</span>
        </span>
      ))}
      <Chip label="Regime" value={r.label} tone={r.tone} />
      {head !== null &&
        (lines.length ? (
          <details className="rc-scan-note" data-rc="scan-notes">
            <summary title={lines[0]}>
              {lines[0]}
              {more}
            </summary>
            {lines.map((line) => (
              <Banner key={line}>{line}</Banner>
            ))}
          </details>
        ) : (
          <span className="rc-scan-note" data-rc="all-good">
            {ALL_GOOD_TEXT}
          </span>
        ))}
    </section>
  );
}

/** The Rules section, the board's second tab (avo 10 Dec 2026): each sub-rule's pass / fail / unknown count over the
 * main list's cards, each rule's passes, and the scan's funnel from the universe to the cards. "Unknown" is a rule the
 * scan could not judge because an input is missing; "Has data" is pass + fail. */
export function RulesSection({ rails, head, at, start, sliders }: {
  rails: Record<string, Obj>;
  head: Obj | null;
  /** The sliders' thresholds and the scan's: a moved slider recounts its rule (avo 12 Dec 2026). */
  at?: Record<string, number>;
  start?: Record<string, number>;
  /** The threshold sliders, drawn above the table (the same ones as on the list, one state). */
  sliders?: ReactNode;
}) {
  const { rows, passed } = rulesCoverage(rails, at, start);
  const cards = Object.keys(rails).length;
  const funnel = funnelRows(head?.funnel_steps);
  const pct = (n: number) => (cards ? `${n} (${Math.round((100 * n) / cards)}%)` : String(n));
  return (
    <div data-rc="rules-section">
      {sliders}
      <section className="rc-panel" aria-label="Rules">
        <header className="rc-panel-head">
          <h2 className="rc-panel-title">Rules and their data · {cards} cards</h2>
        </header>
        <div className="rc-panel-body">
          <table className="rc-geo rc-rules" data-rc="rules-coverage">
            <thead>
              <tr>
                <th>Rule / sub-rule</th>
                <th>Pass</th>
                <th>Fail</th>
                <th>Unknown</th>
                <th>Has data</th>
              </tr>
            </thead>
            <tbody>
              {/* avo 11 Dec 2026: Rule, its sub-rules under it, then the next rule. The rule's own row counts the cards
                  that pass the whole rule. */}
              {passed.flatMap((p) => [
                <tr key={p.gate} data-rc="rule-row">
                  <td>{p.gate}</td>
                  <td data-kind="agree">{p.count}</td>
                  <td />
                  <td />
                  <td />
                </tr>,
                ...rows
                  .filter((r) => r.gate === p.gate)
                  .map((r) => (
                    <tr key={`${r.gate}|${r.id}`} data-rc="subrule-row">
                      <td title={r.threshold}>{r.label}</td>
                      <td data-kind="agree">{r.pass}</td>
                      <td data-kind="far">{r.fail}</td>
                      <td data-kind="near">{r.unknown}</td>
                      <td>{pct(r.pass + r.fail)}</td>
                    </tr>
                  )),
              ])}
            </tbody>
          </table>
        </div>
      </section>
      {funnel.length > 0 && (
        <section className="rc-panel" aria-label="Funnel">
          <header className="rc-panel-head">
            <h2 className="rc-panel-title">Funnel · from the universe to the cards</h2>
          </header>
          <div className="rc-panel-body">
            <table className="rc-geo" data-rc="rules-funnel">
              <thead>
                <tr>
                  <th>Step</th>
                  <th>Note</th>
                  <th>Count</th>
                </tr>
              </thead>
              <tbody>
                {funnel.map((f, i) => (
                  <tr key={i}>
                    <td>{f.label}</td>
                    <td>{f.note}</td>
                    <td>{f.count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

function sliderText(s: Slider, t: number): string {
  if (s.unit === 'pct') return `${Math.round(t * 100)}%`;
  return s.unit === 'x' ? `${t}×` : String(t);
}

/** Each threshold as a slider over the cards (avo 10 Dec 2026), with how many cards clear it beside it. A what-if on
 * the cards the scan kept: the scan itself still runs at its own thresholds, and the funnel's cuts are not here. */
export function ThresholdSliders({ cards, at, onChange, shown, live, onOpen, start, overrides, open = false }: {
  cards: Obj[];
  at: Record<string, number>;
  onChange: (at: Record<string, number>) => void;
  /** The list's rows at these thresholds; null where the list on screen is another tab's (the Rules tab over Turnaround). */
  shown: number | null;
  /** The thresholds the last scan ran with (`fund-head.thresholds`): Default, and where "moved" is measured from. */
  start: Record<string, number>;
  /** The saved values the last scan ran with (`fund-head.setting_overrides`). */
  overrides?: Record<string, number>;
  /** The live funnel over every scanned name (`fund-matrix`), once loaded and checked; null keeps the card counts. */
  live?: LiveFunnel | null;
  onOpen?: () => void;
  /** Drawn open (the Rules tab, avo 12 Dec 2026); the list keeps it folded (avo 11 Dec 2026). */
  open?: boolean;
}) {
  const [profiles, setProfiles] = useState(loadProfiles);
  const [active, setActive] = useState(() => loadActive(profiles));
  const [name, setName] = useState('');
  const byId = Object.fromEntries(SLIDERS.map((s) => [s.id, s]));
  const unsaved = !matching(at, active, profiles, start);
  const use = (n: string) => {
    setActive(n);
    saveActive(n);
    onChange(thresholdsOf(n, profiles, start));
  };
  const save = () => {
    const n = name.trim();
    if (n === '' || n === DEFAULT_PROFILE) return;
    const next = { ...profiles, [n]: at };
    setProfiles(next);
    saveProfiles(next);
    setActive(n);
    saveActive(n);
    setName('');
  };
  const drop = () => {
    const rest = { ...profiles };
    delete rest[active];
    setProfiles(rest);
    saveProfiles(rest);
    use(DEFAULT_PROFILE);
  };
  return (
    // avo 11 Dec 2026: on the main page, folded, compact; each set of thresholds can be kept as a named profile.
    <details className="rc-panel rc-thresholds" data-rc="thresholds" open={open || undefined} onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && onOpen?.()}>
      <summary className="rc-panel-head">
        <h2 className="rc-panel-title">
          Screen · {active}
          {unsaved ? ' (changed)' : ''}
          {shown === null ? '' : ` · list ${shown} of ${cards.length} cards`}
        </h2>
      </summary>
      <div className="rc-panel-body">
        <div className="rc-filter-bar rc-threshold-bar" data-rc="profiles">
          <select className="rc-input" aria-label="Threshold profile" value={unsaved ? '' : active} onChange={(e) => use(e.target.value)}>
            {unsaved && <option value="">Changed, not saved</option>}
            {[DEFAULT_PROFILE, ...Object.keys(profiles)].map((n) => (
              <option key={n} value={n}>
                {n === DEFAULT_PROFILE ? "Default (scan's thresholds)" : n}
              </option>
            ))}
          </select>
          {unsaved && (
            <>
              <input className="rc-input" aria-label="Profile name" placeholder="Profile name" value={name} onChange={(e) => setName(e.target.value)} />
              <button type="button" className="rc-button" data-rc="profile-save" disabled={name.trim() === '' || name.trim() === DEFAULT_PROFILE} onClick={save}>
                Save
              </button>
              <button type="button" className="rc-button" data-rc="thresholds-reset" onClick={() => onChange(thresholdsOf(active, profiles, start))}>
                Undo changes
              </button>
            </>
          )}
          {!unsaved && active !== DEFAULT_PROFILE && (
            <button type="button" className="rc-button" data-rc="profile-delete" onClick={drop}>
              Remove profile
            </button>
          )}
        </div>
        <ScanSettings at={at} scan={start} overrides={overrides} />
        {/* #2176 L8: the counts on the slider lines say what they are out of. */}
        <p className="rc-scan-settings-note" data-rc="slider-denominator">
          {live
            ? `Counts: names that clear the rule / names judged, of ${live.n.toLocaleString('en-US')} scanned names`
            : `Counts: cards that clear the rule / cards judged, of ${cards.length.toLocaleString('en-US')} cards`}
        </p>
        {/* avo 11 Dec 2026: three columns, one per rule, its sliders stacked under its name. */}
        <div className="rc-sliders" data-rc="sliders">
          {[...new Set(SLIDERS.map((s) => s.rule))].map((rule) => (
            <section className="rc-slider-group" key={rule} aria-label={rule} data-rc="slider-group">
              <h3 className="rc-slider-rule">{rule}</h3>
              {SLIDERS.filter((s) => s.rule === rule).map((s) => {
                const t = at[s.id];
                const pair = s.id === 'growth' ? 'roic' : s.id === 'roic' ? 'growth' : null;
                const row = live ? live.now.rules[MATRIX_RULES.find((r) => r.sliders.includes(s.id))!.id] : null;
                const c = row
                  ? { pass: row.pass, data: row.pass + row.fail }
                  : covers(cards, s, t, pair === null ? undefined : { slider: byId[pair], t: at[pair] });
                const fixed = row
                  ? ` of ${live!.n.toLocaleString('en-US')} scanned names; ${row.none} have no input and ${row.aside} were set aside by the scan`
                  : 'fixed' in c && c.fixed > 0 ? `; ${c.fixed} have no number (Net cash or Net debt) and keep the scan's verdict` : '';
                return (
                  // avo 11 Dec 2026 ("click to expand"): one line per slider; a click opens its track.
                  <details className="rc-slider" key={s.id} data-rc="slider">
                    <summary className="rc-slider-head">
                      <span className="rc-slider-label">{s.label}</span>
                      <span className="rc-slider-value" data-rc="slider-value">{sliderText(s, t)}</span>
                      <span className="rc-slider-count" data-rc="slider-count" title={`${c.pass} of ${c.data} judged ${row ? 'names' : 'cards'} clear it${fixed}`}>
                        {c.pass}/{c.data}
                      </span>
                    </summary>
                    <input
                      type="range"
                      min={s.min}
                      max={s.max}
                      step={s.step}
                      value={t}
                      aria-label={`${s.rule}: ${s.label}`}
                      onChange={(e) => onChange({ ...at, [s.id]: Number(e.target.value) })}
                    />
                  </details>
                );
              })}
            </section>
          ))}
        </div>
        {live && <LiveFunnelRows live={live} />}
      </div>
    </details>
  );
}

/** One of the scan's floors as a slider over fixed stops (avo 12 Dec 2026): the name and the value above, the track below. */
function ScanSlider({ id, row, value, onChange }: { id: string; row: SettingRow; value: number; onChange: (v: number) => void }) {
  const stops = stopsFor(id, row.lo, row.hi);
  if (stops.length < 2) {
    return (
      <label className="rc-check">
        {KEY_NAMES[id]}{' '}
        <input className="rc-input" type="number" step="any" min={row.lo ?? undefined} max={row.hi ?? undefined} value={value} onChange={(e) => onChange(Number(e.target.value))} />
      </label>
    );
  }
  return (
    <label className="rc-scan-slider" data-rc="scan-slider">
      <span>{SLIDER_NAMES[id] ?? KEY_NAMES[id]}</span>
      <span className="rc-slider-value">{fmtStop(id, value)}</span>
      <input
        type="range"
        min={0}
        max={stops.length - 1}
        step={1}
        value={nearestStop(stops, value)}
        aria-valuetext={fmtStop(id, value)}
        onChange={(e) => onChange(stops[Number(e.target.value)])}
      />
    </label>
  );
}

/** Save for the scan (live-funnel plan 3.3, avo J1): the sliders and the board's own filters become the next scan's
 * settings; Defaults puts every one back; a short history says who changed what. The line beside Save is one of three
 * states: not saved, saved for the next scan, or what the scan used. */
function ScanSettings({ at, scan, overrides }: { at: Record<string, number>; scan: Record<string, number>; overrides?: Record<string, number> }) {
  const [saved, setSaved] = useState<Saved | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [filters, setFilters] = useState<Record<string, number>>({});
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let live = true;
    void loadSaved().then((s) => {
      if (!live) return;
      if (typeof s === 'string') setNote(s);
      else {
        setSaved(s);
        const v = savedValues(s);
        setFilters(Object.fromEntries(FILTER_KEYS.filter((k) => k in v).map((k) => [k, v[k]])));
      }
    });
    return () => {
      live = false;
    };
  }, [reload]);
  if (saved === null) return note === null ? null : <p className="rc-scan-settings-note" data-rc="save-note">{note}</p>;
  const changes = changesFor(at, filters, saved, scan);
  const pending = Object.keys(changes).length;
  const state = saveState(pending, saved, scan, overrides);
  const overridden = saved.settings.some((r) => r.overridden);
  const go = (c: Record<string, number> | null) => {
    setBusy(true);
    setNote(null);
    void press(c).then((n) => {
      setBusy(false);
      setNote(n);
      setReload((x) => x + 1);
    });
  };
  const rows = Object.fromEntries(saved.settings.map((r) => [r.key, r]));
  return (
    <div className="rc-scan-settings" data-rc="scan-settings">
      <div className="rc-filter-bar rc-threshold-bar" data-rc="scan-filters">
        {FILTER_KEYS.filter((k) => k in rows).map((k) =>
          SWITCHES.has(k) ? (
            <label key={k} className="rc-check">
              <input type="checkbox" checked={filters[k] === 1} onChange={(e) => setFilters({ ...filters, [k]: e.target.checked ? 1 : 0 })} /> {KEY_NAMES[k]}
            </label>
          ) : (
            <ScanSlider key={k} id={k} row={rows[k]} value={filters[k] ?? rows[k].value} onChange={(v) => setFilters({ ...filters, [k]: v })} />
          ),
        )}
      </div>
      <div className="rc-filter-bar rc-threshold-bar" data-rc="scan-save">
        <span data-rc="save-state">
          {state === 'moved'
            ? `${pending} change${pending === 1 ? '' : 's'} not saved for the scan`
            : state === 'next'
              ? 'Saved: applies at the next scan'
              : 'These are the settings the scan used'}
        </span>
        <button type="button" className="rc-button" data-rc="scan-save-press" disabled={busy || pending === 0} onClick={() => go(changes)}>
          Save for the next scan
        </button>
        {overridden && (
          <button type="button" className="rc-button" data-rc="scan-defaults" disabled={busy} onClick={() => go(null)}>
            Defaults
          </button>
        )}
        <span className="rc-scan-settings-note">New picks carry a new model version after a change.</span>
      </div>
      {note !== null && <p className="rc-scan-settings-note" data-rc="save-note">{note}</p>}
      {saved.history.length > 0 && (
        <details className="rc-scan-history" data-rc="scan-history">
          <summary>Changes ({saved.history.length})</summary>
          <ul>
            {saved.history.slice(0, 10).map((h) => (
              <li key={h.change_id}>
                {new Date(h.at * 1000).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' })}
                {h.by ? ` · ${h.by}` : ''}:{' '}
                {h.changes.map((c) => `${KEY_NAMES[c.key] ?? c.key} ${fmtSetting(c.key, c.from)} → ${fmtSetting(c.key, c.to)}${c.default ? ' (default)' : ''}`).join(', ')}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/** The live funnel (live-funnel plan section 2): the fixed line, then the four exits over every scanned name, the
 * scan's count beside the count at the sliders' thresholds; names that would newly be cards are listed by ticker. */
export type LiveFunnel = { scan: Funnel; now: Funnel; n: number; universe: number | null; entering: string[] };
function LiveFunnelRows({ live }: { live: LiveFunnel }) {
  const moved = live.entering.length > 0 || EXITS.some((e) => live.now.exits[e.key] !== live.scan.exits[e.key]);
  return (
    <div className="rc-live-funnel" data-rc="live-funnel">
      <p className="rc-live-funnel-fixed" data-rc="funnel-fixed">
        Universe{live.universe !== null ? ` · ${live.universe.toLocaleString('en-US')}` : ''} → {live.n.toLocaleString('en-US')} scanned · general filters, fixed
      </p>
      <table className="rc-table rc-live-funnel-table">
        <thead>
          <tr>
            <th scope="col">Where a name leaves</th>
            <th scope="col">Scan</th>
            {moved && <th scope="col">Now</th>}
          </tr>
        </thead>
        <tbody>
          {EXITS.map((e) => {
            const d = live.now.exits[e.key] - live.scan.exits[e.key];
            return (
              <tr key={e.key} data-rc="funnel-exit">
                <td>{e.label}</td>
                <td>{live.scan.exits[e.key]}</td>
                {moved && <td>{live.now.exits[e.key]}{d !== 0 && ` (${d > 0 ? '+' : ''}${d})`}</td>}
              </tr>
            );
          })}
        </tbody>
      </table>
      {live.entering.length > 0 && (
        // shortcut: entering names are listed by ticker only (no card in the envelope until the next scan); make them
        // table rows with their rule values if avo wants to sort them.
        <p className="rc-live-funnel-enter" data-rc="funnel-entering">
          Would enter at the next scan ({live.entering.length}): {live.entering.slice(0, 40).join(', ')}
          {live.entering.length > 40 ? ', …' : ''}
        </p>
      )}
    </div>
  );
}

/** One closed fold at the bottom: sub-line, provenance, summary, country line, funnel, help, sources, disclaimer. */
export function AboutFold({ head }: { head: Obj | null }) {
  const prov = provenance(head);
  const geo = countrySummary(head);
  const funnel = funnelRows(head?.funnel_steps);
  return (
    <details className="rc-about" data-rc="about">
      <summary>About these figures</summary>
      <p>{SUB_LINE}</p>
      {prov && <p>{prov}</p>}
      <p>{summaryProse(head)}</p>
      {geo && <p>{geo}</p>}
      {funnel.length > 0 && (
        <ul data-rc="funnel">
          {funnel.map((f, i) => (
            <li key={i}>
              {f.label} {f.count}
              {f.note && ` · ${f.note}`}
              {f.names && ` — ${f.names}`}
            </li>
          ))}
        </ul>
      )}
      <p>{helpText(head)}</p>
      <p>{FILING_NOTES_TEXT}</p>
      <p>{PRICE_LINE}</p>
      <p>{DISCLAIMER}</p>
    </details>
  );
}

const TONE = { PASS: 'pos', FAIL: 'neg', UNKNOWN: 'amber' } as const;

/** One gate: the window's verdict word, score and period, then three rules and "Show all rules" (avo D5 = B). */
function GateBlock({ gate, period }: { gate: Gate; period: string }) {
  const [all, setAll] = useState(false);
  const rules = gate.rules ?? [];
  const verdict = gateVerdict(gate);
  return (
    <div className="rc-rail-item" data-rc="gate">
      <span className="rc-rail-label">{String(gate.name ?? '')}</span>
      <span>
        <Chip label={verdict} tone={TONE[verdict]} /> {String(gate.score ?? '')}
        {period && ` · ${period}`}
      </span>
      {(all ? rules : rules.slice(0, RULE_LINES)).map((r, i) => (
        <span className="rc-rule" data-rc="rule" key={i}>
          {ruleMark(r.passed)} {String(r.label ?? '')} · {String(r.threshold ?? '')} · {fmtVal(r.unit, r.actual)}
        </span>
      ))}
      {!all && rules.length > RULE_LINES && (
        <button type="button" className="rc-button" onClick={() => setAll(true)}>
          Show all rules
        </button>
      )}
    </div>
  );
}

function Countries({ g }: { g: Obj }) {
  const unit = typeof g.unit === 'string' ? g.unit : 'USD';
  const rows = Array.isArray(g.rows) ? (g.rows as Obj[]) : [];
  return (
    <>
      <p>{countriesSub(g)}</p>
      <table className="rc-geo">
        <thead>
          <tr>
            <th>Area</th>
            <th>Annual report</th>
            <th>Compustat</th>
            <th>Difference</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const mark = geoMark(r);
            return (
              <tr key={i}>
                <td title={String(r.member ?? '')}>{String(r.label ?? '')}</td>
                <td>{money(unit, r.value)}</td>
                <td title={compustatTip(r)}>{r.compustat === null || r.compustat === undefined ? '—' : money(unit, r.compustat)}</td>
                <td data-kind={mark.kind} title={geoTip(r)}>
                  {mark.text}
                  {r.weak ? <span title={WEAK_TITLE}> weak</span> : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p>{COUNTRIES_NOTE}</p>
    </>
  );
}

/** The rail's five sections, always in one order; an empty one shows "—" (W14). `row` is the payload row (or
 * null), `countries` its `fund-countries` entry. */
export function RailSections({ row, countries, nowMs }: { row: Obj | null; countries: Obj | null; nowMs: number }) {
  const c: Obj = row ?? {};
  const gates = (c.gates ?? {}) as Record<string, Gate | undefined>;
  const period = qualityAsOf(c) || String(c.period ?? '');
  const gateList = GATES.map((k) => gates[k]).filter((g): g is Gate => g !== undefined);
  const age = periodAge(c, nowMs);
  const periodLines = [c.period ? `${String(c.period)}${age ? ` · ${age}` : ''}` : null, latestQuarterLine(c), fyReasonLine(c), statementsLine(c)].filter(Boolean);
  const audit = auditLines(c);
  const event = eventLine(c);
  const badges = [
    ...(c.sector ? [String(c.sector)] : []),
    ...(Array.isArray(c.index) ? c.index.map(String) : []),
    ...(c.distorted ? ['DISTORTED'] : []),
    ...(c.old_period ? ['OLD YEAR'] : []),
  ];
  const body: Record<(typeof RAIL_SECTIONS)[number], ReactNode> = {
    // Keyed by the row's ticker: another row's gates start with three rules again, never with this one's "all" (D5).
    Gates: gateList.length ? <>{gateList.map((g, i) => <GateBlock key={`${String(c.ticker ?? '')}:${i}`} gate={g} period={period} />)}</> : null,
    'Period and statements': periodLines.length ? <>{periodLines.map((l) => <p key={l}>{l}</p>)}</> : null,
    Countries: countries && Array.isArray(countries.rows) && countries.rows.length ? <Countries g={countries} /> : null,
    'Events and audit':
      event || audit.badges.length ? (
        <>
          {event && <p title={EVENT_TITLE}>{event}</p>}
          {audit.badges.map((b) => (
            <Chip key={b} label={b} tone="amber" title={AUDIT_TITLE} />
          ))}
          {audit.events.map((e, i) => (
            <p key={i}>{e}</p>
          ))}
        </>
      ) : null,
    Badges: badges.length ? <>{badges.map((b) => <Chip key={b} label={b} tone={b === 'DISTORTED' || b === 'OLD YEAR' ? 'amber' : 'neutral'} />)}</> : null,
  };
  return (
    <>
      {RAIL_SECTIONS.map((title) => (
        <section className="rc-rail-section" data-rc="rail-section" key={title} aria-label={title}>
          <h3 className="rc-rail-label">{title}</h3>
          {body[title] ?? <p>—</p>}
        </section>
      ))}
    </>
  );
}

/** The screener's own cells (`DataTable`'s `renderCell`): W10's gate chips, W16's commodity badge on the Sector cell
 * and its negative FY0 EBIT margin; undefined leaves the text. The same rules as Android's `RowCardView`. */
export function screenerCell(column: ColumnSpec, row: Row, text: string): ReactNode | undefined {
  const raw = row.cells[column.key];
  if (column.kind === 'price' && typeof raw === 'object' && raw !== null) {
    const p = raw as PriceCell;
    if (isMissing(p.price) && isMissing(p.d1) && isMissing(p.w1)) return MISSING;
    return <PriceStack cell={raw as PriceCell} symbol={column.symbol ?? ''} precision={column.precision} move={move} />;
  }
  const chip = gateChip(column, row);
  if (chip !== null) return <Chip label={chip.label} tone={chip.tone} />;
  // v1 prints a sector's name whole; the table's own text stops at 15 characters.
  if (column.key === 'sector' && !isMissing(raw))
    return row.cells.commodity === COMMODITY ? (
      <>
        {String(raw)} <Chip label={COMMODITY} tone="amber" title={COMMODITY_TITLE} />
      </>
    ) : (
      String(raw)
    );
  const tone = cellTone(column, row);
  if (tone !== null)
    return (
      <span className="rc-td-tone" data-tone={tone}>
        {text}
      </span>
    );
  return undefined;
}
