import { expect, it } from 'vitest';

import type { Cell, Name, Page } from './data';
import file from './earnings.sample.json';
import { leadOf, plainCell, plainPage, told, underLead } from './words';

const raw = (file as unknown as { page: Page }).page;
const plain = plainPage(raw);
const rowsOf = (page: Page): Name[] => (page.sections ?? []).flatMap((s) => s.rows);

it('no code name and no bare month/day is left in a cell, a tile, a heading or a tier (#3266)', () => {
  const said = rowsOf(plain).flatMap((n) => [...Object.values(n.cells).flatMap((c) => [c.t, c.sub, c.line?.at, c.line?.to]), ...n.card.tiles.map((t) => t.value)]);
  const texts = [...said, ...(plain.sections ?? []).map((s) => s.title), ...(plain.columns ?? []).map((c) => c.label)].filter((t) => t !== undefined);
  expect(texts.length).toBeGreaterThan(100);
  expect(texts.filter((t) => /[A-Z]+_[A-Z]+|\b\d\d\/\d\d\b/.test(t))).toEqual([]);
});

it('the rows keep their order and every value a column sorts by', () => {
  const kept = (page: Page) => rowsOf(page).map((n) => [n.ticker, n.sort]);
  expect(kept(plain)).toEqual(kept(raw));
});

it.each<[string, Cell, Partial<Cell>]>([
  ['datetime', { t: '12/24 AM' }, { t: '24 Dec, before open' }],
  ['datetime', { t: '12/24 PM unconfirmed' }, { t: '24 Dec, after close, unconfirmed' }],
  ['datetime', { t: '12/09 —' }, { t: '9 Dec, time unknown' }],
  ['action', { t: 'OPTIONS_BULL', tone: 'pos', badge: true, sub: 'dir +34 ≥25 · R4 55 ≥50' }, { t: 'Options, bullish', call: 'pos', sub: 'Direction +34, needs 25 either way\nVol edge 55, needs 50' }],
  ['action', { t: 'SHARES_BEAR', sub: 'dir -20 ≥18 · R4 60 <50' }, { t: 'Shares, bearish', call: 'neg', sub: 'Direction -20, needs 18 either way\nVol edge 60' }],
  ['action', { t: 'WATCH_LOW_COVERAGE', sub: 'coverage 22 <50' }, { t: 'Watch, thin evidence', sub: 'Coverage 22, needs 50' }],
  ['bias', { t: 'BEARISH_LEAN' }, { t: '▼ Bearish', tone: 'neg' }],
  ['edge', { t: '1.27x', sub: 'real 8.1% / imp 6.4%' }, { sub: 'Realized 8.1%\nImplied 6.4%' }],
  ['price', { t: '$41.20', sub: 'close 12/04' }, { sub: 'close 4 Dec' }],
  ['insiderBuys', { t: '—' }, { t: 'None' }],
  ['insiderBuys', { t: 'N/A', tip: 'could not be read' }, { t: '—', tip: 'could not be read' }],
  ['insiderBuys', { t: '$2.45M', sub: '3 buyers ✱' }, { sub: '3 buyers, cluster' }],
  ['surprises', { t: '-2%', sub: '-1E from 12/16' }, { sub: 'Last report 16 Dec' }],
  ['liquidity', { t: 'N/A', badge: true }, { t: '—', tone: 'muted', badge: undefined }],
  ['action', { t: 'WATCH_ONLY', sub: '|dir| < 12', tip: 'Composite direction |dir| < 12 (R8) — no edge.' }, { t: 'Watch', tone: 'muted', sub: undefined, tip: 'Composite direction strength < 12 (Sentiment) — no edge.' }],
  ['sinceEr', { t: '-11.6%', line: { points: [], base: 0, from: '$859.8', now: '$760.2', at: '12-17 M', to: '12-24 M' } }, { line: { points: [], base: 0, from: '$859.8', now: '$760.2', at: '17 Dec', to: '24 Dec' } }],
  ['gex', { t: '-0.2% vs flip · 12/15', tone: 'neg', levels: [{ key: 'F', kind: 'flip', name: '', strike: '238.01', tip: '', tick: 0, at: 0 }] }, { t: '15 Dec: 0.2% below flip 238.01', tone: 'muted' }],
  ['gex', { t: 'flip N/A · 12/16', levels: [] }, { t: '16 Dec: no flip level', tone: 'muted' }],
  ['owners', { t: 'Distributing', marks: [{ t: 'DIL', tone: 'neg', tip: 'More shares.' }] }, { t: 'Distributing', marks: undefined, sub: 'Dilution', tip: 'More shares.' }],
  // A word v1 brings later stays as it is, instead of disappearing.
  ['action', { t: 'NEW_CALL', sub: 'some new reason' }, { t: 'NEW_CALL', sub: 'some new reason' }],
])('%s: %o', (id, cell, want) => expect(plainCell(id, cell)).toMatchObject(want));

