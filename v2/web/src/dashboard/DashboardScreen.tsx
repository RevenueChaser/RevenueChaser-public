/** The Dashboard performance prototype (#1792), at `?view=dashboard`.
 *
 * Six widgets over the six envelopes the door serves today, through the client data hub (#1787) and its worker
 * (#1789), on a free drag-and-resize grid (avo, 6 Dec 2026 11:57, answer B). The grid library is
 * react-grid-layout; why it and not gridstack.js is in `v2/README.md`. This screen and its library load only
 * when this view is opened (rule R8: `App.tsx` imports it lazily), so the shell's first load does not carry them.
 *
 * The working layout is kept in this browser (`localStorage`, a per-viewer convenience); named layouts are the
 * toolbar's LAYOUTS / SAVE, kept on the server (#2187, avo "4B"); picking one writes it into the working layout.
 */
import { V2_BOARDS, openBoard } from '../components/boards';
import { useEffect, useMemo, useState } from 'react';
import { GridLayout, useContainerWidth, type Layout } from 'react-grid-layout';
// The library's own sheet places items and handles; every colour in it is overridden by `dashboard.css`.
import 'react-grid-layout/css/styles.css';

import type { FooterSpec, PanelSpec } from '../board/envelope';
import { AppBar, CommandBox, ScreenToolbar, Shell, StatusLine } from '../components';
import { age, num, parseAsof } from '../format/format';
import { hub, useHubStats, useWidget } from '../hub/hub';
import { ALL_WIDGETS, MACRO_WIDGETS, STRESS_WIDGET, WIDGETS, type ChartWidget, type PartWidget, type Widget } from '../hub/widgets';
import { PanelFromSpec } from '../screen/BoardScreen';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { useDensity } from '../theme/density';
import { NARROW_PX, stacked } from './layout';
import './dashboard.css';

const LAYOUT_KEY = 'rc-dashboard-layout';

const [BREADTH_H, BOARDS_H, PAIR_H, SERIES_H, CALENDAR_H] = [5, 5, 8, 10, 12];
/** Today's tone first (#2269 UXV2A-F12): breadth, the boards at a glance and VIX beside the curve stand above the
 * ranked lists, so the first screen says what the market is doing before what to look at. The week's calendar
 * follows them (#2385): what can change the day's tone comes before the lists too. */
const SLICES_TOP = BREADTH_H + BOARDS_H + PAIR_H + CALENDAR_H;
/** The first grid row under the six slices and the stress block: the macro series. */
const MACRO_TOP = SLICES_TOP + Math.ceil(WIDGETS.length / 2) * 12 + 6;
const PAIR_Y = BREADTH_H + BOARDS_H;
const MACRO_PLACE: Record<string, { x: number; y: number; w: number; h: number }> = {
  'macro-breadth': { x: 0, y: 0, w: 12, h: BREADTH_H },
  'macro-boards': { x: 0, y: BREADTH_H, w: 12, h: BOARDS_H },
  'macro-vix': { x: 0, y: PAIR_Y, w: 6, h: PAIR_H },
  'macro-curve': { x: 6, y: PAIR_Y, w: 6, h: PAIR_H },
  'macro-series': { x: 0, y: MACRO_TOP, w: 12, h: SERIES_H },
  'macro-calendar': { x: 0, y: PAIR_Y + PAIR_H, w: 12, h: CALENDAR_H },
};
const MACRO_LAYOUT: Layout = MACRO_WIDGETS.map((widget) => ({ i: widget.id, ...MACRO_PLACE[widget.id], minW: 3, minH: 4 }));

/** The market state on top, then two across, three down: each ranked list half the work area and tall enough for
 * its twelve rows. */
