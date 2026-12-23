/** The texts every screener board's kit shares, as pure functions: v1's own sentences and forms from
 * `core/reporting_common.py`, `core/scan_quality.py` and `core/funnel.py`, with the markup taken out. A board's own
 * words stay in its kit (`fund.ts`, `swing.ts`). Nothing is recomputed.
 */
import { dayText } from '../format/format';

type Obj = Record<string, unknown>;

export function obj(v: unknown): Obj {
  return typeof v === 'object' && v !== null && !Array.isArray(v) ? (v as Obj) : {};
}
export function int(v: unknown): number {
  return typeof v === 'number' && Number.isFinite(v) ? Math.trunc(v) : 0;
}
/** v1 `_fmt_int`: `0` for none, grouped thousands otherwise. */
export function fmtInt(v: unknown): string {
  return v === null || v === undefined ? '0' : Math.trunc(Number(v)).toLocaleString('en-US');
}

export const LOADING_TEXT = 'Loading the scan…';
/** v1's did-not-load line without its "Press Refresh." (W18: v2 has no Refresh press). */
export function didNotLoadText(detail: string): string {
  return `The scan did not load (${detail}).`;
}
/** v1 `no_data_hint`: what to do next; empty when the message already says it. */
function noDataHint(reason: string): string {
  if (['no_universe_stored', 'universe_loading', 'no_scan_stored'].includes(reason)) return '';
  return 'Run Fetch again once the price source is reachable; the demo fixture is not shown for real runs.';
}
/** v1's no-data text (message, then the hint), or null when the run has data. */
export function noDataText(head: Obj | null): string | null {
  if (!head?.no_data) return null;
  const hint = noDataHint(String(head.no_data_reason ?? ''));
  return `${String(head.no_data_message || 'No data.')}${hint ? ` ${hint}` : ''}`;
}

export const DISCLAIMER = 'For information only, not financial advice.';
export const ALL_GOOD_TEXT = 'No data problem on this scan.';
export const RULE_LINES = 3; // avo D5 = B: three rule lines, then "Show all rules"

/** v1 `regime_parts`: the label and the momentum phrase; `None` is unknown, never RISK-ON. */
export function regime(r: unknown): { label: string; momentum: string; tone: 'pos' | 'neg' | 'neutral' } {
  if (r === 'RISK-ON') return { label: 'RISK-ON', momentum: 'momentum in its favor', tone: 'pos' };
  if (r === 'RISK-OFF') return { label: 'RISK-OFF', momentum: 'momentum against it', tone: 'neg' };
  return { label: '—', momentum: 'momentum unknown (no SPY trend)', tone: 'neutral' };
}

/** One count of the SCAN strip; `comparison` is v1's small line under it, the count's title here. */
export type ScanTile = { label: string; value: string; comparison: string };

/** v1 `funnel_panel_html`'s rows as text: label, signed count, "by design" / "needs a look", the names. */
export function funnelRows(steps: unknown): Array<{ label: string; count: string; note: string; names: string }> {
  if (!Array.isArray(steps)) return [];
  return steps.map(obj).map((st) => {
    const drop = st.kind === 'drop';
    const tickers = Array.isArray(st.tickers) ? st.tickers.map(String) : [];
    const more = int(st.count) - tickers.length;
    return {
      label: String(st.label ?? ''),
      count: `${drop ? '−' : ''}${String(st.count ?? '')}`,
      note: drop ? (st.by_design ? 'by design' : 'needs a look') : '',
      names: tickers.length ? `${tickers.join(', ')}${more > 0 ? ` and ${more} more` : ''}` : '',
    };
  });
}

/** v1 `universe_provenance_html`: the identity spine and its market caps (`universe_spine`), or the old store's form. */
export function provenance(head: Obj | null): string | null {
  const by = head?.universe_refreshed_by;
  const ms = Date.parse(String(head?.universe_generated_at ?? ''));
  const ts = Number.isFinite(ms)
    ? `${new Date(ms).toLocaleString('en-US', { month: 'short', day: '2-digit', year: 'numeric', timeZone: 'UTC' })} ` +
      `${new Date(ms).toISOString().slice(11, 16)} UTC`
    : String(head?.universe_generated_at ?? '');
  if (head?.universe_spine) {
    const spine = obj(head.universe_spine);
    return [
      'Universe: identity spine (SEC company tickers, OpenFIGI, Compustat, index fund files)',
      spine.source_as_of && `SEC file of ${String(spine.source_as_of)}`,
      spine.built_at && `built ${String(spine.built_at)}`,
      spine.market_caps === false ? 'market caps: none loaded yet' : by && `market caps refreshed by ${String(by)}${ts ? ` ${ts}` : ''}`,
      head.universe_partial && 'market caps partly stale',
    ].filter(Boolean).join(' · ');
  }
  const partial = head?.universe_partial ? ' · partial fetch' : '';
  if (!by) return partial ? `Universe${partial}` : null;
  return `Universe refreshed by ${String(by)}${ts ? ` · ${ts}` : ''}${partial}`;
}

export function ruleMark(passed: unknown): '✓' | '✗' | '?' {
  return passed === true ? '✓' : passed === false ? '✗' : '?';
}

const DAY = 864e5;
/** `as of 8 Dec · 2 days ago` (avo D6 = A): the data's day (`data_asof`), never the envelope's `built_at`
 * (`core/v2_envelope.py`). */
export function whenText(asof: string | null, nowMs: number): string {
  const ms = asof ? Date.parse(asof) : NaN;
  if (!Number.isFinite(ms)) return 'as of unknown';
  const days = Math.max(0, Math.floor((nowMs - ms) / DAY));
  return `as of ${dayText(ms, nowMs)} · ${days === 0 ? 'today' : days === 1 ? '1 day ago' : `${days} days ago`}`;
}
