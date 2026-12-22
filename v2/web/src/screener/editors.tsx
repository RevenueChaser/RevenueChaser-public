/** The editors behind the screener's filter bar (Fundamentals plan step 4, W6): one at a time, in the menu that drops
 * down under the filter's box.
 *
 * Each editor only changes the `FilterState`; what a state lets through is `filters.ts`. Index, Sector and Theme are
 * one tree menu each, folders opening in place (avo 12 Dec 2026).
 */
import { useState, type ReactElement } from 'react';

import {
  EARN_KEYS,
  MC_BUCKETS,
  MC_PRESET,
  UNTHEMED,
  childrenOf,
  indexFamilies,
  pathTo,
  weekLabel,
  type Choice,
  type FilterMeta,
  type FilterState,
  type RuleChips,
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
  /** The board's rule chips (its kit's); absent on a board without the Rules filter. */
  rules?: RuleChips | null;
  /** Names per index with the index filter left out (v1's count beside each index); absent, no counts. */
  indexCounts?: Record<string, number>;
  /** Closes the menu after a one-pick choice (an index). */
  onDone?: () => void;
};

/** Every tree filter's menu (avo 12 Dec 2026: "subfolder şeklinde gruplandır", "tekrardan bir alt menüye gitmeye gerek
 * yok", and no second select inside the menu): the top level is listed in the menu itself and a folder opens in place
 * to its children. A pickable row's name picks it (Sector at any level keeps every name under it); a family that is not
 * a filter of its own (Index's S&P, Russell, ...) only opens. The picked row's folders start open. */
function TreeMenu({ label, all, top, kids, name, count, pickable, picked, onPick }: {
  label: string;
  all: string;
  top: readonly string[];
  kids: (key: string) => readonly string[];
  name: (key: string) => string;
  count?: (key: string) => number | undefined;
  pickable: (key: string) => boolean;
  /** The picked key, null for all; `path` gives the folders above it. */
  picked: { key: string; path: readonly string[] } | null;
  onPick: (key: string | null) => void;
}) {
  const [open, setOpen] = useState<ReadonlySet<string>>(() => new Set(picked?.path ?? []));
  const toggle = (k: string) => setOpen((now) => (now.has(k) ? new Set([...now].filter((x) => x !== k)) : new Set([...now, k])));
  const num = (k: string) => {
    const n = count?.(k);
    return n === undefined ? null : <span className="rc-index-count">{n.toLocaleString('en-US')}</span>;
  };
  const row = (k: string, depth: number): ReactElement => {
    const children = kids(k);
    const folder = children.length > 0;
    const isOpen = open.has(k);
    return (
      <div key={k}>
        <div className="rc-tree-row" style={{ paddingLeft: `${depth * 1.25}em` }}>
          {folder ? (
            // A family's own name opens it too, so its caret is no second tab stop.
            <button
              type="button"
              className="rc-tree-caret"
              aria-label={`${isOpen ? 'Close' : 'Open'} ${name(k)}`}
              aria-expanded={isOpen}
              tabIndex={pickable(k) ? undefined : -1}
              aria-hidden={pickable(k) ? undefined : true}
              onClick={() => toggle(k)}
            >
              {isOpen ? '▾' : '▸'}
            </button>
          ) : (
            <span className="rc-tree-caret" aria-hidden="true" />
          )}
          {/* A list of buttons, not an ARIA tree (no arrow keys here): a pick is the current one, a family only opens. */}
          <button
            type="button"
            className="rc-index-item"
            data-folder={folder && !pickable(k)}
            aria-current={picked?.key === k ? 'true' : undefined}
            aria-expanded={folder && !pickable(k) ? isOpen : undefined}
            onClick={() => (pickable(k) ? onPick(k) : toggle(k))}
          >
            <span>{name(k)}</span>
            {num(k)}
          </button>
        </div>
        {folder && isOpen && (
          <div role="group" aria-label={name(k)}>
            {children.map((c) => row(c, depth + 1))}
          </div>
        )}
      </div>
    );
  };
  return (
    <div className="rc-index-menu" role="group" aria-label={label}>
      <div className="rc-tree-row">
        <span className="rc-tree-caret" aria-hidden="true" />
        <button type="button" className="rc-index-item" aria-current={picked === null ? 'true' : undefined} onClick={() => onPick(null)}>
          <span>{all}</span>
          {num('all')}
        </button>
      </div>
      {top.map((k) => row(k, 0))}
    </div>
  );
}

const FAMILY = 'family:';

export function FilterEditor({ id, state, onChange, meta, now, sectors, themes, rules, indexCounts, onDone }: Props) {
  const set = (patch: Partial<FilterState>) => onChange({ ...state, ...patch });
  switch (id) {
    case 'rules':
      return (
        <div className="rc-filter-row" role="group" aria-label={rules?.label}>
          {(rules?.chips ?? []).map(({ key: k, label }) => (
            <button
              type="button"
              key={k}
              className="rc-chip"
              data-on={state.rules[k]}
              aria-pressed={state.rules[k]}
              onClick={() => set({ rules: { ...state.rules, [k]: !state.rules[k] } })}
            >
              {label}
            </button>
          ))}
        </div>
      );
    case 'index': {
      const indexName = (k: string) => meta.index_labels?.[k] ?? k;
      const families = indexFamilies(meta.indexes ?? [], indexName);
      const members = Object.fromEntries(families.map((f) => [FAMILY + f.family, f.keys]));
      const home = families.find((f) => f.keys.includes(state.index));
      return (
        <TreeMenu
          key={id}
          label="Index"
          all="All"
          top={Object.keys(members)}
          kids={(k) => members[k] ?? []}
          name={(k) => (k.startsWith(FAMILY) ? k.slice(FAMILY.length) : indexName(k))}
          count={indexCounts === undefined ? undefined : (k) => indexCounts[k] ?? 0}
          pickable={(k) => !k.startsWith(FAMILY)}
          picked={state.index === 'all' ? null : { key: state.index, path: home ? [FAMILY + home.family] : [] }}
          onPick={(k) => {
            set({ index: k ?? 'all' });
            onDone?.();
          }}
        />
      );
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
    case 'theme': {
      const nodes = id === 'gics' ? sectors : themes;
      const choice = id === 'gics' ? state.gics : state.theme;
      const unthemed = id === 'theme';
      const pick = (k: string | null): Choice | null =>
        k === null ? null : k === UNTHEMED ? { key: k, label: 'Unthemed', level: 1 } : { key: k, label: nodes[k].label, level: nodes[k].level };
      return (
        <TreeMenu
          key={id}
          label={id === 'gics' ? 'Sector' : 'Theme'}
          all={id === 'gics' ? 'All sectors' : 'All themes'}
          top={[...childrenOf(nodes, ''), ...(unthemed ? [UNTHEMED] : [])]}
          kids={(k) => (k === UNTHEMED ? [] : childrenOf(nodes, k))}
          name={(k) => (k === UNTHEMED ? 'Unthemed (no 10-K profile yet)' : nodes[k]?.label ?? k)}
          pickable={() => true}
          picked={choice === null ? null : { key: choice.key, path: choice.key === UNTHEMED ? [] : pathTo(nodes, choice.key).slice(0, -1) }}
          onPick={(k) => {
            set(id === 'gics' ? { gics: pick(k) } : { theme: pick(k) });
            onDone?.();
          }}
        />
      );
    }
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
