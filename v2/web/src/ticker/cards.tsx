/** The cards of the ticker page: one per board, each with its own source, day and link, and its own words when it has
 * nothing to show. */
import { Component, useState, type MouseEvent, type ReactNode } from 'react';

import type { FooterSpec } from '../board/envelope';
import { Notice, Panel, SegmentedControl } from '../components';
import { plainDays } from '../format/format';
import { goTo, tickerHref } from '../components/boards';
import { PairList } from '../components/panel';
import type { Answer as Financials } from '../financials/data';
import { linkOf, metaLine, stateOf, timeOf, dayOf, type Card as CallCard, type Stored } from '../news/data';
import { boardHref, drawnOf, insidersOf, optionsOf, ratingsOf, shortOf, valuationOf, type Analysts, type Answer, type Board, type Drawn, type FigureRow, type Insiders, type Line, type Missing, type Options, type Short } from './data';

/** A link into this app: a plain press stays in the page, a middle press opens a tab. */
export function Go({ href, children, className }: { href: string; children: ReactNode; className?: string }) {
  const press = (e: MouseEvent) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    goTo(href);
  };
  return <a href={href} className={className} onClick={press}>{children}</a>;
}

/** What each card is, for its panel's menu. */
const ABOUT: Record<string, string> = {
  module_news: 'The newest stored headlines and the last earnings call that was read.',
  module_earnings_radar: 'The coming report: its day, the move the options price, and what the rules make of it.',
  module_comovement: 'The group the company trades with at each level, and the names that move with it.',
  module_value_chain: 'The suppliers and customers named in the filings.',
  module_relatedness: 'The companies whose annual reports read most alike.',
  module_asymmetric_growth: 'The points of the last scan and the figures behind them.',
  module_swing_potential: 'The setup of the last scan: its levels and the three methods.',
  module_fundamentals: 'The figures and the three rules of the last scan.',
  module_sec_13f: 'What the 13F filers hold, in the newest quarter that is not still arriving.',
  module_leaps: 'The far-dated option contracts of the newest session.',
  analysts: 'How many analysts rate the company a buy, a hold or a sell, in the newest month stored.',
  targets: 'What each bank or research firm says the price will be a year on, beside what the price did, from Yahoo Finance. Each company is asked about once a week.',
  months: 'What the price did in each calendar month of every stored year. The running month counts in no average.',
  insiders: "The officers', directors' and 10% owners' own trades in the company's shares, from their Form 4 filings.",
  short: 'How much of the company is sold short, what a borrowed share costs, and the shares that were not delivered on time.',
  options: 'What the option prices say: the move to the next expiry (85% of the at-the-money straddle), the 30-day volatility, its rank in the year and what it is above the realized one, and the strikes with the most gamma.',
  module_watchlists: 'Your lists that hold the company.',
  module_financials: 'What a share is worth by each model, computed when this page opens, as on the Financials board.',
};
const SCOPE = 'Read from what the board last stored. Nothing is fetched or scored again for this page.';

export function Lines({ lines }: { lines: readonly Line[] }) {
  return (
    <PairList
      rows={lines.map((l) => [
        l.ticker === undefined ? l.label : <Go href={tickerHref(l.ticker)}>{`${l.ticker} · ${l.label}`}</Go>,
        <span key={l.label} data-tone={l.tone} title={l.title}>{l.value}</span>,
      ])}
    />
  );
}

export type ShellProps = { board: string; name: string; scope?: string; footer: FooterSpec; /** Without one there is no board to open. */ href?: string; children: ReactNode };
export function CardShell({ board, name, scope, footer, href, children }: ShellProps) {
  return (
    <div className="rc-tk-card" data-board={board}>
      <Panel title={name} scope={scope} description={ABOUT[board] ?? name} honestScope={board === 'module_financials' ? 'Computed from the stored statements and prices; no provider is asked.' : SCOPE} footer={footer}>
        {children}
        {href !== undefined && <Go href={href} className="rc-tk-open">{`Open ${name}`}</Go>}
      </Panel>
    </div>
  );
}

/** A card that throws while it is drawn says so in its own place; the page and the other cards stand. */
class Guard extends Component<{ children: ReactNode; name: string }, { failed: string | null }> {
  state = { failed: null };
  static getDerivedStateFromError(e: unknown) {
    return { failed: e instanceof Error ? e.message : String(e) };
  }
  render() {
    return this.state.failed === null ? this.props.children : <Notice tone="neg" detail={this.state.failed}>{`${this.props.name} could not be drawn from its file.`}</Notice>;
  }
}

function Body({ card, ticker, nowMs }: { card: Board; ticker: string; nowMs: number }) {
  return <Said {...drawnOf(card, ticker, nowMs)} />;
}
function Said({ lines, notes, scope }: Drawn) {
  return (
    <>
      {scope !== undefined && <p className="rc-tk-scope">{scope}</p>}
      <Lines lines={lines} />
      {notes.map((note) => <p key={note} className="rc-tk-quiet">{plainDays(note).replace(/ · text: ok$/, '')}</p>)}
    </>
  );
}

