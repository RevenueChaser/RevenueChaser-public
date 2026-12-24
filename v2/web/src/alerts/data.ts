/** avo's price alerts (#1238 step 17): the dashboard keeps them (`core/alert_store.py`), the live lane checks them
 * (`v2/live/alerts.py`), and the door says how the watch goes (`GET /api/v1/alerts`). */
import { stamp } from '../format/format';

export type Op = 'above' | 'below';
export type Message = { key: string; title: string; text: string; at: number; alert?: string; ticker?: string; price?: number; note?: string };
export type Alert = { id: string; ticker: string; op: Op; price: number; note: string; armed_at: number; armed: boolean; fired: Message | null };
export type Kept = { alerts: Alert[]; fired: Message[]; armed: number; armed_max: number };

/** The door's answer. Times are epoch seconds. */
export type Watch = {
  /** When the live lane last read the alerts. */
  at: number;
  /** The New York session that is on or comes next. */
  open: number;
  close: number;
  watched: boolean;
  why: string;
  quotes: Record<string, { last?: number; ts: number }>;
  not_live: Record<string, string>;
  phone_asked: number | null;
};

export const OPS: Record<Op, string> = { above: 'at or above', below: 'at or below' };

/** Two decimals, up to four when the price has them, as the messages write it (`core/alert_store.money`). */
export function money(value: number): string {
  return value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 4 });
}

/** How far the price still has to go, from the last price. */
export function distance(alert: Alert, last: number | undefined): string {
  if (last === undefined || !(last > 0)) return '—';
  if (alert.op === 'above' ? last >= alert.price : last <= alert.price) return 'reached';
  return `${(Math.abs(alert.price / last - 1) * 100).toFixed(1)}%`;
}

export type Line = { tone: 'pos' | 'amber' | 'neutral'; text: string };

/** Whether the armed alerts are watched now. `watch` is null when the door has no word from the live lane. */
export function watchLine(armed: number, watch: Watch | null, why: string | null, nowMs: number): Line {
  if (armed === 0) return { tone: 'neutral', text: 'No alert is armed.' };
  const many = `${armed} alert${armed === 1 ? '' : 's'}`;
  if (watch === null) return { tone: 'amber', text: `${many} armed, but nothing watches them now: ${why ?? 'no answer from the live prices'}.` };
  const now = nowMs / 1000;
  if (now < watch.open) return { tone: 'neutral', text: `${many} armed. New York is closed; watching starts ${stamp(watch.open * 1000, nowMs)}.` };
  if (now >= watch.close) return { tone: 'neutral', text: `${many} armed. New York is closed.` };
  if (watch.watched) return { tone: 'pos', text: `${many} watched live until ${stamp(watch.close * 1000, nowMs)}.` };
  return { tone: 'amber', text: `${many} armed, not watched now: ${watch.why || 'live prices are late'}.` };
}

export function phoneLine(asked: number | null | undefined, nowMs: number): string {
  if (asked === undefined || asked === null) return 'The phone app has not asked for messages yet.';
  return `The phone last asked for messages at ${stamp(asked * 1000, nowMs)}.`;
}

/** The typed price, or null when it is no price. A comma is read as a decimal point when it can be nothing else. */
export function priceFrom(text: string): number | null {
  const t = text.trim().replace('$', '');
  const plain = /^\d{1,3}(,\d{3})+(\.\d+)?$/.test(t) ? t.replaceAll(',', '') : t.replace(',', '.');
  const n = /^(\d+\.?\d*|\.\d+)$/.test(plain) ? Number(plain) : Number.NaN;
  return Number.isFinite(n) && n > 0 ? n : null;
}

const KEPT = '/api/v1/proxy/api/settings/alerts';

/** A press that needs a yes first: the alert is already true at the newest close. */
export class NeedsYes extends Error {}

type Answer = Partial<Kept> & { ok?: boolean; errors?: string[]; error?: string; detail?: string; ask?: string };

/** The alerts as they stand, or after one press; a refusal is thrown with its words. */
export async function kept(press?: 'save' | 'arm' | 'delete', body?: object): Promise<Kept> {
  const init: RequestInit =
    press === undefined
      ? { cache: 'no-store' }
      : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-RC-Panel': 'v2' }, body: JSON.stringify(body) };
  const r = await fetch(press === undefined ? KEPT : `${KEPT}/${press}`, init);
  const answer = (await r.json().catch(() => ({}))) as Answer;
  if (r.status === 409 && answer.ask !== undefined) throw new NeedsYes(answer.ask);
  if (!r.ok || answer.ok !== true) throw new Error(answer.errors?.join('; ') ?? answer.error ?? answer.detail ?? `HTTP ${r.status}`);
  return answer as Kept;
}

export async function readWatch(): Promise<Watch> {
  const r = await fetch('/api/v1/alerts', { cache: 'no-store' });
  const answer = (await r.json().catch(() => ({}))) as Watch & { detail?: string };
  if (!r.ok) throw new Error(answer.detail ?? `HTTP ${r.status}`);
  return answer;
}
