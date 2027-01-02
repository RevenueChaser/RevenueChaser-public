/** @vitest-environment jsdom */
import { beforeEach, describe, expect, it } from 'vitest';

import { CategoricalChartBlocked, seriesTokens } from '../components/series';
import type { ChartBody } from '../board/envelope';
import {
  CONGRESS_COLUMNS, congressCaption, congressRows, etfRows, etfTiles, filerRows, filerTiles, flowBodies, holdingsBody, HOME, insiderCaption, insiderRows, managersOf, matchInsiders, matchTrades, placeFrom, placeToSearch,
  placeToView, remember, reportedCaption, sectorBodies, styleLines, tradeOf, withRemembered, type Congress, type Etf, type FiledTrades, type Filer, type Lines, type Place, type ReportedBy, type TypePart,
} from './tabs';
import sample from './tabs.sample.json';

const filer = sample.filer as unknown as Filer;
const etf = sample.etf as unknown as Etf;
const type = sample.type as unknown as TypePart;
const congress = sample.congress as unknown as Congress;
const now = new Date('2026-12-23T21:00:00Z');
beforeEach(() => window.localStorage.clear());
/** The numbers of a body's series, in the column form every one of these charts uses. */
const numbers = (body: ChartBody, i: number) => (body.series[i] as { c: Array<number | null> }).c;

describe('where the reader is', () => {
  const read = (search: string, hash = '') => {
    const q = new URLSearchParams(search);
    return placeFrom((key) => q.get(key), hash);
  };
  const said = (place: Place) => {
    const q = new URLSearchParams('board=module_sec_13f&sort=value');
    placeToSearch(place, q);
    return q.toString();
  };

  it('an address and a place are each other, and the address says only the picks of the open tab (OF13)', () => {
    const place: Place = { tab: 'Investors', mode: 'filer', filer: '901', window: 'all', type: 'esg', etf: 'VTI', etfQuarter: '2026q2', congressQuery: 'hale', insiderQuery: 'brio', insiderTrades: 'all' };
    expect(said(place)).toBe('board=module_sec_13f&sort=value&tab=investors&filer=901&window=all');
    expect(said({ ...place, mode: 'group' })).toBe('board=module_sec_13f&sort=value&tab=investors&mode=group&type=esg');
    expect(said({ ...place, tab: 'ETFs' })).toBe('board=module_sec_13f&sort=value&tab=etfs&etf=VTI&etfQuarter=2026q2');
    expect(said({ ...place, tab: 'Congress' })).toBe('board=module_sec_13f&sort=value&tab=congress&congressQuery=hale');
    expect(said(HOME)).toBe('board=module_sec_13f&sort=value');
    expect(said({ ...place, tab: 'Insiders' })).toBe('board=module_sec_13f&sort=value&tab=insiders&insiderQuery=brio&insiderTrades=all');
    for (const tab of ['Investors', 'ETFs', 'Congress', 'Insiders'] as const) expect(read(said({ ...place, tab })).tab).toBe(tab);
    const view = placeToView(place) as Record<string, unknown>;
    expect(placeFrom((key) => view[key])).toEqual(place);
  });

  it("a saved view holds the picks on the screen, and nothing longer than the store keeps", () => {
    const board = { filer: '7', etf: 'DUNE', type: 'esg' };
    expect(placeToView(HOME, board)).toMatchObject({ tab: 'tickers', ...board });
    expect(placeToView(HOME)).toMatchObject({ filer: '1067983', etf: 'VTI', type: 'value_investor' });
    const long = 'a'.repeat(61);
    const read = placeFrom(() => long);
    expect(read).toEqual({ ...HOME, congressQuery: long.slice(0, 60), insiderQuery: long.slice(0, 60) });
    window.localStorage.setItem('rc.sec13f.filer', long);
    expect(withRemembered(HOME).filer).toBeNull();
    window.localStorage.clear();
  });

  it("v1's #investors, #etfs and #congress open their tab, and what is no id is left out", () => {
    expect(read('', '#investors').tab).toBe('Investors');
    expect(read('', '#etfs').tab).toBe('ETFs');
    expect(read('', '#congress').tab).toBe('Congress');
    expect(read('', '#f=abc')).toEqual(HOME);
    expect(read('tab=nope&filer=../x&window=7&etf=a/b&mode=x')).toEqual(HOME);
  });

  it("the last filer, ETF and type of this browser stand where the address names none, under v1's keys (OF13)", () => {
    remember('filer', '902');
    remember('etf', 'DUNE');
    remember('type', 'esg');
    expect(['filer', 'etf', 'type'].map((key) => window.localStorage.getItem(`rc.sec13f.${key}`))).toEqual(['902', 'DUNE', 'esg']);
    expect(withRemembered({ ...HOME, etf: 'VTI' })).toEqual({ ...HOME, filer: '902', etf: 'VTI', type: 'esg' });
  });
});

