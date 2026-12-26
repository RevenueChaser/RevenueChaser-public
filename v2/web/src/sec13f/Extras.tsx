/** What v1 reads for an opened row beside its own numbers, in v1's order and words (`module_sec_13f/report.py`
 * `EXTRAS_JS`): 5 % owners, short pressure, fund swaps, options, convertible notes, lobbying spend. A live read of the store through the
 * door (`/api/sec_13f/<ticker>/extras`), never a fetch from a provider. A section without rows is left out. */
import { useEffect, useState, type ReactNode } from 'react';

import { Chip, Notice, SegmentedControl } from '../components';
import { money, quarterOf, shares } from './data';
import { lookup } from './load';

type N = number | null | undefined;
type OptionRow = { cik: string; filer_name?: string | null; call_shares?: N; call_value?: N; put_shares?: N; put_value?: N; contracts_read?: boolean };
type Spent = { quarter: string; amount: number | null; in_house: boolean; partial: boolean };
type Swapped = { long: number; short: number; funds: number };
export type ExtrasData = {
  ok?: boolean;
  owners?: { total: number; rows: Array<{ filer_name?: string | null; percent?: N; amount?: N; filed?: string | null; kind: 'D' | 'G'; switched?: boolean }> };
  pressure?: {
    regsho: { on: boolean; days: number; as_of: string | null; seen: number };
    halves: Array<{ half: string; shares: number; pct: N; spike: boolean }>;
  };
  swaps?: {
    levered: Swapped;
    other: Swapped;
    lines: number;
    report_date: string | null;
    rows: Array<{ fund?: string | null; net_assets?: N; notional: number; share?: N; levered: boolean; report_date?: string | null }>;
  };
  options: { period: string | null; filers: number; call_value: N; put_value: N; mm_share: N; funds: OptionRow[]; market_makers: OptionRow[] };
  prn: {
    period: string | null;
    par: number;
    notes: number;
    filers: number;
    rows: Array<{ filer_name?: string | null; cusip?: string | null; name_of_issuer?: string | null; title_of_class?: string | null; par?: N; value?: N }>;
  };
  lobbying?: {
    quarters: Spent[];
    newest: Spent | null;
    filers: Array<{ filer?: string | null; client?: string | null; in_house: boolean; amount: number; counted: boolean }>;
    total: number;
    retrieved: string | null;
  };
};

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const whole = (v: number) => Math.round(v).toLocaleString('en-US');

export function Extras({ ticker }: { ticker: string }) {
  const [state, setState] = useState<{ ticker: string; data: ExtrasData | null | 'failed' } | null>(null);
  useEffect(() => {
    let live = true;
    lookup(`${encodeURIComponent(ticker)}/extras`)
      .then((d) => live && setState({ ticker, data: d as ExtrasData | null }))
      .catch(() => live && setState({ ticker, data: 'failed' }));
    return () => {
      live = false;
    };
  }, [ticker]);
  if (state === null || state.ticker !== ticker) return <p className="rc-13f-quiet" role="status">Loading owners, short pressure, swaps and options…</p>;
  if (state.data === 'failed' || state.data?.ok !== true) return <Notice tone="neg">Owners, short pressure, swaps and options did not load. Open the row again.</Notice>;
  return <ExtraSections data={state.data} />;
}

export function ExtraSections({ data: d }: { data: ExtrasData }) {
  return (
    <>
      {d.owners !== undefined && d.owners.rows.length > 0 && <Owners o={d.owners} />}
      {d.pressure !== undefined && (d.pressure.regsho.seen > 0 || d.pressure.halves.length > 0) && <Pressure s={d.pressure} />}
      {d.swaps !== undefined && d.swaps.lines > 0 && <Swaps w={d.swaps} />}
      {d.options.filers > 0 && <Options o={d.options} />}
      {d.prn.rows.length > 0 && <Notes p={d.prn} />}
      {d.lobbying !== undefined && d.lobbying.quarters.length > 0 && <Lobbying l={d.lobbying} />}
    </>
  );
}

type Cell = { main: string; sub?: string | null; tag?: string; tone?: string };
/** v1's three-column list: the figure, and under it what it is of. */
export function List({ head, rows }: { head: string[]; rows: Cell[][] }) {
  return (
    <div className="rc-13f-list" role="table" data-cols={head.length}>
      <div role="row">{head.map((h) => <span role="columnheader" key={h}>{h}</span>)}</div>
      {rows.map((cells, i) => (
        <div role="row" key={i}>
          {cells.map((c, j) => (
            <span role="cell" key={j}>
              <span data-tone={c.tone}>{c.main}</span>
              {c.tag !== undefined && <Chip label={c.tag} />}
              {c.sub ? <small>{c.sub}</small> : null}
            </span>
          ))}
        </div>
      ))}
    </div>
  );
}

