import { describe, expect, it } from 'vitest';

import type { ColumnSpec, Envelope, TableBody } from '../board/envelope';
import {
  AG_DATA,
  agFooter,
  agText,
  choiceText,
  cleanChoice,
  drawn,
  earningsText,
  filings,
  flagsOf,
  focusLabel,
  hiring,
  institutional,
  methodology,
  ownChoice,
  pointsPass,
  problems,
  scanTiles,
  score,
  signalLines,
  syncLine,
  type Thresholds,
  thresholdsFrom,
  thresholdText,
  tierPass,
  trackValue,
  SLIDERS,
  unpackCards,
} from './ag';
import sample from './ag.sample.json';
import type { Payload } from './kit';
import { selectScreener } from './select';

/** Asymmetric Growth against v1's own page script: `ag.sample.json` `expected` is what `report.py`'s functions printed
 * for the same invented payload, at eight threshold sets with every pair of tabs. */
const HEAD = sample.head as unknown as Payload;
const ROWS = unpackCards(sample.envelope.data).rows as Payload[];
const START = thresholdsFrom(HEAD)!;
const PARTS = sample.parts as unknown as Record<string, { tickers: Record<string, Payload> }>;
const detail = (c: Payload) => PARTS[String(c.detail_part)].tickers[String(c.ticker)];
const row = (ticker: string) => ROWS.find((c) => c.ticker === ticker)!;
type Setting = {
  thresholds: Record<string, number>;
  lists: Record<string, string[]>;
  tiles: string[];
  cards: Record<string, { points: string; signals: string[]; breakthrough: boolean; dilution: boolean }>;
};
type Card = {
  focus: string; earnings: string | null; metrics: string[]; provenance: string; warning: string | null; checks: string | null;
  hiring: { title: string; text: string } | null; verdict: string | null; institutional: string[][];
};
const SETTINGS = sample.expected.settings as unknown as Setting[];
const CARDS = sample.expected.cards as unknown as Record<string, Card>;
const CASES = SETTINGS.map((s) => [JSON.stringify(s.thresholds), s] as const);
const TICKERS = Object.keys(CARDS);

describe("the recount at the reader's thresholds is v1's", () => {
  it.each(CASES)('%s: points, signals, warnings, tiles and every tab', (_name, want) => {
    const at: Thresholds = { ...START, ...want.thresholds };
    const scores = ROWS.map((c) => score(c, at));
    ROWS.forEach((c, i) => {
      const card = want.cards[String(c.ticker)];
      expect(`${scores[i].points}/${scores[i].of}`, String(c.ticker)).toBe(card.points);
      expect(signalLines(scores[i], HEAD).map((l) => `${l.on ? '✓' : '✗'}${l.name}${l.count}`), String(c.ticker)).toEqual(card.signals);
      expect(scores[i].breakthrough).toBe(card.breakthrough);
      expect(flagsOf(c, detail(c), scores[i], at, HEAD).dilution !== null).toBe(card.dilution);
    });
    expect(scanTiles(HEAD, ROWS, scores).slice(1).map((t) => t.value)).toEqual(want.tiles);
    for (const [tabs, tickers] of Object.entries(want.lists)) {
      const [tier, points] = tabs.split(':').map(Number);
      expect(ROWS.filter((c, i) => tierPass(c, tier) && pointsPass(scores[i].points, points)).map((c) => c.ticker), tabs).toEqual(tickers);
    }
  });

  it("without the scan's thresholds a card keeps the scan's own points", () => {
    expect(ROWS.map((c) => score(c, null).points)).toEqual(ROWS.map((c) => score(c, START).points));
    expect(thresholdsFrom(null)).toBeNull();
    expect(thresholdsFrom({ thresholds: { rev_growth: 0.2 } })).toBeNull();
  });
});

describe("a card's texts are v1's", () => {
  it.each(TICKERS)('%s: industry line, filings, flags, hiring and the 13F table', (ticker) => {
    const c = row(ticker);
    const want = CARDS[ticker];
    const d = detail(c);
    const f = flagsOf(c, d, score(c, START), START, HEAD);
    const h = hiring(c);
    const inst = institutional(d);
    expect(focusLabel(c)).toBe(want.focus);
    expect(earningsText(c)).toBe(want.earnings);
    expect(filings(d)).toBe(want.provenance);
    expect([f.dilution, f.checks]).toEqual([want.warning, want.checks]);
    expect(h && { title: h.title, text: ['Hiring', h.value, h.change].filter(Boolean).join(' ') }).toEqual(want.hiring);
    expect(inst && `Institutional (${inst.title}) ${inst.verdict}`).toBe(want.verdict);
    expect(inst?.rows ?? []).toEqual(want.institutional);
  });

  it.each(TICKERS)('%s: the six metrics, a missing one as "—"', (ticker) => {
    const kinds: Array<[string, ColumnSpec['kind'], number?]> = [
      ['rev_growth', 'percent'], ['gross_margin', 'percent'], ['ps_ratio', 'number', 2], ['fcf', 'currency'], ['runway_years', 'number'], ['rd_intensity', 'percent'],
    ];
    const texts = kinds.map(([key, kind, precision]) => agText({ key, kind, precision, label: '' }, (row(ticker)[key] ?? null) as number | null));
    expect(texts).toEqual(CARDS[ticker].metrics.map((t) => (t === 'N/A' ? '—' : t)));
  });

  it('only a mega cap has a Hiring tile, and only when the store holds the counts', () => {
    expect(['NWND', 'FBKM', 'CNTS'].map((t) => hiring(row(t)) !== null)).toEqual([true, true, false]);
    const { hiring: _none, ...data } = sample.envelope.data;
    expect((unpackCards(data).rows as Payload[]).map(hiring)).toEqual(ROWS.map(() => null));
  });

  it('a Financial Services card says it is not comparable', () => {
    expect(flagsOf(row('LTWR'), null, score(row('LTWR'), START), START, HEAD)).toMatchObject({ notComparable: true, checks: null, dilution: null });
  });
});

