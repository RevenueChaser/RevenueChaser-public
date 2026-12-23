/** Asymmetric Growth's screen kit (`kit.ts`): the parts around the table and in the detail rail, and the thresholds
 * that count the points again in the page. Texts and figures: `ag.ts`; the shared parts: `ScanParts.tsx`. */
import { useCallback, useMemo, useState, type ReactNode } from 'react';

import type { ColumnSpec, Row, Value } from '../board/envelope';
import { Chip, SegmentedControl } from '../components';
import { isMissing } from '../format/format';
import {
  agFooter,
  agText,
  ALL_TIERS,
  cardsNotLoaded,
  type Choice,
  choiceText,
  cleanChoice,
  drawn,
  earningsText,
  filings,
  flagsOf,
  focusLabel,
  hiring,
  institutional,
  LOADING_CARDS_TEXT,
  methodology,
  NO_FILTER_MATCH_TEXT,
  NO_MATCH_TEXT,
  NO_RUN_TEXT,
  NOT_COMPARABLE_TITLE,
  ownChoice,
  POINTS,
  pointsPass,
  problems,
  RAIL_SECTIONS,
  rescored,
  scanTiles,
  score,
  type Score,
  SIGNAL_LETTER,
  signalLines,
  type Slider,
  SLIDERS,
  SUB_LINE,
  syncLine,
  type Thresholds,
  thresholdsFrom,
  thresholdText,
  tierName,
  tierPass,
  TIERS,
  TITLE,
  TOGGLES,
  trackValue,
  WIDE_COLUMNS,
} from './ag';
import type { Payload, ScreenKit, Tuning } from './kit';
import { DISCLAIMER, provenance } from './scan';
import { FunnelList, RailList, ScanStrip, SliderLine } from './ScanParts';
import { fmtPct, num, strings } from './select';

/** The table's own cells: the points out of the rules counted, the tier and the three signals as chips. */
export function agCell(column: ColumnSpec, row: Row): ReactNode | undefined {
  const raw = row.cells[column.key] as Value;
  if (column.key === 'tier') {
    const name = tierName(raw);
    return name === null ? undefined : <Chip label={name} tone={raw === 3 ? 'pos' : 'sky'} />;
  }
  // The name whole, as v1; the table's own text stops at 15 characters.
  if (column.key === 'sector' && !isMissing(raw)) return String(raw);
  const text = drawn(column, row);
  if (text === undefined || SIGNAL_LETTER[column.key] === undefined) return text;
  return <Chip label={text} tone={Number(raw) >= 2 ? 'pos' : 'neutral'} />;
}

const orNull = (parts: ReactNode[]) => {
  const some = parts.filter(Boolean);
  return some.length ? <>{some}</> : null;
};

/** The rail's six sections, v1's card below its first line. The figures the table has stand in the rail's own card
 * above them. `detail` is the card's entry in its part, null until that is in. */
