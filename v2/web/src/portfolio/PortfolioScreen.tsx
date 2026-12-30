/** The Portfolio board (#1818; claude-coordinator `repos/revenuechaser/board_portfolio/plans/2026-12-25_0036_claude-a_portfolio-board-plan.md`):
 * the owner's positions as IBKR's last daily report has them. It is read from the store when it is opened, for his login
 * only, and starts nothing: there is no order here and no Fetch. Nothing of it goes into the address, a saved view or the
 * browser's storage. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { readLive } from '../board/live';
import { AppBar, Banner, ChartBlock, CommandBox, Notice, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, SortableHeader, StatusLine, SymbolTile, Tile } from '../components';
import { nowFromSearch, openBoard, openTicker, useSearch, V2_BOARDS } from '../components/boards';
import { ADD_LATER } from '../components/views';
import { footerLine, nextSort, signTone, stamp } from '../format/format';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import {
  called, chartOf, contract, count, day, daysTo, inDays, isOption, largest, LARGEST, money, nextExpiry, ordered, RANGES, share, symbolsOf, weekday,
  type Answer, type Held, type Position, type Range, type Sort, type SortKey,
} from './data';
import './portfolio.css';

const BOARD = 'module_portfolio';
const NO_VIEWS = 'This board keeps no saved views';

type Column = { key: SortKey; label: string; align?: 'right'; second?: string; extra?: { key: SortKey; label: string; about: string } };
const COLUMNS: Column[] = [
  { key: 'name', label: 'Position' },
  { key: 'quantity', label: 'Quantity', align: 'right' },
  { key: 'cost_price', label: 'Average cost', align: 'right' },
  { key: 'price', label: 'Price', align: 'right' },
  { key: 'value_base', label: 'Value', align: 'right', second: '% of account' },
  { key: 'pnl_base', label: 'Profit / loss', align: 'right', extra: { key: 'pnl_share', label: '%', about: 'profit or loss in percent' } },
  { key: 'next_report', label: 'Next report' },
  { key: 'boards', label: 'On boards' },
];

export default function PortfolioScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const [account, setAccount] = useState(0);
  const [turn, setTurn] = useState(0);
  const [d, setD] = useState<Answer | null>(null);
  const [reading, setReading] = useState(true);
  const [why, setWhy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const again = useCallback(() => setTurn((n) => n + 1), []);

  useEffect(() => {
    let live = true;
    setReading(true);
    readLive<Answer>(`portfolio/v2${account === 0 ? '' : `?account=${account}`}`)
      .then((answer) => live && (setD(answer), setWhy(null)))
      .catch((e: unknown) => live && setWhy(e instanceof Error ? e.message : String(e)))
      .finally(() => live && setReading(false));
    return () => {
      live = false;
    };
  }, [account, turn]);

  const held = d?.state === 'ok' ? d : null;
  const status = reading ? 'loading' : why !== null ? 'down' : held === null ? 'no data' : 'ready';
  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: status === 'ready' ? 'pos' : status === 'down' ? 'neg' : 'amber', label: status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <ScreenToolbar
          name="Portfolio"
          state={status}
          count={held?.positions.length ?? 0}
          scope={held === null ? 'positions' : `positions · report of ${weekday(held.day, nowMs)}`}
          off={{ ADD: ADD_LATER, LAYOUTS: NO_VIEWS, SAVE: NO_VIEWS, RESET: NO_VIEWS, ...(reading ? { REFRESH: 'The board is being read' } : {}) }}
          onRefused={setNote}
          onAction={(action) => {
            setNote(null);
            if (action === 'REFRESH') again();
          }}
        />
      }
      statusBar={<StatusLine rows={held?.positions.length ?? 0} running={reading ? 'Reading…' : undefined} build="live read" asof={held?.day ?? 'unknown'} />}
    >
      <div className="rc-pf" data-rc="portfolio">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {why !== null && <Notice tone="neg">{held === null ? why : `The figures below were read before; the board could not be read now (${why}).`}</Notice>}
        {d !== null && d.state !== 'ok' && <Notice>{d.message}</Notice>}
        {held?.sample === true && <Banner>Sample data: every figure below is invented.</Banner>}
        {d !== null && d.warnings.length > 0 && <Notice tone="amber">{d.warnings.join(' ')}</Notice>}
        {d === null && reading && <SkeletonRows widths={['24%', '10%', '26%', '40%']} rows={12} running="Loading the last report…" />}
        {held !== null && (
          <>
            {held.accounts.length > 1 && (
              <SegmentedControl label="Account" options={held.accounts.map((a) => a.name)} selected={held.accounts[held.account].name}
                onSelect={(name) => setAccount(held.accounts.findIndex((a) => a.name === name))} />
            )}
            <Report d={held} nowMs={nowMs} />
          </>
        )}
      </div>
    </Shell>
  );
}

function Report({ d, nowMs }: { d: Held; nowMs: number }) {
  const [range, setRange] = useState<Range>('1Y');
  const symbolOf = useMemo(() => symbolsOf(d), [d]);
  const base = symbolOf(d.base);
  const chart = useMemo(() => chartOf(d, range, base, nowMs), [d, range, base, nowMs]);
  const top = largest(d.positions);
  const next = nextExpiry(d.positions, nowMs);
  return (
    <>
      <div className="rc-pf-tiles">
        <Tile label="Account value" value={money(d.value, base)}
          comparison={d.change === null || d.change_since === null ? undefined : `${money(d.change, base, { signed: true })} since ${day(d.change_since, nowMs)}, deposits included`} />
        <Tile label="Cash" value={money(d.cash, base)} comparison={`${share(d.cash_share)} of the account`} />
        <Tile label="Unrealised profit / loss" value={money(d.pnl, base, { signed: true })} comparison={`${share(d.pnl_share, true)} on its cost`} />
        <Tile label="Largest position" value={top === null ? '—' : share(top.share)} comparison={top === null ? undefined : `${called(top)}${isOption(top) ? ` ${contract(top, nowMs)}` : ''}`} />
        <Tile label="Next option expiry" value={next === null ? 'None' : inDays(daysTo(next.expiry as string, nowMs))}
          comparison={next === null ? undefined : `${next.underlying ?? called(next)} ${contract(next, nowMs)}`} />
      </div>
      <section className="rc-pf-panel" data-rc="portfolio-value">
        <div className="rc-pf-head">
          <h2>Account value</h2>
          <SegmentedControl label="Range" options={RANGES} selected={range} onSelect={(r) => setRange(r as Range)} />
        </div>
        <ChartBlock key={range} body={chart} dataAsof={null} height={200} label="Account value" />
      </section>
      <Positions d={d} nowMs={nowMs} symbolOf={symbolOf} />
      <div className="rc-pf-two">
        <Shares title="By sector" names={d.sectors.map((s) => [s.sector, s.share, money(s.value, base)])} />
        <Shares title="Cash by currency" names={d.currencies.map((c) => [c.currency, null, money(c.amount, symbolOf(c.currency), { digits: 2 })])} />
      </div>
      <p className="rc-panel-footer" data-rc="panel-footer">
        {footerLine({ source: 'IBKR Flex report', asof: d.day, nowMs, build: `read ${stamp(d.read_at * 1000, nowMs)}` })}
      </p>
    </>
  );
}

function Positions({ d, nowMs, symbolOf }: { d: Held; nowMs: number; symbolOf: (code: string | null) => string }) {
  const [sort, setSort] = useState<Sort>(LARGEST);
  const [open, setOpen] = useState<string | null>(null);
  const sheet = useRef<HTMLDivElement | null>(null);
  const watch = useWatchLists(panelName(BOARD));
  const rows = useMemo(() => ordered(d.positions, sort), [d.positions, sort]);
  useEffect(() => {
    if (open !== null) sheet.current?.scrollIntoView?.({ block: 'nearest' });
  }, [open]);
  if (rows.length === 0) return <Notice>The report has no open position.</Notice>;
  const onSort = (key: string) => setSort((was) => nextSort(was, key) as Sort);
  return (
    <section className="rc-pf-panel">
      <h2>Positions</h2>
      <table className="rc-pf-table" aria-label="Positions">
        <thead>
          <tr>
            {COLUMNS.map((c) => (
              <th key={c.key} scope="col" aria-sort={sort.key === c.key || sort.key === c.extra?.key ? (sort.direction === 'asc' ? 'ascending' : 'descending') : undefined}>
                <SortableHeader label={c.label} sortKey={c.key} current={sort} onSort={onSort} align={c.align} secondLine={c.second} extraTargets={c.extra === undefined ? [] : [c.extra]} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ p, under }) => (
            <PositionRow key={p.id} p={p} under={under} d={d} nowMs={nowMs} symbol={symbolOf(p.currency)} lists={p.ticker === null ? 0 : watch.count(p.ticker)} onOpen={(t) => setOpen(open === t ? null : t)} />
          ))}
        </tbody>
      </table>
      <div ref={sheet}>{open !== null && <WatchSheet key={open} ticker={open} watch={watch} onClose={() => setOpen(null)} />}</div>
    </section>
  );
}

type RowProps = { p: Position; under: boolean; d: Held; nowMs: number; symbol: string; lists: number; onOpen: (ticker: string) => void };
function PositionRow({ p, under, d, nowMs, symbol, lists, onOpen }: RowProps) {
  const option = isOption(p);
  const left = option ? daysTo(p.expiry as string, nowMs) : null;
  const about = option ? `Option · ${inDays(left as number)}${(left as number) > 0 ? ' left' : ''}` : [p.ticker === null ? null : p.name, p.sector].filter(Boolean).join(' · ');
  const title = option ? `${under ? '' : `${called(p)} `}${contract(p, nowMs)}` : p.ticker ?? p.name ?? called(p);
  return (
    <tr data-under={under || undefined}>
      <th scope="row">
        <span className="rc-pf-name">
          {under || p.ticker === null ? <i /> : <SymbolTile ticker={p.ticker} etf={p.etf} mark={false} lists={lists} onOpen={() => onOpen(p.ticker as string)} />}
          <span className="rc-pf-stack">
            <b>{option || p.ticker === null ? title : <button type="button" className="rc-pf-open" title="Open the ticker page" onClick={() => openTicker(p.ticker as string, 'row')}>{title}</button>}</b>
            <small>{about}</small>
          </span>
        </span>
      </th>
      <td>
        {count(p.quantity)}
        {p.moved !== null && p.moved !== 0 && d.moved_since !== null && <small data-tone="sky">{`${count(p.moved, true)} since ${weekday(d.moved_since, nowMs)}`}</small>}
      </td>
      <td>{money(p.cost_price, symbol, { digits: 2 })}</td>
      <td>{money(p.price, symbol, { digits: 2 })}</td>
      <td>
        {money(p.value, symbol)}
        <small>{share(p.share)}</small>
      </td>
      <td data-tone={signTone(p.pnl)}>
        {money(p.pnl, symbol, { signed: true })}
        <small>{share(p.pnl_share, true)}</small>
      </td>
      <td>{under || p.next_report === null ? '—' : day(p.next_report, nowMs)}</td>
      <td>{under || p.boards.length === 0 ? '—' : p.boards.join(', ')}</td>
    </tr>
  );
}

/** A name, how much of the account it is as a bar, and the amount. A short is a bar of the other colour. */
function Shares({ title, names }: { title: string; names: Array<[name: string, share: number | null, amount: string]> }) {
  return (
    <section className="rc-pf-panel">
      <h2>{title}</h2>
      {names.length === 0 ? <p className="rc-pf-quiet">None.</p> : (
        <table className="rc-pf-shares" aria-label={title}>
          <tbody>
            {names.map(([name, part, amount]) => (
              <tr key={name}>
                <th scope="row">{name}</th>
                <td>{part !== null && <progress max={1} value={Math.min(1, Math.abs(part))} data-short={part < 0 || undefined} aria-hidden="true" />}</td>
                <td>{part === null ? '' : share(part)}</td>
                <td>{amount}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
