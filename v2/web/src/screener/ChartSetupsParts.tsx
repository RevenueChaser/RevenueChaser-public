/** Chart Setups' screen kit (`kit.ts`): the parts around the table and in the detail rail. Texts and figures:
 * `chartSetups.ts`; the parts every screener shares: `ScanParts.tsx`. */
import type { ReactNode } from 'react';

import type { ColumnSpec, PriceCell, Row, Value } from '../board/envelope';
import { Chip, PriceStack } from '../components';
import { isMissing, MISSING } from '../format/format';
import {
  aboutLines,
  averageLines,
  chartSetupsFooter,
  chartSetupsText,
  dayLines,
  NO_FILTER_MATCH_TEXT,
  NO_MATCH_TEXT,
  NO_RUN_TEXT,
  noDataText,
  NOT_MEASURED,
  problems,
  RAIL_SECTIONS,
  rangeLines,
  scanTiles,
  setupHead,
  WIDE_COLUMNS,
} from './chartSetups';
import type { Payload, ScreenKit } from './kit';
import { didNotLoadText, DISCLAIMER, LOADING_TEXT, provenance } from './scan';
import { RailList, ScanStrip } from './ScanParts';
import { move, strings } from './select';

export function chartSetupsCell(column: ColumnSpec, row: Row): ReactNode | undefined {
  const raw = row.cells[column.key];
  if (column.kind === 'price' && typeof raw === 'object' && raw !== null) {
    const p = raw as PriceCell;
    if (isMissing(p.price) && isMissing(p.d1) && isMissing(p.w1)) return MISSING;
    return <PriceStack cell={p} symbol={column.symbol ?? ''} precision={column.precision} move={move} />;
  }
  // The name whole; the table's own text stops at 15 characters.
  return column.key === 'sector' && !isMissing(raw as Value) ? String(raw) : undefined;
}

/** The open tab's rule, its state and its example, in three cells (ui-design.md "Cell grid"). */
export function SetupBox({ from, head, nowMs }: { from?: string; head: Payload | null; nowMs: number }) {
  const s = setupHead(from, head, nowMs);
  return (
    <section className="rc-setup" data-rc="setup" aria-label="Rule">
      <p>{s.rule}</p>
      <p><Chip label={NOT_MEASURED} tone="amber" /> {s.state}</p>
      <p>
        {s.example !== null && (
          <>
            Shared example: {s.example.link === null ? s.example.text : <a href={s.example.link} target="_blank" rel="noopener noreferrer">{s.example.text}</a>}.
            {' '}Chosen after the fact: not evidence.
          </>
        )}
      </p>
    </section>
  );
}

const lines = (texts: readonly string[]) => <>{texts.map((text) => <p key={text}>{text}</p>)}</>;

export function ChartSetupsRail({ row, nowMs }: { row: Payload | null; nowMs: number }) {
  const c: Payload = row ?? {};
  const names = [...strings(c.themes).slice(0, 3), ...strings(c.index)];
  const body: Record<(typeof RAIL_SECTIONS)[number], ReactNode> = {
    Day: row && lines(dayLines(c, nowMs)),
    Averages: row && lines(averageLines(c)),
    Range: row && lines(rangeLines(c)),
    Sector: c.sector ? <p>{[c.sector, c.industry].filter(Boolean).map(String).join(' · ')}</p> : null,
    'Themes and indexes': names.length ? <>{names.map((t) => <Chip key={t} label={t} />)}</> : null,
  };
  return <RailList titles={RAIL_SECTIONS} body={body} />;
}

export function ChartSetupsAbout({ head }: { head: Payload | null }) {
  const from = provenance(head);
  return (
    <details className="rc-about" data-rc="about">
      <summary>About these figures</summary>
      {lines(aboutLines(head))}
      {from !== null && <p>{from}</p>}
      <p>{DISCLAIMER}</p>
    </details>
  );
}

export const CHART_SETUPS_SCREEN: ScreenKit = {
  refresh: 'module_chart_setups',
  rules: null,
  filterEveryTab: true,
  wide: WIDE_COLUMNS,
  besideRail: { episodic_pivot: ['r60_before', 'market_cap'], squeeze: ['over200', 'high252', 'market_cap'], ema200_touch: ['atr14', 'high252', 'market_cap'] },
  loading: LOADING_TEXT,
  noMatch: NO_MATCH_TEXT,
  noFilterMatch: NO_FILTER_MATCH_TEXT,
  didNotLoad: (detail) => `${didNotLoadText(detail)} Press Refresh.`,
  noRun: NO_RUN_TEXT,
  noData: noDataText,
  outdated: () => null,
  sideLists: {},
  poolButton: () => '',
  cellText: chartSetupsText,
  renderCell: chartSetupsCell,
  scan: (head, nowMs) => <ScanStrip tiles={scanTiles(head, nowMs)} lines={problems(head, nowMs)} ready={head !== null} />,
  tabHead: (from, head, nowMs) => <SetupBox from={from} head={head} nowMs={nowMs} />,
  about: (head) => <ChartSetupsAbout head={head} />,
  rail: (row, _detail, nowMs) => <ChartSetupsRail row={row} nowMs={nowMs} />,
  footer: chartSetupsFooter,
};