describe('the charts', () => {
  const mark = '*';

  it('holdings are at most six lines that end at the last settled quarter, and Other is said (OF8d, OF9b)', () => {
    for (const [lines, note] of [[filer.series, filer.note], [type.holdings, type.note]] as Array<[Lines, string]>) {
      const body = holdingsBody(lines, note, mark);
      expect(lines.lines).toHaveLength(7);
      expect(body.series).toHaveLength(6);
      expect(body.series.map((s) => s.name)).not.toContain('Other');
      expect(() => seriesTokens(body.series.length)).not.toThrow(CategoricalChartBlocked);
      expect(body.categories).toEqual(['25 Q2', '25 Q3', '25 Q4', '26 Q1', '26 Q2', '26 Q3']);
      expect(numbers(body, 0)).toEqual(lines.lines[0].y.slice(0, 6));
      expect(body.method.startsWith(note)).toBe(true);
      const other = lines.lines[6].y[5] as number;
      expect(body.method).toContain(` Other is not drawn: ${other.toFixed(1)}% in 2026 Q3. The lines end before 2026 Q4.`);
    }
  });

  it('a sector has its own chart, all on one scale (OF9c)', () => {
    const bodies = sectorBodies(type.sectors as Lines, mark);
    expect(bodies.map((b) => b.name)).toEqual((type.sectors as Lines).lines.map((l) => l.name));
    expect(new Set(bodies.map((b) => JSON.stringify(b.body.fixedRange))).size).toBe(1);
    const top = Math.max(...(type.sectors as Lines).lines.flatMap((l) => l.y.slice(0, 6) as number[]));
    expect(bodies[0].body.fixedRange).toEqual([0, top * 1.08]);
    expect(bodies[0].body.axis).toBeUndefined();
  });

  it('bought stands over sold on one axis, the net on its own, and a quarter still arriving is said (OF9d)', () => {
    const { gross, net } = flowBodies(type.flow as Lines, mark);
    expect(gross.series.map((s) => s.name)).toEqual(['Bought', 'Sold']);
    expect(numbers(gross, 1).every((v) => v !== null && v <= 0)).toBe(true);
    expect(net.series.map((s) => s.name)).toEqual(['Net']);
    expect(gross.mark).toBe('bars');
    expect(gross.method).toContain('The numbers are those of 2026 Q4, filed so far.');
  });
});

describe('one filer (OF8)', () => {
  it("v1's four tiles and style lines, and a dash where there is no style row", () => {
    expect(filerTiles(filer)).toEqual([
      { label: '13F book, 2026 Q3', value: '$81.4B' },
      { label: 'Names held', value: '34' },
      { label: 'Top-10 weight', value: '87.3%' },
      { label: 'Turnover', value: '4.2% / q' },
    ]);
    expect(styleLines(filer).map((s) => `${s.label} ${s.value}`)).toEqual(['Turnover 4.2% / q', 'Holding period 71.0%', 'Concentration 87.3%', 'Breadth 34 names']);
    expect(filerTiles({ ...filer, style: null }).map((t) => t.value)).toEqual(['—', '—', '—', '—']);
    expect(styleLines({ ...filer, style: null })).toEqual([]);
  });

  it('a change in shares is signed and coloured, under 0.05% it is unchanged, and unknown is a dash', () => {
    const drawn = Object.fromEntries(filerRows(filer, (t) => `${t} Inc`).map((r) => [r.row.id, r.drawn]));
    expect(drawn.BRIO.change).toEqual({ text: '+4.3%', tone: 'pos' });
    expect(drawn.CASK.change).toEqual({ text: '-5.3%', tone: 'neg' });
    expect(drawn.GALE.change.text).toBe('unchanged');
    expect(drawn.KELP.change).toEqual({ text: '—', tone: 'zero' });
    expect(drawn.BRIO.ticker).toEqual({ text: 'BRIO', sub: 'BRIO Inc' });
    expect(drawn.BRIO.weight.bar).toBe(1);
  });
});

