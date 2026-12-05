/** Invented answers of `/api/build/kinds` and `/api/automations` for the sample view and the tests. The times are
 * shaped like homesrv's on 5 Dec 2026; nothing here is read from a live store. */
import type { AutomationRow, KindRow } from './stores';

const every = (kind: string, next = '2026-12-05T13:45:00+01:00'): KindRow => ({ kind, hours: null, next_fetch: next, switch_on: true });

export const SAMPLE_KINDS: KindRow[] = [
  { kind: 'market', hours: [7, 22], next_fetch: '2026-12-05T22:45:00+01:00', switch_on: true },
  every('spine'),
  every('ownership'),
  every('prices'),
  every('delisted'),
  every('fundamentals'),
  every('options'),
  every('sec_forms'),
  every('sec_reads'),
];

const build = (name: string, at: string, after: string | null, last: string, extra: Partial<AutomationRow> = {}): AutomationRow => ({
  name,
  schedule: `daily ${at} (local)`,
  after,
  state: 'enabled',
  result_kind: 'ok',
  last_run: last,
  next_run: `2026-12-06T${at}:00+01:00`,
  ...extra,
});

export const SAMPLE_AUTOMATIONS: AutomationRow[] = [
  { name: 'RC-Store-Fetch', schedule: 'hourly at :45 (local)', after: null, state: 'enabled', result_kind: 'ok' },
  build('RC-Build-Market', '09:25', null, '2026-12-05T09:25:00+01:00'),
  build('RC-Build-Options', '01:30', null, '2026-12-05T12:26:00+01:00'),
  build('RC-Build-Spine', '05:05', 'RC-Build-Options', '2026-12-04T14:34:00+01:00'),
  build('RC-Build-Fundamentals', '06:35', 'RC-Build-Spine', '2026-12-05T13:20:00+01:00'),
  build('RC-Build-Ownership', '07:25', 'RC-Build-Fundamentals', '2026-12-05T14:01:00+01:00', { state: 'running', result_kind: 'running' }),
  build('RC-Build-Sec-Forms', '08:05', 'RC-Build-Ownership', '2026-12-04T14:08:00+01:00'),
  build('RC-Build-Delisted', '08:35', 'RC-Build-Sec-Forms', '2026-12-03T21:51:00+01:00'),
  build('RC-Build-Prices', '12:25', null, '2026-12-05T13:23:00+01:00'),
  build('RC-SEC-Read', '02:35', null, '2026-12-05T02:05:00+01:00', { schedule: 'daily 01:10 (local)' }),
];
