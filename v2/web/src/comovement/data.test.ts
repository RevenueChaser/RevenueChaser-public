import { describe, expect, it } from 'vitest';

import { defaults, type FilterState } from '../screener/filters';
import {
  barWidth, betaWarning, catchText, CATCH_TAIL, chipsOf, cleanSetting, composition, countText, findList, foundText, isResidual, joined, levelFrom,
  levelOf, looseText, LOOSE_NOTE, marked, moveAgainst, movesWith, moveText, nameLines, narrows, noiseText, NO_MATCH, onlyFrom, oosText, partKey, passes,
  plural, pressed, rText, searchWith, segmentText, settingFrom, settingWords, stability, tickAt, unpack, variantRoute, whyText,
  type CoData, type Group, type Head, type Name,
} from './data';
import sample from './comovement.sample.json';

/** Co-movement against v1's own page: `comovement.sample.json` `v1` is what that page printed for the same invented runs,
 * at every level and under the filters named there. */
type Card = {
  label: string; n: string; match: string | null; tight: boolean; segs: string[]; panels: string[][]; bar: string; tick: string | null;
  stats: string[][]; chips: string[]; more: string | null; foot: string[];
};
type Quiet = { quiet: string; note: string; more: string; chips: string[] };
type State = { cut: string; filter: string; only: boolean; count: string; warn: string | null; oos: string | null; empty: string | null; cards: number[] };
type V1 = { states: State[]; cards: Array<Card | Quiet>; finds: Record<string, [string, string]>; names?: Record<string, string[]>; levels: string[] };

const NOW = new Date(sample.now);
const RUNS = sample.runs as unknown as Record<string, CoData & { head: Head }>;
const V1S = sample.v1 as unknown as Record<string, V1>;
const F = Object.fromEntries(
  Object.entries(sample.filters).map(([k, patch]) => [k, { ...defaults(), ...patch } as FilterState]),
);
const passOf = (state: FilterState) => (narrows(state) ? (row: Name) => passes(row, state, NOW) : null);

/** A group as v1's card says it, from the board's own functions. */
function cardOf(g: Group, head: Head, state: FilterState, only: boolean): Card {
  const residual = isResidual(head);
  const pass = passOf(state);
  const held = stability(g.persist, head.lock_reason !== null);
  const chips = chipsOf(g, pass, only);
  return {
    label: g.label,
    n: plural(g.members.length, 'name'),
    match: pass === null ? null : `${g.members.filter((m) => pass(m.row)).length} of ${g.members.length} match filters`,
    tight: residual && g.mean !== null && g.mean >= head.tight_r,
    segs: composition(g.members).map(segmentText),
    panels: composition(g.members).map((s) => [s.title, ...s.industries.map((i) => `${i.name} · ${i.rows.length}: ${i.rows.map((r) => `${r.ticker} ${r.name}`).join(', ')}`)]),
    bar: `${barWidth(g.mean)}%`,
    tick: residual && g.noise !== null ? `${tickAt(g.noise)}%` : null,
    stats: [
      ['Tightness', `${rText(g)} | ${noiseText(g, residual)}`],
      ...(residual && g.catchPct !== null ? [['Catch-all', catchText(g) + CATCH_TAIL]] : []),
      ...(residual ? [['Stability', [held.badge, held.text].filter(Boolean).join(' ')]] : []),
      ...(g.last === null ? [] : [[`Last ${head.setting.horizon}d`, `${moveText(g.last)} ${moveAgainst(head)}`]]),
    ],
    chips: chips.map((m) => [m.row.ticker, joined(m, g, residual) && 'fringe', m.dim && 'dim', marked(m.row, state, NOW) && 'earn'].filter(Boolean).join(' ')),
    more: chips.length > 18 ? `show all ${chips.length} names` : null,
    foot: [
      `${residual && g.catchPct !== null ? '' : 'Dashed = joined since a quarter ago'}${state.earn === 'any' ? '' : ' · amber dot = earnings in the chosen week'}`.trim(),
      ...(pass === null ? [] : ['Numbers are for the whole group']),
    ],
  };
}

const CASES = Object.entries(V1S).flatMap(([run, v1]) =>
  (v1.states ?? []).map((s) => [`${run}, level ${s.cut}, filter ${s.filter}${s.only ? ', only matching' : ''}`, run, s] as const));