describe('one ETF (OF10)', () => {
  it('tiles against the quarter before, and a dash for the first quarter held', () => {
    expect(etfTiles(etf).map((t) => `${t.label}: ${t.value}`)).toEqual(['Report date: 2026-09-30', 'Stock positions: 44', 'Stock value: $26.2B', 'New / sold out vs 2026q2: +1 / −2']);
    expect(etfTiles(sample.etf_first as unknown as Etf)[3]).toEqual({ label: 'New / sold out vs quarter before', value: '—' });
  });

  it('a new holding, a new CUSIP, a change, none, and a holding with no US ticker', () => {
    const rows = etfRows(etf.view.holdings);
    expect(rows.slice(0, 8).map((r) => r.drawn.change.text)).toEqual(['−25,000', '0', '+25,000', 'new', '0', '+25,000', '−25,000', 'new CUSIP']);
    expect(rows[3].row.cells.change).toBe(47_000_000); // all its shares were bought
    expect(rows[7].row.cells.change).toBeNull();
    expect(rows[5].row.symbol).toBeUndefined();
    expect(rows[5].drawn.holding).toEqual({ text: 'Overseas Works 5', tag: 'no ticker', sub: 'XX0000000005 · NL' });
    expect(rows[0].drawn.weight.text).toBe('6.00%');
    expect(etfRows((sample.etf_first as unknown as Etf).view.holdings)[0].drawn.change.text).toBe('—');
  });
});

describe('Congress (OF16)', () => {
  it('an option has no tone, a date after its filing is unreadable, and an outside link is no link', () => {
    const rows = congressRows(congress.rows, now);
    expect(tradeOf(congress.rows[0])).toEqual({ text: 'Buy', tone: 'pos' });
    expect(congress.rows[1].tag).toBe('option');
    expect(tradeOf(congress.rows[1])).toEqual({ text: 'Buy', tone: 'zero' });
    expect(tradeOf({ ...congress.rows[0], type: null, type_raw: null }).text).toBe('—');
    expect(rows[2].drawn.traded).toMatchObject({ text: '—', sub: 'date unreadable · ', after: '' });
    expect(rows[1].drawn.traded).toMatchObject({ text: 'Nov 26', link: { text: 'filed Dec 17' }, after: ' · 21 d' });
    expect(rows[0].drawn.traded.link?.url).toBeNull();
    expect(rows[1].drawn.member).toEqual({ text: 'Imani Ortega', sub: 'House · TX-05 · spouse' });
  });

  it("the share's move since the trade stands over SPY's, and only a bought share has a tone (#3268)", () => {
    const rows = congressRows(congress.rows, now);
    expect(CONGRESS_COLUMNS.at(-1)).toMatchObject({ key: 'since', label: 'Price since', subSort: { key: 'spy', label: 'SPY' } });
    expect(rows[0].drawn.since).toEqual({ text: '+12.4%', tone: 'pos', sub: 'SPY +2.6%' });
    expect(rows[8].drawn.since).toMatchObject({ text: '-22.8%', tone: 'neg' });
    expect(rows[4].drawn.since).toMatchObject({ text: 'unchanged', tone: 'zero' });
    expect([congress.rows[1].tag, rows[1].drawn.since]).toEqual(['option', { text: '-6.3%', tone: 'zero', sub: 'SPY +2.7%' }]);
    expect([congress.rows[5].type, rows[5].drawn.since.tone, rows[5].drawn.since.text]).toEqual(['sell', 'zero', '+15.7%']); // the price rose: no gain to who sold
    expect(rows[6].drawn.since).toMatchObject({ text: '+41.2%', sub: 'SPY +3.2% · to Dec 4' }); // its last stored close
    expect([rows[7].drawn.since, rows[7].row.cells.since]).toEqual([{ text: '—', tone: 'zero' }, null]); // not listed
    expect(congressRows([{ ...congress.rows[0], since: { pct: 1, spy: null, to: null } }], now)[0].drawn.since.sub).toBe('');
    expect(congressCaption({ ...congress, priced_to: null }, 60, '', now)).toMatch(/The prices could not be read, so Price since is empty\.$/);
  });

  it('searches ticker, company and member, and the caption counts what is shown and what is not', () => {
    const hale = matchTrades(congress.rows, ' hale ');
    expect(hale).toHaveLength(20);
    expect(matchTrades(congress.rows, 'brio holdings')).toHaveLength(5);
    expect(congressCaption(congress, 60, '', now)).toBe(
      '60 trades reported in the last 365 days, newest report first (Dec 18). Not listed: 1 whose asset we could not match to a US ticker (such as municipal and Treasury bonds). 1 repeated on a later report, shown once. Price since: the share\'s move from the close of the trade day to Dec 22, without dividends, and SPY\'s over the same days.',
    );
    expect(congressCaption(congress, 20, 'hale', now)).toMatch(/^20 of 60 trades reported/);
    expect(congressCaption(congress, 0, 'zz', now)).toBe('No trade matches.');
    expect(congressCaption({ ...congress, rows: [] }, 0, '', now)).toBe('No trade to list.');
  });
});

