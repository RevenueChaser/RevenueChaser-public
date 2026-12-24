/** `candle-chart`: 1-minute candles over their volume, two stacked panes on one time axis (contract §9, §10).
 *
 * TradingView Lightweight Charts (Apache-2.0) draws it, and is fetched only when a chart is on screen, so the first
 * bundle does not carry it. Its logo is an inline style element that the door's CSP refuses, so it is off and the
 * notice the licence asks for is the last line here.
 */
import { useEffect, useRef, useState } from 'react';
import type { IChartApi, ISeriesApi, UTCTimestamp } from 'lightweight-charts';

import { amsterdamTime, num, price } from '../format/format';
import { lastIsForming, type Bars } from '../live/bars';
import { Legend } from './panel';
import { Notice } from './primitives';

const DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Amsterdam', day: 'numeric', month: 'short' });
const BAR_PX = 4; // a candle's body and wick are apart from here on; the minutes before it are a drag away
const when = (t: number) => `${DAY.format(t * 1000)} ${amsterdamTime(t * 1000)}`;

type Drawn = { chart: IChartApi; candles: ISeriesApi<'Candlestick'>; volume: ISeriesApi<'Histogram'> };

/** Colours from the tokens in force, then the bars; the forming bar is muted, never a finished candle (§10). */
function paint({ chart, candles, volume }: Drawn, host: Element, bars: Bars, running: boolean) {
  const style = getComputedStyle(host);
  const token = (name: string) => style.getPropertyValue(name).trim();
  const [pos, neg, muted, grid, border] = ['--pos', '--neg', '--muted', '--grid', '--border'].map(token);
  chart.applyOptions({
    layout: {
      background: { color: token('--card') },
      textColor: muted,
      fontFamily: style.fontFamily,
      fontSize: 11,
      attributionLogo: false,
      panes: { separatorColor: border, enableResize: false },
    },
    grid: { vertLines: { color: grid }, horzLines: { color: grid } },
    rightPriceScale: { borderColor: border },
    timeScale: { borderColor: border },
  });
  candles.applyOptions({ upColor: pos, downColor: neg, wickUpColor: pos, wickDownColor: neg, borderVisible: false });
  const forming = running ? bars.t.length - 1 : -1;
  candles.setData(
    bars.t.map((t, i) => ({
      time: t as UTCTimestamp,
      open: bars.o[i],
      high: bars.h[i],
      low: bars.l[i],
      close: bars.c[i],
      ...(i === forming ? { color: muted, wickColor: muted } : {}),
    })),
  );
  volume.setData(
    bars.t.map((t, i) => ({
      time: t as UTCTimestamp,
      value: bars.v[i],
      color: i === forming ? muted : bars.c[i] >= bars.o[i] ? pos : neg,
    })),
  );
}

export type CandleChartProps = { bars: Bars; label: string; nowMs: number; height?: number };

export function CandleChart({ bars, label, nowMs, height = 320 }: CandleChartProps) {
  const forming = lastIsForming(bars, nowMs);
  const [failed, setFailed] = useState(false);
  const host = useRef<HTMLDivElement | null>(null);
  const drawn = useRef<Drawn | null>(null);
  const latest = useRef({ bars, forming });
  latest.current = { bars, forming };

  useEffect(() => {
    const element = host.current;
    // A canvas-less environment (the unit tier's jsdom) still gets the words; the browser tier proves the drawing.
    if (element === null || typeof ResizeObserver === 'undefined') return;
    let gone = false;
    const repaint = () => {
      if (drawn.current !== null) paint(drawn.current, element, latest.current.bars, latest.current.forming);
    };
    const theme = new MutationObserver(repaint);
    const scheme = window.matchMedia('(prefers-color-scheme: light)');
    void import('lightweight-charts').then(({ createChart, CandlestickSeries, HistogramSeries }) => {
      if (gone) return;
      const chart = createChart(element, {
        autoSize: true,
        layout: { attributionLogo: false }, // here already: switching it off later has the style element written first
        localization: { timeFormatter: (t: unknown) => when(Number(t)) },
        timeScale: {
          timeVisible: true,
          secondsVisible: false,
          // A mark on a day's first bar (type 0-2) names the day, any other its Amsterdam time.
          tickMarkFormatter: (t: unknown, type: number) =>
            type < 3 ? DAY.format(Number(t) * 1000) : amsterdamTime(Number(t) * 1000),
        },
      });
      const candles = chart.addSeries(CandlestickSeries, { priceLineVisible: false });
      const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceLineVisible: false }, 1);
      chart.panes()[0].setStretchFactor(3);
      chart.panes()[1].setStretchFactor(1);
      drawn.current = { chart, candles, volume };
      repaint();
      const time = chart.timeScale();
      // Once, at the first width there is: after that a resize keeps the reader's zoom and right edge by itself.
      const newest = () => {
        const [n, width] = [latest.current.bars.t.length, time.width()];
        if (n === 0 || width === 0) return;
        time.unsubscribeSizeChange(newest);
        time.setVisibleLogicalRange({ from: Math.max(n - Math.floor(width / BAR_PX), 0), to: n + 4 });
      };
      time.subscribeSizeChange(newest);
      newest();
      theme.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
      scheme.addEventListener('change', repaint);
    }, () => {
      if (!gone) setFailed(true);
    });
    return () => {
      gone = true;
      theme.disconnect();
      scheme.removeEventListener('change', repaint);
      drawn.current?.chart.remove();
      drawn.current = null;
    };
  }, []);

  useEffect(() => {
    if (drawn.current !== null && host.current !== null) paint(drawn.current, host.current, bars, forming);
  }, [bars, forming]);

  const i = bars.t.length - 1;
  return (
    <div className="rc-chart" data-rc="candle-chart" aria-label={label}>
      {failed ? (
        <Notice tone="amber">The chart could not be loaded. Load the page again to try once more.</Notice>
      ) : (
        <>
          <div className="rc-chart-canvas" ref={host} style={{ height }} />
          <Legend
            entries={[
              { name: 'Up minute', token: '--pos' },
              { name: 'Down minute', token: '--neg' },
              ...(forming ? [{ name: 'Minute still running', token: '--muted' }] : []),
            ]}
          />
        </>
      )}
      {i >= 0 && (
        <p className="rc-candle-last" data-rc="candle-last">
          {`${forming ? 'Running' : 'Last'} minute ${when(bars.t[i])}: open ${price(bars.o[i])}, high ${price(bars.h[i])}, low ${price(bars.l[i])}, close ${price(bars.c[i])}, volume ${num(bars.v[i])}.`}
        </p>
      )}
      <p className="rc-chart-method" data-rc="chart-method">
        One-minute trades in regular hours, two days (drag for the earlier ones), Amsterdam time; volume below. A finished minute can still differ
        from IBKR&apos;s settled figure until the chart is opened again.
      </p>
      <p className="rc-chart-method" data-rc="chart-notice">
        Charting by <a href="https://www.tradingview.com/">TradingView Lightweight Charts™</a> · Copyright (c) 2025
        TradingView, Inc.
      </p>
    </div>
  );
}
