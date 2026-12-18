/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { FromWorker } from './messages';
import { Hub, VERSION_POLL_MS } from './hub';

/** A worker stand-in: every board asked is recorded, and its answer is sent by the test. */
class FakeWorker {
  static all: FakeWorker[] = [];
  asked: string[] = [];
  onmessage: ((event: MessageEvent<FromWorker>) => void) | null = null;
  constructor() {
    FakeWorker.all.push(this);
  }
  postMessage(message: { board: string }) {
    this.asked.push(message.board);
  }
  answerDown() {
    for (const board of this.asked) this.onmessage?.({ data: { kind: 'down', board, detail: 'door away', fetchMs: 1 } } as MessageEvent<FromWorker>);
  }
  terminate() {}
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  FakeWorker.all = [];
});

/** #2352 PD-rc-a-2-F3: a topic whose first load failed is asked again on the next version poll. */
describe('the version poll', () => {
  it('asks again for a topic that never loaded', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('Worker', FakeWorker);
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(JSON.stringify({ run_ids: {} }), { status: 200 }))));
    const hub = new Hub();
    hub.start();
    const first = FakeWorker.all.map((w) => w.asked.length);
    for (const worker of FakeWorker.all) worker.answerDown();
    await vi.advanceTimersByTimeAsync(VERSION_POLL_MS);
    hub.stop();
    const after = FakeWorker.all.map((w) => w.asked.length);
    expect(after.length).toBeGreaterThan(0);
    expect(after.every((n, i) => n > first[i])).toBe(true);
  });
});