describe('Insiders (#3259)', () => {
  const filed = sample.insiders as unknown as FiledTrades;
  const nameOf = (ticker: string) => (ticker === 'BRIO' ? 'Brio Foods Holding' : '');

  it('a trade says what it was; only a buy or a sale on the open market has a tone', () => {
    const rows = insiderRows(filed.rows, nameOf, now).map((r) => r.drawn);
    const of = (who: string, trade: string) => rows.find((r) => r.insider.text.startsWith(who) && r.trade.text === trade);
    expect(of('Ortega Imani', 'Buy')).toEqual({
      ticker: { text: 'BRIO', sub: 'Brio Foods Holding' }, insider: { text: 'Ortega Imani', sub: 'Director' }, trade: { text: 'Buy', tone: 'pos', sub: '' },
      traded: { text: 'Dec 21', sub: 'filed Dec 22' }, shares: { text: '5,000' }, price: { text: '$41.17' }, value: { text: '$206K' },
    });
    expect(of('Hale Rowan', 'Sale')?.trade).toEqual({ text: 'Sale', tone: 'neg', sub: '10b5-1 plan' });
    expect(of('Verne Sol', 'Shares kept for tax')?.trade).toEqual({ text: 'Shares kept for tax', tone: 'zero', sub: '' });
    expect(of('Marsh Dana', 'Grant')).toMatchObject({ price: { text: '—' }, value: { text: '—' } });
    expect(of('Harbor Lane Capital LP', 'Buy')?.insider.text).toBe('Harbor Lane Capital LP and 2 more');
  });

  it('shows the open market first, searches ticker, company and insider, and the caption counts what is shown', () => {
    const sided = matchInsiders(filed.rows, '', false, nameOf);
    expect([filed.rows.length, sided.length]).toEqual([62, 58]);
    expect(matchInsiders(filed.rows, ' brio foods ', true, nameOf).map((t) => t.trade)).toEqual(['Buy', 'Shares kept for tax']);
    expect(matchInsiders(filed.rows, 'lund', false, nameOf).every((t) => t.name === 'Lund Petra' && t.side !== null)).toBe(true);
    expect(insiderCaption(filed, sided, '', now)).toBe('Filed in the last 30 days, newest first (Dec 22): 14 buys and 44 sales on the open market.');
    expect(insiderCaption(filed, filed.rows, '', now)).toMatch(/on the open market, 4 other trades\.$/);
    expect(insiderCaption(filed, [], 'zz', now)).toBe('No trade matches.');
    const cut = { ...filed, total: 12345 };
    expect(insiderCaption(cut, filed.rows, '', now)).toMatch(/4 other trades\. Listed: the newest 62 of 12,345 trades\.$/);
    expect(insiderCaption(cut, [], 'zz', now)).toBe('No trade matches among the newest 62 of 12,345 trades.');
    expect(insiderCaption({ ...filed, total: 0, rows: [] }, [], '', now)).toBe('No trade filed in the last 30 days.');
  });
});

it('a holding the build corrected says under the number what was filed (#3167)', () => {
  const rows = filerRows(filer, (t) => t);
  const of = (ticker: string) => rows.find((r) => r.drawn.ticker.text === ticker)?.drawn;
  expect(of('ECHO')?.value).toMatchObject({ sub: 'filed $140.0B', fixed: true });
  expect(of('ECHO')?.change.fixed).toBeUndefined();
  expect(of('JUNO')?.change).toMatchObject({ sub: '7.6M sh, filed 76.0M sh', fixed: true });
  expect(rows.filter((r) => Object.values(r.drawn).some((d) => (d as { fixed?: boolean }).fixed))).toHaveLength(2);
});

it('the filers another manager reports for: count, words and at most three managers (OF9e)', () => {
  const d = sample.reported_by as unknown as ReportedBy;
  expect(reportedCaption(d, '')).toBe('2 filers in 2026 Q3 file a combination report or name other managers.');
  expect(reportedCaption({ ...d, total: 1 }, 'quill')).toBe('1 filer in 2026 Q3 match.');
  expect(reportedCaption({ total: 0, filers: [] }, 'zz')).toBe('No filer or manager matches.');
  expect(reportedCaption({ total: 0, filers: [] }, '')).toBe('Nothing stored yet.');
  expect(managersOf(d.filers[0].managers)).toBe('Quill Advisors, Moss & Vale LLC, Alder Bank +1 more');
  expect(managersOf([])).toBe('not named');
});
