/** Fundamentals' screen kit (`kit.ts`): its texts (`fund.ts`), its parts (`FundParts.tsx`), and its threshold sliders
 * with the live funnel. The sliders' state and effects are `ScreenerScreen.tsx`'s own, moved here unchanged. */
import { useEffect, useMemo, useState } from 'react';

import {
  LOADING_TEXT,
  LT_NOTE,
  NO_RUN_TEXT,
  NO_FILTER_MATCH_TEXT,
  NO_LIVE_FUNNEL_TEXT,
  NO_LT_TEXT,
  NO_MATCH_TEXT,
  NO_TURN_TEXT,
  PRE_V6_TEXT,
  TURN_NOTE,
  didNotLoadText,
  fundFooter,
  noDataText,
  poolButton,
  preV6,
} from './fund';
import { AboutFold, RailSections, RulesSection, ScanPanel, screenerCell, ThresholdSliders } from './FundParts';
import { FLAGS_COLUMN, FUND_RULES, funnelAt, type FundMatrix, fundText, gateChip, matrixChecked, movedSliders, slidersFrom } from './fundSelect';
import type { Payload, ScreenKit, Tuning } from './kit';
import { clean, DEFAULT_PROFILE, loadActive, loadProfiles, thresholdsOf } from './profiles';
import { SECTOR_COLUMN } from './select';

const useFundTuning: NonNullable<ScreenKit['useTuning']> = ({ board, headKey, head, reload, onRequest }): Tuning => {
  // The live funnel's input (`fund-matrix`): asked for once the thresholds open or move; null until it loads and checks.
  const [matrixPart, setMatrix] = useState<unknown>(null);
  // The matrix was asked for and its answer is in, or failed: until then a moved slider is only waiting (#2176 L19).
  const [matrixAnswered, setMatrixAnswered] = useState(false);
  const [wantMatrix, setWantMatrix] = useState(false);
  // The profile in use last time comes back (avo 11 Dec 2026); Default is the scan's own thresholds.
  // null is Default: the thresholds the last scan ran with, known once the head loads.
  const [picked, setThresholds] = useState<Record<string, number> | null>(() => {
    const profiles = loadProfiles();
    const active = loadActive(profiles);
    return active === DEFAULT_PROFILE ? null : thresholdsOf(active, profiles);
  });

  // The scan's own thresholds (`fund-head.thresholds`, a saved setting or config): the sliders' Default.
  const start = useMemo(() => slidersFrom(head?.thresholds), [head]);
  const thresholds = picked ?? start;
  const moved = movedSliders(thresholds, start).length > 0;
  // Values equal to the start are no own thresholds, so a view is not "changed" by them.
  const own = (saved: unknown) => {
    const at = saved !== null && typeof saved === 'object' ? clean(saved) : start;
    return movedSliders(at, start).length > 0 ? at : null;
  };
  const askMatrix = wantMatrix || moved;
  useEffect(() => {
    if (headKey !== 'fund-head' || !askMatrix) return;
    let live = true;
    onRequest();
    fetch(new URL(`/api/v1/boards/${board}/part/fund-matrix`, window.location.href).href)
      .then((response) => (response.ok ? response.json() : null))
      .then((part: { data?: unknown } | null) => {
        if (live) setMatrix(part?.data ?? null);
      })
      .catch(() => undefined)
      .finally(() => {
        if (live) setMatrixAnswered(true);
      });
    return () => {
      live = false;
    };
    // `onRequest` only counts: a new one must not ask again.
  }, [board, headKey, reload, askMatrix]);
  // Checked against the scan's own thresholds, so a scan that ran at saved settings still loads.
  const matrix = useMemo<FundMatrix | null>(() => (matrixPart === null ? null : matrixChecked(matrixPart, start)), [matrixPart, start]);
  const scanFunnel = useMemo(() => (matrix === null ? null : funnelAt(matrix, start)), [matrix, start]);
  const nowFunnel = useMemo(() => (matrix === null ? null : moved ? funnelAt(matrix, thresholds) : scanFunnel), [matrix, moved, thresholds, scanFunnel]);
  const universe = head?.universe_total;

  // The threshold sliders, on the list and on the Rules tab alike: one state, so a move on either shows on both.
  // On the Rules tab (`rules`) the sliders count cards, as the table under them does: no universe funnel there.
  const slidersFor = (rails: Record<string, Payload>, shown: number | null, rules = false) => (
    <ThresholdSliders
      open={rules}
      cards={Object.values(rails)}
      at={thresholds}
      start={start}
      overrides={(head?.setting_overrides ?? undefined) as Record<string, number> | undefined}
      onChange={setThresholds}
      shown={shown}
      onOpen={rules ? undefined : () => setWantMatrix(true)}
      live={
        !rules && matrix && scanFunnel && nowFunnel
          ? {
              scan: scanFunnel,
              now: nowFunnel,
              n: matrix.n,
              universe: typeof universe === 'number' ? universe : null,
              entering: matrix.tickers.filter((t, i) => matrix.exit[i] !== 'k' && nowFunnel.cards.has(t)),
            }
          : null
      }
    />
  );
  return {
    // avo 11 Dec 2026: a moved threshold slider filters the list too ("slider değişince ne oluyor görebileyim").
    // With the matrix, the list is what the scan would keep at these thresholds (decision F1). Without it the list
    // stays as scanned (#2176 L6: any other rule would not be the scan's) and `note` says so (L19).
    cards: moved && nowFunnel !== null ? nowFunnel.cards : null,
    note: moved && matrixAnswered && matrix === null ? NO_LIVE_FUNNEL_TEXT : null,
    sliders: slidersFor,
    rules: (rails, shown) => (
      <RulesSection rails={rails} head={head} at={thresholds} start={start} sliders={Object.keys(rails).length > 0 ? slidersFor(rails, shown, true) : undefined} />
    ),
    saved: own(picked),
    own,
    restore: (saved) => setThresholds(saved !== null && typeof saved === 'object' ? clean(saved) : null),
  };
};

export const FUND_SCREEN: ScreenKit = {
  refresh: 'module_fundamentals',
  rules: FUND_RULES,
  wide: [SECTOR_COLUMN],
  added: { rows: [FLAGS_COLUMN] },
  besideRail: { rows: ['period', 'fcf_margin', 'roic'], turnaround: ['sector', 'fcf_turn', 'margin_up3', 'ro40_up10'], long_term: ['market_cap', 'sector'] },
  besideScreens: { rows: ['period', 'fcf_margin'], turnaround: ['sector', 'fcf_turn'], long_term: ['sector'] },
  loading: LOADING_TEXT,
  noMatch: NO_MATCH_TEXT,
  noFilterMatch: NO_FILTER_MATCH_TEXT,
  didNotLoad: didNotLoadText,
  noRun: NO_RUN_TEXT,
  noData: noDataText,
  outdated: (head) => (preV6(head) ? PRE_V6_TEXT : null),
  sideLists: { turnaround: { note: TURN_NOTE, empty: NO_TURN_TEXT }, long_term: { note: LT_NOTE, empty: NO_LT_TEXT } },
  poolButton,
  cellText: fundText,
  renderCell: screenerCell,
  drawnText: (column, row) => gateChip(column, row)?.label,
  scan: (head) => <ScanPanel head={head} />,
  about: (head) => <AboutFold head={head} />,
  rail: (row, detail, nowMs) => <RailSections row={row} countries={detail} nowMs={nowMs} />,
  footer: fundFooter,
  useTuning: useFundTuning,
};
