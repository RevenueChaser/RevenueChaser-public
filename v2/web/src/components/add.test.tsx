/** @vitest-environment jsdom */
import { act, fireEvent, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { AddMenu, hiddenFrom, useHidden } from './add';
import { ScreenToolbar } from './shell';

const ITEMS = [{ id: 'a', label: 'Alpha' }, { id: 'b', label: 'Beta' }];

function Harness() {
  const [hidden, setHidden] = useHidden('x');
  const add = <AddMenu label="Panels" items={ITEMS} hidden={hidden} onToggle={(id, show) => setHidden(show ? hidden.filter((h) => h !== id) : [...hidden, id])} />;
  return <ScreenToolbar name="X" state="ready" count={1} scope="" onAction={() => undefined} add={add} />;
}

/** #2198: ADD is a tick list of what the screen can show, kept in this browser. */
describe('the ADD menu', () => {
  afterEach(() => window.localStorage.clear());

  it('stands in ADD’s place and unticks and ticks an item without moving it', () => {
    const { container, getByRole } = render(<Harness />);
    const presses = [...container.querySelectorAll('.rc-toolbar > button, summary')].map((el) => el.textContent);
    expect(presses).toEqual(['LAYOUTS', 'REFRESH', 'ADD', 'SAVE', 'RESET']);
    const beta = () => getByRole('menuitemcheckbox', { name: /Beta/, hidden: true });
    expect(beta().getAttribute('aria-checked')).toBe('true');
    fireEvent.click(beta());
    expect(beta().getAttribute('aria-checked')).toBe('false');
    expect([...container.querySelectorAll('[role="menuitemcheckbox"]')].map((el) => el.textContent)).toEqual(['✓Alpha', 'Beta']);
    fireEvent.click(beta());
    expect(beta().getAttribute('aria-checked')).toBe('true');
  });

  it('remembers what is off in this browser', () => {
    const first = render(<Harness />);
    fireEvent.click(first.getByRole('menuitemcheckbox', { name: /Alpha/, hidden: true }));
    first.unmount();
    const again = render(<Harness />);
    expect(again.getByRole('menuitemcheckbox', { name: 'Alpha', hidden: true }).getAttribute('aria-checked')).toBe('false');
  });

  it('closes on Escape, on a press outside and when the focus moves elsewhere, not on its own padding', () => {
    const { container, getByText } = render(<Harness />);
    const menu = container.querySelector<HTMLDetailsElement>('[data-rc="add-menu"]')!;
    act(() => void (menu.open = true));
    const [one, two] = container.querySelectorAll<HTMLElement>('[role="menuitemcheckbox"]');
    fireEvent.blur(one, { relatedTarget: two });
    expect(menu.open).toBe(true);
    fireEvent.pointerDown(menu.querySelector('ul')!);
    fireEvent.blur(two, { relatedTarget: null });
    expect(menu.open).toBe(true);
    fireEvent.pointerDown(document.body);
    expect(menu.open).toBe(false);
    act(() => void (menu.open = true));
    fireEvent.blur(two, { relatedTarget: getByText('SAVE') });
    expect(menu.open).toBe(false);
    act(() => void (menu.open = true));
    fireEvent.keyDown(one, { key: 'Escape' });
    expect(menu.open).toBe(false);
    expect(document.activeElement).toBe(menu.querySelector('summary'));
    // A press on the menu's padding leaves the focus nowhere: Escape still closes it (#2689).
    act(() => void (menu.open = true));
    (document.activeElement as HTMLElement).blur();
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(menu.open).toBe(false);
  });

  it('reads any other stored value as nothing hidden', () => {
    expect(hiddenFrom(['a', 'a', 1, null, 'b'])).toEqual(['a', 'b']);
    for (const raw of [undefined, null, 'a', { a: 1 }]) expect(hiddenFrom(raw)).toEqual([]);
    window.localStorage.setItem('rc-hidden.x', '{broken');
    const { container } = render(<Harness />);
    expect(container.querySelectorAll('[aria-checked="true"]').length).toBe(2);
  });
});
