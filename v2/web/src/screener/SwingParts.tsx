/** Swing Potential's screen kit (`kit.ts`): the parts around the table and in the detail rail. Texts and figures:
 * `swing.ts`; the parts every screener shares: `ScanParts.tsx`. */
import { useState, type ReactNode } from 'react';

import type { ColumnSpec, PriceCell, Row, Tone, Value } from '../board/envelope';
import { Chip, PriceStack, RangeBar } from '../components';
import { isMissing, MISSING, plainDays, signTone } from '../format/format';
import type { Payload, ScreenKit } from './kit';
import { DISCLAIMER, LOADING_TEXT, noDataText, provenance } from './scan';
import { FunnelList, GateBlock, RailList, ScanStrip } from './ScanParts';
import { move, num, strings } from './select';
import {
  barOf,
  caption,
  direction,
  flags,
  gateBlocks,
  hasSlider,
  HELP_TEXT,
  levelsAt,
  levelsLine,
  METHODS,
  methodology,
  NO_FILTER_MATCH_TEXT,
  NO_MATCH_TEXT,
  NO_RECLAIM_TEXT,
  NO_RUN_TEXT,
  outdated,
  problems,
  RECLAIM_NOTE,
  RECLAIMS,
  RAIL_SECTIONS,
  regimeOf,
  scanTiles,
  SUB_LINE,
  summaryProse,
  SWING_RULES,
  swingFooter,
  swingNotLoaded,
  swingText,
  WIDE_COLUMNS,
} from './swing';

const GATE_TONE: Record<string, Tone> = { pass: 'pos', fail: 'neg' };

/** A method's chip words, `7/8`; undefined on every other column. The column's heading names the method. */
export function methodLabel(column: ColumnSpec, row: Row): string | undefined {
  if (!METHODS.some((k) => k === column.key)) return undefined;
  const score = row.cells[`score.${column.key}`] as Value;
  return isMissing(score) ? MISSING : String(score);
}

/** The table's own cells: the price stack, the bar from stop to target, the 1M change by its sign, the gate chips. */
export function swingCell(column: ColumnSpec, row: Row, text: string): ReactNode | undefined {
  const raw = row.cells[column.key];
  if (column.kind === 'price' && typeof raw === 'object' && raw !== null) {
    const p = raw as PriceCell;
    if (isMissing(p.price) && isMissing(p.d1) && isMissing(p.w1)) return MISSING;
    return <PriceStack cell={p} symbol={column.symbol ?? ''} precision={column.precision} move={move} />;
  }
  if (column.key === 'levels') {
    const at = (key: string) => num(row.cells[key]);
    const bar = barOf({ stop: at('stop'), entry: at('entry'), target: at('target') });
    return bar === null ? undefined : <RangeBar {...bar} />;
  }
  const method = methodLabel(column, row);
  if (method !== undefined) return <Chip label={method} tone={GATE_TONE[String(row.cells[`gate.${column.key}`])] ?? 'amber'} />;
  // The name whole, as v1; the table's own text stops at 15 characters.
  if (column.key === 'sector' && !isMissing(raw as Value)) return String(raw);
  const tone = column.key === 'change_1m' ? signTone(raw as Value) : 'neutral';
  return tone === 'neutral' ? undefined : (
    <span className="rc-td-tone" data-tone={tone}>
      {text}
    </span>
  );
}

/** v1's bar with its three figures, the slider that moves the target, and the line under it (W16). */
function LevelsBlock({ row }: { row: Payload }) {
  const [moved, setMoved] = useState<number | null>(null);
  const at = levelsAt(row, moved);
  const bar = barOf(at);
  return (
    <>
      {bar !== null && <RangeBar {...bar} />}
      <p data-rc="levels">{levelsLine(at)}</p>
      {hasSlider(row) && (
        <input
          type="range"
          min={1}
          max={5}
          step={0.1}
          value={moved ?? num(row.rr)!}
          aria-label="Reward to risk"
          onChange={(e) => setMoved(Number(e.target.value))}
        />
      )}
      <p data-rc="levels-caption">{caption(row, moved)}</p>
    </>
  );
}

const orNull = (parts: ReactNode[]) => (parts.length ? <>{parts}</> : null);

