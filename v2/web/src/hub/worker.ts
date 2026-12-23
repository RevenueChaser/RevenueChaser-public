/** The hub's worker (#1789, rule R6): fetch a board envelope, parse it here, hand back only the widget slices.
 *
 * The whole board — 13F is 21 MB of JSON text — is parsed and dropped inside this worker; the main thread gets a
 * dozen rows per widget and the timings. The browser's HTTP cache works in a worker as on the page, so the door's
 * ETag (#1757) turns a repeat into a 304 without any code here.
 */
import { DATA_KITS } from '../screener/boards';
import { selectScreener, versionProblem } from '../screener/select';
import { ALL_WIDGETS, asofOf, topicOf } from './widgets';
import type { FromWorker, ToWorker } from './messages';

// The tsconfig carries the DOM lib, not the webworker one (the two clash); this is all of the worker scope used.
const scope = self as unknown as {
  onmessage: (event: MessageEvent<ToWorker>) => void;
  postMessage: (message: FromWorker) => void;
};

scope.onmessage = async (event: MessageEvent<ToWorker>) => {
  const { board, url, fallback, screener } = event.data;
  const started = performance.now();
  let answer: FromWorker;
  try {
    let response = await fetch(url);
    // A board that has not written its widget part since the deploy (#1788): read the whole board, as before.
    if (response.status === 404 && fallback !== undefined) response = await fetch(fallback);
    const fetched = performance.now();
    if (!response.ok) {
      answer = { kind: 'down', board, code: response.status, detail: `door answered ${response.status} for ${board}`, fetchMs: fetched - started };
    } else {
      const envelope = (await response.json()) as Record<string, unknown>;
      const parsed = performance.now();
      // An unknown envelope version is refused, never half-drawn (the APK's `parseScreener` does the same).
      const problem = screener ? versionProblem(envelope, board) : null;
      if (problem !== null) {
        scope.postMessage({ kind: 'down', board, detail: problem, fetchMs: fetched - started });
        return;
      }
      const views: Record<string, unknown> = {};
      // A screener board's rows are built here too, so its whole `data` never reaches the main thread (R6).
      const kit = DATA_KITS[board];
      if (screener) views.screener = kit === undefined ? null : selectScreener(envelope, Date.now(), kit);
      else for (const widget of ALL_WIDGETS) if (topicOf(widget) === board) views[widget.id] = widget.select(envelope.data);
      // Resource timing gives the door's own share (request sent → first byte) and the bytes on the wire.
      const timing = performance.getEntriesByName(response.url).at(-1) as PerformanceResourceTiming | undefined;
      answer = {
        kind: 'ready',
        board,
        runId: String(envelope.run_id ?? ''),
        asof: asofOf(envelope),
        views,
        fetchMs: fetched - started,
        parseMs: parsed - fetched,
        selectMs: performance.now() - parsed,
        doorMs: timing && timing.responseStart > 0 ? timing.responseStart - timing.requestStart : fetched - started,
        wireBytes: timing?.transferSize ?? 0,
        jsonBytes: timing?.decodedBodySize ?? 0,
      };
    }
  } catch (error) {
    answer = { kind: 'down', board, detail: `the door did not answer: ${String(error)}`, fetchMs: performance.now() - started };
  }
  scope.postMessage(answer);
};
