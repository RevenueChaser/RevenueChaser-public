/** v1's page in plain words, as this screen shows it (avo, 28 Dec 2026, on the example of the Scan view; #3266 for the code
 * names). The server's answer stays v1's own, which the phone and `v1.test.ts` read: this turns it once, before anything is
 * drawn. Words, dates and tones only: no figure, no order and no value a column sorts by changes. Pure. */
import type { Cell, Name, Page, Part } from './data';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "12/04" is "4 Dec", wherever it stands in a text. */
const days = (text: string): string => text.replace(/\b(0[1-9]|1[0-2])\/(0[1-9]|[12]\d|3[01])\b/g, (_, m: string, d: string) => `${Number(d)} ${MONTHS[Number(m) - 1]}`);
/** "2026-12-23" is "23 Dec". */
export const dayOf = (iso: string): string => days(iso.replace(/^\d{4}-(\d\d)-(\d\d).*$/, '$1/$2'));
/** "12-17 M", the close of 17 December, is "17 Dec". */
const closeDay = (text: string): string => days(text.replace(/^(\d\d)-(\d\d)( M)?$/, '$1/$2'));

const LABELS: Record<string, string> = { datetime: 'Report', tradeBy: 'Trade by', ticker: 'Company', insiderBuys: 'Insider 90d', cov: 'Coverage', bias: 'Lean', action: 'Call', price: 'Price', gex: 'Gamma levels', score: 'Score', acceleration: 'Growth', expMove: 'Implied move', sinceEr: 'Since report', surprises: 'Since last 4 reports', mcap: 'Market cap', stkVol: 'Share volume', optVol: 'Option volume', oi: 'Open interest', owners: 'Owners' };
const LEAN: Record<string, Cell> = { BULLISH_LEAN: { t: '▲ Bullish', tone: 'pos' }, BEARISH_LEAN: { t: '▼ Bearish', tone: 'neg' }, NEUTRAL: { t: 'Neutral', tone: 'muted' } };
/** `call`: a trade call, the only thing on the board that is filled with colour. */
const CALLS: Record<string, Cell> = {
  OPTIONS_BULL: { t: 'Options, bullish', call: 'pos' },
  OPTIONS_BEAR: { t: 'Options, bearish', call: 'neg' },
  SHARES_BULL: { t: 'Shares, bullish', call: 'pos' },
  SHARES_BEAR: { t: 'Shares, bearish', call: 'neg' },
  DIRECTIONAL_WATCH: { t: 'Watch direction' },
  WATCH_LOW_COVERAGE: { t: 'Watch, thin evidence' },
  WATCH_ONLY: { t: 'Watch' },
  WATCH: { t: 'Watch' },
};
const SESSION: Record<string, string> = { AM: 'before open', PM: 'after close', '—': 'time unknown' };

/** Why the call is what it is, a reason a line: the figure and the one it is held against (`report._action_basis`). */
const basis = (sub: string): string =>
  sub
    .split(' · ')
    .map((part) =>
      part
        .replace(/^dir ([+-]?\d+) ≥(\d+)$/, 'Direction $1, needs $2 either way')
        .replace(/^R4 (\d+) ≥(\d+)$/, 'Vol edge $1, needs $2')
        // A shares call can stand on a direction too small for options: then v1's "60 <50" is not true and the limit is left out.
        .replace(/^R4 (\d+) <(\d+)$/, (_, v: string, limit: string) => (Number(v) < Number(limit) ? `Vol edge ${v}, under ${limit}` : `Vol edge ${v}`))
        .replace(/^coverage (\d+) <(\d+)$/, 'Coverage $1, needs $2')
        .replace(/^\|dir\| (\d+) \d+–(\d+)$/, 'Direction $1, needs $2')
        .replace(/^\|dir\| < (\d+)$/, 'Direction under $1'),
    )
    .join('\n');