it('the sections of one tier stand as one; a closed one stays apart', () => {
  const section = (title: string, ticker: string, closed?: boolean) => ({ title, count: '1', rows: [{ ...rowsOf(raw)[0], ticker }], ...(closed === undefined ? {} : { closed }) });
  const page = { ...raw, sections: [section('Tier B — Watchlist — AM', 'A'), section('Tier B — Watchlist — PM', 'B'), section('Tier B — Watchlist — Other', 'C', true)] } as Page;
  expect((plainPage(page).sections ?? []).map((s) => [s.title, s.count, s.rows.map((n) => n.ticker)])).toEqual([
    ['Tier B, watchlist', '2', ['A', 'B']],
    ['Tier B, watchlist', '1', ['C']],
  ]);
});

it('the first line counts the trade calls', () => {
  const names = rowsOf(plain);
  const none = names.filter((n) => n.cells.action.call === undefined);
  const call = names.filter((n) => n.cells.action.call !== undefined);
  expect(leadOf(names)).toBe('2 of 6 companies have a trade call');
  expect(leadOf([call[0], ...none])).toBe('1 of 5 companies has a trade call');
  expect(leadOf(none)).toBe('None of the 4 companies has a trade call');
  expect(leadOf(none.slice(0, 1))).toBe('The one company here has no trade call');
  expect(leadOf(call.slice(0, 1))).toBe('1 of 1 company has a trade call');
});

it.each([
  ['OptVol', 'Option volume'],
  ['OI (Open Interest)', 'Open interest'],
  ['No flow data, waiting for ThetaData (#2018 flow)', 'No flow data, waiting for ThetaData'],
  ['Scoring formulas (Rotation + NRC)', 'Scoring formulas (Rotation + tier score)'],
  ['R2, R3 and R7 have no vote (0%), R5 is a tag', 'EPS, Financials and Accounting have no vote (0%), Positioning is a tag'],
  ['levels of the evening of 2026-12-16', 'levels of the evening of 16 Dec 2026'],
  ['score WATCH_LOW_COVERAGE below 50', 'score Watch, thin evidence below 50'],
  ['N/A (Advanced+ feeds est)', '—'],
  ['the NRC score and its tier', 'the tier score and its tier'],
  ['card.rule_audit (R2)', 'The result of the EPS rule'],
  ['2026-09-30: 1.2 vs 1.1 (alphavantage/earnings)', '30 Sep 2026: 1.2 vs 1.1'],
  ['Once this report has passed, -1E is this report', 'Once this report has passed, the last bar is this report'],
  ['live slots only (growth · accel · event), weights renormalized. No 50-fills.', 'only the parts with data count (growth, acceleration, past beats). A missing part is left out, never filled with a middle value.'],
  ['R4 vol-edge 60 ≥ 50 AND |dir| ≥ 25 (R8) -> options vehicle.', 'Volatility edge 60 ≥ 50 and direction strength ≥ 25 (Sentiment): options.'],
])('%s is told as %s', (text, want) => expect(told(text)).toBe(want));

