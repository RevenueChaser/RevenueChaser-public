/** The saved screens beside the table (#2388; avo 23 Dec 2026, "B: Yine de yap"): Default, then the saved views A-Z, each
 * with its criteria in words. The picked one carries the list's row count, and says so once its filters were changed. */
import type { ScreenKit } from './kit';
import { barFilters, filtersFrom, type FilterMeta } from './filters';
import { DEFAULT_VIEW, type ScreenState, type ScreenViews } from '../components/views';

/** A screen's criteria in the filter bar's own words; `null` is Default. */
export function criteriaOf(state: ScreenState | null, kit: Pick<ScreenKit, 'rules' | 'tuned'>, meta: FilterMeta, now: Date, firstTab: string): string[] {
  const s = state ?? {};
  const F = { ...filtersFrom(s.filters, kit.rules), q: typeof s.query === 'string' ? s.query : '' };
  return [
    ...(typeof s.tab === 'string' && s.tab !== '' && s.tab !== firstTab ? [s.tab] : []),
    ...barFilters(F, meta, now, kit.rules).filter((f) => f.on).map((f) => `${f.label}: ${f.value}`),
    ...(s.thresholds !== null && typeof s.thresholds === 'object' ? kit.tuned?.(s.thresholds) ?? ['Own thresholds'] : []),
  ];
}

export function ScreensRail({
  views,
  criteria,
  now,
  count,
}: {
  views: Pick<ScreenViews, 'names' | 'saved' | 'active' | 'pick'>;
  criteria: (state: ScreenState | null) => string[];
  /** What the screen shows now, as SAVE would keep it. */
  now: ScreenState;
  count: number;
}) {
  const current = criteria(now);
  // The words say only that the thresholds are own ones, so their values are compared too.
  const same = (a: ScreenState | null, b: ScreenState | null) => {
    const key = (s: ScreenState | null) => JSON.stringify([criteria(s), Object.entries(s?.thresholds ?? {}).sort()]);
    return key(a) === key(b);
  };
  return (
    <nav className="rc-screens" data-rc="saved-screens" aria-label="Saved screens">
      <h2 className="rc-screens-title">Saved screens</h2>
      <ul>
        {[DEFAULT_VIEW, ...views.names].map((name) => {
          const saved = name === DEFAULT_VIEW ? null : views.saved[name]?.screen ?? null;
          const kept = criteria(saved);
          const on = name === views.active;
          const changed = on && !same(saved, now);
          return (
            <li key={name}>
              <button type="button" className="rc-screens-pick" aria-pressed={on} onClick={() => views.pick(name)}>
                <span className="rc-screens-name">
                  <span>{name}</span>
                  {on && <span className="rc-screens-count">{count.toLocaleString('en-US')}</span>}
                </span>
                {changed && <span className="rc-screens-changed">Changed, not saved</span>}
                {((changed ? current : kept).length > 0 ? (changed ? current : kept) : ['No filters']).map((line) => (
                  <span className="rc-screens-line" key={line}>
                    {line}
                  </span>
                ))}
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