describe('the rows', () => {
  const view = selectScreener(sample.envelope as unknown as Envelope, 0, AG_DATA)!;
  const body = view.panels[0].body as TableBody;
  const cell = (ticker: string, key: string) => {
    const column = body.columns.find((c) => c.key === key)!;
    const at = body.rows.find((r) => r.id === ticker)!;
    return drawn(column, at) ?? agText(column, at.cells[key]);
  };

  it('every card is one, in the order of the scan, the one of another shape too', () => {
    expect(body.rows.map((r) => r.id)).toEqual(['NWND', 'FBKM', 'ADVW', 'TLSP', 'CNTS', 'LTWR', 'WNGT', 'PRSW', 'GRPH']);
    expect(Object.keys(sample.envelope.data.odd)).toEqual(['6']);
    expect(cell('WNGT', 'total_points')).toBe('1/8');
  });

  it('print the points out of the rules counted, the tier, the price and the runway as v1', () => {
    expect(['total_points', 'tier', 'price', 'market_cap', 'runway_years', 'growth'].map((k) => cell('NWND', k))).toEqual(['8/8', 'Balanced', '$181.23', '$412.50B', 'self-funded', 'G 3/3']);
    expect(['tier', 'runway_years', 'momentum'].map((k) => cell('CNTS', k))).toEqual(['Strong', '6.4y', 'M 1/3']);
    expect(['tier', 'price', 'fcf', 'runway_years'].map((k) => cell('GRPH', k))).toEqual(['—', '—', '—', '—']);
  });

  it('carry the filter facts, and no rule sentence to the page', () => {
    expect(view.facts.cards.NWND).toMatchObject({ index: ['S&P 500', 'Nasdaq 100'], theme_ids: ['ai'], gics: ['Technology', 'Technology|Semiconductors'] });
    expect(JSON.stringify(view.rails.cards)).not.toContain('Gross margin ≥');
  });
});

describe('a saved choice', () => {
  const start = { ...START, tier: 0, points: 0 };

  it("keeps only what differs from the board's start, and only what the board has", () => {
    expect(ownChoice({ ...START, tier: 0, points: 0 }, start)).toBeNull();
    expect(ownChoice({ ...START, rev_growth: 0.35, fcf: 0, tier: 4 }, start)).toEqual({ rev_growth: 0.35, fcf: 0, tier: 4 });
    expect(cleanChoice({ rev_growth: 'x', fcf: 2, tier: 9, points: -1, other: 1 })).toEqual({});
  });

  it('is said in words', () => {
    expect(choiceText({ tier: 1, points: 2, runway: 3 })).toEqual(['Tier: Balanced', 'Points: 6-5', 'Own thresholds']);
    expect(choiceText({ tier: 4 })).toEqual(['Tier: ALL']);
  });

  it('a threshold reads as v1 writes it, and the track has its whole number', () => {
    expect([thresholdText('runway', 2.5), thresholdText('vol_ratio', 1.4), thresholdText('rev_growth', 0.55)]).toEqual(['2.5y', '1.4×', '55%']);
    expect(trackValue(SLIDERS[0], 0.55)).toBe(55);
  });
});

describe('the strip and the fold', () => {
  it("shows v1's eight tiles in v1's order; without a funnel the first is the universe", () => {
    const tiles = scanTiles(HEAD, ROWS, ROWS.map((c) => score(c, START)));
    expect(tiles.map((t) => t.label)).toEqual(['Scored', 'Balanced', 'Strong', '8-7 pts', '6-5 pts', '<5 pts', 'Themed', 'Technological Breakthrough']);
    expect(tiles[0]).toMatchObject({ value: '9', comparison: 'of 20 screened · 26 in universe' });
    expect(scanTiles({ ...HEAD, scored: null }, [], [])[0]).toEqual({ label: 'Scanned Universe', value: '20', comparison: 'all market caps' });
  });

  it('counts no breakthrough while the thresholds are not in', () => {
    const value = (head: Payload | null) => scanTiles(head, ROWS, ROWS.map((c) => score(c, thresholdsFrom(head)))).at(-1)!.value;
    expect([value(null), value({ ...HEAD, thresholds: {} }), value(HEAD)]).toEqual(['—', '—', String(ROWS.filter((c) => score(c, START).breakthrough).length)]);
  });

  it("says the QA line in v1's words, and nothing on a clean run", () => {
    expect(problems(HEAD)).toEqual(['QA: 2 ticker(s) could not be scored (KeyError x2); see the log.']);
    expect(problems({ ...HEAD, summary: {} })).toEqual([]);
    expect(problems({ ...HEAD, summary: {}, provider_health: { provider: 'yfinance', failed: 1, calls: 3 } })[0]).toContain('Data incomplete. 1 of 3 Yahoo Finance calls failed');
  });

  it('dates the sync and the prices, and the footer by the data', () => {
    expect(syncLine(HEAD)).toBe('Last sync: Wednesday, December 23, 2026 EOD · Prices: session 2026-12-22');
    expect(methodology(HEAD)).toHaveLength(11);
    const footer = agFooter({ shown: 5, total: 9, asof: '2026-12-22', nowMs: Date.parse('2026-12-23T12:00:00Z'), runId: 'sample0000ag' });
    expect(footer).toMatch(/^5 of 9 candidates · .* · as of 22 Dec · 1 day ago · build sample00 · /);
  });
});
