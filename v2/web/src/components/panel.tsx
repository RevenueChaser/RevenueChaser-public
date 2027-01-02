/** The panel's four parts (contract §7), its footer line, and the panel-level bodies: tile strip and judgement. */
import { useEffect, useRef, useState, type ReactNode } from 'react';

import type { FooterSpec, Tone } from '../board/envelope';
import { footerLine } from '../format/format';
import { Badge, DeltaChip, SegmentedControl } from './primitives';
import { Sparkline } from './cells';

/** `panel-footer`: `source · as of <HH:MM Amsterdam, or the day for a day-only as-of> · <age> · <delay or build id>`, in that order (§7). */
export function PanelFooter(spec: FooterSpec) {
  return (
    <p className="rc-panel-footer" data-rc="panel-footer">
      {footerLine(spec)}
    </p>
  );
}

export type PanelProps = {
  title: string;
  /** Printed after a dot in the header strip (contract §7). */
  scope?: string;
  /** The 3 px coloured tick of the header strip. */
  tone?: Tone;
  count?: number;
  /** The one-sentence description and the honest scope, shown in the panel menu (contract §7). */
  description: string;
  honestScope: string;
  segmented?: { options: readonly string[]; selected: string; onSelect: (option: string) => void; label: string };
  footer: FooterSpec;
  onAdd?: () => void;
  children: ReactNode;
  /** A banner above the body: sample, stale or partial data (contract §8). */
  banner?: ReactNode;
  /** The sentence a board shows above a table when it draws a subset (contract §7). */
  subsetNote?: string;
};

/** `panel`: the four parts, always — header strip, optional segmented control, body, footer line (contract §7). */
export function Panel({
  title,
  scope,
  tone = 'sky',
  count,
  description,
  honestScope,
  segmented,
  footer,
  onAdd,
  children,
  banner,
  subsetNote,
}: PanelProps) {
  return (
    <section className="rc-panel" data-rc="panel" aria-label={title}>
      <header className="rc-panel-head">
        <span className="rc-panel-tick" data-tone={tone} aria-hidden="true" />
        <h2 className="rc-panel-title">
          {title}
          {scope !== undefined && <span className="rc-panel-scope"> · {scope}</span>}
        </h2>
        <span className="rc-panel-spacer" />
        {count !== undefined && <Badge tone="neutral">{count.toLocaleString('en-US')}</Badge>}
        {onAdd !== undefined && (
          <button type="button" className="rc-icon-button" onClick={onAdd} aria-label={`Add to ${title}`}>
            <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">
              <path d="M8 3v10M3 8h10" stroke="currentColor" strokeWidth="1.4" fill="none" />
            </svg>
          </button>
        )}
        <details className="rc-panel-menu" data-rc="panel-menu">
          <summary className="rc-icon-button" aria-label={`${title} menu`}>
            <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">
              <path d="M2.5 4.5h11M2.5 8h11M2.5 11.5h11" stroke="currentColor" strokeWidth="1.4" fill="none" />
            </svg>
          </summary>
          <div className="rc-panel-menu-body">
            <p className="rc-panel-description">{description}</p>
            <p className="rc-panel-honest">{honestScope}</p>
          </div>
        </details>
      </header>
      {segmented !== undefined && (
        <div className="rc-panel-segmented">
          <SegmentedControl {...segmented} />
        </div>
      )}
      {banner}
      {subsetNote !== undefined && <p className="rc-panel-subset">{subsetNote}</p>}
      <div className="rc-panel-body">{children}</div>
      <PanelFooter {...footer} />
    </section>
  );
}

