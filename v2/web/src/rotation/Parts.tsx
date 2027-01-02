/** The sections of the Sector Rotation page round its map: the cards, the open fund, the macro table, the up-volume share. */
import { useEffect, useState } from 'react';

import { readLive } from '../board/live';
import { Notice, Sparkline, SymbolTile } from '../components';
import { plainDays } from '../format/format';
import {
  ABOUT, dotWords, fixed, labelOf, QUADRANTS, read1, signed, title, type Board, type Fund, type Holding, type Holdings, type MacroRow, type Named, type Ranked, type UpVolume,
} from './data';

export type Lists = { lists: (ticker: string) => number; onLists: (ticker: string) => void };
const tone = (v: number | null | undefined) => (v == null || v === 0 ? undefined : v > 0 ? 'pos' : 'neg');

/** v1's strip: what the sector funds do, and the strongest and the weakest of them. */
export function Cards({ d, onOpen }: { d: Board; onOpen: (ticker: string) => void }) {
  const names = (list: readonly Named[]) => (list.length === 0 ? <p className="rc-ro-quiet">None</p> : <p className="rc-ro-chips">{list.map((n) => <Name key={n.ticker} name={n} onOpen={onOpen} />)}</p>);
  return (
    <div className="rc-ro-cards" data-rc="rotation-cards">
      <section aria-label="Sector counts">
        <h2>Sector counts</h2>
        <dl>
          {QUADRANTS.map((q) => (
            <div key={q}>
              <dt data-quadrant={q}>{title(q)}</dt>
              <dd>{d.counts[q] ?? 0}</dd>
            </div>
          ))}
        </dl>
      </section>
      <RankCard heading="Strongest 4 sectors" rows={d.strongest} onOpen={onOpen} />
      <RankCard heading="Weakest 4 sectors" rows={d.weakest} onOpen={onOpen} />
      <section aria-label="Early turn">
        <h2>⚡ Early turn</h2>
        {names(d.early)}
        {d.early_note !== '' && <p className="rc-ro-quiet">{d.early_note}</p>}
      </section>
      <section aria-label="Breakdown">
        <h2>Breakdown</h2>
        {names(d.breakdowns)}
        <p className="rc-ro-quiet">Now Lagging or Weakening, another quadrant in the stored week before</p>
      </section>
    </div>
  );
}
function Name({ name, onOpen }: { name: Named; onOpen: (ticker: string) => void }) {
  return <button type="button" className="rc-ro-link" title={labelOf(name)} onClick={() => onOpen(name.ticker)}>{name.ticker}</button>;
}
function RankCard({ heading, rows, onOpen }: { heading: string; rows: readonly Ranked[]; onOpen: (ticker: string) => void }) {
  return (
    <section aria-label={heading}>
      <h2>{heading} <span className="rc-ro-quiet">by RS-Ratio</span></h2>
      {rows.length === 0 && <p className="rc-ro-quiet">None</p>}
      {rows.map((r) => (
        <p key={r.ticker} className="rc-ro-rank">
          <Name name={r} onOpen={onOpen} />
          <span className="rc-ro-quiet">{r.name}</span>
          <span data-quadrant={r.quadrant} title={r.differs === '' ? undefined : `position in ${r.differs.toLowerCase()}, held by the band`}>{`${title(r.quadrant)}${r.differs === '' ? '' : ' *'}`}</span>
          <b>{r.ratio}</b>
        </p>
      ))}
    </section>
  );
}

