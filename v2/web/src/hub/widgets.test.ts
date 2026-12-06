import { describe, expect, it } from 'vitest';

import fixture from './widgets.fixture.json';
import { ALL_WIDGETS, PRICE_WIDGET, pricePartKey, TOP, topicOf, WIDGET_BOARDS, WIDGETS } from './widgets';

/** The widget slices of the Dashboard prototype (#1792), over real rows of the six live envelopes (the fixture
 * says which runs). The order a widget draws is the rule it names; a missing figure prints "—", never a zero. */
const DATA = fixture as unknown as Record<string, unknown>;

function widget(id: string) {
  const found = WIDGETS.find((item) => item.id === id);
  if (found === undefined) throw new Error(`no widget ${id}`);
  return found;
}

function ids(id: string, data: unknown = DATA[widget(id).board]) {
  return widget(id).select(data).rows.map((row) => row.id);
}

describe('the six widgets', () => {
  it('read six different boards, one widget each, so the hub makes six requests and not more', () => {
    expect(WIDGETS).toHaveLength(6);
    expect(WIDGET_BOARDS).toHaveLength(6);
  });

  it('give the skeleton its real columns from an empty board, without a row', () => {
    for (const item of WIDGETS) {
      const empty = item.select(null);
      expect(empty.columns.length).toBeGreaterThan(1);
      expect(empty.rows).toEqual([]);
    }
  });

  it('draw at most twelve rows (contract §7: 11-13 visible)', () => {
    const many = { rows: Array.from({ length: 40 }, (_, index) => ({ ticker: `T${index}`, rs_rating: index })) };
    expect(widget('swing-top').select(many).rows).toHaveLength(TOP);
  });
});

describe('each widget ranks by the figure it names', () => {
  it('Asymmetric Growth: most points first', () => {
    expect(ids('ag-top')[0]).toBe('ZS');
  });

  it('Asymmetric Growth: the packed payload (#1815) ranks the same as the cards it packs', () => {
    const cards = (DATA.module_asymmetric_growth as { cards: Record<string, unknown>[] }).cards;
    const keys = Object.keys(cards[0]);
    const packed = {
      schema: 2,
      keys,
      rows: cards.map((card, i) => (i === 1 ? null : keys.map((key) => card[key]))),
      odd: { '1': cards[1] },
    };
    expect(ids('ag-top', packed)).toEqual(ids('ag-top'));
  });

  it('Swing Potential: highest relative strength first, and the price carries 1D and 1W in percent', () => {
    const body = widget('swing-top').select(DATA.module_swing_potential);
    expect(body.rows.map((row) => row.id)).toEqual(['ETON', 'LIND', 'REPL']);
    const quote = body.rows[0].cells.quote as { price: number; d1: number; w1: number };
    expect(quote.price).toBe(72.16);
    // The board stores a fraction (0.069…); the cell prints percent.
    expect(quote.d1).toBeCloseTo(6.92, 2);
  });

  it('Fundamentals: highest Rule of 40 first', () => {
    expect(ids('fund-top')).toEqual(['PLTR', 'ETON', 'ARQT']);
  });

  it('Co-movement: tightest significant cluster first, and the catch-all left out', () => {
    expect(ids('comove-top')[0]).toBe('60:14');
    const groups = (DATA.module_comovement as { groups: Record<string, Record<string, unknown>> }).groups;
    const withCatchall = { groups: { ...groups, '60:14': { ...groups['60:14'], catchall: true } } };
    expect(ids('comove-top', withCatchall)).not.toContain('60:14');
  });

  it('SEC 13F: largest value held first, each figure read by its column name and not by position', () => {
    expect(ids('13f-value')).toEqual(['NVDA', 'AAPL', 'AMZN']);
    const row = widget('13f-value').select(DATA.module_sec_13f).rows[0];
    expect(row.cells.holders).toBe(6020);
    expect(row.cells.flow).toBeCloseTo(1.95, 2);
  });

  it('SEC 13F: prints net flow only where the board wrote a percent, never a share count as one', () => {
    const board = DATA.module_sec_13f as { cols: string[]; rows: unknown[][] };
    const at = board.cols.indexOf('netflow');
    const row = structuredClone(board.rows[0]);
    (row[3] as unknown[])[at] = ['359.78M', 359781262.0, 'pos', 'as of 2026 Q2'];
    expect(widget('13f-value').select({ ...board, rows: [row] }).rows[0].cells.flow).toBeNull();
  });

  it('Relatedness: counts companies per coarse theme, and a missing market cap adds nothing', () => {
    const body = widget('rel-themes').select(DATA.module_relatedness);
    expect(body.rows).toHaveLength(4);
    const media = body.rows.find((row) => row.id === 'Technology Media and Telecom');
    expect(media?.cells.count).toBe(1);
    expect(media?.cells.mcap).toBe(0);
  });

  it('Relatedness: reads the counted themes of its part the same as the companies of the whole board', () => {
    const part = { themes: [{ theme: 'Healthcare', count: 953, mcap: 7.9e12 }, { theme: 'Banks', count: 379, mcap: null }] };
    const body = widget('rel-themes').select(part);
    expect(body.rows.map((row) => row.id)).toEqual(['Healthcare', 'Banks']);
    expect(body.rows[1].cells.mcap).toBe(0);
  });

  it('sinks a row whose ranking figure is missing, rather than reading it as zero', () => {
    const data = { rows: [{ ticker: 'NONE', ro40: null }, { ticker: 'NEG', ro40: -5 }] };
    expect(ids('fund-top', data)).toEqual(['NEG', 'NONE']);
  });
});

/** #1762: the price history reads one part of the Swing board, `close-<ticker>`, and draws its columns as they are.
 * The values are AAPL's real split-basis closes of 2-4 Dec 2026 (6 Dec weekly copy of the prices store). */
describe('the price-history widget', () => {
  const part = { ticker: 'AAPL', t: [1796169600, 1796256000, 1796342400], c: [350.95, 346.85, 345.87] };

  it('asks the hub for one part of the Swing board, so the seven widgets make seven requests', () => {
    expect(topicOf(PRICE_WIDGET)).toBe('module_swing_potential/part/close-aapl');
    expect(new Set(ALL_WIDGETS.map(topicOf)).size).toBe(7);
  });

  it('spells the part key as the producer does', () => {
    expect(pricePartKey('BRK.B')).toBe('close-brk-b');
  });

  it('draws a time chart from the part columns, named by the ticker', () => {
    const body = PRICE_WIDGET.select(part);
    expect(body.xKind).toBe('time');
    expect(body.t).toEqual(part.t);
    expect(body.series).toEqual([{ name: 'AAPL close', c: part.c }]);
  });

  it('gives an empty chart, not an error, before the part is in', () => {
    const body = PRICE_WIDGET.select(null);
    expect(body.t).toEqual([]);
    expect(body.series[0]).toMatchObject({ c: [] });
  });
});
