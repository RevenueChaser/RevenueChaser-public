/** The v2 Settings screen (#1318), at `?view=settings`: two tabs, no tab inside a tab.
 *
 * avo, 6 Dec 2026 23:32: "Logs a ihtiaycim yok, suanlik iki tane sekme" — Database and Fetch/Health.
 * Fetch/Health is Grafana's own RC group, framed and never redrawn (avo, 5 Dec 2026 14:39). The Database
 * tab's parts (ticker lookup, the two data flows, LLM writers) arrive with their own steps, read through the hub.
 */
import { useState } from 'react';

import { Notice, SegmentedControl } from '../components';
import { GrafanaFrame } from './GrafanaFrame';
import './settings.css';

export const SETTINGS_TABS = [
  { id: 'data', label: 'Database' },
  { id: 'health', label: 'Fetch/Health' },
] as const;

type TabId = (typeof SETTINGS_TABS)[number]['id'];

/** The tab a first visit opens: the Grafana Jobs frame, until the Database tab has its parts. */
export const FIRST_TAB: TabId = 'health';

function tabFromSearch(search: string): TabId {
  const asked = new URLSearchParams(search).get('tab');
  return SETTINGS_TABS.find((tab) => tab.id === asked)?.id ?? FIRST_TAB;
}

function TabBody({ id }: { id: TabId }) {
  if (id === 'data') {
    return (
      <Notice detail="Ticker lookup, the storage and board data flows, and LLM writers are built next (#1318).">
        The Database tab is not built yet.
      </Notice>
    );
  }
  return <GrafanaFrame />;
}

export function SettingsScreen() {
  const [tab, setTab] = useState<TabId>(() => tabFromSearch(window.location.search));
  const selected = SETTINGS_TABS.find((entry) => entry.id === tab)?.label ?? '';
  return (
    <main className="rc-settings-screen" data-rc="settings-screen">
      <SegmentedControl
        label="Settings tabs"
        options={SETTINGS_TABS.map((entry) => entry.label)}
        selected={selected}
        onSelect={(label) => setTab(SETTINGS_TABS.find((entry) => entry.label === label)?.id ?? FIRST_TAB)}
      />
      <TabBody id={tab} />
    </main>
  );
}
