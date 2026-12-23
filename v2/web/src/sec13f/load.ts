/** What the SEC 13F screen reads from the door: the envelope, the `ix-` parts as the view needs them, one row's detail.
 *
 * Every part is of one run. A part of another run means that the board was drawn again since this page read it: the
 * envelope is read again, once for each such run. An envelope that is still the old one after that (a draw is writing
 * its files) is a failure in words, with its press to try again. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { detailIn, detailKey, isBoard, type BoardData, type Detail, type Envelope, type Live, type Pack } from './data';

const BOARD = 'module_sec_13f';
const url = (path: string) => new URL(`/api/v1/boards/${BOARD}${path}`, window.location.href).href;
const words = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** The body, or null when the door has none. */
async function read(at: string, none: readonly number[] = [404]): Promise<unknown> {
  const r = await fetch(at);
  if (none.includes(r.status)) return null;
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

/** The dashboard's own answers, through the door's proxy. It says 400 to a name that cannot be one of its names. */
export const lookup = (path: string) => read(new URL(`/api/v1/proxy/api/sec_13f/${path}`, window.location.href).href, [404, 400]);

export type Loaded = { status: 'loading' } | { status: 'no data' } | { status: 'old run' } | { status: 'down'; detail: string } | { status: 'ready'; env: Envelope };

class OtherRun extends Error {}

export function useBoard() {
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [turn, setTurn] = useState(0);
  /** Each other run met, with the envelope that was on screen then. */
  const followed = useRef(new Map<string, Envelope | null>());
  const reload = useCallback(() => setTurn((n) => n + 1), []);
  useEffect(() => {
    let live = true;
    read(url(''))
      .then((body) => {
        if (!live) return;
        const env = body as Envelope | null;
        if (env === null) setLoaded({ status: 'no data' });
        else setLoaded(!isBoard(env.data) ? { status: 'old run' } : env.data.row_count === 0 ? { status: 'no data' } : { status: 'ready', env });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: words(e) }));
    return () => {
      live = false;
    };
  }, [turn]);

  const env = loaded.status === 'ready' ? loaded.env : null;
  const run = env?.run_id;
  const part = useCallback(
    async (key: string): Promise<unknown> => {
      const body = (await read(url(`/part/${key}`))) as { run_id?: string } | null;
      if (body === null) throw new Error('HTTP 404');
      if (body.run_id !== run) {
        const other = body.run_id ?? '';
        const met = followed.current.get(other);
        if (met !== undefined && met !== env) throw new Error('the board is being drawn again');
        if (met === undefined) {
          followed.current.set(other, env);
          reload();
        }
        throw new OtherRun('the board was drawn again meanwhile');
      }
      return body;
    },
    [env, run, reload],
  );
  /** Before a reader's own retry: the envelope may be read again for a run already met. */
  const again = useCallback(() => followed.current.clear(), []);
  return { loaded, env, part, reload, again };
}

type Part = ReturnType<typeof useBoard>['part'];

/** The first rows and the first `want` index parts, as whole packs in the board's order. `packs` grows only when every
 * part asked for is in, so a list is never ranked over a part of the rows. */
export function useRows(env: Envelope | null, part: Part, want: number) {
  const store = useRef<{ env: Envelope | null; asked: Map<number, Promise<Pack>> }>({ env: null, asked: new Map() });
  const [state, setState] = useState<{ env: Envelope | null; packs: Pack[]; done: number; failed: string | null }>({ env: null, packs: [], done: 0, failed: null });
  const [tries, setTries] = useState(0);
  const mine = state.env === env;
  const first = useMemo(() => (env === null ? [] : [env.data.first]), [env]);
  const packs = mine && state.packs.length > 0 ? state.packs : first;
  const have = Math.max(0, packs.length - 1);

  useEffect(() => {
    if (env === null || want <= have) return;
    if (store.current.env !== env) store.current = { env, asked: new Map() };
    const { asked } = store.current;
    let live = true;
    let done = 0;
    const one = (i: number) => {
      let pack = asked.get(i);
      if (pack === undefined) {
        pack = part(`${env.data.parts.index.prefix}${String(i).padStart(3, '0')}`).then((body) => (body as { data: Pack }).data);
        asked.set(i, pack);
        pack.catch(() => asked.delete(i)); // a retry asks again
      }
      return pack.then((p) => {
        done += 1;
        if (live) setState((s) => ({ env, packs: s.env === env ? s.packs : [], done, failed: s.env === env ? s.failed : null }));
        return p;
      });
    };
    Promise.all(Array.from({ length: want }, (_, i) => one(i)))
      .then((rest) => live && setState({ env, packs: [env.data.first, ...rest], done: want, failed: null }))
      .catch((e: unknown) => live && !(e instanceof OtherRun) && setState((s) => ({ ...s, env, packs: s.env === env ? s.packs : [], failed: words(e) })));
    return () => {
      live = false;
    };
  }, [env, part, want, have, tries]);

  return { packs, have, done: mine ? state.done : 0, failed: mine ? state.failed : null, retry: () => (setState((s) => ({ ...s, failed: null })), setTries((n) => n + 1)) };
}