/** The rail's six sections (W14, W15). `rules` is the row's entry in its rule part, null until that is in. */
export function SwingRail({ row, rules, head }: { row: Payload | null; rules: Payload | null; head: Payload | null }) {
  const c: Payload = row ?? {};
  const ticker = String(c.ticker ?? '');
  const way = direction(c);
  const marks = flags(c, head);
  const body: Record<(typeof RAIL_SECTIONS)[number], ReactNode> = {
    Sector: c.sector ? <p>{[c.sector, c.industry].filter(Boolean).map(String).join(' · ')}</p> : null,
    // Keyed by the ticker: another row's slider starts at its own R:R, and its gates with three rules again.
    Levels: row === null ? null : <LevelsBlock key={ticker} row={row} />,
    Methods: orNull(gateBlocks(c, rules, head).map((g) => (
      <GateBlock key={`${ticker}:${g.key}`} name={g.name} verdict={g.passed ? 'PASS' : 'FAIL'} tone={g.passed ? 'pos' : 'neg'} score={g.score} rules={g.rules} />
    ))),
    Direction: row === null ? null : <Chip label={way.text} tone={way.tone} />,
    'Themes and indexes': orNull([...strings(c.themes).slice(0, 3), ...strings(c.index)].map((t) => <Chip key={t} label={t} />)),
    Flags: orNull([
      ...marks.chips.map((f) => <Chip key={f.text} label={f.text} tone="amber" title={f.title} />),
      ...(marks.holders === null ? [] : [<p key="13f" title={plainDays(marks.holders.title)}>{marks.holders.text}</p>]),
    ]),
  };
  return <RailList titles={RAIL_SECTIONS} body={body} />;
}

/** The fold: v1's sub-line, provenance, summary, scan line, funnel, methodology table and help. */
export function SwingAbout({ head }: { head: Payload | null }) {
  const from = provenance(head);
  const rows = methodology(head);
  return (
    <details className="rc-about" data-rc="about">
      <summary>About these figures</summary>
      <p>{SUB_LINE}</p>
      {from !== null && <p>{plainDays(from)}</p>}
      <p>{summaryProse(head)}</p>
      {head?.scan_line ? <p data-rc="scan-line">{String(head.scan_line)}</p> : null}
      <FunnelList steps={head?.funnel_steps} />
      {rows.length > 0 && (
        <table className="rc-geo" data-rc="methodology">
          <thead>
            <tr>
              <th>Screener</th>
              <th>Criteria</th>
              <th>Scoring</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.screener}>
                <td>{r.screener}</td>
                <td>{r.criteria}</td>
                <td>{r.scoring}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p>{HELP_TEXT}</p>
      <p>{DISCLAIMER}</p>
    </details>
  );
}

export const SWING_SCREEN: ScreenKit = {
  // v1's job key is `swing`; the door forwards it with `no_fetch=1` only.
  refresh: 'swing',
  rules: SWING_RULES,
  wide: WIDE_COLUMNS,
  besideRail: { rows: ['market_cap', 'rs_rating', 'levels', 'rr'], [RECLAIMS]: ['sma50', 'change_1m', 'market_cap', 'rs_rating'] },
  besideScreens: { rows: ['rs_rating', 'rr'], [RECLAIMS]: ['rs_rating'] },
  loading: LOADING_TEXT,
  noMatch: NO_MATCH_TEXT,
  noFilterMatch: NO_FILTER_MATCH_TEXT,
  didNotLoad: swingNotLoaded,
  noRun: NO_RUN_TEXT,
  noData: noDataText,
  outdated,
  sideLists: { [RECLAIMS]: { note: RECLAIM_NOTE, empty: NO_RECLAIM_TEXT } },
  poolButton: () => '',
  cellText: swingText,
  renderCell: swingCell,
  drawnText: methodLabel,
  scan: (head) => <ScanStrip tiles={scanTiles(head)} regime={regimeOf(head)} lines={problems(head)} ready={head !== null} />,
  about: (head) => <SwingAbout head={head} />,
  detailPart: (row) => (typeof row.gates_part === 'string' ? row.gates_part : null),
  rail: (row, detail, _nowMs, head) => <SwingRail row={row} rules={detail} head={head} />,
  footer: swingFooter,
};
