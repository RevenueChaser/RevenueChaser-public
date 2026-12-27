/** The six Dashboard widgets of the prototype (#1792), one per board the door serves today.
 *
 * Each widget is a **slice** of its board: `select` turns the board's `data` into the small table the panel
 * draws. It runs inside the hub's worker (#1789). The board job writes that slice beside its envelope as a part
 * keyed by the widget id (#1788, `core/v2_widget_parts.py`), in the board's own shape cut to the rows the widget
 * ranks first, so `select` reads a part and a whole board the same way; the worker falls back to the whole board
 * while a board has not written its part yet.
 *
 * Field names are the boards' own, read from the live envelopes on 6 Dec 2026; a field a board does not carry
 * prints "—" in its own place (contract §11), it never breaks the panel.
 */
import type { ChartBody, ColumnSpec, PanelBody, PriceCell, Row, TableBody, TileSpec, Value } from '../board/envelope';
import { asofText, clampPart, compact, MISSING, num as fmt } from '../format/format';

export type Widget = {
  id: string;
  /** The door's board key, `GET /api/v1/boards/{board}`. */
  board: string;
  /** The board part the job writes for this widget (#1788, `core/v2_widget_parts.py`): the widget's id. */
  part: string;
  title: string;
  scope: string;
  /** The panel's sentence and honest scope (contract §7). */
  description: string;
  honestScope: string;
  /** The board's `data` → the rows this panel draws. */
  select: (data: unknown) => TableBody;
};

/** How many rows a widget draws. Contract §7: 11-13 rows visible in a panel. */
export const TOP = 12;

type Obj = Record<string, unknown>;

function obj(value: unknown): Obj {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Obj) : {};
}

function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function num(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value !== '' ? value : null;
}

/** A fraction as the percent the table prints (`0.24` → `24`). */
function percent(value: unknown): number | null {
  const n = num(value);
  return n === null ? null : n * 100;
}

/** Highest first; a missing value sinks (contract §11), the same rule the table's own sort follows. */
function topBy<T>(items: readonly T[], key: (item: T) => number | null, n = TOP): T[] {
  return [...items]
    .sort((a, b) => {
      const x = key(a);
      const y = key(b);
      if (x === null && y === null) return 0;
      if (x === null) return 1;
      if (y === null) return -1;
      return y - x;
    })
    .slice(0, n);
}

function tickerRow(ticker: string, cells: Record<string, Value | PriceCell>): Row {
  return { id: ticker, symbol: ticker, cells };
}

/** Asymmetric Growth's cards, from either payload form: 1 `{cards}`, or 2 packed rows (#1815, `report.pack_cards`).
 * Only plain fields are read here, so a packed row is zipped with `keys`; a card kept whole sits in `odd`. */
function agCards(data: unknown): Obj[] {
  const d = obj(data);
  if (d.schema !== 2) return list(d.cards).map(obj);
  const keys = list(d.keys).map(String);
  const odd = obj(d.odd);
  return list(d.rows).map((row, i) =>
    Array.isArray(row) ? Object.fromEntries(keys.map((k, j) => [k, row[j]])) : obj(odd[String(i)]),
  );
}

const NAME: ColumnSpec = { key: 'name', label: 'Name', kind: 'text', whole: true, detailKey: 'ticker' };
const MCAP: ColumnSpec = { key: 'mcap', label: 'Market cap', kind: 'currency', symbol: '$' };

