/** The RC group of a Grafana board (Jobs by default, Logs), framed: kept in one place, Grafana (#1318). */
import { useEffect, useState } from 'react';

import { grafanaAddress, JOBS_BOARD } from './grafana';
import './settings.css';

function pageTheme(): 'dark' | 'light' {
  const chosen = document.documentElement.getAttribute('data-theme');
  if (chosen === 'light' || chosen === 'dark') return chosen;
  return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
}

export type GrafanaFrameProps = { board?: string; title?: string };

export function GrafanaFrame({ board = JOBS_BOARD, title = 'Fetch and build per DuckDB (Grafana, RC group)' }: GrafanaFrameProps) {
  const [theme, setTheme] = useState<'dark' | 'light'>(() => pageTheme());

  useEffect(() => {
    const watch = new MutationObserver(() => setTheme(pageTheme()));
    watch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => watch.disconnect();
  }, []);

  return (
    <section className="rc-panel rc-grafana" data-rc="grafana-rc">
      <iframe
        className="rc-grafana-frame"
        title={title}
        src={grafanaAddress(window.location, theme, board)}
        loading="lazy"
      />
    </section>
  );
}
