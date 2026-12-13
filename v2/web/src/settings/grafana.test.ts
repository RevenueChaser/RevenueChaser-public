import { describe, expect, it } from 'vitest';

import { LOGS_BOARD, grafanaAddress } from './grafana';

describe('grafanaAddress', () => {
  const host = { protocol: 'https:', hostname: 'homesrv.example.ts.net' };

  it("frames the Jobs board's RC group alone, without Grafana's chrome, on the page's own host", () => {
    expect(grafanaAddress(host, 'dark')).toBe('https://homesrv.example.ts.net:3000/d/jobs/jobs?theme=dark&part=rc&kiosk');
  });

  it("frames the Logs board's RC group for the Logs page", () => {
    expect(grafanaAddress(host, 'light', LOGS_BOARD)).toBe('https://homesrv.example.ts.net:3000/d/logs/logs?theme=light&part=rc&kiosk');
  });

  it("follows the page's theme", () => {
    expect(grafanaAddress(host, 'light')).toContain('theme=light');
  });
});
