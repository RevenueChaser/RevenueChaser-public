/** The frame of contract §6, row by row: app bar, board tabs, document tabs, screen toolbar, work area,
 * status bar, and the ask bubble. The ticker tape is **off** — our data is hourly and a moving tape would lie.
 *
 * The web shell is desktop-only (contract §5.1): a 64 px icon rail below 1440 px, a 240 px sidebar from 1440 px.
 * v2 web is given no phone layout — the phone is the Android app — but a page opened on one stays readable.
 */
import { Fragment, useMemo, useRef, useState, type ReactNode } from 'react';

import brand from '../assets/brand.webp';
import { amsterdamTime } from '../format/format';
import { DENSITIES, DENSITY_LABEL, setDensity, useDensity } from '../theme/density';
import { Badge } from './primitives';
import { SuggestBox, type Suggestion } from './suggest';
import { matchTickers, useTickerNames } from './tickers';

/** `icon`: the board's own mark in the rail (avo 10 Dec 2026); absent, the rail draws the name's first letter. */
export type BoardRef = { key: string; name: string; group?: string; icon?: ReactNode };

export type CommandBoxProps = {
  /** One entry point: a ticker **or** a board name (contract §9). */
  boards: readonly BoardRef[];
  onPickBoard: (key: string) => void;
  /** Absent on a screen with nowhere to take a ticker: the box then suggests boards only (#2269 UXV2A-F10). */
  onPickTicker?: (ticker: string) => void;
};

/** `command-box`: the app bar's one input. A ticker goes to its page, a board name opens the board. Both are
 * suggested as you type: the boards by name, the tickers from v1's list in v1's order (`tickers.ts`). */
export function CommandBox({ boards, onPickBoard, onPickTicker }: CommandBoxProps) {
  const [text, setText] = useState('');
  const [names, askNames] = useTickerNames();
  const suggestions = useMemo<Suggestion[]>(() => {
    const needle = text.trim().toLowerCase();
    if (needle === '') return [];
    const hits = boards.filter((board) => board.name.toLowerCase().includes(needle) || board.key.includes(needle)).slice(0, 4);
    const tickers = (onPickTicker === undefined ? [] : matchTickers(names, text, 8 - hits.length)).map((row) => ({
      id: `ticker:${row.ticker}`,
      label: row.ticker,
      detail: row.name,
    }));
    // The exact ticker stands first, over the boards that only hold its letters (#2677); a board's own name wins.
    const exact = tickers[0]?.label.toLowerCase() === needle && !hits.some((board) => board.name.toLowerCase() === needle);
    return [
      ...(exact ? tickers.slice(0, 1) : []),
      ...hits.map((board) => ({ id: `board:${board.key}`, label: board.name, detail: board.group ?? 'Board' })),
      ...(exact ? tickers.slice(1) : tickers),
    ];
  }, [boards, names, onPickTicker, text]);

  function pick(item: Suggestion) {
    if (item.id.startsWith('board:')) onPickBoard(item.id.slice(6));
    else onPickTicker?.(item.id.slice(7));
    setText('');
  }

  return (
    <div className="rc-command" data-rc="command-box">
      <svg className="rc-command-icon" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">
        <circle cx="7" cy="7" r="4.2" fill="none" stroke="currentColor" strokeWidth="1.3" />
        <path d="M10.2 10.2 14 14" stroke="currentColor" strokeWidth="1.3" fill="none" />
      </svg>
      <SuggestBox
        value={text}
        onChange={setText}
        suggestions={suggestions}
        onPick={pick}
        onEnterFree={
          onPickTicker === undefined
            ? undefined
            : (typed) => {
                onPickTicker(typed.toUpperCase());
                setText('');
              }
        }
        onFirstUse={onPickTicker === undefined ? undefined : askNames}
        label={onPickTicker === undefined ? 'Board' : 'Ticker or board'}
        placeholder={onPickTicker === undefined ? 'Board' : 'Ticker or board'}
        inputClassName="rc-command-input"
      />
    </div>
  );
}