it("no code name is left in the open name, the folds, the help and the gates box (#3266)", () => {
  const texts: string[] = [];
  const walk = (v: unknown): void => { if (typeof v === 'string') texts.push(v); else if (v !== null && typeof v === 'object') Object.entries(v).forEach(([k, x]) => !['date', 'not_this'].includes(k) && walk(x)); }; // a quarter's days: the card draws them through `told`
  walk([plain.gates, plain.folds, plain.help, plain.columns?.map((c) => c.tip), rowsOf(plain).map((n) => ({ ...n.card, tips: Object.values(n.cells).map((c) => [c.tip, ...(c.bars ?? []), ...(c.chips ?? []), ...(c.levels ?? [])].map((x) => (typeof x === 'object' ? x.tip : x))) }))]);
  expect(texts.length).toBeGreaterThan(200);
  expect(texts.filter((t) => /[A-Za-z]+_[A-Za-z]+|\bR[0-8]\b|\bNRC\b|\bOptVol\b|\bOI\b|\bEM\b|\$Vol|#\d{3}|^N\/A|-1E|alphavantage|finnhub\)|[a-z] \(?0%\)?$|\d{4}-\d\d-\d\d/.test(t))).toEqual([]);
});

it('the line under it says the leans, who was left out and on what', () => {
  expect(underLead(raw)).toBe('2 bullish, 1 bearish, 3 neutral, 2 on a watch list. 41 report, 35 were left out (22 on option volume, 13 on open interest).');
  expect(underLead(plain)).toBe(underLead(raw));
  expect(underLead({ ...raw, sub: undefined, gates: undefined })).toBe('');
  const many = [[{ t: 'Filter Gates: 189 tickers → 106 scored · 83 filtered by thresholds: OptVol:81 · $Vol:78 · OI:9 · EM<1.5%:7 · EM>25%:2' }]];
  expect(underLead({ ...raw, sub: '106 events · 0 bullish · 0 bearish · 106 neutral · 5 watchlist', gates: many })).toBe('All neutral, 5 on a watch list. 189 report, 83 were left out, most on option volume and option premium.');
});

it('a gate that v1 cuts in parts is read as one, a role stands in one form, and no tick stands beside what was not read', () => {
  const gates = [[{ t: 'EM', tone: 'muted' as const }, { t: '<', tone: 'muted' as const }, { t: '1.5%:7', tone: 'muted' as const }, { t: ' · ' }]];
  expect(plainPage({ ...raw, gates }).gates).toEqual([[{ t: 'Expected move < 1.5%:7', tone: 'muted' }, { t: ' · ' }]]);
  // A company may be called OI or OM: only the reasons are words.
  const left = [[{ t: 'Not scored:', strong: true }, { t: ' OI (OptVol, OI), OM (cap)' }]];
  expect(plainPage({ ...raw, gates: left }).gates?.[0][1].t).toBe(' OI (option volume, open interest), OM (cap)');
  const roles = (plain.folds ?? []).flatMap((f) => f.blocks).flatMap((b) => (b.kind === 'table' ? b.rows : [])).filter((r) => ['EPS surprise history', 'Volatility', 'Positioning', 'Sentiment'].includes(r[0])).map((r) => r[1]);
  expect(roles).toEqual(['not counted', 'picks options or shares', 'not counted', 'counts 10%']);
  const n = rowsOf(raw)[0];
  const rules = [{ rule: 'R4', role: 'vehicle 0%', tone: 'pos' as const, why: 'IV/RV not read: report already out' }];
  const page = { ...raw, sections: [{ title: 'Tier B', count: '1', rows: [{ ...n, card: { ...n.card, rules, radar: [{ label: 'R5 tag', v: 0 }] } }] }] } as Page;
  expect(rowsOf(plainPage({ ...raw, kit: { ...raw.kit, rows: [{ ticker: n.ticker, name: 'A Company With A Long Name Inc' }] } } as Page))[0].cells.name.t).toBe('A Company With A Long Name Inc');
  expect(rowsOf(plainPage(page))[0].card).toMatchObject({ rules: [{ rule: 'Volatility', role: 'picks options or shares', tone: '' }], radar: [{ label: 'Positioning' }] });
});