export const WIDGETS: readonly Widget[] = [
  {
    id: 'ag-top',
    part: 'ag-top',
    board: 'module_asymmetric_growth',
    title: 'Asymmetric Growth',
    scope: 'TOP 12 BY POINTS',
    description: 'The twelve names with the most Asymmetric Growth points, with revenue growth and price to sales.',
    honestScope: 'From the board build, not live; ties keep the board order.',
    select: (data) => ({
      kind: 'table',
      sort: { key: 'points', direction: 'desc' },
      columns: [
        NAME,
        { key: 'points', label: 'Points', kind: 'number' },
        { key: 'growth', label: 'Rev growth', kind: 'percent', precision: 1 },
        { key: 'ps', label: 'P/S', kind: 'number', precision: 1 },
        MCAP,
      ],
      rows: topBy(agCards(data), (c) => num(c.total_points)).map((c) =>
        tickerRow(String(c.ticker), {
          name: text(c.name),
          ticker: text(c.ticker),
          points: num(c.total_points),
          growth: percent(c.rev_growth),
          ps: num(c.ps_ratio),
          mcap: num(c.market_cap),
        }),
      ),
    }),
  },
  {
    id: 'swing-top',
    part: 'swing-top',
    board: 'module_swing_potential',
    title: 'Swing Potential',
    scope: 'TOP 12 BY RS',
    description: 'The twelve strongest Swing Potential names by relative strength, with the price and its 1D and 1W change.',
    honestScope: 'Prices from the last nightly build, not live quotes.',
    select: (data) => ({
      kind: 'table',
      sort: { key: 'rs', direction: 'desc' },
      columns: [
        NAME,
        { key: 'quote', label: 'Price', kind: 'price', symbol: '$' },
        { key: 'rs', label: 'RS', kind: 'number', precision: 1 },
        { key: 'rr', label: 'R/R', kind: 'number', precision: 1 },
      ],
      rows: topBy(list(obj(data).rows).map(obj), (r) => num(r.rs_rating)).map((r) =>
        tickerRow(String(r.ticker), {
          name: text(r.name),
          ticker: text(r.ticker),
          quote: { price: num(r.price), d1: percent(r.change_pct), w1: percent(r.change_1w) },
          rs: num(r.rs_rating),
          rr: num(r.rr),
        }),
      ),
    }),
  },
  {
    id: 'fund-top',
    part: 'fund-top',
    board: 'module_fundamentals',
    title: 'Fundamentals',
    scope: 'TOP 12 BY RULE OF 40',
    description: 'The twelve names with the highest Rule of 40 score, with the free cash flow margin behind it.',
    honestScope: 'Each row is the period the board names for that company; periods differ between rows.',
    select: (data) => ({
      kind: 'table',
      sort: { key: 'ro40', direction: 'desc' },
      columns: [
        NAME,
        { key: 'ro40', label: 'Rule of 40', kind: 'number', precision: 1 },
        { key: 'fcf', label: 'FCF margin', kind: 'percent', precision: 1 },
        MCAP,
      ],
      rows: topBy(list(obj(data).rows).map(obj), (r) => num(r.ro40)).map((r) =>
        tickerRow(String(r.ticker), {
          name: text(r.name),
          ticker: text(r.ticker),
          ro40: num(r.ro40),
          fcf: percent(r.fcf_margin),
          mcap: num(r.market_cap),
        }),
      ),
    }),
  },
  {
    id: 'rel-themes',
    part: 'rel-themes',
    board: 'module_relatedness',
    title: 'Relatedness',
    scope: 'LARGEST THEMES',
    description: 'The twelve broadest themes of the Relatedness board, by how many companies carry them.',
    honestScope: 'Coarse themes only; a company counts once, under its own coarse theme.',
    select: (data) => {
      const themes = new Map<string, { count: number; mcap: number }>();
      // The board job's part (#1788) carries the themes already counted; the whole board carries the companies.
      for (const theme of list(obj(data).themes).map(obj)) {
        const name = text(theme.theme);
        if (name !== null) themes.set(name, { count: num(theme.count) ?? 0, mcap: num(theme.mcap) ?? 0 });
      }
      for (const company of list(obj(data).companies).map(obj)) {
        const theme = text(company.theme_coarse);
        if (theme === null) continue;
        const entry = themes.get(theme) ?? { count: 0, mcap: 0 };
        entry.count += 1;
        entry.mcap += num(company.market_cap) ?? 0;
        themes.set(theme, entry);
      }
      return {
        kind: 'table',
        sort: { key: 'count', direction: 'desc' },
        columns: [
          { key: 'theme', label: 'Theme', kind: 'text', whole: true },
          { key: 'count', label: 'Companies', kind: 'number' },
          { key: 'mcap', label: 'Market cap', kind: 'currency', symbol: '$' },
        ],
        rows: topBy([...themes], ([, entry]) => entry.count).map(([theme, entry]) => ({
          id: theme,
          cells: { theme, count: entry.count, mcap: entry.mcap },
        })),
      };
    },
  },
  {
    id: 'comove-top',
    part: 'comove-top',
    board: 'module_comovement',
    title: 'Co-movement',
    scope: 'TIGHTEST CLUSTERS',
    description: 'The twelve significant clusters whose members move together most, with the last residual move.',
    honestScope: 'Significant clusters only; the catch-all cluster of each level is left out, and a cluster that is the same at two levels stands once.',
    select: (data) => ({
      kind: 'table',
      sort: { key: 'corr', direction: 'desc' },
      columns: [
        { key: 'label', label: 'Cluster', kind: 'text', whole: true, detailKey: 'cut' },
        { key: 'n', label: 'Members', kind: 'number' },
        { key: 'corr', label: 'Mean corr', kind: 'number', precision: 2 },
        { key: 'residual', label: 'Last residual', kind: 'percent', precision: 2 },
      ],
      rows: topBy(
        Object.values(obj(obj(data).groups))
          .map(obj)
          .filter((g) => g.significant === true && g.catchall !== true),
        (g) => num(g.mean_corr),
      ).map((g) => ({
        id: String(g.cluster_id),
        cells: {
          label: text(g.cluster_label),
          cut: text(g.cut_word),
          n: num(g.cluster_n),
          corr: num(g.mean_corr),
          residual: num(g.last_residual_pct),
        },
      })),
    }),
  },
  {
    id: '13f-value',
    part: '13f-value',
    board: 'module_sec_13f',
    title: 'SEC 13F',
    scope: 'TOP 12 BY VALUE HELD',
    description: 'The twelve names institutions hold the most of by value, with their holders and net flow of shares.',
    // Ranked by value, not net flow: the board's net-flow cell is a percent of shares outstanding where it knows
    // them and a raw share count where it does not (2,735 of 13,509 rows on 6 Dec 2026), so one column mixes units.
    honestScope: 'The last complete 13F quarter; filers report 45 days after it ends.',
    select: (data) => {
      const board = obj(data);
      const cols = list(board.cols).map(String);
      const at = (name: string) => cols.indexOf(name);
      const [value, holders, netflow] = [at('value'), at('holders'), at('netflow')];
      // A row is [ticker, name, sector, cells, history, flag]; a cell is [text, number, tone, detail?].
      const figure = (cells: unknown[], index: number) => (index < 0 ? null : num(list(cells[index])[1]));
      // Net flow only where the board wrote a percent; a share count is another unit and prints "—" here.
      const flow = (cells: unknown[]) => (String(list(cells[netflow])[0] ?? '').endsWith('%') ? figure(cells, netflow) : null);
      const rows = list(board.rows).map(list);
      return {
        kind: 'table',
        sort: { key: 'value', direction: 'desc' },
        columns: [
          NAME,
          { key: 'value', label: 'Value', kind: 'currency', symbol: '$' },
          { key: 'holders', label: 'Holders', kind: 'number' },
          { key: 'flow', label: 'Net flow', kind: 'percent', precision: 2 },
        ],
        rows: topBy(rows, (row) => figure(list(row[3]), value)).map((row) => {
          const cells = list(row[3]);
          return tickerRow(String(row[0]), {
            name: text(row[1]),
            ticker: text(row[0]),
            flow: flow(cells),
            holders: figure(cells, holders),
            value: figure(cells, value),
          });
        }),
      };
    },
  },
];

