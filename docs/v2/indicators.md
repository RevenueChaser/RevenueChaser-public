# Indicators of the v2 live chart

Everything is in [`core/chart_indicators.py`](../../core/chart_indicators.py): the bar sizes, the formulas and the one
registry. The door calculates on `GET /api/v1/bars/{sym}?tf=&ind=` and says what there is on `GET /api/v1/indicators`.
The web and the phone draw the numbers they get; neither holds a formula (#1684).

## Rules

- **Candles** of more than one minute are folded from the stored 1-minute bars, counted from 09:30 New York. A missing
  minute or a clock change moves no candle; the last candle ends with the session.
- **Days join.** The night between two sessions counts as one step. Only VWAP starts again each day.
- **Ten days are held, the newest 800 candles are sent.** The ingest keeps ten sessions of minutes (3,900). A chart of
  5, 15 or 60 minutes is calculated over all of them; a 1-minute chart over the newest 1,500, so that EMA 200 is settled in
  all 800 it sends.
- **`from`** is the first index sent from which a line is settled: a mean that is carried forward (EMA, RSI, MACD) still
  holds its first value before that, and that value then weighs 1 % or more. A client draws the part before it as not
  settled.
- **`end`** is when the last candle ends, so a client knows a running candle without a market calendar.
- **A cut first day.** When the ingest is full, or older bars were left out as above, and the first day does not start at
  09:30, that day has lost its start: it gets no VWAP and no part of a candle. A day that only traded late keeps both.
- A bar with a number that is not finite is left out, as if the minute were not there.
- **Daily candles** (`1D`) are the prices store's sessions, split-adjusted and without dividends: `app/daily_chart.py`
  reads five years, calculates with the same rows (`daily`) and sends the newest 800. The dashboard answers them
  (`/api/live/v2/daily`), so the registry names the size apart, as `day`. They are not
  asked of IBKR, but the opened ticker keeps its minute bars there meanwhile. They end with the last session stored;
  `newest` is the store's own last session, and a client says so when the ticker stopped before it. VWAP starts again each
  day, so it keeps its place there without numbers and says why (`note`).
- **A formula looks back only.** The door works out the earlier candles once a minute (`Chart`) and, while the newest bar
  moves, only the last number of each line. A formula that changes an earlier number, or looks ahead, breaks that; the
  test compares every row with the whole calculation.

| Asked as | Rule |
|---|---|
| `sma:n` | mean of the last n closes |
| `ema:n` | α = 2 / (n + 1), first value = the mean of the first n closes |
| `vwap` | Σ((high + low + close) / 3 × volume) / Σ volume of the day, over the candles shown, so another bar size gives a slightly other value; none while the volume is 0 |
| `bb:n:k` | SMA n, and k population standard deviations of the same closes above and below it |
| `rsi:n` | Wilder: means of the first n gains and losses, then α = 1 / n; 100 where the mean loss is 0 |
| `macd:f:s:g` | EMA f minus EMA s; its EMA g is the signal; the histogram is their difference |

At most four on the price pane and two in panes of their own. A bad one answers `400` with the limit in words. The
Swing board's own EMA and ATR (`module_swing_potential/indicators.py`) follow other rules and are not these.

## From a Pine script to a row

1. Write one function here that takes the candles and the parameters and returns its lines and `from`.
2. Add one row to `INDICATORS`: label, the rule in one sentence, limits, presets, pane, lines.
3. Test it against numbers worked out by hand, and against talipp where talipp has the same rule (a test only; no
   runtime code imports it).

The Pine text itself is never committed. A row draws lines, dashed lines or a histogram; a script that draws shapes,
fills or labels needs a change in both clients first.

`v2/web/src/live/bars.sample.json` is one document with the door's answer for it, for the tests of the web and the
phone. A test fails when the calculator no longer gives that answer.
