/**
 * The left rail of every screen: the RevenueChaser mark, then the boards in the menu's groups (SH2). A group's name opens and
 * closes it, as v1's sidebar does (avo 23 Dec 2026 23:46, "v1 deki click to expand klasor duzenini unutma"), and the
 * browser remembers the closed ones. Arriving at a board in a closed group opens that group again, v1's `navOpenGroup`.
 */
import { Fragment, useEffect, useId, useState } from 'react';

import brand from '../assets/brand.webp';
import { JobBadge } from './jobs';
import type { BoardRef } from './shell';

/** The closed groups, by name (v1 keeps its own under `rc.nav.collapsed`). */
export const RAIL_KEY = 'rc.v2.nav.collapsed';

function readClosed(): readonly string[] {
  try {
    const kept: unknown = JSON.parse(window.localStorage.getItem(RAIL_KEY) ?? '[]');
    return Array.isArray(kept) ? kept.filter((name): name is string => typeof name === 'string') : [];
  } catch {
    return [];
  }
}

function keepClosed(closed: readonly string[]): void {
  try {
    window.localStorage.setItem(RAIL_KEY, JSON.stringify(closed));
  } catch {
    // Storage is blocked: the groups still open and close, this page only.
  }
}

/** The boards in their order, cut where the group's name changes. */
export function railGroups(boards: readonly BoardRef[]): { name: string; boards: BoardRef[] }[] {
  const groups: { name: string; boards: BoardRef[] }[] = [];
  for (const board of boards) {
    const name = board.group ?? '';
    const last = groups[groups.length - 1];
    if (last !== undefined && last.name === name) last.boards.push(board);
    else groups.push({ name, boards: [board] });
  }
  return groups;
}

export type RailProps = { boards: readonly BoardRef[]; active: string; onSelect: (key: string) => void };

export function Rail({ boards, active, onSelect }: RailProps) {
  const id = useId();
  const here = boards.find((board) => board.key === active)?.group;
  const [closed, setClosed] = useState(() => readClosed().filter((name) => name !== here));
  useEffect(() => {
    const kept = readClosed().filter((name) => name !== here);
    setClosed(kept);
    keepClosed(kept);
  }, [active, here]);
  const toggle = (name: string) => {
    const next = closed.includes(name) ? closed.filter((other) => other !== name) : [...closed, name];
    setClosed(next);
    keepClosed(next);
  };

  return (
    <nav className="rc-sidebar" data-rc="sidebar" aria-label="Board groups">
      {/* v1's sidebar mark (avo 23 Dec 2026). */}
      <div className="rc-brand" data-rc="brand" aria-hidden="true">
        <img className="rc-brand-icon" src={brand} alt="" width="40" height="40" />
      </div>
      {railGroups(boards).map((group, at) => {
        const open = group.name === '' || !closed.includes(group.name);
        return (
          <div className="rc-sidebar-group" key={`${at}-${group.name}`} data-open={open}>
            {group.name !== '' && (
              <button
                type="button"
                className="rc-sidebar-header"
                aria-expanded={open}
                aria-controls={`${id}-${at}`}
                onClick={() => toggle(group.name)}
              >
                <span>{group.name}</span>
                <span className="rc-sidebar-caret" aria-hidden="true" />
              </button>
            )}
            <div className="rc-sidebar-items" id={`${id}-${at}`}>
              {group.boards.map((board) => (
                <Fragment key={board.key}>
                <button
                  type="button"
                  className="rc-sidebar-item"
                  title={board.name}
                  aria-current={board.key === active ? 'page' : undefined}
                  onClick={() => onSelect(board.key)}
                >
                  <span className="rc-sidebar-icon" aria-hidden="true">
                    {board.icon ?? board.name.slice(0, 1)}
                  </span>
                  <span className="rc-sidebar-name">{board.name}</span>
                </button>
                <JobBadge board={board.key} />
                </Fragment>
              ))}
            </div>
          </div>
        );
      })}
    </nav>
  );
}