/** A widget drawn from one **part** of a board (`core/v2_parts`, #1788) rather than from the whole board. */
export type ChartWidget = Omit<Widget, 'select'> & {
  /** The part key, `GET /api/v1/boards/{board}/part/{part}`. */
  part: string;
  select: (data: unknown) => ChartBody;
};

/** The ticker the price-history widget shows until the widget has a ticker picker (ADD is not built yet). AAPL
 * because it is one of the longest histories on avo's lists: 10,818 daily closes from 30 Dec 1983 (6 Dec 2026). */
export const PRICE_TICKER = 'AAPL';

/** `close-<ticker>`, as `module_watchlists/series.part_key` writes it: lower case, a dot as `-`. */
export function pricePartKey(ticker: string): string {
  return `close-${ticker.toLowerCase().replace(/[^a-z0-9_-]/g, '-')}`;
}

/** One ticker's whole daily close history (#1762), in column form: the part's `t` and `c` go to the chart as the
 * arrays they arrived as, never split into pairs. */
export const PRICE_WIDGET: ChartWidget = {
  id: 'price-history',
  board: 'module_swing_potential',
  part: pricePartKey(PRICE_TICKER),
  title: 'Price history',
  scope: `${PRICE_TICKER} · DAILY CLOSE`,
  description: `Every daily close of ${PRICE_TICKER} the prices store holds, on the split basis.`,
  honestScope: 'Splits applied, dividends not; from the nightly prices build, not live.',
  select: (data) => {
    const part = obj(data);
    const t = list(part.t).map((value) => num(value) ?? 0);
    // A price of 0 has no place on an axis that doubles.
    const c = list(part.c).map(num).map((close) => (close !== null && close > 0 ? close : null));
    return {
      kind: 'chart',
      xKind: 'time',
      yLabel: 'Close, $',
      t,
      series: [{ name: `${text(part.ticker) ?? PRICE_TICKER} close`, c }],
      doubling: true,
      method: 'Daily close on the split basis (splits applied, dividends not); each grid line is double the one below. From the prices store, written by the Swing board job.',
    };
  },
};

