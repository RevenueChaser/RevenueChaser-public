/** @vitest-environment jsdom */
import { act, cleanup, render, screen } from '@testing-library/react';
import { createElement } from 'react';
import { afterEach, expect, it } from 'vitest';

import { ThemeSwitch } from '../components/theme-switch';
import { THEME_KEY, applyTheme, followTheme } from './theme';

const shown = () => document.documentElement.getAttribute('data-theme');
/** What the browser tells this window when another one writes. */
const elsewhere = (key: string | null, value: string | null) => {
  if (value === null) window.localStorage.removeItem(THEME_KEY);
  else window.localStorage.setItem(THEME_KEY, value);
  act(() => void window.dispatchEvent(new StorageEvent('storage', { key, newValue: value })));
};

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

it('a theme picked in another open window is followed here, by the page and by its picker (SH22)', () => {
  applyTheme('dark');
  const stop = followTheme();
  render(createElement(ThemeSwitch));
  elsewhere(THEME_KEY, 'light');
  expect(shown()).toBe('light');
  expect(screen.getByRole('button', { name: 'Light' }).getAttribute('aria-pressed')).toBe('true');
  elsewhere(THEME_KEY, null);
  expect(shown()).toBe('dark');
  applyTheme('light');
  elsewhere('rc.nav.collapsed', null);
  expect(shown()).toBe('light');
  stop();
  elsewhere(THEME_KEY, 'auto');
  expect(shown()).toBe('light');
});
