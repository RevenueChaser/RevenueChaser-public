/** The v2 Settings screen (#1318), at `?view=settings`: the settings rail (contract §9) and the chosen page.
 *
 * avo, 6 Dec 2026 23:32-23:34: two pages of data for now, Database and Fetch/Health ("Logs a ihtiaycim yok"); Logs
 * came back on 13 Dec 2026 ("Evet ayri bir thraddda bakalim", #2190), Grafana's Logs RC group framed; the
 * theme and the number formats belong here too; and the shape is Fincept Terminal's Settings page — a rail with a
 * search box and grouped rows on the left, the page on the right, each row a label with a dim explanation and its
 * control at the far edge (`docs/v2/fincept/live-walk-2026-11-21.md` §4, §23).
 *
 * Fetch/Health is Grafana's own RC group, framed and never redrawn (avo, 5 Dec 2026 14:39). The Database page
 * has its ticker lookup, the two data flows, the served files and the board files, the LLM writers, and folded under
 * them the need catalog, the routes, the board inputs and the automations.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { AppBar, CommandBox, FormatPreview, RawError, Shell, ThemeSwitch } from '../components';
import { V2_BOARDS, openBoard } from '../components/boards';
import type { SettingsGroup } from '../components/catalogue';
import { Automations } from './Automations';
import { Control } from './Control';
import { DataFlow } from './DataFlow';
import { DatabaseMore } from './DatabaseMore';
import { FetchExtras } from './FetchExtras';
import { GrafanaFrame } from './GrafanaFrame';
import { LOGS_BOARD } from './grafana';
import { LlmWriters } from './LlmWriters';
import { ServedFiles } from './ServedFiles';
import { SourceTest } from './SourceTest';
import { TickerLookup } from './TickerLookup';
import { STALE_MINUTES, readAge } from './more';
import { ReadsProvider } from './part';
import './settings.css';

export const SETTINGS_PAGES: readonly SettingsGroup[] = [
  {
    name: 'Data',
    items: [
      { id: 'data', label: 'Database', words: 'ticker lookup name served files tables rows data flow storage llm writers need catalog routes board inputs serving builds example rows board files automations' },
      { id: 'sources', label: 'Data sources', words: 'source test compare providers agree differ coverage candidates' },
      { id: 'health', label: 'Fetch/Health', words: 'jobs fetch build schedule timers grafana health providers universe tier fill backfill calendar stock filter ibkr gateway log in coverage open problems last runs recount folders' },
      { id: 'logs', label: 'Logs', words: 'logs requests job runs counters grafana' },
    ],
  },
  {
    name: 'Shell',
    items: [
      { id: 'appearance', label: 'Appearance', words: 'theme colour color dark light' },
      { id: 'formats', label: 'Currency and number format', words: 'money symbol precision decimals' },
    ],
  },
];

const SETTINGS_TABS = SETTINGS_PAGES.flatMap((group) => group.items.map((item) => ({ key: item.id, name: item.label })));

/** The page a first visit opens: the Grafana Jobs frame, until the Database page has its parts. */
export const FIRST_PAGE = 'health';

function pageFromSearch(search: string): string {
  const asked = new URLSearchParams(search).get('page') ?? '';
  return SETTINGS_PAGES.some((group) => group.items.some((item) => item.id === asked)) ? asked : FIRST_PAGE;
}

/** One setting: its label, a dim line saying what it does, and the control at the far edge. */
function SettingRow({ label, about, children }: { label: string; about: string; children: ReactNode }) {
  return (
    <div className="rc-setting-row">
      <div>
        <div className="rc-setting-label">{label}</div>
        <div className="rc-setting-about">{about}</div>
      </div>
      <div className="rc-setting-control">{children}</div>
    </div>
  );
}

type Age = { builtMs: number; rebuilding: boolean; staleError: string | null };

/** The reads of a page's parts. The dashboard answers with the model it has and builds a newer one behind the answer, so
 * the parts are read again while it says so: 3, 6 and 12 s later, no more. */
function usePageReads() {
  const [turn, setTurn] = useState(0);
  const [age, setAge] = useState<Age | null>(null);
  const waits = useRef(0);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const next = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = undefined;
    setTurn((n) => n + 1);
  }, []);
  const reread = useCallback(() => {
    waits.current = 0;
    next();
  }, [next]);
  const said = useCallback((builtAt: string | null, rebuilding: boolean, staleError: string | null) => {
    const builtMs = Date.parse(builtAt ?? '');
    if (Number.isFinite(builtMs)) setAge({ builtMs, rebuilding, staleError });
    if (rebuilding && waits.current < 3 && timer.current === undefined) timer.current = window.setTimeout(next, 3_000 * 2 ** waits.current++);
  }, [next]);
  return { reads: useMemo(() => ({ turn, reread, said }), [turn, reread, said]), age, reread };
}

