/** The trail page: every fund's path over the weeks chosen, a dot a week (v1 `report.py` `_trail_html`, on the map's own scale
 * and completed weeks). */
import { useEffect, useMemo, useState } from 'react';

import { readLive } from '../board/live';
import { Notice } from '../components';
import { plainDays } from '../format/format';
import { labelOf, shows, trailPaths, type Board, type Place, type Trail } from './data';
import { RotationMap } from './RotationMap';

const LEGEND = [
  "Each line is one fund's path over the weeks chosen. The newest week is the largest dot, older ones shrink; the arrow points the way it went since the week before. Clockwise is the usual turn.",
  'Point at a path to see it alone, at a dot for its week.',
];

export function TrailPage({ d, place, go, turn }: { d: Board; place: Place; go: (to: Partial<Place>) => void; turn: number }) {
  const [t, setT] = useState<Trail | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [hidden, setHidden] = useState<ReadonlySet<string>>(new Set());
  const [focus, setFocus] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    readLive<Trail>(`rotation/v2/trail${place.start === null || place.end === null ? '' : `?start=${place.start}&end=${place.end}`}`)
      .then((body) => {
        if (!live) return;
        setT(body);
        setFailed(null);
      })
      .catch((e: unknown) => live && setFailed(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [place.start, place.end, turn]);
  const paths = useMemo(() => (t === null ? [] : trailPaths(t, d, place, hidden)), [t, d, place, hidden]);
  const all = (t?.etfs ?? []).filter((e) => shows(e, d, place));
  const start = place.start ?? t?.start ?? '';
  const end = place.end ?? t?.end ?? '';
  const pick = (label: string, value: string, to: (week: string) => { start: string; end: string }) => (
    <label>
      {label}{' '}
      <select className="rc-input" aria-label={label} value={value} onChange={(e) => go(to(e.target.value))}>
        {t?.weeks.map((w) => <option key={w.week} value={w.week}>{`${w.label} · ${plainDays(w.day)}`}</option>)}
      </select>
    </label>
  );
  const toggle = (ticker: string) =>
    setHidden((was) => {
      const next = new Set(was);
      if (!next.delete(ticker)) next.add(ticker);
      return next;
    });
  return (
    <section className="rc-ro-panel" data-rc="rotation-trail" aria-label="Rotation trail">
      {failed !== null && <Notice tone="neg">{`The trail could not be read (${failed}). Press Refresh to try again.`}</Notice>}
      {t === null && failed === null && <p className="rc-ro-quiet" role="status">Reading the trail…</p>}
      {t !== null && t.weeks.length === 0 && <Notice>No stored snapshots in range</Notice>}
      {t !== null && t.weeks.length > 0 && (
        <>
          <div className="rc-ro-pick">
            {/* A start after the end takes the end with it, and the other way round. */}
            {pick('From', start, (week) => ({ start: week, end: week > end ? week : end }))}
            {pick('To', end, (week) => ({ start: week < start ? week : start, end: week }))}
          </div>
          <div className="rc-ro-trail">
            <RotationMap paths={paths} focus={focus} onFocus={(ticker) => setFocus((was) => (was === ticker ? null : ticker))} trail label="Rotation trail: each fund's path, a dot a week" />
            <div>
              <fieldset className="rc-ro-picker">
                <legend>Show tickers</legend>
                <button type="button" className="rc-button" onClick={() => setHidden(new Set())}>All</button>{' '}
                <button type="button" className="rc-button" onClick={() => setHidden(new Set(all.map((e) => e.ticker)))}>None</button>
                {all.map((e) => (
                  <label key={e.ticker} className="rc-check">
                    <input type="checkbox" checked={!hidden.has(e.ticker)} onChange={() => toggle(e.ticker)} /> {labelOf(e)}
                  </label>
                ))}
              </fieldset>
              {LEGEND.map((p) => <p key={p} className="rc-ro-quiet">{p}</p>)}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
