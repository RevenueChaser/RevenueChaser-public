/** An RC group of a Grafana board, framed and never redrawn (#1318): Jobs (fetch and build per DuckDB, the
 * default) or Logs. */
import { useEffect, useState } from 'react';

import { JOBS_BOARD, grafanaAddress } from './grafana';
import './settings.css';

function pageTheme(): 'dark' | 'light' {
  const chosen = document.documentElement.getAttribute('data-theme');
  if (chosen === 'light' || chosen === 'dark') return chosen;
  return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
}

export function GrafanaFrame({
  board = JOBS_BOARD,
  title = 'Fetch and build per DuckDB (Grafana, RC group)',
}: { board?: string; title?: string } = {}) {
  const [theme, setTheme] = useState<'dark' | 'light'>(() => pageTheme());

  useEffect(() => {
    const watch = new MutationObserver(() => setTheme(pageTheme()));
    watch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => watch.disconnect();
  }, []);

  return (
    <section className="rc-panel rc-grafana" data-rc={board === JOBS_BOARD ? 'grafana-rc' : `grafana-rc-${board}`}>
      <iframe
        className="rc-grafana-frame"
        title={title}
        src={grafanaAddress(window.location, theme, board)}
        loading="lazy"
      />
    </section>
  );
}