/** A list of names with their values, one to a line; a `strong` line is the list's result. */
export function PairList({ rows, muted = false }: { rows: ReadonlyArray<readonly [label: ReactNode, value: ReactNode, strong?: boolean]>; muted?: boolean }) {
  return (
    <dl className="rc-pairs" data-muted={muted || undefined}>
      {rows.map(([label, value, strong], i) => (
        <div key={typeof label === 'string' ? label : i} data-strong={strong || undefined}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export type TileProps = {
  label: string;
  value: string;
  delta?: { value: number; label?: string };
  /** The comparison line: a line under a figure is data, never a description (contract §5.2). */
  comparison?: string;
  sparkline?: readonly number[];
  /** The sparkline's series is one where a rise is bad news (#2098). */
  upIsBad?: boolean;
  /** `warn`: a figure below its gate, as v1's "stat warn" (Value Chain precision, #2094); `pos` and `neg`: its sign. */
  tone?: 'warn' | 'pos' | 'neg';
};

/** `tile`: caps label · big value · delta chip · comparison line · optional sparkline (contract §9). */
export function Tile({ label, value, delta, comparison, sparkline, upIsBad, tone }: TileProps) {
  return (
    <div className="rc-tile" data-rc="tile" data-tone={tone}>
      <span className="rc-tile-label">{label}</span>
      <span className="rc-tile-value">{value}</span>
      {delta !== undefined && <DeltaChip value={delta.value} label={delta.label} />}
      {comparison !== undefined && <span className="rc-tile-comparison">{comparison}</span>}
      {sparkline !== undefined && <Sparkline points={sparkline} label={`${label} trend`} upIsBad={upIsBad} />}
    </div>
  );
}

export type JudgementCardProps = {
  title: string;
  /** One big verdict word (contract §9). */
  verdict: string;
  tone: Tone;
  metrics: ReadonlyArray<{ label: string; value: string }>;
  /** The rationale names the yardstick. No score without its rule (contract §9, §12). */
  rationale: string;
};

/** `judgement-card`: coloured top rule · caps title · one verdict word · three metric lines · a rationale. */
export function JudgementCard({ title, verdict, tone, metrics, rationale }: JudgementCardProps) {
  return (
    <div className="rc-judgement" data-rc="judgement-card" data-tone={tone}>
      <span className="rc-judgement-rule" aria-hidden="true" />
      <span className="rc-judgement-title">{title}</span>
      <strong className="rc-judgement-verdict">{verdict}</strong>
      <dl className="rc-judgement-metrics">
        {metrics.map((metric) => (
          <div className="rc-judgement-metric" key={metric.label}>
            <dt>{metric.label}</dt>
            <dd>{metric.value}</dd>
          </div>
        ))}
      </dl>
      <p className="rc-judgement-rationale">{rationale}</p>
    </div>
  );
}

export type LegendProps = {
  /** The legend names every series, in words, with its own number where it has one (contract §10). */
  entries: ReadonlyArray<{ name: string; token: string; value?: string; strength?: number }>;
};

/** `legend`: a colour key with no names is incomplete (contract §10). */
export function Legend({ entries }: LegendProps) {
  return (
    <ul className="rc-legend" data-rc="legend">
      {entries.map((entry) => (
        <li className="rc-legend-row" key={entry.name}>
          <span className="rc-legend-swatch" style={{ background: `var(${entry.token})`, opacity: entry.strength }} aria-hidden="true" />
          <span className="rc-legend-name">{entry.name}</span>
          {entry.value !== undefined && <span className="rc-legend-value">{entry.value}</span>}
        </li>
      ))}
    </ul>
  );
}

export type FilterBarProps = {
  /** A context strip says **in words** whether a filter is on (contract §9). */
  filters: ReadonlyArray<{ id: string; label: string; value: string; on: boolean; about?: string }>;
  /** Takes every filter off (`Reset all`). */
  onClear: () => void;
  /** Takes one filter off: the × on its chip. */
  onRemove: (id: string) => void;
  onOpen: (id: string) => void;
  /** Whether the shared filters are the same on every board, and its switch; absent where they are not kept. */
  linked?: boolean;
  onLinked?: (on: boolean) => void;
  /** What of the kept filters was dropped on this board, and why. */
  notes?: readonly string[];
  /** Opens the sentence with what the rows are, before the filters (`555 candidates of the …`, W6). */
  scope?: string;
  /** The editor of the open filter: under its own box when `openId` names it, else under the strip. */
  children?: ReactNode;
  /** The filter whose editor is open. Its choices drop down under its box, as v1's pickers do (avo 12 Dec 2026:
   * "bu seçimlerin hepsi v1'deki gibi menü açılınca olacak"). */
  openId?: string | null;
  /** Closes the open editor: a click outside its box and menu, or Escape. */
  onClose?: () => void;
  /** Drawn first on the strip's row (a screen's tabs) and last on it (its search box), so one row carries all. */
  lead?: ReactNode;
  trail?: ReactNode;
};

/** `filter-bar`: the strip, plus the sentence that says what it is doing to the rows below (contract §9). */
export function FilterBar({ filters, onClear, onRemove, onOpen, linked, onLinked, notes = [], scope, children, lead, trail, openId, onClose }: FilterBarProps) {
  const on = filters.filter((filter) => filter.on);
  const [about, setAbout] = useState<string | null>(null);
  const shownAbout = filters.find((filter) => filter.id === about)?.about;
  const menu = useRef<HTMLDivElement | null>(null);
  const dropped = openId !== undefined;
  // Keyboard focus follows the menu: into it when it opens, back to its box when it closes and took the focus with it.
  // A click outside closes the menu without pulling the focus (or the page) back to the box.
  const boxes = useRef<Record<string, HTMLButtonElement | null>>({});
  const wasOpen = useRef<string | null>(null);
  const clickedOut = useRef(false);
  useEffect(() => {
    const before = wasOpen.current;
    wasOpen.current = openId ?? null;
    const lost = document.activeElement === null || document.activeElement === document.body;
    if (openId) menu.current?.querySelector<HTMLElement>('button:not(:disabled):not([tabindex="-1"]), input:not(:disabled):not([type="hidden"]):not([tabindex="-1"]), [tabindex]:not([tabindex="-1"])')?.focus();
    else if (before && lost && !clickedOut.current) boxes.current[before]?.focus({ preventScroll: true });
    clickedOut.current = false;
  }, [openId]);
  useEffect(() => {
    if (!openId || onClose === undefined) return;
    const outside = (e: MouseEvent) => {
      const ctrl = menu.current?.parentElement;
      if (ctrl && !ctrl.contains(e.target as Node)) {
        clickedOut.current = true;
        onClose();
      }
    };
    const escape = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    document.addEventListener('mousedown', outside);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('mousedown', outside);
      document.removeEventListener('keydown', escape);
    };
  }, [openId, onClose]);
  return (
    <div className="rc-filter-bar" data-rc="filter-bar">
      {/* The screen's tabs get their own row, so the labelled filters and the search fit one row at 1187. */}
      {lead !== undefined && <div className="rc-filter-row">{lead}</div>}
      <div className="rc-filter-row">
        {filters.map((filter) => (
          // v1's look (avo 12 Dec 2026, "filtreleri boyle goster"): the name and its (i) above, the value in a box.
          <div className="rc-filter-ctrl" key={filter.id}>
            <div className="rc-filter-lbl">
              <span className="rc-filter-label">{filter.label}</span>
              {filter.about !== undefined && (
                <button
                  type="button"
                  className="rc-filter-info"
                  aria-label={`About ${filter.label}`}
                  aria-expanded={about === filter.id}
                  onClick={() => setAbout(about === filter.id ? null : filter.id)}
                >
                  i
                </button>
              )}
            </div>
            <button
              type="button"
              ref={(el) => {
                boxes.current[filter.id] = el;
              }}
              className="rc-filter"
              data-on={filter.on}
              aria-label={`${filter.label}: ${filter.value}`}
              aria-expanded={dropped ? openId === filter.id : undefined}
              onClick={() => onOpen(filter.id)}
            >
              <span className="rc-filter-value">{filter.value}</span>
              <span className="rc-filter-caret" aria-hidden="true">
                ▾
              </span>
            </button>
            {dropped && openId === filter.id && children && (
              <div className="rc-filter-pop" role="dialog" aria-label={filter.label} data-rc="filter-menu" ref={menu}>
                {children}
              </div>
            )}
          </div>
        ))}
        {trail}
      </div>
      {shownAbout !== undefined && (
        <p className="rc-filter-about" role="note">
          {shownAbout}
        </p>
      )}
      {!dropped && children}
      {notes.length > 0 && (
        <p className="rc-filter-notes" role="status">
          {notes.join(' ')}
        </p>
      )}
      <div className="rc-filter-context" data-rc="filter-context">
        <span aria-live="polite">
          {scope !== undefined && `${scope}; `}
          {on.length === 0
            ? scope !== undefined
              ? 'no filter is on.'
              : 'No filter is on: every row the board holds is shown.'
            : `${on.length === 1 ? '1 filter is' : `${on.length} filters are`} on:`}
        </span>
        {on.map((filter) => (
          <span className="rc-filter-on" key={filter.id}>
            {filter.label} {filter.value}
            <button type="button" aria-label={`Remove ${filter.label} ${filter.value}`} onClick={() => onRemove(filter.id)}>
              ×
            </button>
          </span>
        ))}
        {on.length > 0 && (
          <button type="button" className="rc-button" onClick={onClear}>
            Reset all
          </button>
        )}
        {onLinked !== undefined && (
          <label className="rc-filter-linked">
            <input type="checkbox" checked={linked} onChange={(e) => onLinked(e.target.checked)} />
            Same filters on every board
          </label>
        )}
      </div>
    </div>
  );
}
