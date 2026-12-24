/** Welcome's "today" (`/api/welcome/v2`, `module_welcome/v2_split.py`): the header and the five cards of v1's page. The
 * words and their order are the server's; only the US session clock is counted here, as v1's page counts it. */
import { amsterdamTime } from '../format/format';

export type Release = { t: string; event: string; dots: string; dots_label: string };
export type Headline = { headline_id: string; hm: string; headline: string; source: string; tickers: string[]; url: string; kind: string; option: string; move: string; badge: [of: string, icon: string, word: string, tip: string] | null };
export type EarningsRow = { ticker: string; mine: boolean; name: string; session: string; move: string };
export type MarketTile = { key: string; label: string; value: string; delta: string; dir: 'good' | 'bad' | 'neutral' | 'flat'; spark: number[]; spark_label: string; day: string };
export type BuilderFile = { name: string; tone: 'ok' | 'warn' | 'bad'; state: string; error: string; ago: string };
export type Answer = {
  now: number;
  title: string;
  sub: string;
  sessions: Array<[number, number]>;
  calendar: { empty: string; head: string; highlight: (Release & { forecast: string; prev: string }) | null; next: Release[]; ipo: string; open: string };
  headlines: { rows: Headline[]; empty: string };
  earnings: { empty: string; note: string; days: Array<{ title: string; more: string; rows: EarningsRow[] }> };
  market: { tiles: MarketTile[]; empty: string; note: string };
  files: { head: string; rows: BuilderFile[]; empty: string };
  foot: string;
  help: string;
};

export type Session = { state: 'open' | 'pre' | 'closed'; text: string };

const DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Amsterdam', weekday: 'long' });
function left(seconds: number): string {
  const minutes = Math.max(0, Math.round(seconds / 60));
  const hours = Math.floor(minutes / 60);
  return `${hours > 0 ? `${hours} h ` : ''}${minutes % 60} min`;
}

/** v1 `sessionClock`: whether the US market is open, and how long until that changes. */
export function sessionClock(sessions: readonly (readonly [number, number])[], now: number): Session {
  const next = sessions.find(([, close]) => now < close);
  if (next === undefined) return { state: 'closed', text: 'No session data (refresh the page)' };
  const [open, close] = next;
  const at = (seconds: number) => amsterdamTime(seconds * 1000);
  if (now >= open) return { state: 'open', text: `US market open · ${left(close - now)} to the close (${at(close)})` };
  if (open - now < 5.5 * 3600) return { state: 'pre', text: `Pre-market · ${left(open - now)} to the open ${at(open)}` };
  return { state: 'closed', text: `US market closed · opens ${DAY.format(open * 1000)} ${at(open)}` };
}

/** The panels, named as v1's cards, in the order the page reads, with their place in the Dashboard's grid (12 columns). */
export const TODAY_PANELS = [
  { id: 'today-market', title: 'Market · last close', x: 0, y: 0, w: 12, h: 6 },
  { id: 'today-calendar', title: 'Economic calendar · today', x: 0, y: 6, w: 6, h: 7 },
  { id: 'today-headlines', title: 'Latest headlines', x: 6, y: 6, w: 6, h: 7 },
  { id: 'today-earnings', title: 'Earnings · today and the next trading day', x: 0, y: 13, w: 6, h: 14 },
  { id: 'today-files', title: "Data freshness · the builder's files", x: 6, y: 13, w: 6, h: 14 },
] as const;
export type TodayId = (typeof TODAY_PANELS)[number]['id'];
/** Rows of the grid the panels take (two full days of earnings are the tallest, measured at 1187 px), so what stood on top starts under them. */
export const TODAY_H = 27;
