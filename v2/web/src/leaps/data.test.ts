import { describe, expect, it } from 'vitest';

import { ANY, columnsOf, HOME, listed, placeFrom, placeToSearch, placeToView, sortOf, whyOf, type Contract, type Place, type Session } from './data';
import sample from './leaps.sample.json';

const d = sample.newest as Session;
const uw = sample.uw as Session;
const LISTS = [{ id: 'core', tickers: ['AAPL', 'SPY'] }];
const at = (to: Partial<Place>, s = d) => listed(s, { ...HOME, ...to }, LISTS);
const strip = (to: Partial<Place>, s = d) => at(to, s).strip.map((c) => `${c.n} ${c.label}`);

describe('which rows (LE3)', () => {
  it('a search that finds nothing in the picked group moves to the group that has it', () => {
    expect(at({ product: 'stocks', query: 'SPY' })).toMatchObject({ product: 'etfs', moved: true });
    expect(at({ product: null, query: 'SPY' })).toMatchObject({ product: 'etfs', moved: true });
    expect(at({ product: 'etfs', query: 'SPY' }).moved).toBe(false);
    expect(at({ product: 'stocks', query: 'ZZZ' })).toMatchObject({ product: 'stocks', moved: false });
    // Without a search an empty group stays: its choice was pressed.
    expect(at({ product: 'index', list: 'core' }).product).toBe('index');
  });

  it('hides a leveraged fund until it is switched on or searched for', () => {
    const names = (to: Partial<Place>) => new Set(at({ product: 'etfs', ...to }).rows.map((r) => r.t));
    expect(names({})).toEqual(new Set(['SPY']));
    expect(names({ leveraged: true })).toEqual(new Set(['SPY', 'TQQQ']));
    expect(names({ query: 'TQ' })).toEqual(new Set(['TQQQ']));
  });

  it('opens on the first group that has a contract', () => {
    const only = { ...d, rows: d.rows.filter((r) => r.prod === 'index') };
    expect(at({}).product).toBe('stocks');
    expect(at({}, only).product).toBe('index');
  });

  it('the group counts follow the side, the list and the view: names are counted once', () => {
    expect(at({}).counts).toEqual({ stocks: 8, etfs: 2, index: 2 });
    expect(at({ side: 'P' }).counts).toEqual({ stocks: 3, etfs: 1, index: 1 });
    expect(at({ list: 'core' }).counts).toEqual({ stocks: 3, etfs: 2, index: 0 });
    expect(at({ list: ANY }).counts).toEqual(at({ list: 'core' }).counts);
    expect(at({ tab: 'Names' }).counts).toEqual({ stocks: 3, etfs: 1, index: 2 });
  });
});

describe('the count strip and the empty sentences (LE5, LE7)', () => {
  it('counts the rows listed; waiting is said only where one waits, and stale or missing is a warning', () => {
    expect(strip({})).toEqual(['8 contracts', '3 names', '5 matched', '1 waiting for open interest', '2 stale or missing']);
    expect(at({}).strip.at(-1)?.warn).toBe(true);
    expect(strip({ product: 'index' })).toEqual(['2 contracts', '2 names', '2 matched', '0 stale or missing']);
    expect(at({ product: 'index' }).strip.at(-1)?.warn).toBe(false);
    expect(strip({ tab: 'Prints', floor: 100_000 }, uw)).toEqual(['3 prints', '2 names']);
    expect(strip({ tab: 'Prints' }, uw)).toEqual(['2 prints', '2 names']);
  });

  it('a contract without open interest that day has its own count and reason, and no warning (#3063)', () => {
    const none = { ...d, rows: (d.rows as Contract[]).map((r) => (r.st === 'stale' ? { ...r, oi: null } : r)) };
    expect(strip({}, none).slice(-3)).toEqual(['1 waiting for open interest', '1 without open interest that day', '1 stale or missing']);
    const why = whyOf(none.rows.find((r) => r.st === 'stale') as Contract, none.source);
    expect(why).toEqual({ short: 'No open interest that day', long: 'No open interest for this day from the provider, so no share is shown.', warn: false });
  });

  it('says why a list is empty, as v1 does', () => {
    expect(at({ query: 'ZZZ' }).empty).toBe('Nothing matches the search or the list in this group.');
    expect(at({ product: 'index', list: 'core' }).empty).toBe('Nothing matches the search or the list in this group.');
    expect(at({ product: 'index' }, uw).empty).toBe('No contract in this group for this session.');
    expect(at({ tab: 'Prints' }).empty).toContain('end with its last session (30 Nov 2026)');
    expect(at({ tab: 'Prints', product: 'index' }, uw).empty).toBe('No print this large in this group for this session.');
    expect(at({ tab: 'Prints' }, { ...uw, prints: [] }).empty).toBe('No prints are stored for this session.'); // #3063
    expect(at({}).empty).toBeNull();
  });
});

describe('the columns and their sort', () => {
  it('the premium and the side split stand only on a session that has them', () => {
    expect(columnsOf(uw, 'Contracts').map((c) => c.label)).toEqual(['Contract', 'Premium', 'Opened share', 'Volume', 'Open interest', 'At ask', 'At bid', 'Multi-leg', 'Flags']);
    expect(columnsOf(d, 'Names').map((c) => c.key)).not.toContain('prem');
    expect(columnsOf(uw, 'Names').map((c) => c.key)).toContain('prem');
    expect(columnsOf(d, 'Contracts').map((c) => c.label)).toEqual(['Contract', 'Opened share', 'Volume', 'Open interest', 'Flags']);
  });

  it('nothing is ranked by the opened share before it is collected and tested', () => {
    const by = { key: 'share', direction: 'desc' } as const;
    expect(sortOf(d, 'Contracts', by).key).toBe('vol');
    expect(sortOf({ ...d, collecting: false }, 'Contracts', by).key).toBe('vol');
    expect(sortOf({ ...d, collecting: false, tested: true }, 'Contracts', by)).toEqual(by);
    // A session without premiums cannot rank by them.
    expect(sortOf(d, 'Contracts', { key: 'prem', direction: 'desc' }).key).toBe('vol');
    expect(sortOf(uw, 'Contracts', null).key).toBe('prem');
  });
});

describe('what the address and a saved view keep', () => {
  it('gives back what it was given, and leaves what does not fit at its default', () => {
    const place: Place = { tab: 'Prints', product: 'etfs', side: 'P', leveraged: true, list: ANY, floor: 1_000_000, query: 'SPY' };
    const q = new URLSearchParams();
    placeToSearch(place, q);
    expect(placeFrom((key) => q.get(key))).toEqual(place);
    expect(placeFrom((key) => placeToView(place)[key])).toEqual(place);
    placeToSearch(HOME, q);
    expect(q.toString()).toBe('');
    expect(Object.values(placeToView(HOME))).not.toContain(null);
    expect(placeFrom((key) => ({ tab: 'x', product: 'y', side: 'z', list: 'a/b', floor: '-1' })[key])).toEqual(HOME);
  });
});

it('the sample has one row of every state', () => {
  const states = new Set((d.rows as Contract[]).map((r) => (r.st !== 'matched' ? r.st : r.next === null ? 'unread' : r.share === null ? 'noshare' : 'share')));
  expect([...states].sort()).toEqual(['missing', 'noshare', 'pending', 'share', 'stale', 'unread']);
});
