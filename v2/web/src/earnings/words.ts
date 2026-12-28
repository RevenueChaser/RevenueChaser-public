/** v1's page in plain words, as this screen shows it (avo, 28 Dec 2026, on the example of the Scan view; #3266 for the code
 * names). The server's answer stays v1's own, which the phone and `v1.test.ts` read: this turns it once, before anything is
 * drawn. Words, dates and tones only: no figure, no order and no value a column sorts by changes. Pure. */
import type { Cell, Name, Page } from './data';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "12/04" is "4 Dec", wherever it stands in a text. */
const days = (text: string): string => text.replace(/\b(0[1-9]|1[0-2])\/(0[1-9]|[12]\d|3[01])\b/g, (_, m: string, d: string) => `${Number(d)} ${MONTHS[Number(m) - 1]}`);
/** "2026-12-23" is "23 Dec". */
export const dayOf = (iso: string): string => days(iso.replace(/^\d{4}-(\d\d)-(\d\d).*$/, '$1/$2'));

const LABELS: Record<string, string> = { datetime: 'Report', tradeBy: 'Trade by', ticker: 'Company', insiderBuys: 'Insider 90d', cov: 'Coverage', bias: 'Lean', action: 'Call', price: 'Price', gex: 'Gamma levels', score: 'Score', acceleration: 'Growth', expMove: 'Implied move', sinceEr: 'Since report', surprises: 'Since last 4 reports', mcap: 'Market cap', stkVol: 'Share volume', optVol: 'Option volume', oi: 'Open interest' };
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
        .replace(/^dir ([+-]?\d+) ≥(\d+)$/, 'Direction $1, needs $2')
        .replace(/^R4 (\d+) ≥(\d+)$/, 'Vol edge $1, needs $2')
        .replace(/^R4 (\d+) <(\d+)$/, 'Vol edge $1, under $2')
        .replace(/^coverage (\d+) <(\d+)$/, 'Coverage $1, needs $2')
        .replace(/^\|dir\| (\d+) \d+–(\d+)$/, 'Direction $1, needs $2')
        .replace(/^\|dir\| < (\d+)$/, 'Direction under $1'),
    )
    .join('\n');

const plainly = (cell: Cell, more: Partial<Cell>): Cell => ({ ...cell, badge: undefined, tone: undefined, ...more });
/** One cell of a column. A word this file does not know stays as v1 wrote it. */
export function plainCell(id: string, raw: Cell): Cell {
  const cell: Cell = { ...raw, t: days(raw.t), ...(raw.sub === undefined ? {} : { sub: days(raw.sub) }), ...(raw.line === undefined ? {} : { line: { ...raw.line, at: days(raw.line.at), to: days(raw.line.to) } }) };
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
    case 'surprises':
      return { ...cell, ...(cell.sub === undefined ? {} : { sub: cell.sub.replace(/^-1E from /, 'Last report ') }) };
    case 'edge':
      return { ...cell, ...(cell.sub === undefined ? {} : { sub: cell.sub.replace(/^real (\S+) \/ imp (\S+)$/, 'Realized $1\nImplied $2') }) };
    case 'gex': {
      if (raw.levels === undefined) return { ...cell, t: raw.tip?.startsWith('No stored options') ? 'No stored options' : raw.t.replace('N/A', '—') };
      const flip = raw.levels.find((l) => l.kind === 'flip')?.strike;
      return { ...cell, t: cell.t.replace('flip N/A', 'No flip level').replace(/^([+-])([\d.]+%) vs flip/, (_, sign: string, by: string) => `${by} ${sign === '+' ? 'above' : 'below'} flip ${flip ?? ''}`.trimEnd()) };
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
    cells: Object.fromEntries(Object.entries(n.cells).map(([id, cell]) => [id, plainCell(id, cell)])),
    card: {
      ...n.card,
      tiles: n.card.tiles.map((t) => ({ ...t, value: wordOf(t.value) })),
      structure: n.card.structure.map((x) => (x.k === 'Last ER' ? { ...x, k: 'Last report', v: plainCell('datetime', { t: x.v }).t } : x)),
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
    ...(page.columns === undefined ? {} : { columns: page.columns.map((c) => ({ ...c, label: LABELS[c.id] ?? c.label })) }),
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

const GATES: Record<string, string> = { OptVol: 'option volume', OI: 'open interest', $Vol: 'option premium', 'EM<1.5%': 'an expected move under 1.5%', 'EM>25%': 'an expected move over 25%', cap: 'the daily limit' };
/** The leans, then who was left out before the scoring and on what; the gates box holds the whole of it. */
export function underLead(page: Page): string {
  const leans = (page.sub ?? '').split(' · ').slice(1).map((part) => part.replace(/ watchlist$/, ' on a watch list')).join(', ');
  const gate = (page.gates?.[0] ?? []).map((p) => p.t).join('');
  const [total, out] = [/([\d,]+) tickers/.exec(gate)?.[1], /([\d,]+) filtered/.exec(gate)?.[1]];
  const on = [...(gate.split('by thresholds:')[1] ?? '').matchAll(/([^\s·:]+):(\d+)/g)];
  // A name can fail more than one gate, so the reasons may add up to more than the names.
  const more = on.reduce((sum, [, , n]) => sum + Number(n), 0) > Number(out?.replaceAll(',', '')) ? ', some on more than one' : '';
  const why = on.map(([, key, n]) => `${n} on ${GATES[key] ?? key}`).join(', ') + more;
  const left = total === undefined ? '' : out === undefined ? `${total} report, none was left out.` : `${total} report, ${out} were left out${why === '' ? '' : ` (${why})`}.`;
  return [leans === '' ? '' : `${leans}.`, left].filter(Boolean).join(' ');
}