export type Got = { status: 'loading' } | { status: 'failed'; detail: string } | { status: 'ready'; body: unknown };
const LOADING: Got = { status: 'loading' };

/** One part by its key, whole; nothing is read for a null key. */
export function usePart(env: Envelope | null, part: Part, key: string | null) {
  const [state, setState] = useState<{ env: Envelope; key: string; got: Got } | null>(null);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    if (env === null || key === null) return;
    let live = true;
    const say = (got: Got) => live && setState({ env, key, got });
    part(key)
      .then((body) => say({ status: 'ready', body }))
      .catch((e: unknown) => {
        if (!(e instanceof OtherRun)) say({ status: 'failed', detail: words(e) });
      });
    return () => {
      live = false;
    };
  }, [env, part, key, tries]);
  return { got: state !== null && state.env === env && state.key === key ? state.got : LOADING, retry: () => (setState(null), setTries((n) => n + 1)) };
}

/** One answer of the dashboard, by its path after `/api/sec_13f/`; `body` is null where it has none (404). */
export function useLookup(path: string | null) {
  const [state, setState] = useState<{ path: string; got: Got } | null>(null);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    if (path === null) return;
    let live = true;
    lookup(path)
      .then((body) => live && setState({ path, got: { status: 'ready', body } }))
      .catch((e: unknown) => live && setState({ path, got: { status: 'failed', detail: words(e) } }));
    return () => {
      live = false;
    };
  }, [path, tries]);
  return { got: state !== null && state.path === path ? state.got : LOADING, retry: () => (setState(null), setTries((n) => n + 1)) };
}

/** One row's detail: undefined while it is read, null when the board has no such ticker, else its words of failure. */
export type DetailState = { status: 'loading' } | { status: 'none' } | { status: 'failed'; detail: string } | { status: 'ready'; detail: Detail };

export function useDetail(env: Envelope | null, part: Part, ticker: string | null) {
  const { got: read, retry } = usePart(env, part, env === null || ticker === null ? null : detailKey(ticker, (env.data as BoardData).parts.detail));
  const got = useMemo((): DetailState => {
    if (read.status !== 'ready' || ticker === null) return read.status === 'failed' ? read : { status: 'loading' };
    const detail = detailIn(read.body, ticker);
    return detail === null ? { status: 'none' } : { status: 'ready', detail };
  }, [read, ticker]);
  return { got, retry };
}

/** Whether the rows are the live ones, asked when they are read. While the dashboard draws the board the question is
 * asked again, and the new run is read when the draw has ended. */
export const DRAWING_MS = 20_000;
export function useLive(env: Envelope | null, reload: () => void): Live | null {
  const [live, setLive] = useState<{ env: Envelope; live: Live } | null>(null);
  useEffect(() => {
    if (env === null) return;
    let on = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const ask = (was: boolean) => {
      // No answer says nothing about the rows; while a draw is known to run the question stands.
      const again = () => {
        if (on && was) timer = setTimeout(() => ask(true), DRAWING_MS);
      };
      void lookup('v2/state')
        .then((body) => {
          const now = body as (Live & { ok?: boolean }) | null;
          if (now === null || now.ok !== true) return again();
          if (!on) return;
          setLive({ env, live: { stamp: now.stamp, drawing: now.drawing } });
          if (now.drawing) timer = setTimeout(() => ask(true), DRAWING_MS);
          else if (was) reload();
        })
        .catch(again);
    };
    ask(false);
    return () => {
      on = false;
      clearTimeout(timer);
    };
  }, [env, reload]);
  return live !== null && live.env === env ? live.live : null;
}