export function Section({ title, children, note }: { title: string; children: ReactNode; note?: string }) {
  return (
    <section className="rc-13f-section" aria-label={title}>
      <h3>{title}</h3>
      {children}
      {note !== undefined && <p className="rc-13f-quiet">{note}</p>}
    </section>
  );
}

function Owners({ o }: { o: NonNullable<ExtrasData['owners']> }) {
  return (
    <Section
      title="5% owners (13D / 13G)"
      note="A holder files within 10 days of crossing 5% (13D) or by the deadline of its type (13G), so this is earlier than 13F. A group files one line per member; the largest line, the group total, is shown. 13G → 13D: a passive holder now says it may seek to influence the company."
    >
      <p>{`${plural(o.total, 'holder')} of 5% or more by their newest filing in three years${o.total > o.rows.length ? `, largest ${o.rows.length} shown.` : '.'}`}</p>
      <List
        head={['Holder', 'Filed', 'Share']}
        rows={o.rows.map((r) => [
          { main: r.filer_name ?? '', tag: r.switched ? '13G → 13D' : undefined },
          { main: r.filed ?? '', sub: r.kind === 'D' ? '13D: may seek influence' : '13G: passive' },
          { main: r.percent == null ? '—' : `${r.percent.toFixed(1)}%`, sub: r.amount ? `${whole(r.amount)} shares` : null },
        ])}
      />
    </Section>
  );
}

function Pressure({ s }: { s: NonNullable<ExtrasData['pressure']> }) {
  const g = s.regsho;
  const says = g.on
    ? `On the Reg SHO threshold list, ${plural(g.days, 'list day')} in a row up to ${g.as_of}.`
    : g.seen
      ? `Not on the newest Reg SHO list (${g.as_of}); on it ${plural(g.seen, 'day')} in six months.`
      : 'Not on the Reg SHO threshold list in six months.';
  return (
    <Section
      title="Short pressure (Reg SHO, fails to deliver)"
      note="Reg SHO threshold list: a security with persistent fails to deliver (5 settlement days in a row, 10,000+ shares and 0.5% of shares). Fails to deliver: the SEC publishes them twice a month, about two weeks late, so they support the list flag rather than stand alone. A spike is a half-month peak of 0.5% of the shares or more, the list’s own level; quarter-end and index days can cause one across large caps."
    >
      <p>
        {says} {g.on && <Chip label="Reg SHO" tone="amber" />}
      </p>
      {s.halves.length > 0 && (
        <List
          head={['Half-month', 'Peak fails to deliver', 'Of shares']}
          rows={s.halves.slice(0, 12).map((h) => [
            { main: h.half, tag: h.spike ? 'spike' : undefined },
            { main: `${whole(h.shares)} shares` },
            { main: h.pct == null ? '—' : `${h.pct.toFixed(2)}%` },
          ])}
        />
      )}
    </Section>
  );
}

function Swaps({ w }: { w: NonNullable<ExtrasData['swaps']> }) {
  const line = (label: string, g: Swapped) => {
    const parts = [...(g.long ? [`${money(g.long)} long`] : []), ...(g.short ? [`${money(g.short)} short`] : [])];
    return `${label}: ${parts.join(', ') || 'none'}${g.funds ? ` (${plural(g.funds, 'fund')})` : ''}.`;
  };
  return (
    <Section
      title="Fund swaps (N-PORT)"
      note={`Total-return swaps of registered funds (mutual funds and ETFs, not hedge funds) on this one stock, from each fund’s newest N-PORT report in the quarter${w.report_date ? ` (newest ${w.report_date})` : ''}. Public about 60 days after the report date, so this is size and trend, not today’s position. Index swaps (SOXL, TQQQ) are not counted, because they name no single stock. A levered fund rebalances daily in the direction of the move.`}
    >
      <p>
        {line('Levered funds, swap at 50% of net assets or more', w.levered)} {line('Other funds', w.other)}{' '}
        {w.levered.funds > 0 && <Chip label="levered" tone="amber" />}
      </p>
      <List
        head={['Fund', 'Swap notional', 'Of net assets']}
        rows={w.rows.map((r) => [
          { main: r.fund ?? '', sub: r.net_assets ? `net assets ${money(r.net_assets)}` : null, tag: r.levered ? 'levered' : undefined },
          { main: `${money(Math.abs(r.notional))}${r.notional < 0 ? ' short' : ' long'}`, sub: r.report_date },
          { main: r.share == null ? '—' : `${(100 * r.share).toFixed(1)}%` },
        ])}
      />
    </Section>
  );
}

