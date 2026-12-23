/** Saved views of a v2 screen (#2187; avo 13 Dec 2026: "4B" kept on the server, "8A" deletable, "7A" a Fundamentals
 * view carries its thresholds). One hook gives every screen the same LAYOUTS menu, SAVE dialog and RESET, so the
 * toolbar means the same everywhere; the screen only says how to read its state (`capture`) and set it (`apply`).
 *
 * A view is `{v: 1, screen: {...}}`. Picking one applies it into the screen's own working copy (its address, its
 * local layout); nothing is re-applied on open, and a failed read leaves the screen as it is (plan sections 7-8).
 * The server validates every save (`core/view_store.py`); `apply` must still take any field it does not like as
 * that field's default, never throw.
 */
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';

import { Dialog } from './primitives';
import type { ToolbarPress } from './shell';

export type ScreenState = Record<string, unknown>;
export type View = { v: 1; screen: ScreenState };

const BASE = '/api/v1/proxy/api/settings/views/';
const HEADERS = { 'Content-Type': 'application/json', 'X-RC-Panel': 'v2' };
export const DEFAULT_VIEW = 'Default';
/** The reason of a press a screen does not have yet (Value Chain's ADD: its screen has no panel or column to add). */
export const ADD_LATER = 'Not built on this screen yet';

type Answer = { ok?: boolean; views?: Record<string, View>; errors?: string[]; error?: string };

async function read(response: Response): Promise<Answer> {
  try {
    return (await response.json()) as Answer;
  } catch {
    return {};
  }
}

function why(answer: Answer, status: number): string {
  return (answer.errors ?? []).join('; ') || answer.error || `HTTP ${status}`;
}

export type ScreenViews = {
  /** The LAYOUTS menu, for `ScreenToolbar.layouts`. */
  layouts: ReactNode;
  /** The SAVE dialog or the delete confirm while one is open. */
  dialog: ReactNode;
  onPress: (action: ToolbarPress) => boolean;
  /** LAYOUTS and SAVE grey only when the views cannot be read (plan M5); login state is never guessed. */
  off: Partial<Record<ToolbarPress, string>>;
  /** A refusal or a failure in words, for the screen's notice line (contract §8: never a silent no-op). */
  note: string | null;
  setNote: (note: string | null) => void;
  /** For a list of the saved views on the screen itself (#2388): the names A-Z, what each keeps, the picked one. */
  names: readonly string[];
  saved: Readonly<Record<string, View>>;
  active: string;
  pick: (name: string) => void;
};