export type AppBarProps = {
  /** our mark · the command box · the data-freshness dot · the clock (Amsterdam) · the account (contract §6). */
  command: ReactNode;
  freshness: { tone: 'pos' | 'amber' | 'neg'; label: string };
  nowMs: number;
  account: string;
};

/** `app-bar`. */
export function AppBar({ command, freshness, nowMs, account }: AppBarProps) {
  return (
    <header className="rc-appbar" data-rc="app-bar">
      <span className="rc-appbar-mark">RevenueChaser</span>
      <div className="rc-appbar-command">{command}</div>
      <span className="rc-freshness" data-rc="freshness" data-tone={freshness.tone} title={freshness.label}>
        <span className="rc-freshness-dot" aria-hidden="true" />
        <span className="rc-freshness-label">{freshness.label}</span>
      </span>
      <span className="rc-appbar-clock" data-rc="clock">
        {amsterdamTime(nowMs)} Amsterdam
      </span>
      <a className="rc-appbar-link" data-rc="settings-link" href="?view=settings">Settings</a>
      <span className="rc-appbar-account">{account}</span>
    </header>
  );
}

export type BoardTabsProps = {
  boards: readonly BoardRef[];
  active: string;
  onSelect: (key: string) => void;
  /** 12 visible and the rest behind an overflow (contract §6). */
  visible?: number;
};

/** `board-tabs`: one filled block per board, the reference terminal's shape (contract §6). */
export function BoardTabs({ boards, active, onSelect, visible = 12 }: BoardTabsProps) {
  const shown = boards.slice(0, visible);
  const rest = boards.slice(visible);
  return (
    <nav className="rc-board-tabs" data-rc="board-tabs" aria-label="Boards">
      {shown.map((board) => (
        <button
          type="button"
          key={board.key}
          className="rc-board-tab"
          aria-current={board.key === active ? 'page' : undefined}
          onClick={() => onSelect(board.key)}
        >
          {board.name}
        </button>
      ))}
      {rest.length > 0 && <BoardMenu label={`+${rest.length}`} boards={rest} onSelect={onSelect} />}
    </nav>
  );
}

export type BoardMenuProps = {
  label: string;
  boards: readonly BoardRef[];
  onSelect: (key: string) => void;
};

