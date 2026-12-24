/** A search box that suggests as you type: the list opens under the box with the first row picked, the arrows move,
 * Enter takes the picked row, Escape closes the list and Enter then opens it again (v1's combobox,
 * `core/static/rc_filters.js`, as a component).
 *
 * avo, 8 Dec 2026: every search bar in v2 searches as you type, no button.
 */
import { useEffect, useId, useRef, useState, type InputHTMLAttributes } from 'react';

export type Suggestion = { id: string; label: string; detail?: string; /** Stands behind the detail and is never cut. */ why?: string };

export type SuggestBoxProps = {
  value: string;
  onChange: (text: string) => void;
  suggestions: readonly Suggestion[];
  onPick: (item: Suggestion) => void;
  /** Enter with nothing suggested: the typed text as it is. Left out, Enter then does nothing. */
  onEnterFree?: (text: string) => void;
  onFirstUse?: () => void;
  /** No row is picked for the user: Enter takes only a row they moved to. For a list that may miss the exact answer. */
  unpicked?: boolean;
  /** Lines under the suggestions: what the list leaves out, or why it is empty. */
  foot?: readonly string[];
  label: string;
  placeholder?: string;
  inputClassName?: string;
  inputProps?: InputHTMLAttributes<HTMLInputElement>;
};

export function SuggestBox({
  value, onChange, suggestions, onPick, onEnterFree, onFirstUse, unpicked = false, foot = [], label, placeholder, inputClassName = 'rc-input', inputProps,
}: SuggestBoxProps) {
  const listId = useId();
  const [open, setOpen] = useState(false);
  // The row the user moved to, by id: the rows may change under it. Null until they move, and once they type or leave.
  const [moved, setMoved] = useState<string | null>(null);
  const shown = open && suggestions.length > 0;
  const listed = open && (suggestions.length > 0 || foot.length > 0);
  // A row they moved to that is gone from the list leaves no row, never the one now in its place.
  const at = moved !== null ? suggestions.findIndex((item) => item.id === moved) : unpicked || suggestions.length === 0 ? -1 : 0;

  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: 'nearest' });
  }, [at]);

  function close() {
    setOpen(false);
    setMoved(null);
  }

  function pick(item: Suggestion) {
    close();
    onPick(item);
  }

  return (
    <div className="rc-command rc-suggest">
      <input
        {...inputProps}
        className={inputClassName}
        type="search"
        role="combobox"
        aria-label={label}
        aria-expanded={listed}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={shown && at >= 0 ? `${listId}-${at}` : undefined}
        autoComplete="off"
        spellCheck={false}
        placeholder={placeholder}
        value={value}
        onFocus={(event) => {
          onFirstUse?.();
          // What is typed replaces the name that stands in the box; it is not added to it (#2677).
          event.target.select();
        }}
        onBlur={close}
        onChange={(event) => {
          onFirstUse?.();
          onChange(event.target.value);
          setMoved(null);
          setOpen(true);
        }}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            if (!shown) return setOpen(true);
            const next = event.key === 'ArrowDown' ? at + 1 : Math.max(at, 0) - 1;
            setMoved(suggestions[(next + suggestions.length) % suggestions.length].id);
          } else if (event.key === 'Enter') {
            event.preventDefault();
            // A row the user cannot see is not taken: on a list closed with Escape, Enter opens it again.
            if (shown && at >= 0) pick(suggestions[at]);
            else if (suggestions.length > 0) setOpen(true);
            else if (value.trim() !== '') onEnterFree?.(value.trim());
          } else if (event.key === 'Escape' && listed) {
            event.preventDefault();
            close();
          }
        }}
      />
      {listed && (
        <ul className="rc-command-list" ref={list} id={listId} role="listbox" aria-label={`${label} suggestions`}>
          {suggestions.map((item, i) => (
            <li key={item.id}>
              <button
                type="button"
                id={`${listId}-${i}`}
                className="rc-command-row"
                role="option"
                aria-selected={i === at}
                tabIndex={-1}
                // mousedown, not click: the box's blur would close the list before a click lands
                onMouseDown={(event) => {
                  event.preventDefault();
                  pick(item);
                }}
              >
                <span>{item.label}</span>
                {item.detail !== undefined && item.why === undefined && <span className="rc-command-group">{item.detail}</span>}
                {item.why !== undefined && (
                  <span className="rc-command-group rc-command-why">
                    <span>{item.detail}</span>
                    <span>{` · ${item.why}`}</span>
                  </span>
                )}
              </button>
            </li>
          ))}
          {foot.map((line) => (
            <li key={line} className="rc-command-foot" role="presentation">
              {line}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
