/** The client data hub (#1787; plan rules R1, R3, R7): one fetch per board for every widget that reads it.
 *
 * - A board is fetched once, by the worker (#1789), however many widgets read it; each widget gets its own slice.
 * - `/api/v1/version` is polled every 15 s and only a board whose `run_id` moved is fetched again (#1757). The
 *   poll stops while the tab is hidden and runs once when it comes back.
 * - Every widget is its own topic: a panel paints the moment its board is in and never waits for the slowest.
 * - The counts the status bar shows (#1790) are kept here: requests, door latency samples, data as-of.
 *
 * A small store outside React, read through `useSyncExternalStore`; no library.
 */
import { useSyncExternalStore } from 'react';

import type { PanelBody } from '../board/envelope';
import type { FromWorker, WidgetState } from './messages';
import { changedBoards, p95, type Sample } from './stats';
import { ALL_WIDGETS, topicOf, WIDGETS } from './widgets';

const API = '/api/v1';
export const VERSION_POLL_MS = 15_000;

const LOADING: WidgetState = { status: 'loading' };

export type HubStats = {
  requests: number;
  doorP95Ms: number | null;
  /** The oldest `data_asof` among the panels drawn, or null. */
  oldestAsof: string | null;
  ready: number;
  total: number;
  /** Main-thread-free work the worker did, summed: parse and slice, ms. */
  workerMs: number;
  wireBytes: number;
};

export class Hub {
  /** One worker per board, so a small board is never parsed behind 13F's 21 MB (measured: one shared worker
   * queued every panel behind the biggest parse). */
  private workers = new Map<string, Worker>();
  private running = false;
  private states = new Map<string, WidgetState>();
  private loaded = new Map<string, string>();
  private inFlight = new Set<string>();
  private listeners = new Set<() => void>();
  private samples: Sample[] = [];
  private requests = 0;
  private workerMs = 0;
  private wireBytes = 0;
  private timer: ReturnType<typeof setInterval> | null = null;
  private statsCache: HubStats | null = null;

  start(): void {
    if (this.running) return;
    this.running = true;
    for (const topic of new Set(ALL_WIDGETS.map(topicOf))) this.load(topic);
    this.timer = setInterval(() => void this.poll(), VERSION_POLL_MS);
    document.addEventListener('visibilitychange', this.onVisible);
  }

  stop(): void {
    for (const worker of this.workers.values()) worker.terminate();
    this.workers.clear();
    this.running = false;
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
    this.inFlight.clear();
    document.removeEventListener('visibilitychange', this.onVisible);
  }

  /** REFRESH: every board again; the door answers 304 where nothing changed. */
  refreshAll(): void {
    for (const topic of new Set(ALL_WIDGETS.map(topicOf))) this.load(topic);
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  widget(id: string): WidgetState {
    return this.states.get(id) ?? LOADING;
  }

  stats = (): HubStats => {
    if (this.statsCache === null) {
      const ready = ALL_WIDGETS.map((widget) => this.widget(widget.id)).filter((state) => state.status === 'ready');
      const asofs = ready.map((state) => (state.status === 'ready' ? state.asof : null)).filter((a): a is string => a !== null);
      this.statsCache = {
        requests: this.requests,
        doorP95Ms: p95(this.samples, performance.now()),
        oldestAsof: asofs.length === 0 ? null : asofs.reduce((a, b) => (Date.parse(a) <= Date.parse(b) ? a : b)),
        ready: ready.length,
        total: ALL_WIDGETS.length,
        workerMs: this.workerMs,
        wireBytes: this.wireBytes,
      };
    }
    return this.statsCache;
  };

  private onVisible = () => {
    if (document.visibilityState === 'visible') void this.poll();
  };

  private load(board: string): void {
    if (!this.running || this.inFlight.has(board)) return;
    let worker = this.workers.get(board);
    if (worker === undefined) {
      worker = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' });
      worker.onmessage = (event: MessageEvent<FromWorker>) => this.receive(event.data);
      this.workers.set(board, worker);
    }
    this.inFlight.add(board);
    this.requests += 1;
    const base = new URL(`${API}/boards/`, window.location.href).href;
    // A table widget's part (#1788) falls back to its whole board while the board has not written the part yet.
    const table = WIDGETS.find((item) => topicOf(item) === board);
    worker.postMessage({ board, url: base + board, fallback: table === undefined ? undefined : base + table.board });
  }

  private async poll(): Promise<void> {
    if (document.visibilityState !== 'visible') return; // R3: a hidden tab does no work
    this.requests += 1;
    try {
      const response = await fetch(`${API}/version`, { cache: 'no-store' });
      if (!response.ok) return;
      const body = (await response.json()) as { run_ids?: Record<string, string | null> };
      // A part is the same run as its board (`core/v2_parts`), so a part topic is checked against its board's run.
      const runIds = body.run_ids ?? {};
      const byTopic = Object.fromEntries([...this.loaded.keys()].map((topic) => [topic, runIds[topic.split('/')[0]] ?? null]));
      for (const topic of changedBoards(this.loaded, byTopic)) this.load(topic);
      // A topic whose first load failed is in neither map: ask it again, or its panel waits for a manual Refresh
      // (#2352 PD-rc-a-2-F3). `load` skips one still in flight.
      for (const topic of new Set(ALL_WIDGETS.map(topicOf))) if (!this.loaded.has(topic)) this.load(topic);
    } catch {
      // The door is away; the panels keep what they drew, and the next poll tries again.
    } finally {
      this.emit();
    }
  }

  private receive(message: FromWorker): void {
    this.inFlight.delete(message.board);
    const now = performance.now();
    for (const widget of ALL_WIDGETS) {
      if (topicOf(widget) !== message.board) continue;
      const before = this.states.get(widget.id);
      if (message.kind === 'ready') {
        this.states.set(widget.id, {
          status: 'ready',
          body: message.views[widget.id] as PanelBody,
          asof: message.asof,
          runId: message.runId,
        });
        if (before?.status !== 'ready') performance.mark(`rc:panel:${widget.id}`);
      } else if (before?.status !== 'ready') {
        // A board that drew once keeps its rows when a refetch fails; only a panel with nothing shows the notice.
        this.states.set(widget.id, { status: 'down', detail: message.detail });
      }
    }
    if (message.kind === 'ready') {
      this.loaded.set(message.board, message.runId);
      this.samples.push({ at: now, ms: message.doorMs });
      this.samples = this.samples.filter((sample) => now - sample.at <= 60_000);
      this.workerMs += message.parseMs + message.selectMs;
      this.wireBytes += message.wireBytes;
    }
    if (ALL_WIDGETS.every((widget) => this.states.get(widget.id)?.status === 'ready') && performance.getEntriesByName('rc:all-panels').length === 0) {
      performance.mark('rc:all-panels');
    }
    this.emit();
  }

  private emit(): void {
    this.statsCache = null;
    for (const listener of this.listeners) listener();
  }
}

/** The one hub of the page. */
export const hub = new Hub();

export function useWidget(id: string): WidgetState {
  return useSyncExternalStore(hub.subscribe, () => hub.widget(id));
}

export function useHubStats(): HubStats {
  return useSyncExternalStore(hub.subscribe, hub.stats);
}