export function useScreenViews(screen: string, capture: () => ScreenState, apply: (state: ScreenState | null) => void): ScreenViews {
  const [views, setViews] = useState<Record<string, View>>({});
  const [down, setDown] = useState<string | null>(null);
  const [active, setActive] = useState(DEFAULT_VIEW);
  const [note, setNote] = useState<string | null>(null);
  const [saving, setSaving] = useState<{ name: string; errors: string[] } | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    fetch(BASE + screen, { cache: 'no-store' })
      .then(async (r) => {
        const answer = await read(r);
        if (!live) return;
        if (r.ok && answer.views !== undefined && typeof answer.views === 'object') {
          setViews(answer.views);
          setDown(null);
        } else setDown(why(answer, r.status));
      })
      .catch((e: unknown) => live && setDown(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [screen]);

  const names = useMemo(() => Object.keys(views).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' })), [views]);

  const pick = useCallback(
    (name: string) => {
      const view = name === DEFAULT_VIEW ? null : views[name];
      if (name !== DEFAULT_VIEW && view === undefined) return;
      apply(view === null || view === undefined ? null : view.screen ?? null);
      setActive(name);
    },
    [views, apply],
  );

  async function post(path: string, body: unknown): Promise<{ ok: boolean; answer: Answer; status: number }> {
    try {
      const r = await fetch(BASE + screen + path, { method: 'POST', headers: HEADERS, body: JSON.stringify(body) });
      return { ok: r.ok, answer: await read(r), status: r.status };
    } catch (e) {
      return { ok: false, answer: { error: e instanceof Error ? e.message : String(e) }, status: 0 };
    }
  }

  async function save(name: string) {
    const { ok, answer, status } = await post('/save', { name, view: { v: 1, screen: capture() } });
    if (!ok) {
      setSaving({ name, errors: [`Not saved: ${why(answer, status)}`] });
      return;
    }
    if (answer.views) setViews(answer.views);
    setActive(name.trim());
    setSaving(null);
  }

  async function remove(name: string) {
    const { ok, answer, status } = await post('/delete', { name });
    setRemoving(null);
    if (!ok) {
      setNote(`Not deleted: ${why(answer, status)}`);
      return;
    }
    if (answer.views) setViews(answer.views);
    if (active === name) setActive(DEFAULT_VIEW);
  }

  const layouts = (
    <details className="rc-views" name="rc-toolbar-menu" data-rc="views-menu">
      <summary className="rc-button">LAYOUTS</summary>
      <ul className="rc-views-list" role="menu" aria-label="Saved views">
        {[DEFAULT_VIEW, ...names].map((name) => (
          <li className="rc-views-row" key={name}>
            <button
              type="button"
              role="menuitemradio"
              aria-checked={name === active}
              className="rc-views-pick"
              onClick={(event) => {
                pick(name);
                event.currentTarget.closest('details')?.removeAttribute('open');
              }}
            >
              <span className="rc-views-tick" aria-hidden="true">
                {name === active ? '✓' : ''}
              </span>
              {name}
            </button>
            {name !== DEFAULT_VIEW && (
              <button type="button" className="rc-icon-button rc-views-delete" aria-label={`Delete ${name}`} onClick={() => setRemoving(name)}>
                ×
              </button>
            )}
          </li>
        ))}
        {names.length === 0 && <li className="rc-views-empty">No saved views yet</li>}
      </ul>
    </details>
  );

  const dialog =
    saving !== null ? (
      <SaveDialog
        name={saving.name}
        errors={saving.errors}
        replaces={saving.name.trim() !== '' && views[saving.name.trim()] !== undefined}
        onName={(name) => setSaving({ name, errors: [] })}
        onSave={() => void save(saving.name)}
        onCancel={() => setSaving(null)}
      />
    ) : removing !== null ? (
      <Dialog
        title="Delete saved view"
        onDismiss={() => setRemoving(null)}
        actions={
          <>
            <button type="button" className="rc-button" onClick={() => setRemoving(null)}>
              Cancel
            </button>
            <button type="button" className="rc-button" data-variant="primary" onClick={() => void remove(removing)}>
              Delete
            </button>
          </>
        }
      >
        <p className="rc-dialog-text">{`Delete the saved view "${removing}"? The screen keeps what it shows now.`}</p>
      </Dialog>
    ) : null;

  const unreachable = down === null ? undefined : `Saved views are not reachable: ${down}`;
  return {
    layouts,
    dialog,
    off: unreachable === undefined ? {} : { LAYOUTS: unreachable, SAVE: unreachable },
    note,
    setNote,
    names,
    saved: views,
    active,
    pick,
    onPress: (action) => {
      if (action === 'SAVE') {
        setSaving({ name: active === DEFAULT_VIEW ? '' : active, errors: [] });
        return true;
      }
      if (action === 'RESET') {
        pick(DEFAULT_VIEW);
        return true;
      }
      return false;
    },
  };
}

function SaveDialog({
  name,
  errors,
  replaces,
  onName,
  onSave,
  onCancel,
}: {
  name: string;
  errors: string[];
  replaces: boolean;
  onName: (name: string) => void;
  onSave: () => void;
  onCancel: () => void;
}) {
  return (
    <Dialog
      title="Save view"
      onDismiss={onCancel}
      actions={
        <>
          <button type="button" className="rc-button" onClick={onCancel}>
            Cancel
          </button>
          <button type="button" className="rc-button" data-variant="primary" disabled={name.trim() === ''} onClick={onSave}>
            Save
          </button>
        </>
      }
    >
      <label className="rc-views-name">
        <span className="rc-views-name-label">Name</span>
        <input
          className="rc-input"
          value={name}
          maxLength={40}
          autoFocus
          onChange={(event) => onName(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && name.trim() !== '') onSave();
          }}
        />
      </label>
      {replaces && <p className="rc-dialog-text rc-views-hint">{`Replaces the saved view "${name.trim()}".`}</p>}
      {errors.map((e) => (
        <p className="rc-dialog-text rc-views-error" key={e}>
          {e}
        </p>
      ))}
    </Dialog>
  );
}