/** The time the numbers on this page are from, what the page holds and starts, and v1's strip once they are an hour old. */
function ReadLine({ age, onRefresh, children }: { age: Age | null; onRefresh: () => void; children: ReactNode }) {
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    const look = () => setNowMs(Date.now());
    look();
    const timer = window.setInterval(look, 60_000);
    document.addEventListener('visibilitychange', look);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', look);
    };
  }, [age]);
  const { clock, stale } = age === null ? { clock: null, stale: false } : readAge(age.builtMs, nowMs);
  return (
    <div data-rc="settings-read">
      {stale && age?.rebuilding === false && (
        <p className="rc-notice rc-fx-go" data-tone="amber" role="status" data-rc="settings-stale">
          <b>Stale</b> these numbers are from {clock} <button type="button" className="rc-button" onClick={onRefresh}>Refresh</button>
        </p>
      )}
      {age?.staleError && <RawError words="The last rebuild failed">{age.staleError}</RawError>}
      <details className="rc-settings-help">
        <summary>{clock === null ? '' : `Read ${clock} (Amsterdam) · `}What am I looking at?</summary>
        {children}
      </details>
    </div>
  );
}

const DATA_HELP = (
  <p className="rc-setting-about rc-flow-about">
    What the data is and where it goes: the ticker lookup (which served file holds what for one name, and since when), the data flow from each source
    through the served files to the boards and the file each board writes, then each served file with its build steps, the boards that read it and
    example rows. Under it sit, each folded, the need catalog, the routes, the board inputs and the automations. Nothing here starts a job, and no
    press here calls a provider. After {STALE_MINUTES} minutes a strip on top says the numbers are old.
  </p>
);
const HEALTH_HELP = (
  <p className="rc-setting-about rc-flow-about">
    The frame is the Grafana board: the alerts, the switches, each dataset with its Fetch, Pause and cadence, the queue, the timers, the providers&apos;
    limits and the backups. A press there puts one request in the builder&apos;s queue; the builder calls the provider, never this page. Under it: the
    universe and the fills, the IBKR gateway with its login, the stock filter of each board, Recount folders, and for each file the coverage, the open
    problems row by row and the last three runs.
  </p>
);

function Page({ id }: { id: string }) {
  const { reads, age, reread } = usePageReads();
  if (id === 'data') {
    return (
      <ReadsProvider value={reads}><div className="rc-settings-stack">
        <ReadLine age={age} onRefresh={reread}>{DATA_HELP}</ReadLine>
        <TickerLookup />
        <DataFlow />
        <ServedFiles />
        <LlmWriters />
        <DatabaseMore />
        <Automations />
      </div></ReadsProvider>
    );
  }
  if (id === 'sources') return <SourceTest />;
  if (id === 'appearance') {
    return (
      <section className="rc-panel rc-settings-page" data-rc="settings-appearance">
        <h2 className="rc-settings-heading">Theme</h2>
        <SettingRow label="Colour theme" about="Dark, light, or the same as this device. Kept in this browser.">
          <ThemeSwitch />
        </SettingRow>
      </section>
    );
  }
  if (id === 'formats') {
    return (
      <section className="rc-panel rc-settings-page" data-rc="settings-formats">
        <h2 className="rc-settings-heading">Currency and number format</h2>
        <SettingRow
          label="How figures are written"
          about="A price keeps its own currency and its market's precision; a code shows only where two currencies share a symbol."
        >
          <FormatPreview rules={{ currency: 'USD', alsoInView: ['CAD'], precision: 2 }} />
        </SettingRow>
      </section>
    );
  }
  if (id === 'logs') return <GrafanaFrame board={LOGS_BOARD} title="Job run logs (Grafana, RC group)" />;
  // Fetch/Health: Grafana's Jobs RC group, then what v1 keeps under it: the control parts, the universe and the fills.
  return (
    <ReadsProvider value={reads}><div className="rc-settings-stack">
      <ReadLine age={age} onRefresh={reread}>{HEALTH_HELP}</ReadLine>
      <GrafanaFrame />
      <Control />
      <FetchExtras />
    </div></ReadsProvider>
  );
}

export function SettingsScreen() {
  const [page, setPage] = useState(() => pageFromSearch(window.location.search));
  const [nowMs] = useState(() => Date.now());
  // In the boards' own frame, so the left rail stays and leads back (avo 12 Dec 2026: "V2 boardda hala settings yok").
  return (
    <Shell
      boards={V2_BOARDS}
      active="module_settings"
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: 'pos', label: 'settings' }}
          nowMs={nowMs}
          account="avo"
        />
      }
      // The pages are tabs on the top strip, as Fundamentals / Rules are (avo 12 Dec 2026: "bunlar tab olmali").
      sections={{ items: SETTINGS_TABS, active: page, onSelect: setPage }}
      statusBar={null}
    >
      <main className="rc-settings-screen" data-rc="settings-screen">
        <div className="rc-settings-content">
          <Page key={page} id={page} />
        </div>
      </main>
    </Shell>
  );
}