/** The cross-asset derivatives stress block (RC-public #64): the Welcome job's `macro-stress` part. Not one of the
 * six board slices: Welcome is not a board screen of the prototype, so it has no whole board to fall back to. The
 * composite is withheld as `DEGRADED` when a leg is stale; each leg keeps its own positions date. */
export const STRESS_WIDGET: Widget = {
  id: 'macro-stress',
  board: 'module_welcome',
  part: 'macro-stress',
  title: 'Derivatives stress',
  scope: 'CFTC · RATES + ENERGY',
  description:
    'How crowded speculative futures positioning is against its own last 104 weeks: rates and energy legs, one regime.',
  honestScope: 'Weekly CFTC positions (Tuesday, published Friday); size of positioning, not direction; not a signal.',
  select: (data) => {
    const part = obj(data);
    const legRows = list(part.legs).map(obj).map((leg) => ({
      id: text(leg.leg) ?? '',
      cells: { leg: text(leg.label), what: text(leg.what), z: num(leg.z), regime: null, why: null, asof: text(leg.as_of) },
      partial: leg.stale === true ? ['asof'] : [],
    }));
    const reasons = list(part.degraded_reasons).map(String);
    const composite: Row = {
      id: 'composite',
      cells: {
        leg: 'Composite',
        what: `rules ${text(part.rules_version) ?? '—'}, ${legRows.length} legs weighted`,
        z: num(part.composite),
        regime: text(part.regime),
        why: reasons.length > 0 ? reasons.join('; ') : null,
        asof: text(part.as_of),
      },
      partial: reasons.length > 0 ? ['regime'] : [],
    };
    return {
      kind: 'table',
      columns: [
        { key: 'leg', label: 'Leg', kind: 'text', detailKey: 'what', sortable: false },
        { key: 'z', label: 'Stress z', kind: 'number', precision: 2, sortable: false },
        { key: 'regime', label: 'Regime', kind: 'text', detailKey: 'why', sortable: false },
        { key: 'asof', label: 'Positions', kind: 'date', sortable: false },
      ],
      rows: data === null || data === undefined ? [] : [...legRows, composite],
    };
  },
};

/** A widget drawn from one Welcome part (#1820) with any panel body: tiles, a chart or a table. */
export type PartWidget = Omit<Widget, 'select'> & { select: (data: unknown) => PanelBody };

/** A signed figure: `+0.14`, `−0.05`, `—` when missing. */
/** The sign a figure prints with: none when it rounds to zero at the precision shown, so never `−0.00`. */
function signOf(value: number, precision: number, plus: boolean): string {
  if (Number(Math.abs(value).toFixed(precision)) === 0) return '';
  return value < 0 ? '−' : plus ? '+' : '';
}

function signed(value: number | null, precision: number): string {
  if (value === null) return MISSING;
  return `${signOf(value, precision, true)}${fmt(Math.abs(value), precision)}`;
}

/** `a − b`, or null when either is missing. */
function net(a: unknown, b: unknown): number | null {
  const x = num(a);
  const y = num(b);
  return x === null || y === null ? null : x - y;
}

/** A tile's history line without its gaps (the sparkline draws numbers only); none at all under two points. */
function line(value: unknown): number[] | undefined {
  const points = list(value).map(num).filter((n): n is number => n !== null);
  return points.length > 1 ? points : undefined;
}

/** `2026-12-09` → `9 Dec`: the day a slice is from, said on the slice itself when it can differ from the panel's. */
function day(value: unknown): string {
  const iso = text(value);
  return iso === null || !Number.isFinite(Date.parse(iso)) ? MISSING : asofText(iso, Date.now());
}

