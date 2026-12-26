/** Chart Setups' kit without React (`chartSetups.ts`), over invented rows in the shape the job writes (`chartSetups.sample.json`). */
import { describe, expect, it } from 'vitest';

import type { ColumnSpec, Envelope, TableBody, Value } from '../board/envelope';
import {
  aboutLines, averageLines, CHART_SETUPS_DATA, chartSetupsFooter, chartSetupsText, dayLines, noDataText, problems, rangeLines, scanTiles, setupHead,
} from './chartSetups';
import sample from './chartSetups.sample.json';
import type { Payload } from './kit';
import { selectScreener } from './select';

const NOW = Date.parse('2026-12-25T09:00:00Z');
const HEAD = sample.head as unknown as Payload;
const [ADVW, CNTS] = sample.envelope.data.episodic_pivot as unknown as Payload[];
const [FABK, TLSP] = sample.envelope.data.squeeze as unknown as Payload[];
const view = selectScreener(sample.envelope as unknown as Envelope, NOW, CHART_SETUPS_DATA)!;
const body = (id: string) => view.panels.find((p) => p.id === id)!.body as TableBody;
const texts = (list: string, id: string) => {
  const row = body(list).rows.find((r) => r.id === id)!;
  return Object.fromEntries(body(list).columns.filter((c) => c.kind !== 'price')
    .map((c: ColumnSpec) => [c.key, chartSetupsText(c, row.cells[c.key] as Value)]));
};

describe('the tabs', () => {
  it('are one list a setup, by ticker, each with its own columns', () => {
    expect(view.panels.map((p) => p.title)).toEqual(['Episodic Pivot', 'Squeeze', 'EMA 200 touch']);
    expect([body('episodic_pivot'), body('squeeze'), body('ema200_touch')].map((b) => b.rows.map((r) => r.id))).toEqual([['ADVW', 'CNTS', 'NWND'], ['FABK', 'TLSP'], ['LTWR', 'WNGT']]);
  });

  it('print the figures with their sign and unit, and keep the place of a missing one', () => {
    expect(texts('episodic_pivot', 'CNTS')).toEqual({ ticker: 'CNTS', gap: '+41.7%', volx: '23.4×', in_range: '91%', r60_before: '+14.6%', market_cap: '$310.0M' });
    expect(texts('episodic_pivot', 'ADVW').market_cap).toBe('—');
    expect(texts('squeeze', 'FABK')).toEqual({ ticker: 'FABK', over21: '+0.9%', over200: '+18.7%', atr14: '2.1%', high252: '-1.3%', market_cap: '$48.70B' });
    expect(chartSetupsText(body('ema200_touch').columns.find((c) => c.key === 'le200')!, -0.0004)).toBe('0.0%');
    expect(texts('ema200_touch', 'LTWR')).toEqual({ ticker: 'LTWR', le200: '-0.4%', over200: '+0.5%', atr14: '2.8%', high252: '-21.4%', market_cap: '$27.30B' });
  });

  it('a company with merger papers says so under its ticker and in the rail, and stays in the list', () => {
    const [plain, sold] = body('squeeze').rows;
    expect([plain.cells.name, sold.cells.name]).toEqual(['Fabrikam Software', 'Merger filing 16 Nov · Tailspin Toys']);
    expect([dayLines(TLSP, NOW)[0], dayLines(FABK, NOW).length]).toEqual([
      'Filed merger papers with the SEC on 16 Nov: the price may follow the offer and not the chart', 3]);
  });

  it("the day's rise and the week's stand under the price", () => {
    expect(body('episodic_pivot').rows[1].cells.price).toEqual({ price: 14.6, d1: expect.closeTo(62.4), w1: expect.closeTo(70.1) });
  });
});

describe('the box over the list', () => {
  it('says the rule of the open tab, that nobody has measured it, and the example with its post', () => {
    const s = setupHead('episodic_pivot', HEAD, NOW);
    expect(s.rule).toContain('opens at least 10% above the last close');
    expect(s.state).toBe('Counted over a year: about 1 company a day, and none on one day in three. Nobody knows yet whether these do better than the rest.');
    expect(s.example).toEqual({ text: 'MRNA, 19 Aug, the shared post', link: expect.stringMatching(/^https:\/\//) });
    expect(setupHead('squeeze', HEAD, NOW).example).toEqual({ text: 'NOW, 24 Sep, your own screenshot', link: null });
  });

  it('still says that nobody has measured it while the head part is missing', () => {
    expect(setupHead('squeeze', null, NOW)).toEqual({ rule: '', state: 'Nobody knows yet whether these do better than the rest.', example: null });
  });
});

describe('the detail rail', () => {
  it("shows every setup's figures for a company of either list", () => {
    expect([dayLines(CNTS, NOW), averageLines(CNTS), rangeLines(FABK)]).toEqual([
      ["Opened +41.7% from the last close · closed at 91% of the day's range", '23.4× the average dollar volume of the 20 days before · $410.0M a day over 10 days', '+14.6% over the 60 days before'],
      ['8, 21, 50 and 200-day averages: not in order', '+48.0% from the 21-day · +55.0% from the 200-day, the day\'s low +6.0%'],
      ['Squeeze: day 1', 'Average true range of 14 days: 2.1% of the price', '-1.3% from the 52-week high'],
    ]);
  });

  it('a figure without its history is unknown, not zero', () => {
    expect([averageLines(ADVW), rangeLines(ADVW)[0]]).toEqual([['8, 21, 50 and 200-day averages: unknown, too few daily prices', '— from the 21-day · — from the 200-day, the day\'s low —'], 'Squeeze: unknown']);
  });
});

describe('the words around the table', () => {
  it('the strip gives the day of the lists and the companies read', () => {
    expect(scanTiles(HEAD, NOW).map((t) => [t.label, t.value])).toEqual([['Session', '23 Dec'], ['Scanned', '5,230']]);
    expect(scanTiles(null, NOW).map((t) => t.value)).toEqual(['—', '—']);
  });

  it('late prices, a hole in the prices and no data each say so', () => {
    expect([problems(HEAD, NOW), problems(null, NOW)]).toEqual([[], []]);
    expect(problems({ ...HEAD, data_as_of: '2026-12-22' }, NOW)).toEqual(["Prices are from 22 Dec; the newest session is 23 Dec. These are that day's lists."]);
    expect(problems({ ...HEAD, prices_outage: true, missing: 900 }, NOW)[0]).toContain('900 of 5,230 companies have no price on this session');
    expect([noDataText(HEAD), noDataText({ no_data: true, no_data_message: 'No session.' })]).toEqual([null, 'No session.']);
  });

  it('the fold names our own choices for each setup, and the footer what the list holds', () => {
    expect(aboutLines(HEAD).slice(0, 3).map((line) => line.split(':')[0])).toEqual(['Episodic Pivot', 'Squeeze', 'EMA 200 touch']);
    expect(chartSetupsFooter({ shown: 2, total: 3, asof: '2026-12-23', nowMs: NOW, runId: 'testrun00000' }))
      .toMatch(/^2 of 3 companies · .* · ADRs are in this list and not in the past test · .* · build testrun0 · /);
  });
});
