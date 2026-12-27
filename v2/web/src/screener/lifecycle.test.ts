/** Lifecycle's kit without React (`lifecycle.ts`), over invented rows in the shape the job writes (`lifecycle.sample.json`). */
import { describe, expect, it } from 'vitest';

import type { ColumnSpec, Envelope, TableBody, Value } from '../board/envelope';
import { defaults, passAll } from './filters';
import type { Payload } from './kit';
import {
  businessLines, chartLines, flags, HELP_TEXT, LIFECYCLE_DATA, LIFECYCLE_RULES, lifecycleFooter, lifecycleText, noDataText, peakLines,
  problems, scanTiles, SUB_LINE, warning, whyLines,
} from './lifecycle';
import sample from './lifecycle.sample.json';
import { selectScreener } from './select';

const NOW = Date.parse('2026-12-25T09:00:00Z');
const HEAD = sample.head as unknown as Payload;
const ROWS = sample.envelope.data.rows as unknown as Payload[];
const [NWND, FABK, CNTS, ADVW, TLSP] = ROWS;
const view = selectScreener(sample.envelope as unknown as Envelope, NOW, LIFECYCLE_DATA)!;
const body = (id: string) => view.panels.find((p) => p.id === id)!.body as TableBody;
const texts = (id: string) => {
  const row = body('rows').rows.find((r) => r.id === id)!;
  return Object.fromEntries(body('rows').columns.filter((c) => c.kind !== 'price')
    .map((c: ColumnSpec) => [c.key, lifecycleText(c, row.cells[c.key] as Value)]));
};

it('prints the strings the phone prints too: one file holds both ports (`LifecycleTest.kt`)', () => {
  const of = (f: (c: Payload) => unknown) => Object.fromEntries(ROWS.map((c) => [c.ticker, f(c)]));
  expect(Object.fromEntries(ROWS.map((c) => {
    const { ticker, ...cells } = texts(String(c.ticker));
    return [ticker, cells];
  }))).toEqual(sample.expected.cells);
  expect([of(whyLines), of((c) => peakLines(c, NOW)), of(chartLines), of((c) => businessLines(c, NOW))])
    .toEqual([sample.expected.why, sample.expected.peak, sample.expected.chart, sample.expected.business]);
  expect(of((c) => flags(c, NOW).map((f) => `${f.text}: ${f.title}`))).toEqual(sample.expected.flags);
  expect(scanTiles(HEAD).map((x) => `${x.label} ${x.value} | ${x.comparison}`)).toEqual(sample.expected.tiles);
  expect([warning(HEAD), SUB_LINE, HELP_TEXT]).toEqual([sample.expected.warning, sample.expected.sub, sample.expected.help]);
});

describe('the tabs', () => {
  it('are read out of the one list: every company in All and in exactly one group', () => {
    const names = (id: string) => body(id).rows.map((r) => r.id);
    expect(names('rows')).toEqual(['NWND', 'FABK', 'CNTS', 'ADVW', 'TLSP']);
    expect([names('aligned'), names('turning'), names('desert')]).toEqual([['NWND', 'FABK'], ['CNTS', 'ADVW'], ['TLSP']]);
  });

  it('are empty, not missing, on a session without rows', () => {
    expect(LIFECYCLE_DATA.unpack!({})).toEqual({ rows: [], aligned: [], turning: [], desert: [] });
  });
});

describe("a row's cells", () => {
  it('print the group and the business in words and the figures with their units', () => {
    expect(texts('NWND')).toMatchObject({ ticker: 'NWND', column: 'Aligned', stage: 'Confirmed', x_trough: '3.33×', base_months: '28', share_change: '-4.3%' });
    expect(texts('CNTS')).toMatchObject({ column: 'Turning', stage: 'Loss', share_change: '+6.1%' });
  });

  it('keep the place of a missing value', () => {
    expect(texts('ADVW')).toMatchObject({ stage: 'No data', net_income: '—', share_change: '—' });
  });

  it('rank the groups, so the first press on State puts the furthest turned on top', () => {
    expect(body('rows').rows.map((r) => r.cells.column)).toEqual([3, 3, 2, 2, 1]);
    expect(body('rows').rows.map((r) => r.cells.stage)).toEqual([4, 3, 2, 1, 2]);
  });
});