/** `nav-group-sheet`: the web's overflow menu, counterpart of the phone's upward group sheet (contract §5.2). */
export function BoardMenu({ label, boards, onSelect }: BoardMenuProps) {
  return (
    <details className="rc-board-overflow" data-rc="nav-group-sheet">
      <summary className="rc-board-tab">{label}</summary>
      <ul className="rc-board-overflow-list" role="menu">
        {boards.map((board) => (
          <li key={board.key}>
            <button type="button" className="rc-board-overflow-row" role="menuitem" onClick={() => onSelect(board.key)}>
              {board.name}
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
}

export type DocumentTab = { id: string; title: string };

export type DocumentTabsProps = {
  /** Kept, for sub-screens only: a ticker page opened from a board splits the view (contract §6). */
  tabs: readonly DocumentTab[];
  active: string;
  onSelect: (id: string) => void;
  onClose: (id: string) => void;
};

/** `document-tabs`. */
export function DocumentTabs({ tabs, active, onSelect, onClose }: DocumentTabsProps) {
  if (tabs.length === 0) return null;
  return (
    <div className="rc-doc-tabs" data-rc="document-tabs" role="tablist" aria-label="Open pages">
      {tabs.map((tab) => (
        <span className="rc-doc-tab" key={tab.id} data-active={tab.id === active}>
          <button type="button" className="rc-doc-tab-name" role="tab" aria-selected={tab.id === active} onClick={() => onSelect(tab.id)}>
            {tab.title}
          </button>
          <button type="button" className="rc-doc-tab-close" aria-label={`Close ${tab.title}`} onClick={() => onClose(tab.id)}>
            ×
          </button>
        </span>
      ))}
    </div>
  );
}

/** The screen toolbar's action order is fixed, and both surfaces keep it (contract §6). COMPACT's slot holds the
 * density slider (#2187, avo "1A"); the id stays so the order is the contract's. */
export const TOOLBAR_ACTIONS = ['LAYOUTS', 'COMPACT', 'REFRESH', 'ADD', 'SAVE', 'RESET'] as const;
export type ToolbarAction = (typeof TOOLBAR_ACTIONS)[number];
/** The five presses; the slider is the shell's own and never reaches a screen. */
export type ToolbarPress = Exclude<ToolbarAction, 'COMPACT'>;

export type ScreenToolbarProps = {
  /** name · state · item count · scope · then the actions, in `TOOLBAR_ACTIONS` order (contract §6). */
  name: string;
  state: string;
  count: number;
  scope: string;
  onAction: (action: ToolbarPress) => void;
  /** A press that cannot work on this screen yet, with the sentence that says why (avo 13 Dec 2026: "tam bir
   * universal design"). It stays in its place, greyed, and its reason is its title and, when pressed, the
   * screen's notice (`onRefused`). A button cannot be greyed without its sentence. */
  off?: Partial<Record<ToolbarPress, string>>;
  onRefused?: (reason: string) => void;
  /** LAYOUTS opens this menu in place of a press, when the screen keeps saved views (#2187, `views.tsx`). */
  layouts?: ReactNode;
  /** ADD opens this menu in place of a press, when the screen has panels or columns to add (#2198, `add.tsx`). */
  add?: ReactNode;
};

/** `density-slider`: three steps, Wide / Normal / Tight (avo "1A", "6A"), per browser; the label box is sized for
 * its longest word so nothing after it moves. */
export function DensitySlider() {
  const density = useDensity();
  const at = DENSITIES.indexOf(density);
  return (
    <label className="rc-density" data-rc="density-slider">
      <span className="rc-visually-hidden">Row density</span>
      <input
        type="range"
        min={0}
        max={DENSITIES.length - 1}
        step={1}
        value={at}
        aria-valuetext={DENSITY_LABEL[density]}
        onChange={(event) => setDensity(DENSITIES[Number(event.target.value)] ?? 'normal')}
      />
      <span className="rc-density-label" aria-hidden="true">
        {DENSITY_LABEL[density]}
      </span>
    </label>
  );
}

/** `screen-toolbar`. */
export function ScreenToolbar({ name, state, count, scope, onAction, off = {}, onRefused, layouts, add }: ScreenToolbarProps) {
  return (
    <div className="rc-toolbar" data-rc="screen-toolbar">
      <span className="rc-toolbar-name">{name}</span>
      <Badge kind="state" tone="sky">
        {state}
      </Badge>
      <span className="rc-toolbar-count">{count} items</span>
      <span className="rc-toolbar-scope">{scope}</span>
      <span className="rc-toolbar-spacer" />
      {TOOLBAR_ACTIONS.map((action) => {
        if (action === 'COMPACT') return <DensitySlider key={action} />;
        const reason = off[action];
        const menu = action === 'LAYOUTS' ? layouts : action === 'ADD' ? add : undefined;
        if (reason === undefined && menu !== undefined) return <Fragment key={action}>{menu}</Fragment>;
        return (
          <button
            type="button"
            key={action}
            className="rc-button"
            aria-disabled={reason !== undefined ? true : undefined}
            title={reason}
            onClick={() => (reason !== undefined ? onRefused?.(reason) : onAction(action))}
          >
            {action}
          </button>
        );
      })}
    </div>
  );
}

export type StatusLineProps = {
  /** rows, the build or job that produced them, and the as-of (contract §6). */
  rows: number;
  build: string;
  asof: string;
  /** What is running, repeated here from a loading panel's strip (contract §8). */
  running?: string;
  /** The screen's own cost (contract §6, plan rule R10): an item over its budget is marked amber. */
  cost?: ReadonlyArray<{ label: string; value: string; over?: boolean }>;
};

/** `status-bar`. */
export function StatusLine({ rows, build, asof, running, cost = [] }: StatusLineProps) {
  return (
    <footer className="rc-statusbar" data-rc="status-bar">
      <span>{rows.toLocaleString('en-US')} rows</span>
      <span>{build}</span>
      <span>as of {asof}</span>
      {running !== undefined && <span className="rc-statusbar-running">{running}</span>}
      {cost.length > 0 && <span className="rc-statusbar-spacer" />}
      {cost.map((item) => (
        <span className="rc-statusbar-cost" data-rc="status-cost" data-over={item.over === true} key={item.label}>
          {item.label} {item.value}
        </span>
      ))}
    </footer>
  );
}

export type DetailRailProps = {
  title: string;
  children: ReactNode;
  onClose: () => void;
};

/** `detail-rail`: a row opens it; the phone's counterpart is a modal bottom sheet (contract §9). */
export function DetailRail({ title, children, onClose }: DetailRailProps) {
  return (
    <aside className="rc-detail-rail" data-rc="detail-rail" aria-label={title}>
      <header className="rc-detail-head">
        <h2 className="rc-detail-title">{title}</h2>
        <button type="button" className="rc-icon-button" onClick={onClose} aria-label="Close">
          ×
        </button>
      </header>
      <div className="rc-detail-body">{children}</div>
    </aside>
  );
}

export type ShellProps = {
  boards: readonly BoardRef[];
  active: string;
  onSelectBoard: (key: string) => void;
  appBar: ReactNode;
  documentTabs?: ReactNode;
  /** The board's own sub-sections on the top strip (avo 10 Dec 2026). Absent, there is no top strip: the left rail
   * lists the boards, and a second list of them on top was dropped (avo 12 Dec 2026 00:51, "bu ust menuye gerek yok
   * kaldir"). */
  sections?: { items: readonly BoardRef[]; active: string; onSelect: (key: string) => void };
  toolbar?: ReactNode;
  statusBar: ReactNode;
  /** The one fixed rail per board: freshness, running jobs, today's alerts, next earnings, market hours (§6). */
  rail?: ReactNode;
  detail?: ReactNode;
  children: ReactNode;
  askBubble?: ReactNode;
};

/** `shell`: the rail/sidebar of contract §5.1 and the seven frame rows of §6, in that order. */
export function Shell({
  boards,
  active,
  onSelectBoard,
  appBar,
  documentTabs,
  sections,
  toolbar,
  statusBar,
  rail,
  detail,
  children,
  askBubble,
}: ShellProps) {
  const main = useRef<HTMLDivElement | null>(null);
  return (
    <div className="rc-shell" data-rc="shell">
      {appBar}
      <div className="rc-shell-main">
        <nav className="rc-sidebar" data-rc="sidebar" aria-label="Board groups">
          {/* v1's sidebar mark (avo 23 Dec 2026): the picture alone in the 64 px rail, with its name from 1440 px. */}
          <div className="rc-brand" data-rc="brand">
            <img className="rc-brand-icon" src={brand} alt="RevenueChaser" width="170" height="170" />
            <span className="rc-brand-name" aria-hidden="true">REVENUE CHASER</span>
          </div>
          {boards.map((board) => (
            <button
              type="button"
              key={board.key}
              className="rc-sidebar-item"
              title={board.name}
              aria-current={board.key === active ? 'page' : undefined}
              onClick={() => onSelectBoard(board.key)}
            >
              <span className="rc-sidebar-icon" aria-hidden="true">
                {board.icon ?? board.name.slice(0, 1)}
              </span>
              <span className="rc-sidebar-name">{board.name}</span>
            </button>
          ))}
        </nav>
        <div className="rc-shell-screen">
          {sections !== undefined && (
            <BoardTabs boards={sections.items} active={sections.active} onSelect={sections.onSelect} />
          )}
          {documentTabs}
          {toolbar}
          <div className="rc-work" data-rc="work-area" ref={main}>
            <div className="rc-work-panels">{children}</div>
            {rail !== undefined && (
              <aside className="rc-work-rail" data-rc="board-rail">
                {rail}
              </aside>
            )}
          </div>
        </div>
        {detail}
      </div>
      {statusBar}
      {askBubble}
    </div>
  );
}
