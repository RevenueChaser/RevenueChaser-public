/** The hub's pure rules: which boards to refetch, and the door latency the status bar shows (#1787, #1790).
 *
 * Pure so the unit tier checks them without a worker, a network or a clock.
 */

/** The boards whose `run_id` in the door's version map differs from the one the hub drew (#1757's pointer).
 * A board the map no longer carries (`null`: its envelope is gone) is not refetched: the panel keeps its rows. */
export function changedBoards(
  loaded: ReadonlyMap<string, string>,
  runIds: Readonly<Record<string, string | null>>,
): string[] {
  const out: string[] = [];
  for (const [board, runId] of loaded) {
    const now = runIds[board];
    if (typeof now === 'string' && now !== runId) out.push(board);
  }
  return out;
}

/** One door answer: when it ended (ms since the page started) and how long the door took (ms). */
export type Sample = { at: number; ms: number };

/** The 95th percentile of the samples of the last `windowMs`, nearest-rank; `null` when there is none. */
export function p95(samples: readonly Sample[], nowMs: number, windowMs = 60_000): number | null {
  const recent = samples.filter((sample) => nowMs - sample.at <= windowMs).map((sample) => sample.ms);
  if (recent.length === 0) return null;
  recent.sort((a, b) => a - b);
  return recent[Math.ceil(0.95 * recent.length) - 1];
}
