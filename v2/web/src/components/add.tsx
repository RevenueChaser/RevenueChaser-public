/** ADD in the screen toolbar (#2198; avo 22 Dec 2026 "A: Çalışır yap"): one menu of everything the screen can show,
 * ticked while it is on. A tick adds, an untick takes away; the order never changes. What is off is kept in this
 * browser, as the Dashboard's grid is, and SAVE carries it in the view as `hidden`.
 */
import { useCallback, useEffect, useRef, useState } from 'react';

export type AddItem = { id: string; label: string };

/** A stored or saved `hidden`: a list of ids, anything else nothing hidden (never throws, `views.tsx`). */
export function hiddenFrom(raw: unknown): string[] {
  return Array.isArray(raw) ? [...new Set(raw.filter((id): id is string => typeof id === 'string'))] : [];
}

/** What this browser keeps off the screen `screen`. */
export function useHidden(screen: string): [readonly string[], (next: readonly string[]) => void] {
  const key = `rc-hidden.${screen}`;
  const [hidden, setHidden] = useState<readonly string[]>(() => {
    try {
      return hiddenFrom(JSON.parse(window.localStorage.getItem(key) ?? '[]'));
    } catch {
      return []; // no site data in this browser: everything shows
    }
  });
  const put = useCallback(
    (next: readonly string[]) => {
      setHidden(next);
      try {
        window.localStorage.setItem(key, JSON.stringify(next));
      } catch {
        // the choice still holds for this page
      }
    },
    [key],
  );
  return [hidden, put];
}

export type AddMenuProps = {
  /** What the list holds, for a screen reader: "Panels", "Columns". */
  label: string;
  items: readonly AddItem[];
  hidden: readonly string[];
  onToggle: (id: string, show: boolean) => void;
};

/** `add-menu`: LAYOUTS' menu shape; it stays open while items are ticked and closes on Escape, on a press
 * outside it or when the focus moves elsewhere. */
export function AddMenu({ label, items, hidden, onToggle }: AddMenuProps) {
  const menu = useRef<HTMLDetailsElement>(null);
  // Safari gives a pressed button no focus, so the focus alone does not tell a press outside.
  useEffect(() => {
    const outside = (event: MouseEvent) => {
      if (menu.current !== null && !menu.current.contains(event.target as Node)) menu.current.open = false;
    };
    document.addEventListener('mousedown', outside);
    return () => document.removeEventListener('mousedown', outside);
  }, []);
  return (
    <details
      ref={menu}
      className="rc-views"
      name="rc-toolbar-menu"
      data-rc="add-menu"
      onBlur={(event) => {
        // No related target: the press was on the menu's own padding, or the window lost the focus.
        if (event.relatedTarget !== null && !event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Escape' || !event.currentTarget.open) return;
        event.currentTarget.open = false;
        event.currentTarget.querySelector('summary')?.focus();
      }}
    >
      <summary className="rc-button">ADD</summary>
      <ul className="rc-views-list rc-add-list" role="menu" aria-label={label}>
        {items.map((item) => {
          const on = !hidden.includes(item.id);
          return (
            <li className="rc-views-row" role="none" key={item.id}>
              <button type="button" role="menuitemcheckbox" aria-checked={on} className="rc-views-pick" onClick={() => onToggle(item.id, !on)}>
                <span className="rc-views-tick" aria-hidden="true">
                  {on ? '✓' : ''}
                </span>
                {item.label}
              </button>
            </li>
          );
        })}
      </ul>
    </details>
  );
}
