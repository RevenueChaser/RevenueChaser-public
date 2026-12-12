/** The editors behind the screener's filter bar (Fundamentals plan step 4, W6): one at a time, under the strip.
 *
 * Each editor only changes the `FilterState`; what a state lets through is `filters.ts`. The Sector and Theme
 * editors are cascades of selects, one per level, as deep as the picked node has children.
 */
import { useState, type ReactElement } from 'react';

import { GATES } from './select';
import {
  EARN_KEYS,
  GICS_LEVELS,
  MC_BUCKETS,
  MC_PRESET,
  RULE_LABEL,
  THEME_LEVELS,
  UNTHEMED,
  childrenOf,
  indexFamilies,
  pathTo,
  weekLabel,
  type Choice,
  type FilterMeta,
  type FilterState,
  type Tree,
} from './filters';

type Props = {
  id: string;
  state: FilterState;
  onChange: (next: FilterState) => void;
  meta: FilterMeta;
  now: Date;
  sectors: Tree;
  themes: Tree;
  /** Names per index with the index filter left out (v1's count beside each index); absent, no counts. */
  indexCounts?: Record<string, number>;
};

function Cascade({ label, levels, nodes, picked, onPick, unthemed }: {
  label: string;
  levels: string[];
  nodes: Tree;
  picked: Choice | null;
  onPick: (choice: Choice | null) => void;
  unthemed?: boolean;
}) {
  const path = picked === null || picked.key === UNTHEMED ? [] : pathTo(nodes, picked.key);
  const choose = (key: string, parent: string) => {
    if (key === UNTHEMED) onPick({ key, label: 'Unthemed', level: 1 });
    else if (key !== '') onPick({ key, label: nodes[key].label, level: nodes[key].level });
    else onPick(parent ? { key: parent, label: nodes[parent].label, level: nodes[parent].level } : null);
  };
  const selects: ReactElement[] = [];
  for (let i = 0, parent = ''; i <= path.length; parent = path[i], i += 1) {
    const kids = childrenOf(nodes, parent);
    if (kids.length === 0 && !(i === 0 && unthemed)) break;
    const value = i === 0 && picked?.key === UNTHEMED ? UNTHEMED : path[i] ?? '';
    const p = parent;
    selects.push(
      <select className="rc-input" key={`${i}-${p}`} aria-label={`${label}: ${levels[i] ?? ''}`} value={value} onChange={(e) => choose(e.target.value, p)}>
        <option value="">{i === 0 ? `All ${label.toLowerCase()}s` : `Any ${levels[i] ?? ''}`}</option>
        {kids.map((k) => (
          <option key={k} value={k}>
            {nodes[k].label}
          </option>
        ))}
        {i === 0 && unthemed && <option value={UNTHEMED}>Unthemed (no 10-K profile yet)</option>}
      </select>,
    );
  }
  return <div className="rc-filter-row">{selects}</div>;
}

/** The Index editor: the families on the left (S&P, Dow Jones, Russell, Nasdaq), the open family's indexes on the
 * right, each with its count when the screen gives counts. It opens on the picked index's family. */
function IndexPicker({ keys, name, counts, picked, onPick }: {
  keys: readonly string[];
  name: (key: string) => string;
  counts?: Record<string, number>;
  picked: string;
  onPick: (key: string) => void;
}) {
  const families = indexFamilies(keys, name);
  const [open, setOpen] = useState(() => families.find((f) => f.keys.includes(picked))?.family ?? families[0]?.family ?? '');
  const count = (k: string) =>
    counts === undefined ? null : <span className="rc-index-count">{(counts[k] ?? 0).toLocaleString('en-US')}</span>;
  const item = (k: string) => (
    <button type="button" key={k} className="rc-index-item" aria-pressed={picked === k} onClick={() => onPick(k)}>
      <span>{name(k)}</span>
      {count(k)}
    </button>
  );
  return (
    <div className="rc-index-picker" data-rc="index-picker">
      <div className="rc-index-families" role="group" aria-label="Index families">
        {item('all')}
        {families.map((f) => (
          <button
            type="button"
            key={f.family}
            className="rc-index-family"
            aria-expanded={f.family === open}
            onClick={() => setOpen(f.family)}
          >
            <span>{f.family}</span>
            <span className="rc-index-count" aria-hidden="true">
              ›
            </span>
          </button>
        ))}
      </div>
      <div className="rc-index-list" role="group" aria-label={`${open} indexes`}>
        {families.find((f) => f.family === open)?.keys.map(item)}
      </div>
    </div>
  );
}