export function BoardCard({ card, ticker, nowMs }: { card: Board; ticker: string; nowMs: number }) {
  const footer = { source: card.source, asof: card.as_of, nowMs, build: card.run_id === null ? 'live read' : `build ${card.run_id.slice(0, 8)}` };
  return (
    <CardShell board={card.board} name={card.name} footer={footer} href={boardHref(card.board, ticker)}>
      {card.state === 'data' ? (
        <Guard name={card.name} key={card.run_id}>
          <Body card={card} ticker={ticker} nowMs={nowMs} />
        </Guard>
      ) : (
        <Notice tone={card.state === 'unread' ? 'neg' : 'neutral'}>{card.words}</Notice>
      )}
    </CardShell>
  );
}

/** The analyst rating counts; a company without any is one line at the foot of the page. */
export function AnalystCard({ a, nowMs }: { a: Exclude<Answer['analysts'], null>; nowMs: number }) {
  if (a.state === 'absent') return null;
  const d = a.state === 'data' ? (a as Analysts) : null;
  return (
    <CardShell board="analysts" name="Analyst ratings" footer={{ source: d?.source ?? 'Finnhub, analyst rating counts', asof: d?.as_of ?? null, nowMs, build: 'live read' }}>
      {d === null ? <Notice tone="neg">{a.words}</Notice> : <Said {...ratingsOf(d)} />}
    </CardShell>
  );
}