export const DEFAULT_LAYOUT: Layout = [
  ...WIDGETS.map((widget, index) => ({
    i: widget.id,
    x: (index % 2) * 6,
    y: SLICES_TOP + Math.floor(index / 2) * 12,
    w: 6,
    h: 12,
    minW: 3,
    minH: 4,
  })),
  // The derivatives stress block (#64) under the six, the whole width: three rows and a regime need no more.
  { i: STRESS_WIDGET.id, x: 0, y: SLICES_TOP + Math.ceil(WIDGETS.length / 2) * 12, w: 12, h: 6, minW: 4, minH: 4 },
  // The macro widgets of the Welcome job (#1820): breadth's four tiles, the four boards tiles (#1834 N7) and VIX beside
  // the curve (both fit eight rows) on top, the twelve calendar rows the whole width under them; the eleven macro tiles
  // under the stress block. Heights measured on the 1187 px screen, light and dark: no panel scrolls inside.
  ...MACRO_LAYOUT,
  // The price history (#1762) at the foot, the whole width: a 43-year line needs the room. Eight rows hold its
  // 220 px chart, legend and method line with no empty band below (measured on the 1187 px screen).
  { i: 'price-history', x: 0, y: MACRO_TOP + SERIES_H, w: 12, h: 8, minW: 4, minH: 6 },
];

/** Plan section 3 budgets the status bar compares against (R10). */
const BUDGET = { doorP95Ms: 50, heapMb: 300 };

function savedLayout(): Layout {
  try {
    const raw = window.localStorage.getItem(LAYOUT_KEY);
    const parsed = raw === null ? null : (JSON.parse(raw) as Layout);
    // A saved layout that does not name every widget is an old one: start again from the default.
    if (Array.isArray(parsed) && ALL_WIDGETS.every((widget) => parsed.some((item) => item.i === widget.id))) return parsed;
  } catch {
    // no site data in this browser: the default layout, nothing remembered
  }
  return DEFAULT_LAYOUT;
}

/** A saved view's layout over the default: each panel takes the saved place and size when it is a whole number in
 * the 12-column grid, else its default one; a panel the view does not name keeps its default place (plan M3, M9). */
export function layoutFrom(raw: unknown): Layout {
  const saved = Array.isArray(raw) ? (raw as Array<Record<string, unknown>>) : [];
  const whole = (v: unknown, lo: number, hi: number) => typeof v === 'number' && Number.isInteger(v) && v >= lo && v <= hi;
  return DEFAULT_LAYOUT.map((item) => {
    const s = saved.find((x) => x !== null && typeof x === 'object' && x.i === item.i);
    if (s === undefined) return item;
    const { x, y, w, h } = s as { x: number; y: number; w: number; h: number };
    return whole(x, 0, 11) && whole(w, 1, 12) && x + w <= 12 && whole(y, 0, 200) && whole(h, 1, 60) ? { ...item, x, y, w, h } : item;
  });
}

function saveLayout(layout: Layout): void {
  try {
    window.localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout));
  } catch {
    // the layout still applies for this page
  }
}

function heapMb(): number | null {
  // Chromium only (`performance.memory` is not standard); elsewhere the item says so.
  const memory = (performance as Performance & { memory?: { usedJSHeapSize: number } }).memory;
  return memory === undefined ? null : memory.usedJSHeapSize / 1_048_576;
}

function WidgetPanel({ widget, nowMs }: { widget: Widget | ChartWidget | PartWidget; nowMs: number }) {
  const state = useWidget(widget.id);
  // The empty slice gives the real columns, so the skeleton is the table's own shape (contract §8).
  const empty = useMemo(() => widget.select(null), [widget]);
  const spec: PanelSpec = {
    id: widget.id,
    title: widget.title,
    scope: widget.scope,
    description: widget.description,
    honestScope: widget.honestScope,
    state: state.status === 'ready' ? 'ready' : state.status === 'down' ? 'upstream-down' : 'loading',
    body: state.status === 'ready' ? state.body : empty,
  };
  const footer: FooterSpec = {
    source: widget.title,
    asof: state.status === 'ready' ? state.asof : null,
    nowMs,
    build: state.status === 'ready' ? `run ${state.runId}` : 'run —',
  };
  return (
    <PanelFromSpec
      spec={spec}
      footer={footer}
      dataAsof={footer.asof}
      text={{
        running: `Reading the ${widget.title} board`,
        sentence: 'The door did not hand this board over.',
        detail: state.status === 'down' ? state.detail : undefined,
      }}
    />
  );
}

