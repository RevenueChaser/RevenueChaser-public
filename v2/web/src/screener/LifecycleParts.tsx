/** Lifecycle's screen kit (`kit.ts`): the parts around the table and in the detail rail. Texts and figures: `lifecycle.ts`; the
 * parts every screener shares: `ScanParts.tsx`. */
import type { ReactNode } from 'react';

import type { ColumnSpec, PriceCell, Row, Value } from '../board/envelope';
import { Chip, Notice, PriceStack } from '../components';
import { isMissing, MISSING, signTone } from '../format/format';
import type { Payload, ScreenKit } from './kit';
import {
  businessLines,
  chartLines,
  flags,
  HELP_TEXT,
  LIFECYCLE_RULES,
  lifecycleFooter,
  lifecycleText,
  markOf,
  NO_FILTER_MATCH_TEXT,
  NO_MATCH_TEXT,
  NO_RUN_TEXT,
  noDataText,
  peakLines,
  problems,
  RAIL_SECTIONS,
  scanTiles,
  SUB_LINE,
  warning,
  whyLines,
  WIDE_COLUMNS,
} from './lifecycle';
import { didNotLoadText, DISCLAIMER, LOADING_TEXT, provenance } from './scan';
import { FunnelList, RailList, ScanStrip } from './ScanParts';
import { move, strings } from './select';

export function lifecycleCell(column: ColumnSpec, row: Row, text: string): ReactNode | undefined {
  const raw = row.cells[column.key];
  if (column.kind === 'price' && typeof raw === 'object' && raw !== null) {
    const p = raw as PriceCell;
    if (isMissing(p.price) && isMissing(p.d1) && isMissing(p.w1)) return MISSING;
    return <PriceStack cell={p} symbol={column.symbol ?? ''} precision={column.precision} move={move} />;
  }
  const mark = markOf(column, raw);
  if (mark !== null) return <Chip label={mark.label} tone={mark.tone} />;
  // The name whole; the table's own text stops at 15 characters.
  if (column.key === 'sector' && !isMissing(raw as Value)) return String(raw);
  return column.key === 'net_income' && signTone(raw as Value) === 'neg' ? <span className="rc-td-tone" data-tone="neg">{text}</span> : undefined;
}

const lines = (texts: readonly string[]) => (texts.length ? <>{texts.map((text) => <p key={text}>{text}</p>)}</> : null);

export function LifecycleRail({ row, nowMs }: { row: Payload | null; nowMs: number }) {
  const c: Payload = row ?? {};
  const names = [...strings(c.themes).slice(0, 3), ...strings(c.index)];
  const marks = flags(c, nowMs);
  const body: Record<(typeof RAIL_SECTIONS)[number], ReactNode> = {
    'Why here': row && lines(whyLines(c)),
    'Peak and low': row && lines(peakLines(c, nowMs)),
    Chart: row && lines(chartLines(c)),
    Business: lines(businessLines(c, nowMs)),
    Sector: c.sector ? <p>{[c.sector, c.industry].filter(Boolean).map(String).join(' · ')}</p> : null,
    'Themes and indexes': names.length ? <>{names.map((t) => <Chip key={t} label={t} />)}</> : null,
    Flags: marks.length ? <>{marks.map((f) => <Chip key={f.text} label={f.text} tone="amber" title={f.title} />)}</> : null,
  };
  return <RailList titles={RAIL_SECTIONS} body={body} />;
}

export function LifecycleAbout({ head }: { head: Payload | null }) {
  const from = provenance(head);
  return (
    <details className="rc-about" data-rc="about">
      <summary>About these figures</summary>
      <p>{SUB_LINE}</p>
      <p>{HELP_TEXT}</p>
      {strings(head?.unproven).map((text) => <p key={text} data-rc="unproven">{text}</p>)}
      {from !== null && <p>{from}</p>}
      {head?.scan_line ? <p data-rc="scan-line">{String(head.scan_line)}</p> : null}
      <FunnelList steps={head?.funnel_steps} />
      <p>{DISCLAIMER}</p>
    </details>
  );
}

export function LifecycleScan({ head }: { head: Payload | null }) {
  return (
    <>
      <ScanStrip tiles={scanTiles(head)} lines={problems(head)} ready={head !== null} />
      <Notice tone="amber">{warning(head)}</Notice>
    </>
  );
}

export const LIFECYCLE_SCREEN: ScreenKit = {
  refresh: 'module_lifecycle',
  rules: LIFECYCLE_RULES,
  filterEveryTab: true,
  wide: WIDE_COLUMNS,
  besideRail: Object.fromEntries(
    ['rows', 'aligned', 'turning', 'desert'].map((from) => [from, ['fall_trough', 'base_months', 'net_income', 'share_change', 'market_cap']]),
  ),
  besideScreens: Object.fromEntries(['rows', 'aligned', 'turning', 'desert'].map((from) => [from, ['fall_trough', 'share_change']])),
  loading: LOADING_TEXT,
  noMatch: NO_MATCH_TEXT,
  noFilterMatch: NO_FILTER_MATCH_TEXT,
  didNotLoad: (detail) => `${didNotLoadText(detail)} Press Refresh.`,
  noRun: NO_RUN_TEXT,
  noData: noDataText,
  outdated: () => null,
  sideLists: {},
  poolButton: () => '',
  cellText: lifecycleText,
  renderCell: lifecycleCell,
  drawnText: (column, row) => markOf(column, row.cells[column.key])?.label,
  scan: (head) => <LifecycleScan head={head} />,
  about: (head) => <LifecycleAbout head={head} />,
  rail: (row, _detail, nowMs) => <LifecycleRail row={row} nowMs={nowMs} />,
  footer: lifecycleFooter,
};
