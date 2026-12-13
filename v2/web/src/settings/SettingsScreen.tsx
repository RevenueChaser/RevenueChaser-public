/** The v2 Settings screen (#1318), at `?view=settings`: the settings rail (contract §9) and the chosen page.
 *
 * avo, 6 Dec 2026 23:32-23:34: two pages of data for now, Database and Fetch/Health ("Logs a ihtiaycim yok"); Logs
 * came back on 13 Dec 2026 ("Evet ayri bir thraddda bakalim", #2190), Grafana's Logs RC group framed; the
 * theme and the number formats belong here too; and the shape is Fincept Terminal's Settings page — a rail with a
 * search box and grouped rows on the left, the page on the right, each row a label with a dim explanation and its
 * control at the far edge (`docs/v2/fincept/live-walk-2026-11-21.md` §4, §23).
 *
 * Fetch/Health is Grafana's own RC group, framed and never redrawn (avo, 5 Dec 2026 14:39). The Database page
 * has its ticker lookup, the storage data flow and the LLM writers; the board-files flow arrives with its own step.
 */
import { useState, type ReactNode } from 'react';

import { AppBar, CommandBox, FormatPreview, Shell, ThemeSwitch } from '../components';
import { V2_BOARDS, openBoard } from '../components/boards';
import type { SettingsGroup } from '../components/catalogue';
import { DataFlow } from './DataFlow';
import { DatabaseMore } from './DatabaseMore';
import { FetchExtras } from './FetchExtras';
import { GrafanaFrame } from './GrafanaFrame';
import { LOGS_BOARD } from './grafana';
import { LlmWriters } from './LlmWriters';
import { TickerLookup } from './TickerLookup';
import './settings.css';

export const SETTINGS_PAGES: readonly SettingsGroup[] = [
  {
    name: 'Data',
    items: [
      { id: 'data', label: 'Database', words: 'ticker lookup name served files tables rows data flow storage llm writers need catalog routes board inputs' },
      { id: 'health', label: 'Fetch/Health', words: 'jobs fetch build schedule timers grafana health providers universe tier fill backfill calendar' },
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

function Page({ id }: { id: string }) {
  if (id === 'data') {
    return (
      <div className="rc-settings-stack">
        <TickerLookup />
        <DataFlow />
        <LlmWriters />
        <DatabaseMore />
      </div>
    );
  }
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
  // Fetch/Health: Grafana's Jobs RC group, then what it does not carry (#2190): the universe and the fills.
  return (
    <div className="rc-settings-stack">
      <GrafanaFrame />
      <FetchExtras />
    </div>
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
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} onPickTicker={() => undefined} />}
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
          <Page id={page} />
        </div>
      </main>
    </Shell>
  );
}
