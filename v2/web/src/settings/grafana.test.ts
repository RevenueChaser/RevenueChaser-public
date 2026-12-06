import { describe, expect, it } from 'vitest';

import { grafanaAddress } from './grafana';

describe('grafanaAddress', () => {
  const host = { protocol: 'https:', hostname: 'homesrv.example.ts.net' };

  it("frames the Jobs board's RC group alone, without Grafana's chrome, on the page's own host", () => {
    expect(grafanaAddress(host, 'dark')).toBe('https://homesrv.example.ts.net:3000/d/jobs/jobs?theme=dark&part=rc&kiosk');
  });

  it("follows the page's theme", () => {
    expect(grafanaAddress(host, 'light')).toContain('theme=light');
  });
});
