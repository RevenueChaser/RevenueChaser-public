/** The "Fed & CPI" view's one read (#1819): the odds the dashboard has stored, in the words `module_oipd/odds.py` writes.
 * It is about no ticker, so it is asked only when the view is opened, and again on REFRESH. */
import { useEffect, useState } from 'react';

import { readLive } from '../board/live';

/** A Fed meeting or an inflation release; a row is one contract, a text for each of `columns`. */
export type Block = { title: string; about: string | null; line: string | null; rows: string[][] };
export type Odds = { read: string; asof: string | null; old: boolean; note: string; columns: string[]; fed: Block[]; inflation: Block[] };
export type OddsRead = { odds: Odds | null; failed: string | null; loading: boolean };

export function useOdds(wanted: boolean, turn: number): OddsRead {
  const [state, setState] = useState<OddsRead>({ odds: null, failed: null, loading: true });
  useEffect(() => {
    if (!wanted) return undefined;
    let live = true;
    setState((was) => ({ ...was, loading: true }));
    readLive<Odds>('oipd/odds')
      .then((odds) => live && setState({ odds, failed: null, loading: false }))
      .catch((e: unknown) => live && setState((was) => ({ ...was, failed: e instanceof Error ? e.message : String(e), loading: false })));
    return () => {
      live = false;
    };
  }, [wanted, turn]);
  return state;
}