const WHO = ['Funds', 'Market makers and banks'];
function Options({ o }: { o: ExtrasData['options'] }) {
  const [who, setWho] = useState(o.funds.length > 0 ? WHO[0] : WHO[1]);
  const rows = who === WHO[0] ? o.funds : o.market_makers;
  const side = (value: N, held: N, tone: string): Cell => (value ? { main: money(value), sub: shares(held), tone } : { main: '—' });
  return (
    <Section
      title="Options held (put and call exposure)"
      note="13F shows long options only: no written options, no premium, no strike or expiry, no trades. So this is exposure, not a put/call ratio, not volume and not leverage. A line written in contracts, not shares, is read times 100."
    >
      <p>{`Long puts and calls filers reported for ${quarterOf(o.period)}, in underlying shares and the stock’s dollars. Never added to holders, value or % Out.`}</p>
      <p className="rc-13f-kpis">
        <span>Filers <b>{o.filers}</b></span>
        <span>Calls <b data-tone="pos">{money(o.call_value)}</b></span>
        <span>Puts <b data-tone="neg">{money(o.put_value)}</b></span>
      </p>
      {o.mm_share != null && (
        <>
          <span className="rc-13f-split" aria-hidden="true">
            <i style={{ width: `${o.mm_share}%` }} />
          </span>
          <p>{`${Math.round(o.mm_share)}% of these dollars are market makers and banks (grey), ${Math.round(100 - o.mm_share)}% funds (blue).`}</p>
        </>
      )}
      <SegmentedControl label="Who" options={WHO} selected={who} onSelect={setWho} />
      {rows.length === 0 ? (
        <p>None in this quarter.</p>
      ) : (
        <List
          head={['Filer', 'Calls', 'Puts']}
          rows={rows.map((r) => [
            { main: r.filer_name || r.cik, tag: r.contracts_read ? 'read in contracts' : undefined },
            side(r.call_value, r.call_shares, 'pos'),
            side(r.put_value, r.put_shares, 'neg'),
          ])}
        />
      )}
    </Section>
  );
}

function Notes({ p }: { p: ExtrasData['prn'] }) {
  return (
    <Section
      title="Convertible notes held"
      note="Principal (PRN), not shares. Convert holders often short the stock to hedge, so part of the short interest (Short% above) is not a bet on a fall. Shown beside it, never subtracted from it. The issuer is matched by the first six CUSIP characters; when share classes or preferreds share them, the notes go to the class managers hold most."
    >
      <p>{`${money(p.par)} principal across ${plural(p.notes, 'note')}, ${plural(p.filers, 'filer')}, ${quarterOf(p.period)}.`}</p>
      <List
        head={['Filer', 'Note', 'Principal']}
        rows={p.rows.map((r) => [
          { main: r.filer_name ?? '' },
          { main: r.title_of_class || r.name_of_issuer || '', sub: r.cusip },
          { main: money(r.par), sub: `${money(r.value)} value` },
        ])}
      />
    </Section>
  );
}

/** v1's eight quarters, newest first and one a line, because the panel is narrower than v1's row. */
function Lobbying({ l }: { l: NonNullable<ExtrasData['lobbying']> }) {
  const usd = (v: number) => (v >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : money(v));
  const quarter = (q: string) => `${q.slice(0, 4)} Q${q.slice(5)}`;
  const top = Math.max(...l.quarters.map((q) => q.amount ?? 0));
  return (
    <Section
      title="Lobbying spend (LDA)"
      note={`A company’s own report already includes what it paid to outside firms, so the two are not added. Companies are matched by name: a subsidiary that files under another name can be missing. Source: LDA.gov, retrieved ${l.retrieved ?? '—'}. Senate Office of Public Records cannot vouch for the data or analyses derived from these data after the data have been retrieved from LDA.gov.`}
    >
      {l.newest !== null && l.newest.amount !== null && (
        <p>{`${usd(l.newest.amount)} in ${quarter(l.newest.quarter)}${l.newest.in_house ? ', from the company’s own report.' : ', the income its outside firms report.'}`}</p>
      )}
      <ul className="rc-13f-spent">
        {[...l.quarters].reverse().map((q) => (
          <li key={q.quarter} data-partial={q.partial || undefined}>
            <span>{quarter(q.quarter)}</span>
            <span aria-hidden="true">{q.amount ? <i style={{ width: `${Math.max(1, (100 * q.amount) / top)}%` }} /> : null}</span>
            <span>{`${q.amount === null ? '—' : usd(q.amount)}${q.partial ? '*' : ''}`}</span>
          </li>
        ))}
      </ul>
      {l.quarters.some((q) => q.partial) && <p>* Not complete: not every report is filed or fetched yet, or the company’s own report is missing.</p>}
      {l.filers.length > 0 && (
        <List
          head={['Filer', 'For', 'Amount']}
          rows={l.filers.map((f) => [
            { main: f.filer ?? '', tag: f.in_house ? 'in-house' : undefined },
            { main: f.client ?? '' },
            { main: usd(f.amount), sub: f.counted ? null : 'not added' },
          ])}
        />
      )}
      {l.total > l.filers.length && <p>{`First ${l.filers.length} of ${l.total} filers shown.`}</p>}
    </Section>
  );
}
