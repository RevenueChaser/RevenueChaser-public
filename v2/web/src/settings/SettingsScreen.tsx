/** The v2 Settings screen, first section (#1318), at `?view=settings`. `&sample=1` draws the invented answers of
 * `fixture.ts`, which is what the browser tier and the screenshots use; otherwise the two answers are read through
 * the door's proxy (class Read), so a screen that cannot reach the dashboard says so instead of drawing old rows. */
import { useEffect, useState } from 'react';

import { SAMPLE_AUTOMATIONS, SAMPLE_KINDS } from './fixture';
import { StoresPanel } from './StoresPanel';
import { storeRows, type AutomationRow, type KindRow, type StoreRow } from './stores';

const PROXY = '/api/v1/proxy';

type Loaded = { state: 'loading' } | { state: 'down'; reason: string } | { state: 'ready'; rows: StoreRow[]; asof: string };

async function read<T>(path: string): Promise<T> {
  const answer = await fetch(`${PROXY}${path}`, { headers: { Accept: 'application/json' } });
  if (!answer.ok) throw new Error(`${path} answered ${answer.status}`);
  return (await answer.json()) as T;
}

export function SettingsScreen({ sample, nowMs }: { sample: boolean; nowMs: number }) {
  const [loaded, setLoaded] = useState<Loaded>(() =>
    sample ? { state: 'ready', rows: storeRows(SAMPLE_KINDS, SAMPLE_AUTOMATIONS), asof: 'sample' } : { state: 'loading' },
  );

  useEffect(() => {
    if (sample) return;
    let live = true;
    Promise.all([read<{ kinds: KindRow[] }>('/api/build/kinds'), read<{ rows: AutomationRow[] }>('/api/automations')])
      .then(([kinds, automations]) => {
        if (!live) return;
        const asof = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Amsterdam', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(nowMs);
        setLoaded({ state: 'ready', rows: storeRows(kinds.kinds ?? [], automations.rows ?? []), asof: `read ${asof}, Amsterdam` });
      })
      .catch((error: unknown) => {
        if (live) setLoaded({ state: 'down', reason: error instanceof Error ? error.message : String(error) });
      });
    return () => {
      live = false;
    };
  }, [sample, nowMs]);

  return (
    <main className="rc-settings-screen" data-rc="settings-screen">
      {loaded.state === 'loading' && <p className="rc-settings-note">Reading the timers…</p>}
      {loaded.state === 'down' && (
        <p className="rc-settings-note" data-rc="settings-down">
          The dashboard did not answer: {loaded.reason}
        </p>
      )}
      {loaded.state === 'ready' && <StoresPanel rows={loaded.rows} asof={loaded.asof} />}
    </main>
  );
}