/** Market breadth over the board universe (#1820 step 1): four fixed tiles, in this order, whatever the part holds. */
export const BREADTH_WIDGET: PartWidget = {
  id: 'macro-breadth',
  board: 'module_welcome',
  part: 'macro-breadth',
  title: 'Market breadth',
  scope: 'BOARD UNIVERSE · DAILY',
  description: 'How many of the board universe’s companies rose, and how many trade above their 50-day average or near their 52-week high.',
  honestScope: 'Operating companies of the board universe, split-basis daily closes; the last 20 sessions in each line.',
  select: (data) => {
    const p = obj(data);
    const l = obj(p.line);
    // The move is the last session against the one before it, read unfiltered: a gap gives "—", never a skip.
    const raw = list(l.pct_above_50d).map(num);
    const move = net(raw.at(-1), raw.at(-2));
    const count = (n: unknown, of: unknown) => `${fmt(num(n))} of ${fmt(num(of))} names`;
    const tiles: TileSpec[] = [
      {
        id: 'above-50d',
        label: '% above 50-day average',
        value: num(p.pct_above_50d) === null ? MISSING : `${fmt(num(p.pct_above_50d), 1)}%`,
        comparison: `${count(p.above_50d, p.above_50d_of)} · ${signed(move, 1)} pp vs prior session`,
        sparkline: line(l.pct_above_50d),
      },
      {
        id: 'ad-net',
        label: 'Advancers − decliners',
        value: signed(net(p.advancers, p.decliners), 0),
        comparison: `${fmt(num(p.advancers))} up · ${fmt(num(p.decliners))} down`,
        sparkline: line(l.ad_net),
      },
      {
        id: 'near-high',
        label: 'Within 5% of 52-week high',
        value: num(p.pct_near_high) === null ? MISSING : `${fmt(num(p.pct_near_high), 1)}%`,
        comparison: count(p.near_high, p.near_high_of),
      },
      {
        id: 'coverage',
        label: 'Names with a bar',
        value: num(p.names) === null ? MISSING : `${fmt(num(p.names))} of ${fmt(num(p.universe))}`,
      },
    ];
    return { kind: 'tiles', tiles };
  },
};

/** The Treasury par curve on its newest session (#1820 step 2), with 2s10s and 3m10y in the method line. */
export const CURVE_WIDGET: PartWidget = {
  id: 'macro-curve',
  board: 'module_welcome',
  part: 'macro-curve',
  title: 'Yield curve',
  scope: 'US TREASURY · PAR',
  description: 'The US Treasury par yield curve on its newest session, with the 2s10s and 3m10y spreads.',
  honestScope: 'Par yields, not CMT; every maturity takes the same width, so the slope between two points is not per year.',
  select: (data) => {
    const p = obj(data);
    const spreads = obj(p.spreads);
    const spread = (key: string, source: string) => {
      const s = obj(spreads[key]);
      return `${key} ${signed(num(s.value), 2)} pp (${source}, ${day(s.as_of)})`;
    };
    const older = num(p.tenors_older) ?? 0;
    const tenors = list(p.tenors).map(obj).filter((t) => num(t.months) !== null);
    return {
      kind: 'chart',
      xKind: 'value',
      yLabel: 'Par yield, %',
      categories: tenors.map((t) => text(t.tenor) ?? ''),
      series: [
        {
          name: 'Par yield by maturity',
          points: tenors.map((t, i): [number, number | null] => [i, num(t.value)]),
        },
      ],
      method:
        `US Treasury daily par yield curve, one step per maturity. ${spread('2s10s', 'FRED T10Y2Y')}; ` +
        `${spread('3m10y', 'par 10Y − 3M, same session')}.` +
        (older > 0 ? ` ${older} ${older === 1 ? 'maturity is' : 'maturities are'} from an older session and left out.` : ''),
    };
  },
};

/** Cboe's VIX index term structure (#1820 step 3): fixed rows, shortest horizon first, then VVIX. */
const VIX_ROWS: ReadonlyArray<[string, number | null]> = [
  ['VIX9D', 9],
  ['VIX', 30],
  ['VIX3M', 93],
  ['VIX6M', 183],
  ['VIX1Y', 365],
  ['VVIX', null],
];

export const VIX_WIDGET: PartWidget = {
  id: 'macro-vix',
  board: 'module_welcome',
  part: 'macro-vix',
  title: 'VIX term structure',
  scope: 'CBOE INDICES',
  description: 'Cboe’s volatility indices from 9 days to 1 year, and VVIX, with the change from the prior session.',
  honestScope: 'Index term structure, not the futures curve; each index its own close.',
  select: (data) => {
    const p = obj(data);
    const curve = new Map(list(p.curve).map(obj).map((c) => [text(c.series) ?? '', c]));
    const vvix = obj(p.vvix);
    const ratio = num(p.vix3m_over_vix);
    const rows: Row[] = VIX_ROWS.map(([series, days]) => {
      const c = series === 'VVIX' ? vvix : obj(curve.get(series));
      let detail = days === null ? `volatility of VIX · ${day(vvix.as_of)}` : `${days} days`;
      if (series === 'VIX3M' && ratio !== null) detail += ` · ${fmt(ratio, 2)}× VIX${ratio > 1 ? ', contango' : ratio < 1 ? ', backwardation' : ''}`;
      return { id: series, cells: { index: series, detail, level: num(c.value), change: num(c.change) } };
    });
    return {
      kind: 'table',
      columns: [
        { key: 'index', label: 'Index', kind: 'text', detailKey: 'detail', sortable: false },
        { key: 'level', label: 'Level', kind: 'number', precision: 2, sortable: false },
        { key: 'change', label: 'Change, pt', kind: 'number', precision: 2, sortable: false },
      ],
      rows: data === null || data === undefined ? [] : rows,
    };
  },
};

