/** What the hub and its worker say to each other (#1787, #1789). Types only. */
import type { PanelBody } from '../board/envelope';

/** `board` is the hub's topic: a board key, or `<board>/part/<key>` for one part of it (`widgets.topicOf`). */
/** `fallback` is the whole board, read only when a table widget's part is not written yet (#1788). */
/** `screener` asks for the screener `select` (`screener/select.ts`) instead of the Dashboard widgets' slices. */
export type ToWorker = { board: string; url: string; fallback?: string; screener?: boolean };

export type FromWorker =
  | {
      kind: 'ready';
      board: string;
      runId: string;
      asof: string | null;
      /** Widget id → its slice. */
      views: Record<string, unknown>;
      fetchMs: number;
      parseMs: number;
      selectMs: number;
      /** Request sent → first byte, from resource timing: the door's latency as the browser saw it. */
      doorMs: number;
      /** 0 on a 304 served from the cache. */
      wireBytes: number;
      jsonBytes: number;
    }
  /** `code`: the door's HTTP status, when it answered; 404 is a board whose job has not written yet. */
  | { kind: 'down'; board: string; code?: number; detail: string; fetchMs: number };

/** One widget's state, as a panel reads it. */
export type WidgetState =
  | { status: 'loading' }
  | { status: 'ready'; body: PanelBody; asof: string | null; runId: string }
  | { status: 'down'; detail: string };
