/** The v2 Settings screen, first section (#1318), at `?view=settings`: Grafana's RC group, framed (`GrafanaFrame`). */
import { GrafanaFrame } from './GrafanaFrame';

export function SettingsScreen() {
  return (
    <main className="rc-settings-screen" data-rc="settings-screen">
      <GrafanaFrame />
    </main>
  );
}