/** The macro tiles of #1820 step 4, in the Welcome job's `TILES` order (`module_welcome/widgets.py`). */
const SERIES_TILES: ReadonlyArray<[string, string]> = [
  ['DGS2', 'US 2-year yield'],
  ['US10Y', 'US 10-year yield'],
  ['DGS30', 'US 30-year yield'],
  ['T10YIE', '10-year breakeven inflation'],
  ['BAMLH0A0HYM2', 'High-yield OAS'],
  ['BAMLC0A0CM', 'Investment-grade OAS'],
  ['MORTGAGE30US', '30-year mortgage rate'],
  ['WALCL', 'Fed balance sheet'],
  ['RRPONTSYD', 'Overnight reverse repo'],
  ['DCOILWTICO', 'WTI crude'],
  ['MOVE', 'MOVE (bond volatility)'],
];

/** Yields, credit spreads and MOVE: a rise is tighter money or more risk, so their line reads up = bad (#2098; MOVE as on the tile of the day). */
export const UP_IS_BAD: ReadonlySet<string> = new Set(['DGS2', 'US10Y', 'DGS30', 'BAMLH0A0HYM2', 'BAMLC0A0CM', 'MORTGAGE30US', 'MOVE']);

/** A stored value in its unit: `%` yields and spreads, `$` with the part's scale (`USD mn`, `USD bn`), plain index. */
function inUnit(value: number | null, unit: string, change = false): string {
  if (value === null) return MISSING;
  const sign = signOf(value, unit === '' ? 1 : 2, change);
  const abs = Math.abs(value);
  if (unit === '%') return change ? `${sign}${fmt(abs, 2)} pp` : `${fmt(abs, 2)}%`;
  if (unit === 'USD mn') return `${sign}${compact(abs * 1e6, '$')}`;
  if (unit === 'USD bn') return `${sign}${compact(abs * 1e9, '$')}`;
  if (unit === 'USD') return `${sign}$${fmt(abs, 2)}`;
  return `${sign}${fmt(abs, 1)}`;
}

export const SERIES_WIDGET: PartWidget = {
  id: 'macro-series',
  board: 'module_welcome',
  part: 'macro-series',
  title: 'Macro series',
  scope: 'FRED · YAHOO',
  description: 'Treasury yields, inflation breakeven, credit spreads, mortgage rate, Fed liquidity, oil and MOVE.',
  honestScope: 'Each tile its own last print and date; weekly series lag.',
  select: (data) => {
    const tiles = new Map(list(obj(data).tiles).map(obj).map((t) => [text(t.series) ?? '', t]));
    return {
      kind: 'tiles',
      tiles: SERIES_TILES.map(([series, label]): TileSpec => {
        const t = tiles.get(series);
        if (t === undefined) return { id: series, label, value: MISSING };
        const unit = text(t.unit) ?? '';
        return {
          id: series,
          label: text(t.label) ?? label,
          value: inUnit(num(t.value), unit),
          comparison: `${inUnit(num(t.change), unit, true)} vs prior print · ${day(t.as_of)}`,
          // No line drawn rather than an empty one, and no zeros padded onto a short weekly line.
          sparkline: line(t.line),
          upIsBad: UP_IS_BAD.has(series),
        };
      }),
    };
  },
};

/** Four other boards' stored numbers (#1834 N7, NorthStar page 01), each tile the owner's number for its own day.
 * Fixed tiles in a fixed order; a tile the part does not hold is "—" in its place (same order, same place). */
const BOARD_TILES = [
  ['swing', 'Swing regime'],
  ['turnaround', 'Turnaround kept'],
  ['sector', 'Strongest sector'],
  ['earnings', 'Earnings Radar cards'],
] as const;