export function FilterEditor({ id, state, onChange, meta, now, sectors, themes, indexCounts }: Props) {
  const set = (patch: Partial<FilterState>) => onChange({ ...state, ...patch });
  switch (id) {
    case 'rules':
      return (
        <div className="rc-filter-row" role="group" aria-label="Rules">
          {GATES.map((k) => (
            <button
              type="button"
              key={k}
              className="rc-chip"
              data-on={state.rules[k]}
              aria-pressed={state.rules[k]}
              onClick={() => set({ rules: { ...state.rules, [k]: !state.rules[k] } })}
            >
              {RULE_LABEL[k]}
            </button>
          ))}
        </div>
      );
    case 'index': {
      const name = (k: string) => (k === 'all' ? 'All' : meta.index_labels?.[k] ?? k);
      return <IndexPicker keys={meta.indexes ?? []} name={name} counts={indexCounts} picked={state.index} onPick={(k) => set({ index: k })} />;
    }
    case 'mc': {
      const millions = (v: number | null) => (v === null ? '' : String(v / 1e6));
      const read = (v: string) => (v.trim() === '' || Number.isNaN(Number(v)) ? null : Number(v) * 1e6);
      return (
        <form
          key={`${state.mc.min}-${state.mc.max}`}
          className="rc-filter-row"
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            set({ mc: { ...state.mc, min: read(String(f.get('min') ?? '')), max: read(String(f.get('max') ?? '')) } });
          }}
        >
          {MC_BUCKETS.map((b) => {
            const below = b.max <= (meta.floor_mc ?? 0);
            const on = state.mc.b.includes(b.key);
            return (
              <label key={b.key}>
                <input
                  type="checkbox"
                  checked={on}
                  disabled={below && !on}
                  onChange={() => set({ mc: { ...state.mc, b: on ? state.mc.b.filter((k) => k !== b.key) : [...state.mc.b, b.key] } })}
                />{' '}
                {b.label} {b.range}
              </label>
            );
          })}
          <input className="rc-input" name="min" type="number" min="0" step="1" placeholder="min $M" aria-label="Minimum, $ millions" defaultValue={millions(state.mc.min)} />
          <input className="rc-input" name="max" type="number" min="0" step="1" placeholder="max $M" aria-label="Maximum, $ millions" defaultValue={millions(state.mc.max)} />
          <button type="submit" className="rc-button">Apply</button>
          <button type="button" className="rc-button" onClick={() => set({ mc: { b: [], min: MC_PRESET.min, max: MC_PRESET.max } })}>
            {MC_PRESET.label}
          </button>
          <button type="button" className="rc-button" onClick={() => set({ mc: { b: [], min: null, max: null } })}>
            All sizes
          </button>
        </form>
      );
    }
    case 'gics':
      return <Cascade label="Sector" levels={GICS_LEVELS} nodes={sectors} picked={state.gics} onPick={(gics) => set({ gics })} />;
    case 'theme':
      return <Cascade label="Theme" levels={THEME_LEVELS} nodes={themes} picked={state.theme} onPick={(theme) => set({ theme })} unthemed />;
    case 'earnings':
      return (
        <div className="rc-filter-row" role="radiogroup" aria-label="Earnings week">
          {EARN_KEYS.map((k) => (
            <label key={k}>
              <input type="radio" name="rc-earn" checked={state.earn === k} onChange={() => set({ earn: k })} /> {weekLabel(k, now)}
            </label>
          ))}
          {meta.earnings_mode === 'mark' && (
            <label>
              <input type="checkbox" checked={state.earnFilter} onChange={(e) => set({ earnFilter: e.target.checked })} /> Filter (remove names
              outside the week)
            </label>
          )}
        </div>
      );
    default:
      return null;
  }
}