type Read = { status: 'reading' } | { status: 'failed'; detail: string } | { status: 'ready'; h: Holdings };
/** The open fund: its place in v1's words, the figures of the second table, and what it holds. Mounted anew for each fund. */
export function FundRail({ fund, lists, onLists }: { fund: Fund } & Lists) {
  const [read, setRead] = useState<Read>({ status: 'reading' });
  const { ticker, holds } = fund;
  useEffect(() => {
    if (!holds) return;
    let live = true;
    readLive<Holdings>(`rotation/v2/holdings?ticker=${encodeURIComponent(ticker)}`)
      .then((h) => live && setRead({ status: 'ready', h }))
      .catch((e: unknown) => live && setRead({ status: 'failed', detail: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [ticker, holds]);
  const figures: [string, string, string | undefined, number | null][] = [
    ['Price', fund.price, ABOUT.close, null],
    ['Net creations 1W', fund.flow_1w.text, fund.flow_1w.title || ABOUT.flow, fund.flow_1w.pct],
    ['Net creations 4W', fund.flow_4w.text, fund.flow_4w.title || ABOUT.flow, fund.flow_4w.pct],
    ['Holders', fund.holders.text, fund.owners_title || ABOUT.holders, null],
    ['$ held', fund.held.text, fund.owners_title || ABOUT.held, null],
  ];
  return (
    <div className="rc-ro-rail" data-rc="rotation-fund">
      <p className="rc-ro-rank">
        {fund.watch && <SymbolTile ticker={ticker} etf lists={lists(ticker)} onOpen={() => onLists(ticker)} />}
        <span>
          {fund.name}
          {fund.by_data !== '' && <span className="rc-ro-quiet">{` by holdings: ${fund.by_data}`}</span>}
        </span>
      </p>
      {fund.points !== null && dotWords(fund).slice(1).map((line) => <p key={line} className="rc-ro-quiet">{line}</p>)}
      <dl className="rc-ro-figures">
        {figures.map(([label, text, about, sign]) => (
          <div key={label} title={about}>
            <dt>{label}</dt>
            <dd data-tone={tone(sign)}>{text}</dd>
          </div>
        ))}
      </dl>
      {fund.owners_title !== '' && <p className="rc-ro-quiet">{plainDays(fund.owners_title)}</p>}
      {holds && read.status === 'reading' && <p className="rc-ro-quiet" role="status">Loading holdings…</p>}
      {holds && read.status === 'failed' && <Notice tone="neg">{`Failed to load holdings (${read.detail}).`}</Notice>}
      {holds && read.status === 'ready' && <HoldingsList h={read.h} lists={lists} onLists={onLists} />}
    </div>
  );
}

function HoldingsList({ h, lists, onLists }: { h: Holdings } & Lists) {
  if (h.rows.length === 0) return <Notice>{h.empty}</Notice>;
  const industries = h.kind === 'industries';
  // v1 says over the weights how much of the fund the list holds.
  const weight = industries ? 'Weight' : `Weight (${fixed(h.rows.reduce((sum, r) => sum + r.weight, 0), 1)}%)`;
  const line = (r: Holding, i: number) => (
    <tr key={`${r.ticker} ${i}`}>
      <th scope="row" title={r.name}>
        <span>
          {r.ticker !== '' && <SymbolTile ticker={r.ticker} lists={lists(r.ticker)} onOpen={() => onLists(r.ticker)} />}
          <span>
            {r.ticker || r.name}
            {!industries && r.ticker !== '' && <span className="rc-ro-quiet">{r.name}</span>}
          </span>
        </span>
      </th>
      <td>{`${fixed(r.weight, 2)}%`}</td>
      {industries ? (
        <td className="rc-ro-name" title={r.name}>{r.name}</td>
      ) : (
        <>
          {[r.rs_1w, r.rs_1m, r.rs_3m].map((v, n) => <td key={n} data-tone={tone(v == null ? v : read1(v))}>{signed(v)}</td>)}
          <td>{r.close == null ? '—' : `$${fixed(r.close, 2)}`}</td>
        </>
      )}
    </tr>
  );
  return (
    <>
      <table className="rc-ro-holdings">
        <caption>{h.title}</caption>
        <thead>
          <tr>
            {(industries ? ['Ticker', weight, 'Name'] : ['Ticker', weight, 'RS 5D', 'RS 21D', 'RS 63D', 'Price']).map((name) => <th key={name} scope="col">{name}</th>)}
          </tr>
        </thead>
        {industries ? (
          [...new Set(h.rows.map((r) => r.industry ?? ''))].map((name) => (
            <tbody key={name}>
              <tr><th className="rc-ro-industry" scope="rowgroup" colSpan={3}>{name}</th></tr>
              {h.rows.filter((r) => (r.industry ?? '') === name).map(line)}
            </tbody>
          ))
        ) : (
          <tbody>{h.rows.map(line)}</tbody>
        )}
      </table>
      {h.source !== '' && (
        <p className="rc-ro-quiet">
          {plainDays(h.source)}
          {h.link !== null && (
            <>
              {' · '}
              <a href={h.link.url} target="_blank" rel="noreferrer">{h.link.label}</a>
              {` (${h.link.licence})`}
            </>
          )}
        </p>
      )}
    </>
  );
}

const CHANGES = [['1w', 'chg_1w'], ['4w', 'chg_4w'], ['13w', 'chg_13w']] as const;
export function Macro({ macro }: { macro: NonNullable<Board['macro']> }) {
  const line = (r: MacroRow) => (
    <tr key={r.ticker}>
      <th scope="row"><b>{r.ticker}</b> {r.name}</th>
      <td>{r.last} <span className="rc-ro-quiet">{plainDays(r.last_date)}</span></td>
      {CHANGES.map(([, key]) => <td key={key} data-tone={tone(r[key].n)}>{r[key].text}</td>)}
      <td>{r.pct_1y ?? '—'}</td>
      <td><Sparkline points={r.spark} width={96} label={`${r.name}, the last 65 days`} /></td>
    </tr>
  );
  return (
    <section className="rc-ro-panel" data-rc="rotation-macro" aria-label="Macro backdrop">
      <header>
        <h2>Macro backdrop</h2>
        <p className="rc-ro-quiet">{macro.note}</p>
      </header>
      <table className="rc-ro-macro">
        <thead>
          <tr>{['Series', 'Last', ...CHANGES.map(([label]) => label), '1y pct', 'Last 65 days'].map((name) => <th key={name} scope="col">{name}</th>)}</tr>
        </thead>
        {[...new Set(macro.rows.map((r) => r.block))].map((block) => (
          <tbody key={block}>
            <tr><th className="rc-ro-industry" scope="rowgroup" colSpan={7}>{block}</th></tr>
            {macro.rows.filter((r) => r.block === block).map(line)}
          </tbody>
        ))}
      </table>
    </section>
  );
}

export function UpVolumePanel({ up }: { up: UpVolume }) {
  const side = (heading: string, s: UpVolume['up']) => (
    <section aria-label={heading}>
      <h3>{heading}</h3>
      {s.empty !== '' && <p className="rc-ro-quiet">{s.empty}</p>}
      {s.rows.map((r) => (
        <p key={r.ticker} className="rc-ro-rank">
          <b>{r.ticker}</b>
          <span className="rc-ro-quiet">{r.name}</span>
          <b data-tone={tone(r.score)}>{`${r.score > 0 ? '+' : ''}${r.score.toFixed(1)}`}</b>
        </p>
      ))}
    </section>
  );
  return (
    <section className="rc-ro-panel" data-rc="rotation-up-volume" aria-label="Up-volume share">
      <header>
        <h2>Up-volume share, top and bottom, 21 days</h2>
        <p className="rc-ro-quiet">{plainDays(up.asof)}</p>
      </header>
      {up.partial !== '' && <Notice tone="amber">{up.partial}</Notice>}
      <div className="rc-ro-halves">
        {side('Most up-volume', up.up)}
        {side('Most down-volume', up.down)}
      </div>
      <details className="rc-ro-help">
        <summary>What the score means</summary>
        {up.about.map((p) => <p key={p}>{p}</p>)}
      </details>
    </section>
  );
}
