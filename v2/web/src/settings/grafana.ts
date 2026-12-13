/** Where v2 Settings frames Grafana from (#1318).
 *
 * avo, 5 Dec 2026 14:39: "Yeniden yaratma, direk grafana dan kullan ... Tek yerden maintain etmek icin". The fetch
 * and build controls per DuckDB live in one place, the RC group of Grafana's Jobs board (home-server
 * `grafana/make_dashboards.py`), and v2 Settings frames that group rather than drawing a copy of it. `?part=rc`
 * makes the board show its RC group alone (`RC_PART_V2_JS`) and `kiosk` drops Grafana's own chrome, exactly as the
 * v1 Settings board frames it (`module_settings/report.py` `LIVE_JS`). Grafana lets the door's origin frame it
 * (home-server `units/grafana-server.service.d/life.conf`, `frame-ancestors`).
 */

/** Grafana's port on homesrv; the frame is served from the same host name the page was opened on. */
export const GRAFANA_PORT = 3000;

/** The Jobs board's uid, which is also its slug. */
export const JOBS_BOARD = 'jobs';

/** The Logs board's uid: its RC group is v1 Settings' Logs tab (avo, 21 Nov 2026: "RC Logs da ayni sekilde"). */
export const LOGS_BOARD = 'logs';

export function grafanaAddress(where: { protocol: string; hostname: string }, theme: 'dark' | 'light', board = JOBS_BOARD): string {
  return `${where.protocol}//${where.hostname}:${GRAFANA_PORT}/d/${board}/${board}?theme=${theme}&part=rc&kiosk`;
}
