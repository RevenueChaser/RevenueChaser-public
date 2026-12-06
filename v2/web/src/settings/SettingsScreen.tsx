/** The v2 Settings screen (#1318), at `?view=settings`: the settings rail (contract §9) and the chosen item.
 *
 * Jobs and Logs are Grafana's own RC groups, framed and never redrawn (avo, 5 Dec 2026 14:39). No item here reads
 * the door: the reads of the Database and Sources items arrive with their own steps, through the hub.
 */
import { useState } from 'react';

import { FormatPreview, SettingsRail, ThemeSwitch } from '../components';
import type { SettingsGroup } from '../components/catalogue';
import { GrafanaFrame } from './GrafanaFrame';
import './settings.css';

export const SETTINGS_ITEMS: readonly SettingsGroup[] = [
  {
    name: 'Shell',
    items: [
      { id: 'theme', label: 'Theme' },
      { id: 'formats', label: 'Numbers and currencies' },
    ],
  },
  {
    name: 'Data',
    items: [
      { id: 'jobs', label: 'Jobs and schedules' },
      { id: 'logs', label: 'Logs' },
    ],
  },
];

/** The item a first visit opens: the Grafana Jobs frame, which is what this address showed before the rail. */
export const FIRST_ITEM = 'jobs';

function itemFromSearch(search: string): string {
  const asked = new URLSearchParams(search).get('item') ?? '';
  return SETTINGS_ITEMS.some((group) => group.items.some((item) => item.id === asked)) ? asked : FIRST_ITEM;
}

function Item({ id }: { id: string }) {
  if (id === 'logs') return <GrafanaFrame board="logs" title="Job run logs (Grafana, RC group)" />;
  if (id === 'theme') {
    return (
      <section className="rc-panel rc-settings-item-panel" data-rc="settings-theme">
        <ThemeSwitch />
      </section>
    );
  }
  if (id === 'formats') {
    return (
      <section className="rc-panel rc-settings-item-panel" data-rc="settings-formats">
        <FormatPreview rules={{ currency: 'USD', alsoInView: ['CAD'], precision: 2 }} />
      </section>
    );
  }
  return <GrafanaFrame />;
}

export function SettingsScreen() {
  const [item, setItem] = useState(() => itemFromSearch(window.location.search));
  return (
    <main className="rc-settings-screen" data-rc="settings-screen">
      <SettingsRail groups={SETTINGS_ITEMS} active={item} onSelect={setItem} />
      <div className="rc-settings-content">
        <Item id={item} />
      </div>
    </main>
  );
}