export default function DashboardScreen() {
  const [layout, setLayout] = useState<Layout>(savedLayout);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [heap, setHeap] = useState<number | null>(heapMb);
  const stats = useHubStats();
  const { width, containerRef, mounted } = useContainerWidth({ debounceTimeout: 100 });
  // The grid's units (44 px) were measured with 52 px table rows; Normal and Tight rows are shorter, so they keep them.
  // Wide's 14 px type makes the macro tiles taller, so Wide takes larger units; measured live per step at 1187 px:
  // no panel scrolls inside (#2187, plan M6).
  const rowHeight = useDensity() === 'wide' ? 52 : 44;
  const views = useScreenViews(
    'dashboard',
    () => ({ layout: layout.map(({ i, x, y, w, h }) => ({ i, x, y, w, h })) }),
    (state: ScreenState | null) => {
      const next = state === null ? DEFAULT_LAYOUT : layoutFrom(state.layout);
      setLayout(next);
      saveLayout(next);
    },
  );

  useEffect(() => {
    hub.start();
    const tick = setInterval(() => {
      setNowMs(Date.now());
      setHeap(heapMb());
    }, 5_000);
    return () => {
      clearInterval(tick);
      hub.stop();
    };
  }, []);

  const rows = ALL_WIDGETS.reduce((total, widget) => {
    const state = hub.widget(widget.id);
    return total + (state.status === 'ready' && state.body.kind === 'table' ? state.body.rows.length : 0);
  }, 0);
  const oldest = parseAsof(stats.oldestAsof);
  const narrow = width < NARROW_PX;

  return (
    <Shell
      boards={V2_BOARDS}
      active="dashboard"
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: stats.ready === stats.total ? 'pos' : 'amber', label: `${stats.ready} of ${stats.total} panels` }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
          <ScreenToolbar
            name="Dashboard"
            state="prototype"
            count={ALL_WIDGETS.length}
            scope="SEVEN BOARDS"
            off={{ ADD: ADD_LATER, ...views.off }}
            layouts={views.layouts}
            onRefused={views.setNote}
            onAction={(action) => {
              if (action === 'REFRESH') hub.refreshAll();
              else views.onPress(action);
            }}
          />
          {views.dialog}
          {views.note !== null && <p className="rc-toolbar-note" role="status">{views.note}</p>}
        </>
      }
      statusBar={
        <StatusLine
          rows={rows}
          build={`${stats.ready} of ${stats.total} panels`}
          asof={oldest === null ? 'unknown' : `${age(oldest, nowMs)} (oldest panel)`}
          cost={[
            { label: 'requests', value: String(stats.requests) },
            {
              label: 'door p95',
              value: stats.doorP95Ms === null ? '—' : `${num(stats.doorP95Ms, 0)} ms`,
              over: stats.doorP95Ms !== null && stats.doorP95Ms > BUDGET.doorP95Ms,
            },
            { label: 'worker', value: `${num(stats.workerMs, 0)} ms` },
            {
              label: 'JS heap',
              value: heap === null ? 'not given by this browser' : `${num(heap, 0)} MB`,
              over: heap !== null && heap > BUDGET.heapMb,
            },
          ]}
        />
      }
    >
      <div className="rc-dashboard" data-rc="dashboard" ref={containerRef}>
        {mounted && (
          <GridLayout
            width={width}
            layout={narrow ? stacked(layout) : layout}
            gridConfig={{ cols: 12, rowHeight, margin: [12, 12], containerPadding: [0, 0] }}
            dragConfig={{ handle: '.rc-panel-head', cancel: 'button, summary, input, a' }}
            onLayoutChange={(next) => {
              if (narrow) return; // the one-column view is drawn from the saved layout, never saved over it
              setLayout(next);
              saveLayout(next);
            }}
          >
            {ALL_WIDGETS.map((widget) => (
              <div key={widget.id} className="rc-dashboard-item" data-widget={widget.id}>
                <WidgetPanel widget={widget} nowMs={nowMs} />
              </div>
            ))}
          </GridLayout>
        )}
      </div>
    </Shell>
  );
}
