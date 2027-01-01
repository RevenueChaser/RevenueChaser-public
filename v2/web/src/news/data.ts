/** The News board as v2 draws it: what `/api/news/v2` answers (`module_news/v2_split.py`, v1's own rows and words) and
 * the rules of v1's page script (`module_news/report.py` `_JS`, `_TQ_JS`), ported. `v1.test.ts` runs v1's own
 * functions beside these. Pure. */
import { plainDays, wordsOf } from '../format/format';

export type Dots = { dots: string; dots_label: string };
export type Release = Dots & {
  day: string; t: string; kind: string; event: string; forecast: string; prev: string; past: boolean; highlight: boolean;
};
export type Catalyst = Dots & {
  day: string; t: string; dated: boolean; event: string; sub: string; indication: string; status: string; past: boolean;
};
export type Calendar = {
  week: Array<{ day: string; wd: string; dn: number; label: string; econ: number; fda: number }>;
  econ: { rows: Release[]; next: { ts: number; event: string; when: string } | null; none_left: string; empty: string };
  fda: {
    rows: Catalyst[]; undated: Catalyst[]; next: { clock: string; event: string; when: string } | null;
    none_left: string; empty: string; later: string;
  };
  earnings: {
    title: string; count: string; note: string; empty: string; empty_day: string; names: number;
    days: Array<{ label: string; count: string; rows: Array<{ ticker: string; company: string; when: string }> }>;
  };
  ipo: {
    count: number; shown: number; empty: string; note: string;
    groups: Array<{ title: string; rows: Array<{ t: string; name: string; sub: string; price: string; deal: string }> }>;
  };
};
export type LaneKey = 'market' | 'stocks' | 'x';
/** One headline, the same in the first answer and in the poll. `badge` is the check of an X post: class, mark, word, and
 * what it means. */
export type Headline = {
  headline_id: string; published_at: number; hm: string; headline: string; source: string; tickers: string[]; kind: string;
  option: string; badge: [cls: string, mark: string, word: string, why: string] | null; move: string; group: string; url: string;
  lane: LaneKey; run_at: number | null; sentiment: string;
};
export type Lane = { title: string; empty: string; fresh_at: number | null; rows: Headline[] };
export type Highlight = Dots & { event: string; at: string; forecast: string; prev: string; text: string };
export type Answer = {
  now: number; turns_at: number; eyebrow: string; today: string; title: string; sub: string; updated: string; stamp: number | null; since: number; limit: number;
  health: unknown[]; calendar: Calendar; highlight: Highlight | null; no_highlight: string; lanes: Record<LaneKey, Lane>;
  foot: string; help: string[];
};

/** The call's card as a reader writes it: `2026Q4` is `Q4 2026`. What the call or the release said stays as it was said. */
export const plainCard = (card: Card | null): Card | null =>
  wordsOf(card, ['quote', 'src'], (text) => plainDays(text).replace(/\b(\d{4})Q([1-4])\b/g, 'Q$2 $1'));

export const PAGES = [['cal', 'Calendar'], ['heads', 'Headlines'], ['x', 'X']] as const;
export const TABS = [['econ', 'Economic'], ['fda', 'FDA'], ['earn', 'Earnings'], ['ipo', 'IPO']] as const;
export type Page = (typeof PAGES)[number][0];
export type Tab = (typeof TABS)[number][0];
export type Place = { page: Page; tab: Tab };
/** The page and the calendar's tab an address or a saved view names; anything else is the first one. */
export function placeFrom(get: (key: string) => unknown): Place {
  const one = <T extends string>(all: ReadonlyArray<readonly [T, string]>, key: string) => (all.find(([k]) => k === get(key)) ?? all[0])[0];
  return { page: one(PAGES, 'page'), tab: one(TABS, 'tab') };
}

/** v1 `_hms` and `newsTick`: m:ss, h:mm:ss past the hour, and "now" from 30 seconds before. */
export function clock(ts: number, nowSec: number): string {
  if (ts - nowSec <= 30) return 'now';
  const s = Math.round(ts - nowSec);
  const [h, m, x] = [Math.floor(s / 3600), Math.floor((s % 3600) / 60), s % 60];
  const two = (n: number) => String(n).padStart(2, '0');
  return h > 0 ? `${h}:${two(m)}:${two(x)}` : `${m}:${two(x)}`;
}

/** v1 `_addHead`: new headlines take their place by time, none twice, and a list holds `limit`. An X post is counted in
 * its own stock's group. */
export function added(rows: readonly Headline[], fresh: readonly Headline[], limit: number): Headline[] {
  const have = new Set(rows.map((r) => r.headline_id));
  const out = [...rows];
  for (const r of fresh) {
    if (have.has(r.headline_id)) continue;
    have.add(r.headline_id);
    const at = out.findIndex((o) => o.published_at <= r.published_at);
    out.splice(at === -1 ? out.length : at, 0, r);
  }
  const held = new Map<string, number>();
  return out.filter((r) => {
    const n = (held.get(r.group) ?? 0) + 1;
    held.set(r.group, n);
    return n <= limit;
  });
}

/** The newest write among the rows and `was`. A row of the live tape that no pass has stored yet has none. */
const newest = (was: number | null, rows: readonly Headline[]): number | null => {
  const at = [was, ...rows.map((r) => r.run_at)].filter((t) => t !== null);
  return at.length === 0 ? null : Math.max(...at);
};
/** The answer with what a poll brought, and where the next poll goes on from (v1 `newsPoll`). A tape row not stored yet
 * comes with every poll: with nothing new the answer stays the same one. */
