/** The "Fed & CPI" view's one read (#1819): the odds the dashboard has stored, in the words `module_oipd/odds.py` writes.
 * It is about no ticker, so it is asked only when the view is opened, and again on REFRESH. */
import { useEffect, useState } from 'react';

import { LiveError, readLive } from '../board/live';

/** A Fed meeting or an inflation release; a row is one contract, a text for each of `columns`. */
export type Block = { title: string; about: string | null; line: string | null; rows: string[][] };
export type Odds = { read: string; asof: string | null; old: boolean; note: string; columns: string[]; fed: Block[]; inflation: Block[] };
/** `refused`: the login may not read the odds, so none stay on the screen and reading again cannot help. */
export type OddsRead = { odds: Odds | null; failed: string | null; refused: boolean; loading: boolean };

export function useOdds(wanted: boolean, turn: number): OddsRead {
  const [state, setState] = useState<OddsRead>({ odds: null, failed: null, refused: false, loading: true });
  useEffect(() => {
    if (!wanted) return undefined;
    let live = true;
    setState((was) => ({ ...was, loading: true }));
    readLive<Odds>('oipd/odds')
      .then((odds) => live && setState({ odds, failed: null, refused: false, loading: false }))
      .catch((e: unknown) => {
        const refused = e instanceof LiveError && e.status === 403;
        if (live) setState((was) => ({ odds: refused ? null : was.odds, failed: e instanceof Error ? e.message : String(e), refused, loading: false }));
      });
    return () => {
      live = false;
    };
  }, [wanted, turn]);
  return state;
}
