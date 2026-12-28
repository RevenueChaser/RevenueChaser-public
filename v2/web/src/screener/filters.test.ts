import { describe, expect, it } from 'vitest';

import type { Envelope } from '../board/envelope';
import sample from './fundamentals.sample.json';
import {
  barFilters,
  childrenOf,
  defaults as blank,
  earnKey,
  facetCounts,
  filtersFrom,
  gicsKeys,
  gicsNodes,
  passAll,
  passEarnings,
  passGics,
  passIndex,
  passMc,
  passRules,
  passSearch,
  passTheme,
  pathTo,
  scopeSentence,
  themeNodes,
  without,
  type EarnKey,
  type FilterRow,
  type FilterState,
} from './filters';
import { factOf, FUND_DATA, FUND_RULES } from './fundSelect';
import { selectScreener } from './select';

/** Fundamentals plan step 4: v1's filter semantics (`core/static/rc_filters.js` `makeCore`, and the v1 page's rule
 * chips and search in `module_fundamentals/report.py`), one case table per filter and one for their AND. */
const VIEW = selectScreener(sample as unknown as Envelope, Date.parse('2026-12-10T12:00:00Z'), FUND_DATA)!;
const FACTS = Object.values(VIEW.facts['quality-growth']);
const NOW = new Date(2026, 11, 10, 12); // a Thursday; its week starts Monday 7 Dec

const defaults = () => blank(FUND_RULES);
function state(patch: Partial<FilterState>): FilterState {
  return { ...defaults(), ...patch };
}
function kept(test: (r: FilterRow) => boolean): string[] {
  return FACTS.filter(test).map((r) => r.ticker);
}
const ALL = ['NVDA', 'MSFT', 'AAPL', 'META', 'TSM', 'COST', 'ANET', 'LLY', 'ADBE', 'SNOW'];
const BARE: FilterRow = {
  ticker: 'ZZZ',
  name: 'Bare Co',
  index: [],
  market_cap: null,
  theme_ids: [],
  earnings_date: null,
  rules: { rule_of_40: 'unknown', quality: 'unknown', momentum: 'unknown' },
};

describe('the facts the worker builds', () => {
  it('one per row of the open tab, by ticker', () => {
    expect(FACTS.map((r) => r.ticker)).toEqual(ALL);
    expect(Object.keys(VIEW.facts.turnaround)).toHaveLength(2);
  });

  it('a row with no gates is unknown on every rule', () => {
    expect(factOf({ ticker: 'X' }).rules).toEqual({ rule_of_40: 'unknown', quality: 'unknown', momentum: 'unknown' });
  });
});

describe('Rules: a row passes every ticked rule; an unknown is not a pass', () => {
  it.each([
    [{}, ALL],
    [{ rule_of_40: true }, ['NVDA', 'MSFT', 'META', 'TSM', 'ANET', 'LLY', 'ADBE']],
    [{ quality: true }, ['NVDA', 'MSFT', 'AAPL', 'META', 'TSM', 'ANET', 'LLY', 'ADBE']],
    [{ momentum: true }, ['NVDA', 'MSFT', 'TSM', 'COST', 'ANET', 'LLY']],
    [{ rule_of_40: true, quality: true, momentum: true }, ['NVDA', 'MSFT', 'TSM', 'ANET', 'LLY']],
  ])('%j', (ticked, expected) => {
    const F = state({ rules: { ...defaults().rules, ...ticked } });
    expect(kept((r) => passRules(r, F))).toEqual(expected);
  });
});

describe('Index', () => {
  it.each([
    ['all', ALL],
    ['S&P 500', ['NVDA', 'MSFT', 'AAPL', 'META', 'COST', 'ANET', 'LLY', 'ADBE']],
    ['Nasdaq Composite', ['NVDA', 'MSFT', 'AAPL', 'META', 'COST', 'ADBE']],
    ['Dow Jones', []],
  ])('%s', (index, expected) => {
    expect(kept((r) => passIndex(r, state({ index })))).toEqual(expected);
  });
});

describe('Market cap: buckets OR-ed, a range min ≤ cap < max, both must hold; no cap fails any of them', () => {
  it.each([
    [{ b: [], min: null, max: null }, ALL],
    [{ b: ['mega'], min: null, max: null }, ['NVDA', 'MSFT', 'AAPL', 'META', 'TSM', 'COST', 'LLY']],
    [{ b: ['large'], min: null, max: null }, ['ANET', 'ADBE', 'SNOW']],
    [{ b: ['micro', 'small', 'mid'], min: null, max: null }, []],
    [{ b: [], min: 150e9, max: 500e9 }, ['COST', 'ANET']],
    [{ b: [], min: null, max: 400e9 }, ['ANET', 'ADBE', 'SNOW']],
    [{ b: [], min: 50e6, max: 5e9 }, []],
    [{ b: ['large'], min: 150e9, max: null }, ['ANET']],
  ])('%j', (mc, expected) => {
    expect(kept((r) => passMc(r, state({ mc: mc as FilterState['mc'] })))).toEqual(expected);
  });

  it('a row without a cap passes only when no size is asked for', () => {
    expect(passMc(BARE, defaults())).toBe(true);
    expect(passMc(BARE, state({ mc: { b: ['micro'], min: null, max: null } }))).toBe(false);
    expect(passMc(BARE, state({ mc: { b: [], min: 0, max: null } }))).toBe(false);
  });
});