/** Why the Radar's tile has no number: its job stopped storing the count (RC-ER0, `module_welcome/widgets.py`). */
export const NO_CARDS = 'not counted since the Radar became an options list';

function frozen(t: Record<string, unknown>): string {
  const mv = text(t.model_version);
  return `frozen ${day(t.as_of)}${mv === null ? '' : ` · model ${mv}`}`;
}

export const BOARDS_WIDGET: PartWidget = {
  id: 'macro-boards',
  board: 'module_welcome',
  part: 'macro-boards',
  title: 'Boards at a glance',
  scope: 'STORED OUTPUT · OWN DAY EACH',
  description: 'The Swing regime, the Turnaround picks kept, the strongest sector fund and the Earnings Radar cards, as each board stored them.',
  honestScope: 'Each tile is its board’s own stored number for the day it prints; the boards build on their own schedules, so the days can differ.',
  select: (data) => {
    const tiles = obj(obj(data).tiles);
    return {
      kind: 'tiles',
      tiles: BOARD_TILES.map(([id, label]): TileSpec => {
        const raw = tiles[id];
        if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return id === 'earnings' ? { id, label, value: MISSING, comparison: NO_CARDS } : { id, label, value: MISSING };
        const t = obj(raw);
        if (id === 'swing') {
          const value = clampPart(text(t.regime) ?? MISSING);
          if (t.spy_missing === true) return { id, label, value, comparison: `SPY bar missing · ${day(t.as_of)}` };
          const stale = t.spy_stale === true ? ' · SPY bar stale' : '';
          return {
            id,
            label,
            value,
            comparison: `SPY ${fmt(num(t.spy_price), 2)} vs 200-day ${fmt(num(t.spy_sma200), 2)} · ${day(t.as_of)}${stale}`,
          };
        }
        if (id === 'sector') {
          const ticker = text(t.ticker);
          const rs = text(t.rs_ratio);
          return {
            id,
            label,
            // The RS-Ratio is the figure that must match the board's card: a long ticker is cut, never the ratio.
            value: ticker === null || rs === null ? MISSING : `${clampPart(ticker, Math.max(1, 14 - rs.length))} ${rs}`,
            comparison: `${text(t.name) ?? MISSING} · RS-Ratio vs ${text(t.benchmark) ?? MISSING} · ${day(t.as_of)}`,
          };
        }
        return { id, label, value: clampPart(fmt(num(t.count))), comparison: frozen(t) };
      }),
    };
  },
};

/** `1797341400` → `['Tue 15 Dec', '14:30']`, Amsterdam: the day as the cell's figure, the time under it (a table
 * figure is at most 15 characters, contract §11). */
function when(seconds: number | null): [string | null, string | null] {
  if (seconds === null) return [null, null];
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Amsterdam',
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(new Date(seconds * 1000));
  const get = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
  return [`${get('weekday')} ${get('day')} ${get('month')}`, `${get('hour')}:${get('minute')}`];
}

/** The score's rows in their fixed order: a row the part does not hold is "—" in its place. */
const RISK_INPUTS = [
  ['trend', 'S&P 500 trend'],
  ['vix', 'VIX'],
  ['credit', 'Credit spread'],
  ['audjpy', 'AUD/JPY'],
  ['copper_gold', 'Copper / gold'],
] as const;

/** The risk-on / risk-off score and the five rows it is the mean of (#1820 step 6). The words follow the part's own
 * cut-offs, so the page holds no threshold. A withheld score is `DEGRADED` with its reason, never a number. */