const TRADES_FIRST = 8;
const SIDED = 'Buys and sales';
/** The insiders' own trades; a company without any is one line at the foot of the page. */
export function InsiderCard({ d, nowMs }: { d: Exclude<Answer['insiders'], null>; nowMs: number }) {
  const [kind, setKind] = useState(SIDED);
  const [whole, setWhole] = useState(false);
  if (d.state === 'absent') return null;
  const got = d.state === 'data' ? (d as Insiders) : null;
  const drawn = got === null ? null : insidersOf(got, nowMs);
  const rows = drawn?.rows.filter((r) => kind !== SIDED || r.side !== null) ?? [];
  return (
    <CardShell board="insiders" name="Insider trades" footer={{ source: got?.source ?? 'SEC Form 4', asof: got?.as_of ?? null, nowMs, build: 'live read' }}>
      {drawn === null ? <Notice tone="neg">{d.words}</Notice> : (
        <>
          <div className="rc-tk-trades-bar">
            <SegmentedControl label="Trades shown" options={[SIDED, 'All']} selected={kind} onSelect={setKind} />
            <p className="rc-tk-scope">{drawn.scope}</p>
          </div>
          {rows.length === 0 ? <p className="rc-tk-quiet">No buy or sale on the open market. All shows the other trades.</p> : (
            <table className="rc-tk-trades" aria-label="Insider trades">
              <thead>
                <tr><th scope="col">Date</th><th scope="col">Insider</th><th scope="col">Trade</th><th scope="col">Shares</th><th scope="col">Price</th><th scope="col">Value</th></tr>
              </thead>
              <tbody>
                {rows.slice(0, whole ? undefined : TRADES_FIRST).map((r, i) => (
                  <tr key={i}>
                    <td>{r.day}</td>
                    <th scope="row">{r.who}<small>{r.role}</small></th>
                    <td><span data-tone={r.side === 'buy' ? 'pos' : r.side === 'sale' ? 'neg' : undefined}>{r.trade}</span>{r.notes !== '' && <small>{r.notes}</small>}</td>
                    <td>{r.shares}</td>
                    <td>{r.price}</td>
                    <td>{r.value}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {rows.length > TRADES_FIRST && <button type="button" className="rc-button" onClick={() => setWhole(!whole)}>{whole ? `Show the newest ${TRADES_FIRST}` : `Show all ${rows.length}`}</button>}
          <p className="rc-tk-quiet">Shares and prices as filed, before any later split. The price is the average of the day.</p>
        </>
      )}
    </CardShell>
  );
}

/** A card of figures that each have a day of their own; a company without any is one line at the foot of the page. */
function FigureCard({ board, name, d, source, rows, nowMs, children }: { board: string; name: string; d: Missing | { state: string; as_of: string; source: string }; source: string; rows: readonly FigureRow[] | null; nowMs: number; children?: ReactNode }) {
  const got = rows === null ? null : (d as { as_of: string; source: string });
  return (
    <CardShell board={board} name={name} footer={{ source: got?.source ?? source, asof: got?.as_of ?? null, nowMs, build: 'live read' }}>
      {rows === null ? <Notice tone="neg">{(d as Missing).words}</Notice> : (
        <table className="rc-tk-figures" aria-label={name}>
          <thead><tr><th scope="col">Figure</th><th scope="col">Value</th><th scope="col">As of</th></tr></thead>
          <tbody>
            {rows.map((r) => <tr key={r.label} data-lead={r.lead}><th scope="row">{r.label}</th><td>{r.value}</td><td>{r.day}</td></tr>)}
          </tbody>
        </table>
      )}
      {children}
    </CardShell>
  );
}

export function ShortCard({ d, nowMs }: { d: Exclude<Answer['short'], null>; nowMs: number }) {
  if (d.state === 'absent') return null;
  return <FigureCard board="short" name="Short interest" d={d} source="FINRA, IBKR, SEC" rows={d.state === 'data' ? shortOf(d as Short, nowMs) : null} nowMs={nowMs} />;
}

export function OptionsCard({ d, nowMs }: { d: Exclude<Answer['options'], null>; nowMs: number }) {
  if (d.state === 'absent') return null;
  const drawn = d.state === 'data' ? optionsOf(d as Options, nowMs) : null;
  return (
    <FigureCard board="options" name="Options" d={d} source="Option chains, daily bars" rows={drawn?.rows ?? null} nowMs={nowMs}>
      {drawn?.notes.map((note) => <p key={note} className="rc-tk-quiet">{note}</p>)}
    </FigureCard>
  );
}

/** A read of its own beside the page's: what came, or why it did not. */
export type Read<T> = { d: T | null; trouble: string | null };

const HEADLINES = 3;
export function NewsCard({ ticker, stored, call, nowMs }: { ticker: string; stored: Read<Stored>; call: Read<{ card: CallCard | null }>; nowMs: number }) {
  const newest = stored.d?.rows[0]?.published_at;
  const state = stored.d === null ? null : stateOf(stored.d);
  const now = nowMs / 1000;
  return (
    <CardShell
      board="module_news"
      name="News"
      scope={stored.d === null ? undefined : metaLine(stored.d)}
      footer={{ source: 'Stored headlines · earnings call reader', asof: newest === undefined ? null : new Date(newest * 1000).toISOString(), nowMs, build: 'live read' }}
      href={boardHref('module_news', ticker)}
    >
      {stored.trouble !== null && <Notice tone="neg">{`The stored headlines could not be read (${stored.trouble}).`}</Notice>}
      {stored.d === null && stored.trouble === null && <p className="rc-tk-quiet">Reading the stored headlines…</p>}
      {state !== null && (state.bad ? <Notice tone="neg">{state.text}</Notice> : <p className="rc-tk-quiet">{stored.d?.ask === null ? 'No headline stored yet; the News board asks for them.' : state.text}</p>)}
      {stored.d !== null && stored.d.rows.length > 0 && (
        <ul className="rc-tk-heads">
          {stored.d.rows.slice(0, HEADLINES).map((r) => (
            <li key={r.headline_id}>
              <small>{`${dayOf(r.published_at, now)} ${timeOf(r.published_at)} · ${r.source ?? ''}`}</small>
              {linkOf(r.url) === undefined ? <span>{r.headline}</span> : <a href={linkOf(r.url)} target="_blank" rel="noreferrer noopener">{r.headline}</a>}
            </li>
          ))}
        </ul>
      )}
      {call.trouble !== null && <Notice tone="neg">{`The earnings call could not be read (${call.trouble}).`}</Notice>}
      {call.d !== null && (
        <p className="rc-tk-quiet" data-rc="ticker-call">
          {call.d.card === null ? 'No earnings call read yet.' : [call.d.card.title, ...call.d.card.tags.map((t) => t.t)].join(' · ')}
        </p>
      )}
    </CardShell>
  );
}

export function Valuation({ ticker, read, nowMs }: { ticker: string; read: Read<Financials>; nowMs: number }) {
  const { d, trouble } = read;
  const found = d === null ? null : valuationOf(d);
  return (
    <CardShell
      board="module_financials"
      name="Financials"
      scope="valuation"
      footer={{ source: d === null ? 'Statements and prices stores' : 'SEC statements · prices store', asof: d?.as_of ?? null, nowMs, build: 'live read' }}
      href={boardHref('module_financials', ticker)}
    >
      {trouble !== null && <Notice tone="neg">{`The models could not be computed (${trouble}).`}</Notice>}
      {d === null && trouble === null && <p className="rc-tk-quiet">{`Computing the models of ${ticker}…`}</p>}
      {d !== null && found !== null && (
        <>
          {d.warnings.length > 0 && (
            <details className="rc-tk-warnings">
              <summary>{`${d.warnings.length} ${d.warnings.length === 1 ? 'warning' : 'warnings'} on these figures`}</summary>
              <ul>{d.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
            </details>
          )}
          <Lines
            lines={[
              ...d.facts.filter((f) => f.label !== 'Sector').map((f) => ({ label: f.label, value: f.value, title: f.note || undefined })),
              { label: 'Quick remarks', value: d.remarks.scored ? `${d.remarks.score} of ${d.remarks.max}` : 'not scored yet', title: d.remarks.signals.map((s) => `${s.name} ${s.score}`).join('\n') || undefined },
              ...found.values,
              ...found.credit,
            ]}
          />
        </>
      )}
    </CardShell>
  );
}
