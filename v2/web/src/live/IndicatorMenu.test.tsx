/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { CandleChart } from '../components';
import { linePoints } from '../components/candles';
import { IndicatorMenu } from './IndicatorMenu';
import { lastIsForming, type Bars } from './bars';
import sample from './bars.sample.json';
import type { Registry } from './indicators';

const length = { name: 'length', min: 2, max: 400, step: 1 };
const REGISTRY: Registry = {
  sizes: [1, 5],
  limits: { price: 2, own: 1 },
  indicators: [
    { id: 'ema', label: 'EMA', rule: 'a mean', pane: 'price', presets: [[20], [50]], params: [length] },
    { id: 'vwap', label: 'VWAP', rule: 'by volume', pane: 'price', presets: [[]], params: [] },
    { id: 'rsi', label: 'RSI', rule: 'gain against loss', pane: 'own', presets: [[14]], params: [length] },
  ],
};
const menu = (on: string[]) => {
  const onChange = vi.fn();
  render(<IndicatorMenu registry={REGISTRY} on={on} onChange={onChange} />);
  return onChange;
};
const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;

afterEach(cleanup);

describe('IndicatorMenu', () => {
  it('adds behind the ones that are on, so no line changes its colour', () => {
    const onChange = menu(['rsi:14']);
    fireEvent.click(button('EMA'));
    expect(onChange).toHaveBeenCalledWith(['rsi:14', 'ema:20']);
  });

  it('offers nothing past a limit, and says which', () => {
    menu(['ema:20', 'vwap']);
    expect(button('EMA').disabled).toBe(true);
    expect(button('EMA').title).toBe('At most 2 over the candles');
    expect(button('VWAP').title).toBe('VWAP is on already');
    expect(button('RSI').disabled).toBe(false);
  });

  it('changes a number when the box is left, in its place', () => {
    const onChange = menu(['ema:20', 'rsi:14']);
    const [box] = screen.getAllByLabelText('length') as HTMLInputElement[];
    fireEvent.change(box, { target: { value: '34' } });
    expect(onChange).not.toHaveBeenCalled(); // not at every key
    fireEvent.blur(box);
    expect(onChange).toHaveBeenCalledWith(['ema:34', 'rsi:14']);
  });

  it('puts back a number out of its limits, and one that is on already', () => {
    const onChange = menu(['ema:20', 'ema:50']);
    const [box] = screen.getAllByLabelText('length') as HTMLInputElement[];
    for (const bad of ['1', '401', '', '50']) {
      fireEvent.change(box, { target: { value: bad } });
      fireEvent.blur(box);
      expect(box.value).toBe('20');
    }
    expect(onChange).not.toHaveBeenCalled();
  });

  it('takes one off', () => {
    const onChange = menu(['ema:20', 'vwap']);
    fireEvent.click(button('Remove EMA 20'));
    expect(onChange).toHaveBeenCalledWith(['vwap']);
  });
});

describe('the colour of a point', () => {
  const tones = { muted: 'grey', pos: 'up', neg: 'down' };
  const drawn = (kind: 'line' | 'hist', running: boolean) =>
    linePoints([60, 120, 180, 240, 300], { name: '', kind, v: [null, 1, -1, 2, -2] }, 2, running, tones).map((p) => ('color' in p ? p.color : 'value' in p ? 'own' : 'gap'));

  it("is grey before `from`, and a line's running stretch starts at the point before it", () => {
    expect(drawn('line', false)).toEqual(['gap', 'grey', 'own', 'own', 'own']);
    expect(drawn('line', true)).toEqual(['gap', 'grey', 'own', 'grey', 'grey']);
    expect(drawn('hist', false)).toEqual(['gap', 'grey', 'down', 'up', 'down']);
    expect(drawn('hist', true)).toEqual(['gap', 'grey', 'down', 'up', 'grey']);
  });
});

describe("the door's answer in words", () => {
  const bars = sample.answer as unknown as Bars;

  it('gives each indicator its last numbers, and says which are not settled', () => {
    const { container } = render(<CandleChart bars={bars} label="AAA" nowMs={bars.end! * 1000 + 60_000} rules={{ ema: 'EMA: a mean.', vwap: 'VWAP: by volume.' }} />);
    const legend = [...container.querySelectorAll('[data-rc="legend"] li')].map((li) => li.textContent);
    expect(legend).toEqual([
      'Up candle', 'Down candle', 'EMA 9181.83', 'VWAP181.14', 'Bollinger 20, 2basis 181.78 · upper 183.83 · lower 179.73',
      'RSI 1447.19 (not settled yet)', 'MACD 12, 26, 9MACD 0.301 · signal 0.406 · histogram -0.106 (not settled yet)']);
    expect(container.querySelector('[data-rc="candle-last"]')!.textContent).toMatch(/^Last 5-minute candle 24 Dec 18:55: open /);
    expect(container.querySelector('[data-rc="chart-method"]')!.textContent).toContain('EMA: a mean. VWAP: by volume.');
  });

  it('calls a candle running until the end the door names, on a half day too', () => {
    const end = bars.end!;
    expect(end).toBe(Date.UTC(2026, 11, 24, 18, 0) / 1000); // 13:00 New York
    expect(lastIsForming(bars, end * 1000 - 1)).toBe(true);
    expect(lastIsForming(bars, end * 1000 + 6_000)).toBe(false);
    expect(lastIsForming({ ...bars, ts: end + 1 }, end * 1000 - 1)).toBe(false);
  });
});