export function AgRail({ row, detail, head, at }: { row: Payload | null; detail: Payload | null; head: Payload | null; at: Thresholds | null }) {
  const c: Payload = row ?? {};
  const s = score(c, at);
  const flags = flagsOf(c, detail, s, at, head);
  const inst = institutional(detail);
  const hire = hiring(c);
  const [ps, rd] = [num(c.ps_ratio), num(c.rd_intensity)];
  const read = filings(detail);
  const body: Record<(typeof RAIL_SECTIONS)[number], ReactNode> = {
    Identity: orNull([
      c.sector || strings(c.index).length ? (
        <span key="chips" className="rc-rail-chips">
          {c.sector ? <Chip label={String(c.sector)} /> : null}
          {strings(c.index).map((i) => <Chip key={i} label={i} />)}
        </span>
      ) : null,
      focusLabel(c) ? <p key="focus">{focusLabel(c)}</p> : null,
      earningsText(c) === null ? null : <p key="earnings">{earningsText(c)}</p>,
    ]),
    Metrics: row === null ? null : (
      <table className="rc-geo">
        <tbody>
          <tr><td>P/S</td><td>{ps === null ? '—' : ps.toFixed(2)}</td></tr>
          <tr><td>R&D / Rev</td><td>{rd === null ? '—' : fmtPct(rd)}</td></tr>
          {hire !== null && (
            <tr data-rc="hiring" title={hire.title}>
              <td>Hiring</td>
              <td>
                {hire.value}
                {hire.change !== null && <span className="rc-td-tone" data-tone={hire.up ? 'pos' : 'neg'}> {hire.change}</span>}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    ),
    Filings: read === null ? null : <p>{read}</p>,
    Signals: row === null ? null : signalLines(s, head).map((l) => (
      <p key={l.name} className="rc-rule" data-rc="signal">
        <span className="rc-td-tone" data-tone={l.on ? 'pos' : 'neutral'}>{l.on ? '✓' : '✗'}</span> {l.name} · {l.count}
      </p>
    )),
    Flags: orNull([
      (flags.notComparable || flags.breakthrough) && (
        <span key="chips" className="rc-rail-chips">
          {flags.notComparable && <Chip label="Not comparable" tone="amber" title={NOT_COMPARABLE_TITLE} />}
          {flags.breakthrough && <Chip label="Technological Breakthrough" tone="pos" />}
        </span>
      ),
      flags.dilution && <p key="dilution" className="rc-td-tone" data-tone="neg">{flags.dilution}</p>,
      flags.checks && <p key="checks">{flags.checks}</p>,
    ]),
    Institutional: inst === null ? null : (
      <>
        <span className="rc-rail-chips">
          {inst.title} <Chip label={inst.verdict} tone={inst.tone} />
        </span>
        <table className="rc-geo">
          <tbody>
            {inst.rows.map(([name, text]) => (
              <tr key={name}><td>{name}</td><td>{text}</td></tr>
            ))}
          </tbody>
        </table>
      </>
    ),
  };
  return <RailList titles={RAIL_SECTIONS} body={body} />;
}

/** The number beside a track: a typed value counts at once; an empty box changes nothing (v1 `setThrNum`). */
function NumberBox({ slider, value, onChange }: { slider: Slider; value: number; onChange: (v: number) => void }) {
  const [typed, setTyped] = useState<string | null>(null);
  return (
    <input
      className="rc-input"
      type="number"
      min={0}
      max={slider.max}
      step={slider.step}
      aria-label={`${slider.label} (number)`}
      value={typed ?? String(trackValue(slider, value))}
      onChange={(e) => {
        setTyped(e.target.value);
        const n = Number.parseFloat(e.target.value);
        if (Number.isFinite(n)) onChange(n / slider.scale);
      }}
      onBlur={() => setTyped(null)}
    />
  );
}

/** The rules by signal, then the two figures that count no point. */
const GROUPS: ReadonlyArray<{ name: string; ids: readonly string[] }> = [
  { name: 'Accelerated Growth', ids: ['rev_growth', 'accelerating', 'gross_margin'] },
  { name: 'Survival / Runway', ids: ['fcf', 'net_debt_assets', 'runway'] },
  { name: 'Momentum / Volume', ids: ['dist_52w', 'vol_ratio', 'above_sma50'] },
  { name: 'Overlays and warnings', ids: ['rd_intensity', 'dilution'] },
];

/** v1's fold: eight sliders, three tick boxes, "Reset defaults" (AG3). `start` is the scan's own set. */
export function AgThresholds({ at, start, shown, total, onChange }: {
  at: Thresholds;
  start: Thresholds;
  shown: number | null;
  total: number;
  onChange: (at: Choice) => void;
}) {
  const set = (id: string, v: number) => onChange({ ...at, [id]: v });
  return (
    <details className="rc-panel rc-thresholds" data-rc="thresholds">
      <summary className="rc-panel-head">
        <h2 className="rc-panel-title">
          Thresholds (adjustable on the go){shown === null ? '' : ` · ${shown} of ${total} candidates shown`}
        </h2>
      </summary>
      <div className="rc-panel-body">
        <div className="rc-filter-bar rc-threshold-bar">
          <button type="button" className="rc-button" data-rc="thresholds-reset" onClick={() => onChange({})}>
            Reset defaults
          </button>
        </div>
        <div className="rc-sliders" data-rc="sliders">
          {GROUPS.map((group) => (
            <section className="rc-slider-group" key={group.name} aria-label={group.name}>
              <h3 className="rc-slider-rule">{group.name}</h3>
              {group.ids.map((id) => {
                const toggle = TOGGLES.find((t) => t.id === id);
                if (toggle !== undefined)
                  return (
                    <label className="rc-check" key={id}>
                      <input type="checkbox" checked={at[id] !== 0} onChange={(e) => set(id, Number(e.target.checked))} /> {toggle.label}{' '}
                      <span className="rc-slider-start">(default: {start[id] === 0 ? 'off' : 'on'})</span>
                    </label>
                  );
                const s = SLIDERS.find((x) => x.id === id)!;
                return (
                  <SliderLine
                    key={id}
                    label={s.label}
                    text={thresholdText(id, at[id])}
                    name={s.label}
                    min={0}
                    max={s.max}
                    step={s.step}
                    value={trackValue(s, at[id])}
                    onChange={(v) => set(id, v / s.scale)}
                  >
                    <span className="rc-slider-box">
                      <NumberBox slider={s} value={at[id]} onChange={(v) => set(id, v)} />
                      <span className="rc-slider-start">default {thresholdText(id, start[id])}</span>
                    </span>
                  </SliderLine>
                );
              })}
            </section>
          ))}
        </div>
      </div>
    </details>
  );
}

/** The fold: v1's title, provenance, dates, funnel, methodology table with its note, and help (AG1, AG2, AG4). */
export function AgAbout({ head }: { head: Payload | null }) {
  const from = provenance(head);
  const sync = syncLine(head);
  const rows = methodology(head);
  // A row without a section belongs to the one above it, whose cell spans both.
  const span = (i: number) => {
    let n = 1;
    while (rows[i + n]?.section === null) n += 1;
    return n;
  };
  return (
    <details className="rc-about" data-rc="about">
      <summary>About these figures</summary>
      <p>
        {TITLE}. {SUB_LINE}
      </p>
      {from !== null && <p>{from}</p>}
      {sync !== null && <p data-rc="sync">{sync}</p>}
      <FunnelList steps={head?.funnel_steps} />
      {rows.length > 0 && (
        <table className="rc-geo rc-methodology" data-rc="methodology">
          <thead>
            <tr>
              <th>Section</th>
              <th>Signal</th>
              <th>Criteria (each sub-criterion counts toward the signal's X/3)</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={`${r.section}:${r.signal}:${i}`}>
                {r.section !== null && <td rowSpan={span(i)}>{r.section}</td>}
                <td>{r.signal}</td>
                <td>{r.criteria}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {head?.methodology_note ? <p>{String(head.methodology_note)}</p> : null}
      {head?.help ? <p>{String(head.help)}</p> : null}
      <p>{DISCLAIMER}</p>
    </details>
  );
}

const NO_CHOICE: Choice = {};

/** The thresholds and the two tab rows: v1 counts every card again on each change and never moves its tier or place. */
const useAgTuning: NonNullable<ScreenKit['useTuning']> = ({ head, rails }): Tuning => {
  const [moved, setMoved] = useState<Choice>(NO_CHOICE);
  const [tabs, setTabs] = useState<Choice>(NO_CHOICE);
  const scan = useMemo(() => thresholdsFrom(head), [head]);
  const at = useMemo(() => (scan === null ? null : { ...scan, ...moved }), [scan, moved]);
  // Cards scored before the tiers have none, so the board then opens on every card (v1 `tier_default`).
  const start: Choice = { ...scan, tier: head?.old_rows ? ALL_TIERS : 0, points: 0 };
  const tier = tabs.tier ?? start.tier;
  const points = tabs.points ?? 0;

  const scores = useMemo(() => new Map<string, Score>(Object.entries(rails).map(([id, c]) => [id, score(c, at)])), [rails, at]);
  const rows = useCallback((list: Row[]) => list.map((row) => rescored(row, scores.get(row.id))), [scores]);
  const cards = useMemo(() => {
    if (tier === ALL_TIERS && points === 0) return null;
    return new Set(Object.keys(rails).filter((id) => tierPass(rails[id], tier) && pointsPass(scores.get(id)!.points, points)));
  }, [rails, scores, tier, points]);
  const tiles = useMemo(() => scanTiles(head, Object.values(rails), [...scores.values()]), [head, rails, scores]);

  const tab = (label: string, options: readonly string[], selected: number, id: string) => (
    <SegmentedControl label={label} options={[...options]} selected={options[selected]} onSelect={(o) => setTabs({ ...tabs, [id]: options.indexOf(o) })} />
  );
  return {
    rows,
    cards,
    note: null,
    scan: () => <ScanStrip tiles={tiles} lines={problems(head)} ready={head !== null} />,
    lead: (
      <div className="rc-tab-rows" data-rc="tab-rows">
        <span>Tier</span>
        {tab('Tier', TIERS, tier, 'tier')}
        <span>Points</span>
        {tab('Points', POINTS, points, 'points')}
      </div>
    ),
    sliders: (all, shown) =>
      at === null || scan === null ? null : <AgThresholds at={at} start={scan} shown={shown} total={Object.keys(all).length} onChange={(next) => setMoved(ownChoice(next, scan) ?? NO_CHOICE)} />,
    rail: (row, detail) => <AgRail row={row} detail={detail} head={head} at={at} />,
    saved: ownChoice({ ...moved, ...tabs }, start),
    own: (saved) => ownChoice(saved, start),
    restore: (saved) => {
      const { tier: t, points: p, ...thresholds } = cleanChoice(saved);
      setMoved(thresholds);
      setTabs({ ...(t === undefined ? {} : { tier: t }), ...(p === undefined ? {} : { points: p }) });
    },
  };
};

export const AG_SCREEN: ScreenKit = {
  refresh: 'module_asymmetric_growth',
  rules: null,
  wide: WIDE_COLUMNS,
  besideRail: { rows: ['market_cap', 'gross_margin', 'fcf', 'runway_years'] },
  besideScreens: { rows: ['gross_margin', 'runway_years'] },
  loading: LOADING_CARDS_TEXT,
  noMatch: NO_MATCH_TEXT,
  noFilterMatch: NO_FILTER_MATCH_TEXT,
  didNotLoad: cardsNotLoaded,
  noRun: NO_RUN_TEXT,
  noData: (head) => (head?.no_data_message ? String(head.no_data_message) : null),
  outdated: (head) => (head?.old_rows ? String(head.old_rows_text) : null),
  sideLists: {},
  poolButton: () => '',
  cellText: agText,
  renderCell: agCell,
  drawnText: (column, row) => (column.key === 'tier' ? tierName(row.cells.tier) ?? undefined : drawn(column, row)),
  // The strip and the rail follow the thresholds, so the tuning below draws both.
  scan: () => null,
  rail: () => null,
  about: (head) => <AgAbout head={head} />,
  detailPart: (row) => (typeof row.detail_part === 'string' ? row.detail_part : null),
  tuned: choiceText,
  footer: agFooter,
  useTuning: useAgTuning,
};