describe("the board says what v1's page says", () => {
  it.each(CASES)('%s: the count, the warning, the line under the filters and every card', (_, run, state) => {
    const { head } = RUNS[run];
    const residual = isResidual(head);
    const filters = F[state.filter];
    const level = levelOf(unpack(RUNS[run]), state.cut, residual, passOf(filters));
    expect(countText(level)).toBe(state.count);
    expect(betaWarning(level.shown, residual, head.beta_share)).toBe(state.warn);
    expect(oosText(head, state.cut)).toBe(state.oos);
    expect(level.groups === 0 ? NO_MATCH : null).toBe(state.empty);
    const quiet = {
      quiet: looseText(level.loose.length, head.etf_used), note: LOOSE_NOTE, more: `show all ${level.loose.length} members`,
      chips: level.loose.map((m) => m.row.ticker),
    };
    const drawn = [...level.shown.map((g) => cardOf(g, head, filters, state.only)), ...(level.loose.length > 0 ? [quiet] : [])];
    expect(drawn).toEqual(state.cards.map((at) => V1S[run].cards[at]));
  });

  it('finds a name with its group and the names it moves with', () => {
    for (const run of ['residual', 'raw', 'short']) {
      const { head } = RUNS[run];
      const board = unpack(RUNS[run]);
      const cut = head.cuts[1];
      for (const [ticker, [text, co]] of Object.entries(V1S[run].finds)) {
        const group = board.groups.find((g) => g.cut === cut && g.members.some((m) => m.row.ticker === ticker))!;
        const row = board.names.find((n) => n.ticker === ticker)!;
        expect([foundText(row, group, head.cut_words[1]), movesWith(board, ticker, head)]).toEqual([text, co]);
      }
    }
  });

  it("says each name's tooltip", () => {
    const board = unpack(RUNS.residual);
    const themes = RUNS.residual.head.filters?.themes;
    const members = board.groups.filter((g) => g.cut === RUNS.residual.head.cuts[1]).flatMap((g) => g.members);
    const said = Object.fromEntries(members.map((m) => [m.row.ticker + (m.core === false ? '*' : ''), nameLines(m, themes, NOW)]));
    expect(said).toEqual(V1S.residual.names);
  });
});

describe('the rules v1 keeps in its script', () => {
  const group = (id: string, n: number, more: Partial<Group> = {}): Group => ({
    id, cut: '1', label: id, mean: 0.4, noise: null, persist: null, noShared: false, last: null, catchPct: null,
    members: Array.from({ length: n }, (_, i) => ({ row: { ticker: `${id}${i}`, name: '', sector: '', industry: '' } as Name, core: true })), ...more,
  });

  it('warns above forty percent, not at it', () => {
    expect(betaWarning([group('a', 4), group('b', 3), group('c', 3)], false, 0.4)).toBeNull();
    expect(betaWarning([group('a', 5), group('b', 4), group('c', 3)], false, 0.4)).toContain('a holds 5 of 12 names (42%)');
    expect(betaWarning([group('a', 9)], true, 0.4)).toBeNull();
  });

  it('explains a name that was earned and a number that was not', () => {
    expect(whyText('Gold 67%, ×9.0')).toBe('Named Gold 67%, ×9.0: the share and ×lift in the name are against all grouped names at this level (BH q < 0.01).');
    expect(whyText('Cluster 3')).toContain('keeps a neutral number');
  });

  it('lists the passing names under Find and counts the hidden ones', () => {
    const board = unpack(RUNS.residual);
    const cut = RUNS.residual.head.cuts[0];
    const gold = passOf(F.semis);
    expect(findList(board, cut, gold, '').suggestions.map((s) => s.id)).toEqual(['FBKM', 'LTWR', 'NWND']);
    expect(findList(board, cut, gold, 'gold')).toEqual({ suggestions: [], foot: ['No matches', '1 more match but are hidden by your filters'] });
    expect(findList(board, cut, null, 'prsw').suggestions[0]).toEqual({ id: 'PRSW', label: 'PRSW', detail: 'Proseware Gold · Gold Miners 67%, ×9.0' });
  });
});

describe('the four settings', () => {
  const start = { view: 'stock', benchmark: 'spy', horizon: 5, window: 252 };

  it('go to the address and back, and into the part key and the route', () => {
    const search = searchWith('?view=board&board=module_comovement&sort=n&dir=asc', { setting: start, level: 2, only: true });
    expect(settingFrom(search)).toEqual(start);
    expect([levelFrom(search), onlyFrom(search), new URLSearchParams(search).get('sort')]).toEqual([2, true, 'n']);
    expect(searchWith(search, { setting: null })).toBe('?view=board&board=module_comovement&sort=n&dir=asc&level=2&only=1');
    expect(searchWith(search, { setting: null, level: 0, only: false })).toBe('?view=board&board=module_comovement&sort=n&dir=asc');
    expect(partKey(start)).toBe('co-v-stock-spy-5-252');
    expect(variantRoute(start)).toBe('module_comovement/variant/stock/spy/5/252');
  });

  it.each([null, {}, { ...start, view: '../x' }, { ...start, horizon: 1.5 }, { ...start, window: -1 }, { ...start, benchmark: 'SPY' }])(
    'refuses %j', (raw) => expect(cleanSetting(raw)).toBeNull(),
  );

  it('a press changes one of them, and a short window takes the horizon back to one day', () => {
    expect(pressed(start, 'market', 'off', 126)).toEqual({ ...start, benchmark: 'off' });
    expect(pressed(start, 'view', 'etf', 126)).toEqual({ ...start, view: 'etf' });
    expect(pressed(start, 'window', '126', 126)).toEqual({ ...start, window: 126 });
    expect(pressed(start, 'window', '42', 126)).toEqual({ ...start, horizon: 1, window: 42 });
  });

  it("says a setting in the controls' words", () => {
    expect(settingWords(start, RUNS.residual.head.controls)).toBe('Stocks · S&P 500 SPY · 5d · 1y');
  });
});
