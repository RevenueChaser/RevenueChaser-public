/** @vitest-environment jsdom */
import { act, fireEvent, render, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ScreenToolbar } from './shell';
import { useScreenViews, type ScreenState } from './views';

/** #2187 (avo "4B", "8A"): one LAYOUTS / SAVE / RESET for every screen, kept on the server. */
function Harness({ capture, apply }: { capture: () => ScreenState; apply: (s: ScreenState | null) => void }) {
  const views = useScreenViews('dashboard', capture, apply);
  return (
    <>
      <ScreenToolbar
        name="X"
        state="ready"
        count={1}
        scope=""
        off={views.off}
        layouts={views.layouts}
        onRefused={views.setNote}
        onAction={(a) => views.onPress(a)}
      />
      {views.dialog}
      {views.note !== null && <p data-testid="note">{views.note}</p>}
    </>
  );
}

const reply = (status: number, body: unknown) =>
  Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) } as Response);
const SAVED = { Morning: { v: 1, screen: { layout: [{ i: 'a', x: 0, y: 0, w: 6, h: 4 }] } } };

describe('saved views', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('lists Default then the saved names, and a pick applies the view; RESET applies the default', async () => {
    vi.stubGlobal('fetch', vi.fn(() => reply(200, { ok: true, views: SAVED })));
    const apply = vi.fn();
    const { findByText, getByText } = render(<Harness capture={() => ({})} apply={apply} />);
    fireEvent.click(await findByText('Morning'));
    expect(apply).toHaveBeenLastCalledWith(SAVED.Morning.screen);
    fireEvent.click(getByText('RESET'));
    expect(apply).toHaveBeenLastCalledWith(null);
  });

  it('saves what the screen captures under the typed name, through the door', async () => {
    const fetchFn = vi.fn((url: string) =>
      reply(200, { ok: true, views: url.endsWith('/save') ? { ...SAVED, Night: { v: 1, screen: { layout: [] } } } : SAVED }),
    );
    vi.stubGlobal('fetch', fetchFn);
    const { getByText, getByRole, findByText } = render(<Harness capture={() => ({ layout: [] })} apply={() => undefined} />);
    await findByText('Morning');
    fireEvent.click(getByText('SAVE'));
    fireEvent.change(getByRole('textbox'), { target: { value: 'Night' } });
    await act(async () => fireEvent.click(getByText('Save')));
    const [url, init] = fetchFn.mock.calls.at(-1) as unknown as [string, RequestInit];
    expect(url).toBe('/api/v1/proxy/api/settings/views/dashboard/save');
    expect(JSON.parse(String(init.body))).toEqual({ name: 'Night', view: { v: 1, screen: { layout: [] } } });
    expect((init.headers as Record<string, string>)['X-RC-Panel']).toBe('v2');
    await findByText('Night');
  });

  it('shows the refusal in the dialog and keeps it open', async () => {
    vi.stubGlobal('fetch', vi.fn((url: string) => (url.endsWith('/save') ? reply(403, { error: 'login required' }) : reply(200, { ok: true, views: {} }))));
    const { getByText, getByRole, findByText } = render(<Harness capture={() => ({})} apply={() => undefined} />);
    await findByText('No saved views yet');
    fireEvent.click(getByText('SAVE'));
    fireEvent.change(getByRole('textbox'), { target: { value: 'x' } });
    await act(async () => fireEvent.click(getByText('Save')));
    await findByText('Not saved: login required');
  });

  it('greys LAYOUTS and SAVE with the reason when the views cannot be read', async () => {
    vi.stubGlobal('fetch', vi.fn(() => reply(404, { ok: false, error: 'unknown screen' })));
    const { getByText } = render(<Harness capture={() => ({})} apply={() => undefined} />);
    await waitFor(() => expect(getByText('SAVE').getAttribute('aria-disabled')).toBe('true'));
    expect(getByText('SAVE').title).toBe('Saved views are not reachable: unknown screen');
    expect(getByText('LAYOUTS').getAttribute('aria-disabled')).toBe('true');
  });
});