/** v1's rules by the names its own methodology gives them, where v1 writes a number. */
const RULES = ['', 'Drivers', 'EPS', 'Financials', 'Volatility', 'Positioning', 'Macro', 'Accounting', 'Sentiment'];
const TERMS: ReadonlyArray<[RegExp, string]> = [
  // The sentences of v1's own explanations that name its code, its data files or its old labels.
  [/live slots only \(growth · accel · event\), weights renormalized\. No 50-fills\./g, 'only the parts with data count (growth, acceleration, past beats). A missing part is left out, never filled with a middle value.'],
  [/Live slots only — revision\/corroboration dropped\. A missing accel skips its weight \(no 50-fill\), and R7 quality/g, 'Only the parts with data count. A missing growth acceleration skips its weight, and accounting quality'],
  [/Mapped from v1 direction score \(not raw revenue growth\)/g, 'The direction score, not raw revenue growth'],
  [/No Asymmetric Growth scan in ticker_scores/g, 'No Asymmetric Growth scan is stored'],
  [/No AGH accel flag/g, 'No growth acceleration is stored'],
  [/^R2's own read: /g, 'How the EPS rule reads it: '],
  [/ gamma regime — (positive|negative) gamma — /g, ' gamma regime: '],
  [/ \(no 0 fill\)/g, ''],
  [/\bticker_scores\b/g, 'Asymmetric Growth scan'],
  [/^card\.rule_audit \(R2\)$/g, 'The result of the EPS rule'],
  [/^earnings_reported \(EPS vs consensus\)$/g, 'Reported EPS against the consensus'],
  [/ \((alphavantage|finnhub|yahoo|yfinance)[^)]*\)/g, ''],
  [/\byfinance EPS trend \(stored\)/g, 'The stored trend of the EPS estimate (Yahoo)'],
  [/\bFRED DGS10 \(stored\)/g, 'The stored 10-year Treasury yield (FRED)'],
  [/\b10Y rate beta\b/g, 'sensitivity to the 10-year yield'],
  [/\bSigned Sloan \(R7\) mapped 0–100/g, 'Accruals of the accounting rule on a scale of 0–100'],
  [/\b(Signed )?Sloan accruals\b/gi, 'accruals'],
  [/\bSloan inputs\b/g, 'figures to work out accruals'],
  [/\bSloan period mismatch \(IS net_income vs cash-flow net_income\)/g, 'net income differs between the income and the cash-flow statement'],
  [/Expected-move box, volume-book GEX regime, last-4 straddle/g, 'Expected move, gamma regime, the last four straddles'],
  [/Lean \/ Thin \/ package-risk \/ squeeze read/g, 'Institutional lean, multi-leg trades, short squeeze'],
  [/\bpackage-risk: /g, ''],
  [/GAAP operating margin \+ opex\/franchise tag/g, 'GAAP operating margin, and whether costs or the gross margin moved it'],
  [/\bthe drawer says why/g, 'the open company says why'],
  [/marked ·sec\b/g, 'marked “sector fund”'],
  [/\bwatchlist ★/gi, 'Watch list'],
  [/\bExp\. Move Min\b/g, 'Expected move, lowest'],
  [/\bExp\. Move Max\b/g, 'Expected move, highest'],
  [/\bvolume book: EM band net gamma red\b/g, 'net gamma inside the expected move is negative'],
  [/\bvolume book: EM band net gamma green\b/g, 'net gamma inside the expected move is positive'],
  [/ -> options vehicle/g, ': options'],
  [/ -> shares/g, ': shares'],
  [/ AND /g, ' and '],
  [/\bis a tag \(never a vote\)/g, 'is shown and never votes'],
  [/\bpicks the vehicle\b/g, 'picks options or shares'],
  [/\bGM (held|fell|below)\b/g, 'gross margin $1'],
  [/\btake rate\/GM\b/g, 'take rate or gross margin'],
  [/\b(core )?OM\b/g, '$1operating margin'],
  [/\bop\. margin\b/g, 'operating margin'],
  [/ ?\(#\d+[^)]*\)/g, ''],
  [/ ?\(-4E(\.\.|, )-1E\)/g, ''],
  [/-1E\b/g, 'the last bar'],
  [/\bReturn since print\b/g, 'Return since the report'],
  [/\bR\d · /g, ''],
  [/\bR4 vol-edge\b/g, 'volatility edge'],
  [/(\bdirection )?\|dir\|/gi, 'direction strength'],
  [/\bNRC( Scoring| score)?\b/g, 'tier score'],
  [/\bAGH\b/g, 'Asymmetric Growth'],
  [/\bOI \(Open Interest\)/g, 'open interest'],
  [/\bOptVol\b/g, 'option volume'],
  [/\bOI\b/g, 'open interest'],
  [/\$Vol\b/g, 'option premium'],
  [/\bEM([<>])/g, 'expected move $1 '],
  [/\bEM\b/g, 'expected move'],
  [/\bExp\. ?Move\b/g, 'expected move'],
];
/** A sentence of v1 without its code names, issue numbers and ISO dates; the figures stay. */
export function told(text: string): string {
  if (/^N\/A\b/.test(text)) return '—';
  let said = text.replace(/\b(20\d\d)-(\d\d)-(\d\d)\b/g, (_, y: string, m: string, d: string) => `${days(`${m}/${d}`)} ${y}`);
  for (const [from, to] of TERMS) said = said.replace(from, to);
  said = said.replace(/\bR([1-8])\b/g, (_, n: string) => RULES[Number(n)]).replace(/\b[A-Z]+(_[A-Z]+)+\b/g, (code) => (CALLS[code] ?? LEAN[code])?.t.replace(/^[▲▼] /, '') ?? code).replace(/\b[a-z]+(_[a-z]+)+\b/g, (name) => name.replaceAll('_', ' '));
  return /^[A-Z$|]/.test(text) ? said.charAt(0).toUpperCase() + said.slice(1) : said;
}
/** Every text under a value, told. */
function toldAll<T>(value: T): T {
  if (typeof value === 'string') return told(value) as T;
  if (Array.isArray(value)) return value.map(toldAll) as T;
  return value !== null && typeof value === 'object' ? (Object.fromEntries(Object.entries(value).map(([k, v]) => [k, toldAll(v)])) as T) : value;
}
const tipped = <T extends { tip?: string }>(o: T): T => (o.tip === undefined ? o : { ...o, tip: told(o.tip) });
const ROLES: ReadonlyArray<[RegExp, string]> = [[/(^|· )((logged|no vote) \(0%\)|tag( 0%)? \(no vote\)|reserved 0%)$/, '$1not counted'], [/^vehicle 0%$/, 'picks options or shares'], [/^warning 0%$/, 'warning only'], [/^\w+ (\d+%)$/, 'counts $1']];
/** v1 cuts a line of the gates box where its page changes colour or tag, inside a word too: what looks the same is one part. */
const joined = (line: readonly Part[]): Part[] =>
  line.reduce<Part[]>((parts, part) => {
    const last = parts.at(-1);
    return last !== undefined && last.tone === part.tone && last.strong === part.strong ? [...parts.slice(0, -1), { ...last, t: last.t + part.t }] : [...parts, part];
  }, []);
/** The names left out keep their tickers (`OI` and `OM` are companies too); only the reasons between brackets are told. */
const gateLine = (line: readonly Part[]): Part[] =>
  line[0]?.t.startsWith('Not scored') ? joined(line).map((p) => ({ ...p, t: p.t.replace(/\(([^)]*)\)/g, (_, why: string) => `(${told(` ${why}`).trim()})`) })) : toldAll(joined(line));
const roleOf = (role: string): string => ROLES.reduce((said, [from, to]) => said.replace(from, to), role);

const plainly = (cell: Cell, more: Partial<Cell>): Cell => ({ ...cell, badge: undefined, tone: undefined, ...more });
/** One cell of a column. A word this file does not know stays as v1 wrote it. */
export function plainCell(id: string, raw: Cell): Cell {
  const cell: Cell = {
    ...tipped(raw), ...(raw.marks === undefined ? {} : { marks: raw.marks.map(tipped) }), ...(raw.bars === undefined ? {} : { bars: raw.bars.map(tipped) }), ...(raw.chips === undefined ? {} : { chips: raw.chips.map(tipped) }), ...(raw.levels === undefined ? {} : { levels: raw.levels.map(tipped) }),
    t: days(raw.t), ...(raw.sub === undefined ? {} : { sub: days(raw.sub) }), ...(raw.line === undefined ? {} : { line: { ...raw.line, at: closeDay(raw.line.at), to: closeDay(raw.line.to) } }),
  };
  // v1 has two marks for a value it does not know, N/A and a dash: here it is the dash, with v1's reason in the tip.
  if (raw.t === 'N/A' && id !== 'gex') return plainly(cell, { t: '—', tone: 'muted' });
  const missing = raw.t === '—';
  switch (id) {
    case 'datetime':
      return { ...cell, t: cell.t.replace(/ (AM|PM|—)( unconfirmed)?$/, (_, at: string, not: string | undefined) => `, ${SESSION[at]}${not === undefined ? '' : ', unconfirmed'}`) };
    case 'ticker':
      return { ...cell, marks: cell.marks?.map((m) => (m.tip === 'BINARY RISK' ? { ...m, t: 'Binary risk', tip: undefined } : m)) };
    case 'bias':
      return LEAN[raw.t] === undefined ? cell : plainly(cell, LEAN[raw.t]);
    case 'action':
      // Most names are only watched, for one and the same reason: it stands in the tip, not on every row.
      if (raw.t.startsWith('WATCH_ONLY') || raw.t === 'WATCH') return plainly(cell, { t: 'Watch', tone: 'muted', sub: undefined });
      return { ...(CALLS[raw.t] === undefined ? cell : plainly(cell, CALLS[raw.t])), ...(cell.sub === undefined ? {} : { sub: basis(cell.sub) }) };
    case 'rotation': {
      const word = raw.t.replace(' ·sec', '');
      return plainly(cell, { t: missing ? raw.t : word[0] + word.slice(1).toLowerCase(), tone: missing ? 'muted' : raw.tone === 'neg' ? 'neg' : undefined, sub: word === raw.t ? undefined : 'sector fund' });
    }
    case 'liquidity':
      return plainly(cell, { tone: missing ? 'muted' : raw.tone === 'neg' ? 'neg' : undefined });
    case 'acceleration':
      return missing ? cell : plainly(cell, raw.tone === 'neg' ? { t: 'Not faster', tone: 'neg' } : { t: 'Faster' });
    case 'score':
      // v1 lights a score from 6 up; below that it steps back.
      return raw.pips === undefined ? cell : { ...cell, tone: raw.pips >= 6 ? undefined : 'muted', lit: undefined };
    case 'insiderBuys':
      return missing ? { ...cell, t: 'None' } : { ...cell, ...(cell.sub === undefined ? {} : { sub: cell.sub.replace(' ✱', ', cluster') }) };
    case 'owners': {
      const dilutes = cell.marks?.find((m) => m.t === 'DIL');
      return dilutes === undefined ? cell : { ...cell, marks: undefined, sub: 'Dilution', tip: [cell.tip, dilutes.tip].filter(Boolean).join('. ') };
    }
    case 'surprises':
      return { ...cell, ...(cell.sub === undefined ? {} : { sub: cell.sub.replace(/^-1E from /, 'Last report ') }) };
    case 'edge':
      return { ...cell, ...(cell.sub === undefined ? {} : { sub: cell.sub.replace(/^real (\S+) \/ imp (\S+)$/, 'Realized $1\nImplied $2') }) };
    case 'gex': {
      if (raw.levels === undefined) return { ...cell, t: raw.tip?.startsWith('No stored options') ? 'No stored options' : raw.t.replace('N/A', '—') };
      const flip = raw.levels.find((l) => l.kind === 'flip')?.strike;
      // Levels of another evening say so first, and in grey: the price beside them is a later one.
      const [said, day] = cell.t.split(' · ');
      const old = day === undefined ? {} : { tone: 'muted' as const };
      return { ...cell, ...old, t: (day === undefined ? '' : `${day}: `) + said.replace('flip N/A', day === undefined ? 'No flip level' : 'no flip level').replace(/^([+-])([\d.]+%) vs flip/, (_, sign: string, by: string) => `${by} ${sign === '+' ? 'above' : 'below'} flip ${flip ?? ''}`.trimEnd()) };
    }
    default:
      return cell;
  }
}

/** "Tier B — Watchlist — AM" is "Tier B, watchlist": the session stands on each row. */
const tierOf = (title: string): string => title.replace(/ — (AM|PM|Other)$/, '').replace(/ — (.)/g, (_, first: string) => `, ${first.toLowerCase()}`);

const wordOf = (code: string): string => (CALLS[code] ?? LEAN[code])?.t ?? code;

/** The answer as this screen shows it: v1's rows in v1's order, the sections of one tier as one. */
export function plainPage(page: Page): Page {
  const full = new Map((page.kit?.rows ?? []).map((r) => [r.ticker, r.name]));
  const name = (n: Name): Name => ({
    ...n,
    name: full.get(n.ticker) ?? n.name,
    cells: Object.fromEntries(Object.entries(n.cells).map(([id, cell]) => [id, plainCell(id, id === 'name' ? { ...cell, t: full.get(n.ticker) ?? cell.t } : cell)])),
    card: {
      ...n.card,
      tiles: n.card.tiles.map((t) => ({ ...t, value: told(wordOf(t.value)), note: told(t.note) })),
      // A rule's tick is about its score: beside a reason that says nothing was read it would say the opposite.
      rules: n.card.rules.map((r) => ({ ...r, rule: told(r.rule), role: roleOf(r.role), why: told(r.why), tone: /\bnot read\b/.test(r.why) ? ('' as const) : r.tone })),
      radar: n.card.radar.map((a) => ({ ...a, label: told(a.label).replace(/ tag$/, '') })),
      figures: toldAll(n.card.figures),
      quarters: n.card.quarters.map((q) => ({ ...q, words: toldAll(q.words) })),
      structure: n.card.structure.map((x) => (x.k === 'Last ER' ? { ...x, k: 'Last report', v: plainCell('datetime', { t: closeDay(x.v) }).t } : { ...x, v: told(x.v) })),
    },
  });
  const sections: NonNullable<Page['sections']> = [];
  for (const section of page.sections ?? []) {
    const title = tierOf(section.title);
    const rows = section.rows.map(name);
    const last = sections.at(-1);
    if (last !== undefined && last.title === title && last.closed === section.closed) sections[sections.length - 1] = { ...last, rows: [...last.rows, ...rows], count: `${last.rows.length + rows.length}` };
    else sections.push({ ...section, title, rows });
  }
  return {
    ...page,
    ...(page.columns === undefined ? {} : { columns: page.columns.map((c) => ({ ...c, label: LABELS[c.id] ?? c.label, tip: told(c.tip) })) }),
    ...(page.help === undefined ? {} : { help: told(page.help) }),
    ...(page.gates === undefined ? {} : { gates: page.gates.map(gateLine) }),
    ...(page.folds === undefined ? {} : { folds: page.folds.map((f) => ({ title: told(f.title), blocks: f.blocks.map((b) => ({ ...toldAll(b.kind !== 'table' ? b : { ...b, rows: b.rows.map((row) => row.map(roleOf)) }), kind: b.kind }) as typeof b) })) }),
    ...(page.sections === undefined ? {} : { sections }),
  };
}

/* ── what the page says first ─────────────────────────────────────────────── */
export function leadOf(names: readonly Name[]): string {
  const calls = names.filter((n) => n.cells.action?.call !== undefined).length;
  const all = `${names.length} ${names.length === 1 ? 'company' : 'companies'}`;
  if (calls === 0) return names.length === 1 ? 'The one company here has no trade call' : `None of the ${all} has a trade call`;
  return `${calls} of ${all} ${calls === 1 ? 'has' : 'have'} a trade call`;
}

/** The leans, then who was left out before the scoring and on what; the gates box holds the whole of it. */
export function underLead(page: Page): string {
  const leans = (page.sub ?? '').split(' · ').slice(1).filter((part) => !part.startsWith('0 '));
  const [watched, lean] = [leans.filter((part) => part.endsWith(' watchlist')), leans.filter((part) => !part.endsWith(' watchlist'))];
  const first = [...(lean.length === 1 ? [`All ${lean[0].replace(/^\d+ /, '')}`] : lean), ...watched.map((part) => part.replace(/ watchlist$/, ' on a watch list'))].join(', ');
  const gate = told((page.gates?.[0] ?? []).map((p) => p.t).join(''));
  const [total, out] = [/([\d,]+) tickers/.exec(gate)?.[1], /([\d,]+) filtered/.exec(gate)?.[1]];
  const on = [...(gate.split('by thresholds:')[1] ?? '').matchAll(/([^·:]+):(\d+)/g)].map(([, key, n]) => ({ key: key.trim().replace(/^[A-Z]/, (c) => c.toLowerCase()).replace(/^cap$/, 'the daily limit'), n: Number(n) }));
  // Two reasons are said with their numbers; of more, the two that took most.
  const most = [...on].sort((a, b) => b.n - a.n).slice(0, 2);
  const why = on.length === 0 ? '' : on.length <= 2 ? ` (${on.map((g) => `${g.n} on ${g.key}`).join(', ')})` : `, most on ${most.map((g) => g.key).join(' and ')}`;
  const left = total === undefined ? '' : out === undefined ? `${total} report, none was left out.` : `${total} report, ${out} were left out${why}.`;
  return [first === '' ? '' : `${first}.`, left].filter(Boolean).join(' ');
}