describe('the two filter chips', () => {
  const passing = (key: string) => {
    const f = defaults(LIFECYCLE_RULES);
    return ROWS.map((c) => LIFECYCLE_DATA.factOf(c)).filter((fact) => passAll(fact, { ...f, rules: { ...f.rules, [key]: true } }, new Date(NOW))).map((fact) => fact.ticker);
  };

  it('In profit keeps the years with a profit; a company with no annual report is not one', () => {
    expect(passing('profit')).toEqual(['NWND', 'FABK']);
  });

  it('Fewer shares keeps a falling count; an unknown one is not one', () => {
    expect(passing('fewer')).toEqual(['NWND']);
  });
});

describe('the detail rail', () => {
  it('says why the company stands in its group, and what a breakout with a loss lacks', () => {
    expect(whyLines(NWND)).toHaveLength(2);
    expect(whyLines(CNTS)).toEqual([expect.stringContaining('Chart: breakout.'), 'Business: the last fiscal year ended with a loss.', 'Aligned also needs a year in profit.']);
    expect(whyLines(ADVW)).toHaveLength(2);
  });

  it('gives the peak and the low with their days, the fall with and without dividends', () => {
    expect(peakLines(NWND, NOW)).toEqual([
      'Peak $310.50 on 19 Nov 2021 · now -86.7%, with dividends -85.7%',
      'Low $12.36 on 7 Aug 2024 · -96.0% from the peak',
      '28 months without a new low · now 3.33× the low',
    ]);
  });

  it('gives a dash for a chart figure that is missing', () => {
    expect(chartLines({})).toEqual(['— from the 52-week high', '150-day average —', '200-day average — · 21 days before —']);
  });

  it('says why a share change is unknown, and nothing at all without an annual report', () => {
    expect(businessLines({ ...NWND, share_change: null, share_note: 'split_between_filings' }, NOW)[2]).toContain('unknown: a split lies between the two filings');
    expect(businessLines(ADVW, NOW)).toEqual([]);
  });

  it('flags what can bend the figures', () => {
    const said = (c: Payload) => flags(c, NOW).map((f) => f.text);
    expect([said(NWND), said(FABK), said(CNTS), said(TLSP)]).toEqual([[], ['Spin-off 1 Jun 2022'], ['1 odd price'], ['Listed again 11 Mar 2019']]);
  });
});

describe('the words around the table', () => {
  it('the strip counts the scanned names and each group', () => {
    expect(scanTiles(HEAD).map((t) => [t.label, t.value])).toEqual([['Scanned', '3,100'], ['Aligned', '2'], ['Turning', '2'], ['Desert', '1']]);
    expect(scanTiles(null).map((t) => t.value)).toEqual(['—', '—', '—', '—']);
    expect(scanTiles(null).map((t) => t.comparison)).toEqual(['', '', '', '']);   // no count, no "of —"
  });

  it('the warning says that the list is no signal and what nobody has measured', () => {
    expect(warning(HEAD)).toMatch(/^A screen, not a tested buy signal\. Not measured yet: /);
    expect([warning(null), warning({})]).toEqual(['A screen, not a tested buy signal.', 'A screen, not a tested buy signal.']);
  });

  it('a session with a hole in the prices, or with no data, says so', () => {
    expect([problems(HEAD), problems({ ...HEAD, prices_outage: true }).length]).toEqual([[], 1]);
    expect([noDataText(HEAD), noDataText({ no_data: true, no_data_message: 'No session.' })]).toEqual([null, 'No session.']);
  });

  it('the footer counts the shown companies of all', () => {
    expect(lifecycleFooter({ shown: 2, total: 5, asof: '2026-12-23', nowMs: NOW, runId: 'testrun00000' })).toMatch(/^2 of 5 companies · .* · build testrun0 · /);
  });
});
