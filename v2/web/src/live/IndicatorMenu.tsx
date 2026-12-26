/** The rows under the chart's `Indicators` button: what is on, its numbers, and what can be added (#1684). It stands in
 * the page and not over it, so the chart is in sight while it changes. */
import { idOf, nextKey, valuesOf, withValue, type Registry } from './indicators';

type Props = { registry: Registry; on: string[]; onChange: (keys: string[]) => void };

export function IndicatorMenu({ registry, on, onChange }: Props) {
  const row = (key: string) => registry.indicators.find((r) => r.id === idOf(key));
  const used = (pane: string) => on.filter((k) => row(k)?.pane === pane).length;
  return (
    <div className="rc-ind" data-rc="indicator-menu">
      {on.length > 0 && (
        <ul>
          {on.map((key, at) => {
            const r = row(key);
            if (r === undefined) return null;
            const values = valuesOf(key);
            const name = `${r.label} ${values.join(', ')}`.trim();
            return (
              <li key={key}>
                <span className="rc-legend-swatch" style={{ background: `var(--c${at + 1})` }} aria-hidden="true" />
                <b>{r.label}</b>
                {r.params.map((p, i) => (
                  <label key={p.name}>
                    {p.name}
                    <input
                      type="number" min={p.min} max={p.max} step={p.step} defaultValue={values[i]}
                      title={`${p.min} to ${p.max}`}
                      onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }}
                      onBlur={(e) => {
                        const box = e.currentTarget;
                        const next = withValue(key, i, box.valueAsNumber);
                        // A number out of its limits, or a line that is on already, goes back to what it was.
                        if (!box.validity.valid || box.value === '' || (next !== key && on.includes(next))) box.value = String(values[i]);
                        else if (next !== key) onChange(on.map((k) => (k === key ? next : k)));
                      }}
                    />
                  </label>
                ))}
                <button type="button" className="rc-button" aria-label={`Remove ${name}`} onClick={() => onChange(on.filter((k) => k !== key))}>×</button>
              </li>
            );
          })}
        </ul>
      )}
      <p>
        <span>Add</span>
        {registry.indicators.map((r) => {
          const next = nextKey(r, on);
          const full = used(r.pane) >= registry.limits[r.pane];
          const why = next === null ? `${r.label} is on already`
            : full ? `At most ${registry.limits[r.pane]} ${r.pane === 'price' ? 'over the candles' : 'under them'}` : undefined;
          return (
            <button key={r.id} type="button" className="rc-button" disabled={why !== undefined} title={why ?? r.rule}
              onClick={() => next !== null && onChange([...on, next])}>{r.label}</button>
          );
        })}
        <span>At most {registry.limits.price} over the candles and {registry.limits.own} under them.</span>
      </p>
    </div>
  );
}