describe('Sector: a pick keeps every name under it', () => {
  it.each([
    ['Technology', ['NVDA', 'MSFT', 'AAPL', 'TSM', 'ANET', 'ADBE', 'SNOW']],
    ['Technology›Software & Services', ['MSFT', 'ADBE']],
    ['Technology›Software & Services›451030›45103020', ['MSFT', 'ADBE']],
    ['Healthcare', ['LLY']],
    ['Energy', []],
  ])('%s', (key, expected) => {
    expect(kept((r) => passGics(r, state({ gics: { key, label: key, level: 1 } })))).toEqual(expected);
  });

  it('no path falls back to sector › industry, and to Unclassified', () => {
    expect(gicsKeys({ sector: 'Technology', industry: '' })).toEqual(['Technology']);
    expect(gicsKeys({ sector: 'Energy', industry: 'Oil' })).toEqual(['Energy', 'Energy›Oil']);
    expect(gicsKeys({})).toEqual(['Unclassified']);
  });

  it('the cascade: roots sorted with Unclassified last, a path from the root down', () => {
    const tree = gicsNodes([...FACTS, BARE]);
    expect(childrenOf(tree, '')).toEqual(['Communication Services', 'Consumer Defensive', 'Healthcare', 'Technology', 'Unclassified']);
    expect(pathTo(tree, 'Technology›Software & Services›451030')).toEqual([
      'Technology',
      'Technology›Software & Services',
      'Technology›Software & Services›451030',
    ]);
  });
});

describe('Theme: a theme id, or Unthemed for a row with none', () => {
  it.each([
    ['t1', ['NVDA', 'TSM']],
    ['t2', ['MSFT', 'META', 'ADBE']],
    ['__none__', ['COST', 'LLY', 'SNOW']],
    ['t9', []],
  ])('%s', (key, expected) => {
    expect(kept((r) => passTheme(r, state({ theme: { key, label: key, level: 1 } })))).toEqual(expected);
  });

  it('the catalog tree: a parent outside the catalog makes a root', () => {
    const tree = themeNodes({ t1: { label: 'Chips', level: 'coarse' }, t1a: { label: 'GPUs', level: 'medium', parent: 't1' }, t5: { label: 'Lost', level: 'fine', parent: 'gone' } });
    expect(tree.t1a).toEqual({ label: 'GPUs', level: 2, parent: 't1' });
    expect(tree.t5.parent).toBe('');
  });
});

describe('Earnings: calendar weeks from this Monday', () => {
  it.each([
    ['any', ALL],
    ['0', ['NVDA', 'ADBE']],
    ['1', ['MSFT', 'LLY']],
    ['2', ['TSM']],
    ['3', ['COST']],
    ['4', ['AAPL', 'ANET']],
    ['unknown', ['SNOW']],
  ])('%s', (earn, expected) => {
    expect(kept((r) => passEarnings(r, state({ earn: earn as EarnKey }), NOW))).toEqual(expected);
  });

  it('a date before this week is past and passes only "any"', () => {
    const meta = FACTS.find((r) => r.ticker === 'META')!;
    expect(earnKey(meta, NOW)).toBe('past');
  });

  it('mark mode keeps every row unless Filter is ticked', () => {
    expect(kept((r) => passEarnings(r, state({ earn: '0' }), NOW, 'mark')).length).toBe(10);
    expect(kept((r) => passEarnings(r, state({ earn: '0', earnFilter: true }), NOW, 'mark'))).toEqual(['NVDA', 'ADBE']);
  });
});

describe('Search: ticker or company, case ignored', () => {
  it.each([
    ['', ALL],
    ['   ', ALL],
    ['nv', ['NVDA']],
    ['SOFT', ['MSFT']],
    ['semiconductor', ['TSM']],
    ['zzz', []],
  ])('%j', (q, expected) => {
    expect(kept((r) => passSearch(r, q))).toEqual(expected);
  });
});

it('a search for a share class that has no row of its own finds the company (#3053)', () => {
  const berkshire = { ...BARE, ticker: 'BRK-A', name: 'Berkshire Hathaway', also: ['BRK-B'] };
  expect(['brk-b', 'BRK-A', 'hathaway', 'BRK-C'].map((q) => passSearch(berkshire, q))).toEqual([true, true, true, false]);
});

