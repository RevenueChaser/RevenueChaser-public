/** `candle-chart`: candles over their volume, and the indicators the door calculated, in stacked panes on one time axis
 * (contract §9, §10).
 *
 * TradingView Lightweight Charts (Apache-2.0) draws it, and is fetched only when a chart is on screen, so the first
 * bundle does not carry it. Its logo is an inline style element that the door's CSP refuses, so it is off and the
 * notice the licence asks for is the last line here.
 */
import { useEffect, useRef, useState } from 'react';
import type { AutoscaleInfo, IChartApi, ISeriesApi, UTCTimestamp } from 'lightweight-charts';

import { amsterdamTime, num, price } from '../format/format';
import { lastIsForming, type Bars, type Indicator } from '../live/bars';
import { DAY } from '../live/indicators';
import { Legend } from './panel';
import { Notice } from './primitives';

const CLOCK_DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Amsterdam', day: 'numeric', month: 'short' });
const BAR_PX = 4; // a candle's body and wick are apart from here on; the minutes before it are a drag away
/** A daily candle's `t` is midnight UTC of its session: a date, never a clock time. */
const SESSION = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' });
/** A mark on the daily axis: the first day of a year names the year, of a month the month (the library's types 0 and 1). */
const SESSION_MARKS = [{ year: 'numeric' }, { month: 'short' }, { day: 'numeric', month: 'short' }].map(
  (part) => new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', ...(part as Intl.DateTimeFormatOptions) }));
const when = (t: number, tf?: number) => (tf === DAY ? SESSION.format(t * 1000) : `${CLOCK_DAY.format(t * 1000)} ${amsterdamTime(t * 1000)}`);

/** An indicator's own pane adds this to the chart, so the candles keep their height. */
const OWN_PX = 72;
const color = (at: number) => `--c${at + 1}`; // the order chosen (§10)
/** Three digits that say something, also for a MACD of 0.00042. */
const short = (v: number) => String(Number(v.toPrecision(3)));

type Drawn = {
  chart: IChartApi;
  candles: ISeriesApi<'Candlestick'>;
  volume: ISeriesApi<'Histogram'>;
  lines: { shape: string; series: ISeriesApi<'Line' | 'Histogram'>[][] };
  addLine: (kind: string, pane: number) => ISeriesApi<'Line' | 'Histogram'>;
  tf: number;
};

/** One series' points, grey where it is not settled or its candle still runs. The library draws the stretch after a line's
 * point in that point's colour, so the one before the running candle is grey too; a histogram's bar is its own. */
export function linePoints(
  t: number[], { kind, v }: Indicator['series'][number], from: number, running: boolean, { muted, pos, neg }: Record<'muted' | 'pos' | 'neg', string>,
) {
  const runs = running ? t.length - (kind === 'hist' ? 1 : 2) : t.length;
  return t.map((at, x) => {
    const time = at as UTCTimestamp;
    const value = v[x];
    if (value === null) return { time };
    return { time, value, ...(x < from || x >= runs ? { color: muted } : kind === 'hist' ? { color: value >= 0 ? pos : neg } : {}) };
  });
}

/** The indicators' series, made again when another set, or another theme, is on; else only their points are new. */
function paintLines(drawn: Drawn, bars: Bars, height: number, token: (name: string) => string, running: boolean) {
  const { chart, lines, addLine } = drawn;
  const ind = bars.ind ?? [];
  const [pos, neg, muted, border] = ['--pos', '--neg', '--muted', '--border'].map(token);
  const shape = JSON.stringify([muted, height, ind.map((i) => i.key)]);
  if (shape !== lines.shape) {
    lines.series.flat().forEach((s) => chart.removeSeries(s)); // a pane left empty goes with its last series
    let own = 1;
    lines.series = ind.map((i, at) => {
      if (i.pane === 'own') own += 1;
      const made = i.series.map((s) => {
        const series = addLine(s.kind, i.pane === 'own' ? own : 0);
        series.applyOptions({
          color: token(color(at)),
          ...(i.pane === 'own' ? { priceFormat: { type: 'custom', formatter: short, minMove: 1e-6 } } : {}),
          ...(i.range ? { autoscaleInfoProvider: (): AutoscaleInfo => ({ priceRange: { minValue: i.range![0], maxValue: i.range![1] } }) } : {}),
        });
        return series;
      });
      i.guides?.forEach((price) => made[0].createPriceLine({ price, color: border, lineWidth: 1, lineStyle: 0, axisLabelVisible: false, title: '' }));
      return made;
    });
    chart.panes().forEach((p, i) => p.setStretchFactor([height * 0.75, height * 0.25][i] ?? OWN_PX));
    lines.shape = shape;
  }
  ind.forEach((i, at) => i.series.forEach((s, k) => {
    lines.series[at][k].setData(linePoints(bars.t, s, i.from, running, { muted, pos, neg }));
  }));
}

const figure = (v: number) => (Math.abs(v) >= 1 ? num(v, 2) : short(v));

/** An indicator's last numbers, each with its line's name where it has more than one. */
function lastValue({ series, from, note }: Indicator, i: number): string {
  if (note !== undefined) return note;
  const said = series.map((s) => `${s.name ? `${s.name} ` : ''}${s.v[i] === null || s.v[i] === undefined ? '—' : figure(s.v[i])}`).join(' · ');
  return i < from ? `${said} (not settled yet)` : said;
}

/** Colours from the tokens in force, then the bars; the forming bar is muted, never a finished candle (§10). */
function paint(drawn: Drawn, host: Element, bars: Bars, height: number, running: boolean) {
  const { chart, candles, volume } = drawn;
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
  paintLines(drawn, bars, height, token, running);
  const tf = bars.tf ?? 1;
  if (tf !== drawn.tf) chart.timeScale().resetTimeScale(); // another bar size starts at its newest candle
  drawn.tf = tf;
}

export type CandleChartProps = {
  bars: Bars;
  label: string;
  nowMs: number;
  /** The candles and their volume; an indicator with a pane of its own comes on top of it. */
  height?: number;
  /** An indicator's name and rule in a sentence, by its id. */
  rules?: Readonly<Record<string, string>>;
};

export function CandleChart({ bars, label, nowMs, height = 320, rules = {} }: CandleChartProps) {
  const forming = lastIsForming(bars, nowMs);
  const [failed, setFailed] = useState(false);
  const host = useRef<HTMLDivElement | null>(null);
  const drawn = useRef<Drawn | null>(null);
  const latest = useRef({ bars, height, forming });
  latest.current = { bars, height, forming };
  const ind = bars.ind ?? [];
  const tf = bars.tf ?? 1;

  useEffect(() => {
    const element = host.current;
    // A canvas-less environment (the unit tier's jsdom) still gets the words; the browser tier proves the drawing.
    if (element === null || typeof ResizeObserver === 'undefined') return;
    let gone = false;
    const repaint = () => {
      if (drawn.current !== null) paint(drawn.current, element, latest.current.bars, latest.current.height, latest.current.forming);
    };
    const theme = new MutationObserver(repaint);
    const scheme = window.matchMedia('(prefers-color-scheme: light)');
    void import('lightweight-charts').then(({ createChart, CandlestickSeries, HistogramSeries, LineSeries }) => {
      if (gone) return;
      const chart = createChart(element, {
        autoSize: true,
        layout: { attributionLogo: false }, // here already: switching it off later has the style element written first
        localization: { timeFormatter: (t: unknown) => when(Number(t), latest.current.bars.tf) },
        timeScale: {
          timeVisible: true,
          secondsVisible: false,
          barSpacing: BAR_PX, // from the newest bar back; a resize keeps the reader's zoom and right edge by itself
          rightOffset: 4,
          // A mark on a day's first bar (type 0-2) names the day, any other its Amsterdam time.
          tickMarkFormatter: (t: unknown, type: number) =>
            latest.current.bars.tf === DAY ? SESSION_MARKS[Math.min(type, 2)].format(Number(t) * 1000)
              : type < 3 ? CLOCK_DAY.format(Number(t) * 1000) : amsterdamTime(Number(t) * 1000),
        },
      });
      const candles = chart.addSeries(CandlestickSeries, { priceLineVisible: false });
      const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceLineVisible: false }, 1);
      const quiet = { priceLineVisible: false, lastValueVisible: false };
      const addLine = (kind: string, pane: number) => kind === 'hist'
        ? chart.addSeries(HistogramSeries, quiet, pane)
        : chart.addSeries(LineSeries, { ...quiet, lineWidth: 1, lineStyle: kind === 'dashed' ? 2 : 0, crosshairMarkerVisible: false }, pane);
      drawn.current = { chart, candles, volume, lines: { shape: '', series: [] }, addLine, tf: latest.current.bars.tf ?? 1 };
      repaint();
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
    if (drawn.current !== null && host.current !== null) paint(drawn.current, host.current, bars, height, forming);
  }, [bars, height, forming]);

  const i = bars.t.length - 1;
  const own = ind.filter((x) => x.pane === 'own').length;
  const byDay = tf === DAY;
  const one = tf === 1 ? 'minute' : byDay ? 'day' : 'candle';
  const candle = tf === 1 || byDay ? one : `${tf}-minute candle`;
  return (
    <div className="rc-chart" data-rc="candle-chart" aria-label={label}>
      {failed ? (
        <Notice tone="amber">The chart could not be loaded. Load the page again to try once more.</Notice>
      ) : (
        <>
          <div className="rc-chart-canvas" ref={host} style={{ height: height + own * OWN_PX }} />
          <Legend
            entries={[
              { name: `Up ${one}`, token: '--pos' },
              { name: `Down ${one}`, token: '--neg' },
              ...(forming ? [{ name: `${tf === 1 ? 'Minute' : 'Candle'} still running`, token: '--muted' }] : []),
              ...ind.map((x, at) => ({ name: x.label, token: color(at), value: lastValue(x, i) })),
            ]}
          />
        </>
      )}
      {i >= 0 && (
        <p className="rc-candle-last" data-rc="candle-last">
          {`${forming ? 'Running' : 'Last'} ${candle} ${when(bars.t[i], tf)}: open ${price(bars.o[i])}, high ${price(bars.h[i])}, low ${price(bars.l[i])}, close ${price(bars.c[i])}, volume ${num(bars.v[i])}.`}
        </p>
      )}
      <p className="rc-chart-method" data-rc="chart-method">
        {byDay ? 'Daily candles from the stored prices, adjusted for splits and not for dividends, at most the last 800 sessions (drag for the earlier ones); volume below. The session of today is not in it.'
          : `${tf === 1 ? 'One-minute trades' : `${tf}-minute candles, made here from one-minute trades,`} in regular hours, ${tf === 1 ? 'the last 800 minutes' : 'ten days'} (drag for the earlier ones), Amsterdam time; volume below. A finished minute can still differ from IBKR's settled figure until the chart is opened again.`}
        {ind.length > 0 && ` ${[...new Set(ind.map((x) => rules[x.key.split(':')[0]]))].join(' ')} Grey: not settled yet${byDay ? '' : ', or the candle still running'}.`}
      </p>
      <p className="rc-chart-method" data-rc="chart-notice">
        Charting by <a href="https://www.tradingview.com/">TradingView Lightweight Charts™</a> · Copyright (c) 2025
        TradingView, Inc.
      </p>
    </div>
  );
}
