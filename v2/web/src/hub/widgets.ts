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
import type { ChartBody, ColumnSpec, PriceCell, Row, TableBody, Value } from '../board/envelope';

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

const NAME: ColumnSpec = { key: 'name', label: 'Name', kind: 'text', detailKey: 'ticker' };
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
          { key: 'theme', label: 'Theme', kind: 'text' },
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
    honestScope: 'Significant clusters only; the catch-all cluster of each cut is left out.',
    select: (data) => ({
      kind: 'table',
      sort: { key: 'corr', direction: 'desc' },
      columns: [
        { key: 'label', label: 'Cluster', kind: 'text', detailKey: 'cut' },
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
          cut: text(g.cut) === null ? null : `${String(g.cut)}-day cut`,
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
    const c = list(part.c).map(num);
    return {
      kind: 'chart',
      xKind: 'time',
      yLabel: 'Close, $',
      t,
      series: [{ name: `${text(part.ticker) ?? PRICE_TICKER} close`, c }],
      method: 'Daily close on the split basis (splits applied, dividends not), from the prices store, written by the Swing board job.',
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

/** The as-of a panel's footer shows: a part that states its own `as_of` (the Welcome parts: the stress block's CFTC
 * positions date, #64) is dated by it; anything else by its board's `data_asof`, which a part only copies. */
export function asofOf(envelope: Record<string, unknown>): string | null {
  const own = obj(envelope.data).as_of;
  if (typeof envelope.part === 'string' && typeof own === 'string' && own !== '') return own;
  return typeof envelope.data_asof === 'string' ? envelope.data_asof : null;
}

/** Every Dashboard widget: the six board slices, the stress block, then the price history. */
export const ALL_WIDGETS: readonly (Widget | ChartWidget)[] = [...WIDGETS, STRESS_WIDGET, PRICE_WIDGET];

/** What the hub fetches for a widget: one part of its board (every widget names one since #1788). The worker answers
 * under the same name; a table widget falls back to its whole board in the hub. */
export function topicOf(widget: Widget | ChartWidget): string {
  return `${widget.board}/part/${widget.part}`;
}

/** The boards the widgets read, each once, in widget order. */
export const WIDGET_BOARDS: readonly string[] = [...new Set(WIDGETS.map((widget) => widget.board))];