export const RISK_WIDGET: PartWidget = {
  id: 'macro-risk',
  board: 'module_welcome',
  part: 'macro-risk',
  title: 'Risk-on / risk-off',
  scope: '0-100 · FIVE INPUTS',
  description: 'How the last year ranks today: 100 is the most risk-on day of the last 252 sessions, 0 the most risk-off, over five equal inputs.',
  honestScope: 'A description, not a signal: three of the five inputs are equity risk. Not the Swing regime, which has its own rule. All five are read on one day; copper and gold are front-month futures, not roll-adjusted.',
  select: (data) => {
    const part = obj(data);
    const cuts = list(part.regimes).map(obj);
    const word = (value: number | null) =>
      value === null ? null : text(cuts.find((cut) => num(cut.below) === null || Math.round(value) < (num(cut.below) ?? 0))?.regime);
    const inputs = new Map(list(part.inputs).map(obj).map((input) => [text(input.input) ?? '', input]));
    const reasons = list(part.degraded_reasons).map(String);
    const score: Row = {
      id: 'score',
      cells: {
        input: 'Score',
        what: reasons.length > 0 ? reasons.join('; ') : 'mean of the five',
        value: num(part.composite),
        reads: text(part.regime),
        asof: text(part.as_of),
      },
      partial: reasons.length > 0 ? ['reads'] : [],
    };
    const rows = RISK_INPUTS.map(([id, label]): Row => {
      const input = inputs.get(id) ?? {};
      const value = num(input.value);
      return {
        id,
        cells: { input: label, what: text(input.what), value, reads: word(value), asof: text(input.as_of) },
        partial: input.stale === true ? ['asof'] : [],
      };
    });
    return {
      kind: 'table',
      columns: [
        { key: 'input', label: 'Input', kind: 'text', detailKey: 'what', sortable: false },
        { key: 'value', label: '0-100', kind: 'number', precision: 0, sortable: false },
        { key: 'reads', label: 'Reads', kind: 'text', sortable: false },
        { key: 'asof', label: 'Day', kind: 'date', sortable: false },
      ],
      rows: data === null || data === undefined ? [] : [score, ...rows],
    };
  },
};

/** The coming week's economic releases (#1820 step 5), from the News board's calendar, in time order. */
export const CALENDAR_WIDGET: PartWidget = {
  id: 'macro-calendar',
  board: 'module_welcome',
  part: 'macro-calendar',
  title: 'Economic calendar',
  scope: 'NEXT 7 DAYS · TOP 12',
  description: 'The twelve most important US releases and Fed Board appearances of the next seven days, in time order.',
  honestScope: 'Fed Board members only; regional Fed presidents’ speeches have no source. Times in Amsterdam.',
  select: (data) => ({
    kind: 'table',
    columns: [
      { key: 'when', label: 'When', kind: 'text', detailKey: 'time', sortable: false },
      { key: 'event', label: 'Event', kind: 'text', whole: true, detailKey: 'about', sortable: false },
      { key: 'importance', label: 'Importance', kind: 'number', sortable: false },
      { key: 'forecast', label: 'Forecast', kind: 'text', sortable: false },
      { key: 'prev', label: 'Prior', kind: 'text', sortable: false },
    ],
    rows: list(obj(data).events)
      .map(obj)
      .map((e, index) => {
        const [date, time] = when(num(e.ts));
        return {
          // `news_events` is keyed by time, event and type; the index keeps a malformed duplicate apart too.
          id: `${String(e.ts)}-${String(e.event)}-${String(e.type)}-${index}`,
          cells: {
            when: date,
            time,
            event: text(e.event),
            about: text(e.period),
            importance: num(e.importance),
            forecast: text(e.forecast),
            prev: text(e.prev),
          },
        };
      }),
  }),
};

/** The seven macro widgets (the boards tiles of #1834 N7 among them), in their Dashboard order. */
export const MACRO_WIDGETS: readonly PartWidget[] = [BREADTH_WIDGET, BOARDS_WIDGET, VIX_WIDGET, RISK_WIDGET, CURVE_WIDGET, SERIES_WIDGET, CALENDAR_WIDGET];

/** The as-of a panel's footer shows: a part that states its own `as_of` (the Welcome parts: the stress block's CFTC
 * positions date, #64) is dated by it; anything else by its board's `data_asof`, which a part only copies. A part
 * whose own `as_of` is null has no dated figure, so it gets no date rather than the board's. */
export function asofOf(envelope: Record<string, unknown>): string | null {
  const own = obj(envelope.data).as_of;
  if (typeof envelope.part === 'string' && (own === null || (typeof own === 'string' && own !== ''))) return own;
  return typeof envelope.data_asof === 'string' ? envelope.data_asof : null;
}

/** Every Dashboard widget: the six board slices, the stress block, the seven macro widgets, then the price history. */
export const ALL_WIDGETS: readonly (Widget | ChartWidget | PartWidget)[] = [...WIDGETS, STRESS_WIDGET, ...MACRO_WIDGETS, PRICE_WIDGET];

/** What the hub fetches for a widget: one part of its board (every widget names one since #1788). The worker answers
 * under the same name; a table widget falls back to its whole board in the hub. */
export function topicOf(widget: Widget | ChartWidget | PartWidget): string {
  return `${widget.board}/part/${widget.part}`;
}

/** The boards the widgets read, each once, in widget order. */
export const WIDGET_BOARDS: readonly string[] = [...new Set(WIDGETS.map((widget) => widget.board))];
