/** Welcome, at `?view=dashboard` (it began as the performance prototype of #1792).
 *
 * v1's page of the day (`today/`, read live) over widgets of the boards' envelopes, which come through the client data
 * hub (#1787) and its worker (#1789), on a free drag-and-resize grid (avo, 6 Dec 2026 11:57, answer B). The grid library is
 * react-grid-layout; why it and not gridstack.js is in `v2/README.md`. This screen and its library load only
 * when this view is opened (rule R8: `App.tsx` imports it lazily), so the shell's first load does not carry them.
 *
 * The working layout is kept in this browser (`localStorage`, a per-viewer convenience); named layouts are the
 * toolbar's LAYOUTS / SAVE, kept on the server (#2187, avo "4B"); picking one writes it into the working layout.
 */
import { V2_BOARDS, openBoard } from '../components/boards';
import { useEffect, useMemo, useState } from 'react';
import { GridLayout, useContainerWidth, type Layout, type LayoutItem } from 'react-grid-layout';
// The library's own sheet places items and handles; every colour in it is overridden by `dashboard.css`.
import 'react-grid-layout/css/styles.css';

import type { FooterSpec, PanelSpec } from '../board/envelope';
import { AppBar, CommandBox, NextStepCard, ScreenToolbar, Shell, StatusLine } from '../components';
import { age, num, parseAsof } from '../format/format';
import { hub, useHubStats, useWidget } from '../hub/hub';
import { ALL_WIDGETS, MACRO_WIDGETS, STRESS_WIDGET, WIDGETS, type ChartWidget, type PartWidget, type Widget } from '../hub/widgets';
import { PanelFromSpec } from '../screen/BoardScreen';
import { AddMenu, hiddenFrom, useHidden } from '../components/add';
import { useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { useDensity } from '../theme/density';
import { TODAY_H, TODAY_PANELS } from '../today/data';
import { TodayFooter, TodayHeader, TodayPanel, useToday } from '../today/today';
import { NARROW_PX, fitted, rearranged, stacked } from './layout';
import './dashboard.css';

const LAYOUT_KEY = 'rc-dashboard-layout';

const [BREADTH_H, BOARDS_H, PAIR_H, CURVE_H, SERIES_H, CALENDAR_H] = [5, 5, 8, 8, 10, 12];
/** Today's tone first (#2269 UXV2A-F12): breadth, the boards at a glance, VIX beside the risk score and the
 * curve stand above the ranked lists, so the first screen says what the market is doing before what to look at.
 * The week's calendar follows them (#2385): what can change the day's tone comes before the lists too. */
const SLICES_TOP = BREADTH_H + BOARDS_H + PAIR_H + CURVE_H + CALENDAR_H;
/** The first grid row under the six slices and the stress block: the macro series. */
const MACRO_TOP = SLICES_TOP + Math.ceil(WIDGETS.length / 2) * 12 + 6;
const PAIR_Y = BREADTH_H + BOARDS_H;
const MACRO_PLACE: Record<string, { x: number; y: number; w: number; h: number }> = {
  'macro-breadth': { x: 0, y: 0, w: 12, h: BREADTH_H },
  'macro-boards': { x: 0, y: BREADTH_H, w: 12, h: BOARDS_H },
  'macro-vix': { x: 0, y: PAIR_Y, w: 6, h: PAIR_H },
  'macro-risk': { x: 6, y: PAIR_Y, w: 6, h: PAIR_H },
  'macro-curve': { x: 0, y: PAIR_Y + PAIR_H, w: 12, h: CURVE_H },
  'macro-series': { x: 0, y: MACRO_TOP, w: 12, h: SERIES_H },
  'macro-calendar': { x: 0, y: PAIR_Y + PAIR_H + CURVE_H, w: 12, h: CALENDAR_H },
};
const MACRO_LAYOUT: Layout = MACRO_WIDGETS.map((widget) => ({ i: widget.id, ...MACRO_PLACE[widget.id], minW: 3, minH: 4 }));

/** The market state on top, then two across, three down: each ranked list half the work area and tall enough for
 * its twelve rows. */
const BOARDS_LAYOUT: Layout = [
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
  // The macro widgets of the Welcome job (#1820): breadth's four tiles, the four boards tiles (#1834 N7), VIX beside
  // the risk score (#1820 step 6), the curve and the twelve calendar rows on top; the eleven macro tiles the whole
  // width under the stress block. Heights measured on the 1187 px screen, light and dark: no panel scrolls inside.
  ...MACRO_LAYOUT,
  // The price history (#1762) at the foot, the whole width: a 43-year line needs the room. Eight rows hold its
  // 220 px chart, legend and method line with no empty band below (measured on the 1187 px screen).
  { i: 'price-history', x: 0, y: MACRO_TOP + SERIES_H, w: 12, h: 8, minW: 4, minH: 6 },
];
/** v1's page of the day (its market tiles, calendar, headlines, earnings and builder files) stands over all of it. */
export const DEFAULT_LAYOUT: Layout = [
  ...TODAY_PANELS.map(({ id, x, y, w, h }) => ({ i: id, x, y, w, h, minW: 3, minH: 4 })),
  ...BOARDS_LAYOUT.map((item) => ({ ...item, y: item.y + TODAY_H })),
];
const TITLES = new Map<string, string>([...ALL_WIDGETS, ...TODAY_PANELS].map((panel) => [panel.id, panel.title]));

/** ADD's list: every panel, in the order the default screen reads. */
const PANELS = stacked(DEFAULT_LAYOUT).map((item) => ({ id: item.i, label: TITLES.get(item.i) ?? item.i }));

/** Plan section 3 budgets the status bar compares against (R10). */
const BUDGET = { doorP95Ms: 50, heapMb: 300 };

function savedLayout(): Layout {
  try {
    const raw = window.localStorage.getItem(LAYOUT_KEY);
    // A panel added since it was saved takes its default place, or one right under what he put there.
    if (raw !== null) return layoutFrom(JSON.parse(raw));
  } catch {
    // no site data in this browser: the default layout, nothing remembered
  }
  return DEFAULT_LAYOUT;
}

/** A layout saved before the risk score (#1820 step 6), with the curve still in its first place beside the VIX panel: the
 * curve takes its new row and everything below moves down by it. A curve he had moved himself stays where he put it. */
function withRiskRow(saved: Array<Record<string, unknown>>): Array<Record<string, unknown>> {
  const at = (id: string) => saved.find((item) => item?.i === id);
  const curve = at('macro-curve');
  if (at('macro-risk') || curve?.x !== 6 || curve.y !== PAIR_Y || curve.w !== 6 || curve.h !== PAIR_H) return saved;
  const below = PAIR_Y + PAIR_H;
  return saved
    .filter((item) => item !== curve)
    .map((item) => (typeof item?.y === 'number' && item.y >= below ? { ...item, y: item.y + CURVE_H } : item));
}

/** A layout saved before the panels of the day (step 15): they take the top, and what he arranged moves down as it is. */
function withToday(saved: Array<Record<string, unknown>>): Array<Record<string, unknown>> {
  if (saved.length === 0 || saved.some((item) => TODAY_PANELS.some((panel) => panel.id === item?.i))) return saved;
  return saved.map((item) => (typeof item?.y === 'number' ? { ...item, y: item.y + TODAY_H } : item));
}

/** A saved view's layout over the default: each panel takes the saved place and size when it is a whole number in
 * the 12-column grid; any other panel keeps its default place, or takes one right under what stands there (plan M3, M9; #2689). */
export function layoutFrom(raw: unknown): Layout {
  const saved = withToday(withRiskRow(Array.isArray(raw) ? (raw as Array<Record<string, unknown>>) : []));
  const whole = (v: unknown, lo: number, hi: number) => typeof v === 'number' && Number.isInteger(v) && v >= lo && v <= hi;
  const named = DEFAULT_LAYOUT.flatMap((item) => {
    const s = saved.find((x) => x !== null && typeof x === 'object' && x.i === item.i);
    if (s === undefined) return [];
    const { x, y, w, h } = s as { x: number; y: number; w: number; h: number };
    return whole(x, 0, 11) && whole(w, 1, 12) && x + w <= 12 && whole(y, 0, 200) && whole(h, 1, 60) ? [{ ...item, x, y, w, h }] : [];
  });
  const all = fitted(named, DEFAULT_LAYOUT.filter((item) => !named.some((n) => n.i === item.i)));
  return DEFAULT_LAYOUT.map((item) => all.find((at) => at.i === item.i) ?? item);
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
  const [hidden, setHidden] = useHidden('dashboard');
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [heap, setHeap] = useState<number | null>(heapMb);
  const stats = useHubStats();
  const today = useToday();
  useJobEnds('dashboard', () => {
    hub.refreshAll();
    today.read();
  });
  const { width, containerRef, mounted } = useContainerWidth({ debounceTimeout: 100 });
  // The grid's units (44 px) were measured with 52 px table rows; Normal and Tight rows are shorter, so they keep them.
  // Wide's 14 px type makes the macro tiles taller, so Wide takes larger units; measured live per step at 1187 px:
  // no panel scrolls inside (#2187, plan M6).
  const rowHeight = useDensity() === 'wide' ? 52 : 44;
  const views = useScreenViews(
    'dashboard',
    () => ({ layout: layout.map(({ i, x, y, w, h }) => ({ i, x, y, w, h })), hidden: hidden.filter((id) => PANELS.some((panel) => panel.id === id)) }),
    (state: ScreenState | null) => {
      const next = state === null ? DEFAULT_LAYOUT : layoutFrom(state.layout);
      setLayout(next);
      saveLayout(next);
      setHidden(hiddenFrom(state?.hidden));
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

  // shortcut: the hub still reads a hidden panel's board, so a tick shows it at once; skip it there if the reads cost.
  const widgets = ALL_WIDGETS.filter((widget) => !hidden.includes(widget.id));
  const days = TODAY_PANELS.filter((panel) => !hidden.includes(panel.id));
  const panels = widgets.length + days.length;
  const visible = layout.filter((item) => !hidden.includes(item.i));
  const ready = widgets.filter((widget) => hub.widget(widget.id).status === 'ready').length + (today.answer === null || today.down !== null ? 0 : days.length);
  const rows = widgets.reduce((total, widget) => {
    const state = hub.widget(widget.id);
    return total + (state.status === 'ready' && state.body.kind === 'table' ? state.body.rows.length : 0);
  }, 0);
  const asofs = widgets.flatMap((widget) => {
    const state = hub.widget(widget.id);
    const asof = state.status === 'ready' ? parseAsof(state.asof) : null;
    return asof === null ? [] : [asof];
  });
  const oldest = asofs.length === 0 ? null : asofs.reduce((a, b) => (a <= b ? a : b));
  const narrow = width < NARROW_PX;

  function keep(next: Layout, was: LayoutItem | null, now: LayoutItem | null) {
    if (narrow) return; // the one-column view is drawn from the saved layout, never saved over it
    const whole = rearranged(layout, next, was, now);
    setLayout(whole);
    saveLayout(whole);
  }

  return (
    <Shell
      boards={V2_BOARDS}
      active="dashboard"
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: ready === panels ? 'pos' : 'amber', label: `${ready} of ${panels} panels` }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <>
          <ScreenToolbar
            name="Welcome"
            state={ready === panels ? 'ready' : 'reading'}
            count={panels}
            scope="THE DAY AND THE BOARDS"
            off={views.off}
            layouts={views.layouts}
            add={
              <AddMenu
                label="Panels"
                items={PANELS}
                hidden={hidden}
                onToggle={(id, show) => setHidden(show ? hidden.filter((item) => item !== id) : [...hidden, id])}
              />
            }
            onRefused={views.setNote}
            onAction={(action) => {
              if (action === 'REFRESH') {
                hub.refreshAll();
                today.read();
              } else views.onPress(action);
            }}
          />
          {views.dialog}
          {views.note !== null && <p className="rc-toolbar-note" role="status">{views.note}</p>}
        </>
      }
      statusBar={
        <StatusLine
          rows={rows}
          build={`${ready} of ${panels} panels`}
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
        <TodayHeader today={today} nowMs={nowMs} />
        {panels === 0 && (
          <NextStepCard
            title="No panels"
            what="Every panel is off. ADD brings one back."
            action="Show all"
            onAction={() => setHidden([])}
          />
        )}
        {mounted && panels > 0 && (
          <GridLayout
            width={width}
            layout={narrow ? stacked(visible) : visible}
            gridConfig={{ cols: 12, rowHeight, margin: [12, 12], containerPadding: [0, 0] }}
            dragConfig={{ handle: '.rc-panel-head', cancel: 'button, summary, input, a' }}
            // Only his own drag or resize is kept, never the grid closing up after a panel was hidden.
            onDragStop={keep}
            onResizeStop={keep}
          >
            {days.map(({ id }) => (
              <div key={id} className="rc-dashboard-item" data-widget={id}>
                <TodayPanel id={id} today={today} nowMs={nowMs} />
              </div>
            ))}
            {widgets.map((widget) => (
              <div key={widget.id} className="rc-dashboard-item" data-widget={widget.id}>
                <WidgetPanel widget={widget} nowMs={nowMs} />
              </div>
            ))}
          </GridLayout>
        )}
        <TodayFooter answer={today.answer} />
      </div>
    </Shell>
  );
}
