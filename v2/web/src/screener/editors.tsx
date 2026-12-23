/** The editors behind the screener's filter bar (Fundamentals plan step 4, W6): one at a time, in the menu that drops
 * down under the filter's box.
 *
 * Each editor only changes the `FilterState`; what a state lets through is `filters.ts`. Index, Sector and Theme are
 * one tree menu each, folders opening in place (avo 12 Dec 2026).
 */
import { useRef, useState, type KeyboardEvent, type ReactElement } from 'react';

import {
  EARN_KEYS,
  GICS_LEVELS,
  MC_BUCKETS,
  MC_PRESET,
  THEME_LEVELS,
  UNTHEMED,
  childrenOf,
  fmtCap,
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
  /** Names per choice with this filter left out (`facetCounts`, v1's count beside each choice); absent, no counts. */
  counts?: Record<string, number>;
  /** Closes the menu after a one-pick choice (an index). */
  onDone?: () => void;
};

/** Every tree filter's menu (avo 12 Dec 2026: "subfolder şeklinde gruplandır", "tekrardan bir alt menüye gitmeye gerek
 * yok", and no second select inside the menu): the top level is listed in the menu itself and a folder opens in place
 * to its children. A pickable row's name picks it (Sector at any level keeps every name under it); a family that is not
 * a filter of its own (Index's S&P, Russell, ...) only opens. The picked row's folders start open. A choice with no
 * names is greyed (v1). Up and Down walk the rows, Right opens a folder, Left closes it or goes to the one above; with
 * `find`, a box over the list keeps the rows whose name, or a name under them, holds the text (v1's tree picker). */
function TreeMenu({ label, all, top, kids, name, level, count, find, pickable, picked, onPick }: {
  label: string;
  all: string;
  top: readonly string[];
  kids: (key: string) => readonly string[];
  name: (key: string) => string;
  /** The row's level in words, after its name (sector, industry group, ...). */
  level?: (key: string) => string;
  count?: (key: string) => number;
  /** The search box's placeholder; absent, no box. */
  find?: string;
  pickable: (key: string) => boolean;
  /** The picked key, null for all; `path` gives the folders above it. */
  picked: { key: string; path: readonly string[] } | null;
  onPick: (key: string | null) => void;
}) {
  const [open, setOpen] = useState<ReadonlySet<string>>(() => new Set(picked?.path ?? []));
  const [query, setQuery] = useState('');
  const menu = useRef<HTMLDivElement>(null);
  const q = query.trim().toLowerCase();
  const matches = (k: string): boolean => q === '' || name(k).toLowerCase().includes(q) || kids(k).some(matches);
  const toggle = (k: string) => setOpen((now) => (now.has(k) ? new Set([...now].filter((x) => x !== k)) : new Set([...now, k])));
  const num = (k: string) => {
    return count === undefined ? null : <span className="rc-index-count">{count(k).toLocaleString('en-US')}</span>;
  };
  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const items = [...(menu.current?.querySelectorAll<HTMLElement>('.rc-index-item') ?? [])];
    const at = items.indexOf(document.activeElement as HTMLElement);
    const box = menu.current?.querySelector('input');
    const key = items[at]?.dataset.key;
    if (at < 0) {
      if (e.key !== 'ArrowDown' || document.activeElement !== box) return;
      items.find((item) => item.getAttribute('aria-disabled') !== 'true')?.focus();
    } else if (e.key === 'ArrowDown') items[at + 1]?.focus();
    else if (e.key === 'ArrowUp') (items[at - 1] ?? box)?.focus();
    else if (e.key === 'ArrowRight' && key !== undefined) {
      if (kids(key).length > 0 && !open.has(key)) toggle(key);
    } else if (e.key === 'ArrowLeft' && key !== undefined) {
      if (open.has(key)) toggle(key);
      else items.find((item) => item.dataset.key === items[at].dataset.parent)?.focus();
    } else return;
    e.preventDefault();
  }
  const row = (k: string, depth: number, parent?: string): ReactElement | null => {
    if (!matches(k)) return null;
    const children = kids(k);
    const folder = children.length > 0;
    const isOpen = q !== '' || open.has(k);
    const none = pickable(k) && picked?.key !== k && count?.(k) === 0;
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
          {/* A list of buttons, not an ARIA tree: a pick is the current one, a family only opens. */}
          <button
            type="button"
            className="rc-index-item"
            data-folder={folder && !pickable(k)}
            data-key={k}
            data-parent={parent}
            aria-disabled={none || undefined}
            aria-current={picked?.key === k ? 'true' : undefined}
            aria-expanded={folder && !pickable(k) ? isOpen : undefined}
            onClick={() => (none ? undefined : pickable(k) ? onPick(k) : toggle(k))}
          >
            <span>
              {name(k)}
              {level !== undefined && level(k) !== '' && <span className="rc-tree-level">{level(k)}</span>}
            </span>
            {num(k)}
          </button>
        </div>
        {folder && isOpen && (
          <div role="group" aria-label={name(k)}>
            {children.map((c) => row(c, depth + 1, k))}
          </div>
        )}
      </div>
    );
  };
  return (
    <div className="rc-index-menu" role="group" aria-label={label} ref={menu} onKeyDown={onKeyDown}>
      {find !== undefined && (
        <input className="rc-input" type="search" placeholder={find} aria-label={find} value={query} onChange={(e) => setQuery(e.target.value)} />
      )}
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

export function FilterEditor({ id, state, onChange, meta, now, sectors, themes, rules, counts, onDone }: Props) {
  const set = (patch: Partial<FilterState>) => onChange({ ...state, ...patch });
  const count = counts === undefined ? undefined : (k: string) => counts[k] ?? 0;
  const num = (k: string) => count !== undefined && <span className="rc-index-count">{count(k).toLocaleString('en-US')}</span>;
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
          count={count}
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
                />
                <span>
                  {b.label} {b.range}
                </span>
                {below ? <span className="rc-index-count">below this board&apos;s {fmtCap(meta.floor_mc ?? 0)} floor</span> : num(b.key)}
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
          find={id === 'gics' ? 'Search sectors and industries' : 'Search themes'}
          level={(k) => (id === 'gics' ? GICS_LEVELS : THEME_LEVELS)[(nodes[k]?.level ?? 0) - 1] ?? ''}
          count={count}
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
              <input type="radio" name="rc-earn" checked={state.earn === k} onChange={() => set({ earn: k })} /> <span>{weekLabel(k, now)}</span>
              {num(k === 'any' ? 'all' : k)}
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