describe('every filter at once is their AND', () => {
  const base = state({
    rules: { rule_of_40: false, quality: true, momentum: false },
    index: 'S&P 500',
    mc: { b: ['mega'], min: null, max: null },
    gics: { key: 'Technology', label: 'Technology', level: 1 },
  });
  it.each([
    [{}, ['NVDA', 'MSFT', 'AAPL']],
    [{ theme: { key: 't1', label: 'Chips', level: 1 } }, ['NVDA']],
    [{ theme: { key: 't1', label: 'Chips', level: 1 }, earn: '0' }, ['NVDA']],
    [{ theme: { key: 't1', label: 'Chips', level: 1 }, earn: '1' }, []],
    [{ q: 'apple' }, ['AAPL']],
    [{ index: 'all', q: 'semi' }, ['TSM']],
  ])('%j', (patch, expected) => {
    const F: FilterState = { ...base, ...(patch as Partial<FilterState>) };
    expect(kept((r) => passAll(r, F, NOW))).toEqual(expected);
  });

  it('defaults keep every row', () => {
    expect(kept((r) => passAll(r, defaults(), NOW))).toEqual(ALL);
  });
});

describe('the words on the bar', () => {
  it('opens with the scope, and leaves the universe out without the head part', () => {
    expect(scopeSentence(555, 6123)).toBe('555 candidates of the 6,123-name universe');
    expect(scopeSentence(555, null)).toBe('555 candidates');
  });

  it('names each filter in v1 order, none on at open', () => {
    const bar = barFilters(defaults(), {}, NOW, FUND_RULES);
    expect(bar.map((f) => f.label)).toEqual(['Rules', 'Index', 'Market cap', 'Sector', 'Theme (10-K)', 'Earnings', 'Search']);
    expect(bar.filter((f) => f.on)).toEqual([]);
    const on = barFilters(
      state({ rules: { rule_of_40: true, quality: true, momentum: false }, index: 'Nasdaq Composite', mc: { b: ['mega'], min: 50e6, max: null } }),
      { index_labels: { 'Nasdaq Composite': 'Nasdaq-listed' } },
      NOW,
      FUND_RULES,
    );
    expect(on.filter((f) => f.on).map((f) => f.value)).toEqual(['Rule of 40 + Quality', 'Nasdaq-listed', 'Mega + $50M–∞']);
  });

  it('explains each filter in its (i) text, as v1', () => {
    const about = Object.fromEntries(barFilters(defaults(), { floor_mc: 3e8, earnings_mode: 'mark' }, NOW).map((f) => [f.id, f.about ?? '']));
    expect(about.index).toContain("read from the index funds' daily holdings files");
    expect(about.mc).toContain('This board only covers names of $300M and up');
    expect(about.gics).toContain('sector → industry group → industry → sub-industry');
    expect(about.theme).toContain("from each company's 10-K business description");
    expect(about.earnings).toContain('On this board it marks matching names');
  });

  it('a payload scored before v6 has no Rules control, only its notice (v1 `rules_row`)', () => {
    expect(barFilters(defaults(), {}, NOW, null).map((f) => f.id)).toEqual(['index', 'mc', 'gics', 'theme', 'earnings', 'search']);
  });
});

describe('one filter taken off', () => {
  const F = state({ index: 'S&P 500', gics: { key: 'Technology', label: 'Technology', level: 1 }, mc: { b: ['mega'], min: 1, max: 2 }, earn: '0', q: 'nv' });
  it.each([
    ['index', { index: 'all' }],
    ['gics', { gics: null }],
    ['mc', { mc: { b: [], min: null, max: null } }],
    ['earnings', { earn: 'any' }],
    ['search', { q: '' }],
  ])('%s, and the others stay', (id, expected) => {
    expect(without(F, id)).toEqual({ ...F, ...expected });
  });

  it('rules: none ticked', () => {
    expect(without(state({ rules: { rule_of_40: true, quality: true, momentum: false } }), 'rules').rules).toEqual({ rule_of_40: false, quality: false, momentum: false });
  });
});

describe("the counts beside each choice: this board's names that pass the other filters", () => {
  const counts = (id: string, patch: Partial<FilterState> = {}, meta = {}) => {
    const base = without(state(patch), id);
    return facetCounts(id, FACTS.filter((r) => passAll(r, base, NOW)), meta, NOW);
  };

  it('an index, its family counted once per name, its own pick left out', () => {
    const got = counts('index', { index: 'S&P 500' });
    expect([got.all, got['S&P 500'], got['family:S&P']]).toEqual([10, 8, 8]);
  });

  it('a size, a sector at every level, a theme and Unthemed, a week', () => {
    expect(counts('mc')).toMatchObject({ mega: 7, large: 3 });
    expect(counts('gics')).toMatchObject({ Technology: 7, 'Technology›Software & Services': 2, Healthcare: 1 });
    expect(counts('theme')).toMatchObject({ t1: 2, t2: 3, __none__: 3 });
    expect(counts('earnings')).toMatchObject({ '0': 2, '1': 2, unknown: 1 });
  });

  it('the other filters narrow them', () => {
    expect(counts('mc', { gics: { key: 'Technology', label: 'Technology', level: 1 } })).toMatchObject({ all: 7, mega: 4, large: 3 });
  });
});

it('a kept size that is no size here is dropped, not a filter that hides every row', () => {
  expect(filtersFrom({ mc: { b: ['huge', 'mega'], min: null, max: null } }).mc.b).toEqual(['mega']);
});