export function polled(d: Answer, fresh: readonly Headline[]): Answer {
  if (fresh.length === 0) return d;
  const lane = (key: LaneKey): Lane => {
    const mine = fresh.filter((r) => r.lane === key);
    const was = d.lanes[key];
    if (mine.every((r) => r.run_at === null && was.rows.some((o) => o.headline_id === r.headline_id))) return was;
    return { ...was, fresh_at: newest(was.fresh_at, mine), rows: added(was.rows, mine, d.limit) };
  };
  const lanes = { market: lane('market'), stocks: lane('stocks'), x: lane('x') };
  const same = lanes.market === d.lanes.market && lanes.stocks === d.lanes.stocks && lanes.x === d.lanes.x;
  return same ? d : { ...d, since: newest(d.since, fresh) ?? d.since, lanes };
}

export type Group = { key: string; line: string; rows: Headline[] };
/** The X posts by stock, the newest first; the posts of no stock ("General") last (v1 `_x_groups`). */
export function groups(rows: readonly Headline[]): Group[] {
  const by = new Map<string, Headline[]>();
  for (const r of rows) by.set(r.group, [...(by.get(r.group) ?? []), r]);
  return [...by]
    .map(([key, mine]) => {
      const kinds = [...new Set(mine.map((r) => r.kind).filter((k) => k !== ''))].join(', ');
      return { key, line: `${mine.length} post${mine.length === 1 ? '' : 's'} · ${kinds}`, rows: mine };
    })
    .sort((a, b) => Number(a.key === '') - Number(b.key === '') || b.rows[0].published_at - a.rows[0].published_at);
}

const SENTIMENT = ['positive', 'neutral', 'negative'];
/** The word of a headline's dot; null for one not read yet and for an X post. */
export function sentiment(r: Headline): string | null {
  const word = r.sentiment.toLowerCase();
  return r.lane !== 'x' && SENTIMENT.includes(word) ? word : null;
}

// ── News for one stock ──
export type Stored = {
  ticker: string;
  rows: Array<{ headline_id: string; published_at: number; headline: string; source: string | null; tickers: string | null; url: string | null }>;
  ask: { at: number; error?: string | null } | null;
};
type Run = { t: string; c: string };
type Cite = { src: string; quote: string; kind: 'release' | 'call' };
export type Card = {
  title: string; tags: Run[]; cites: Cite[]; note: string; peer: string; foot: string;
  sections: Array<{ title: string; rows: Array<{ parts: Run[]; tags: Run[]; cites: Cite[] }> }>;
};

const AMSTERDAM = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Europe/Amsterdam', year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
function parts(sec: number): { day: string; hm: string } {
  const p = Object.fromEntries(AMSTERDAM.formatToParts(sec * 1000).map((x) => [x.type, x.value]));
  return { day: `${p.day} ${p.month} ${p.year}`, hm: `${p.hour}:${p.minute}` };
}
export const timeOf = (sec: number) => parts(sec).hm;
/** v1 `tqDay`: Today, Yesterday, or the day and the month. */
export function dayOf(sec: number, nowSec: number): string {
  const { day } = parts(sec);
  if (day === parts(nowSec).day) return 'Today';
  if (day === parts(nowSec - 86_400).day) return 'Yesterday';
  return day.replace(/ \d+$/, '');
}

/** v1 `tqWhy`: IBKR's error in the board's words. */
export function whyNot(error: string): string {
  if (/historical data farm is down/.test(error)) return "IBKR's historical news server is down, so no headline came back.";
  if (/does not know/.test(error)) return 'IBKR does not know this symbol.';
  if (/gateway|session|connect/i.test(error)) return 'Could not connect to the IBKR Gateway.';
  return `IBKR answered: ${error}`;
}

export const metaLine = (d: Stored) => `last 7 days · ${d.rows.length} headlines · ${d.ask === null ? 'not asked yet' : `asked at ${timeOf(d.ask.at)}`}`;

/** The sources of the stored headlines with their counts, "All" first. */
export function sources(d: Stored): Array<{ key: string; label: string }> {
  const n = new Map<string, number>();
  for (const r of d.rows) n.set(r.source ?? '', (n.get(r.source ?? '') ?? 0) + 1);
  return [{ key: '', label: `All ${d.rows.length}` }, ...[...n.keys()].sort().map((key) => ({ key, label: `${key} ${n.get(key)}` }))];
}

/** What stands over the stored headlines, or null: the last ask's error, or why there are none. */
export function stateOf(d: Stored): { bad: boolean; text: string } | null {
  if (d.ask?.error) return { bad: true, text: whyNot(d.ask.error) + (d.rows.length > 0 ? ' The last stored headlines are below.' : '') };
  if (d.rows.length > 0) return null;
  return { bad: false, text: d.ask === null ? "Not asked yet: press 'Get headlines'." : `No Dow Jones or Briefing headline for ${d.ticker} in the last 7 days.` };
}

/** The other names a stored headline is about. */
export function othersOf(tickers: string | null, own: string): string[] {
  try {
    const all: unknown = JSON.parse(tickers ?? '[]');
    return Array.isArray(all) ? all.map(String).filter((t) => t !== own) : [];
  } catch {
    return [];
  }
}
/** Stored text is never a link unless it is a web address. */
export const linkOf = (url: string | null | undefined): string | undefined => (/^https?:\/\//.test(url ?? '') ? (url ?? undefined) : undefined);
