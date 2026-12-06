/** The RC group of Grafana's Jobs board, framed: the one place fetch and build per DuckDB are kept (#1318). */
import { useEffect, useState } from 'react';

import { grafanaAddress } from './grafana';
import './settings.css';

function pageTheme(): 'dark' | 'light' {
  const chosen = document.documentElement.getAttribute('data-theme');
  if (chosen === 'light' || chosen === 'dark') return chosen;
  return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
}

export function GrafanaFrame() {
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
        title="Fetch and build per DuckDB (Grafana, RC group)"
        src={grafanaAddress(window.location, theme)}
        loading="lazy"
      />
    </section>
  );
}
