/** The option flow of the opened ticker, under its chart (#1684). One expiry at a time, calls left and puts right. */
import { useEffect, useRef, useState } from 'react';

import { Banner, Notice, Panel, SkeletonRows } from '../components';
import { age, num, stamp } from '../format/format';
import { expiries, fiveLabel, gaps, isOld, join, lastFive, startFlow, strikes, wholeDay, type Cell, type Flow, type Joined } from './flow';
import type { Feed } from './quotes';

const DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short' });
const dayOf = (exp: string) => DAY.format(Date.UTC(Number(exp.slice(0, 4)), Number(exp.slice(4, 6)) - 1, Number(exp.slice(6))));

function FlowCell({ side, cell }: { side: 'l' | 'c' | 'r'; cell: Cell }) {
  return (
    <td className={`${side} num`}>
      {cell.figure}
      {cell.detail !== '' && <small>{cell.detail}</small>}
    </td>
  );
}

/** Keyed by its ticker, like the chart above it, so one name's figures never stand under another's title. */
export function FlowPanel({ sym, feed, reached, hidden, nowMs }: { sym: string; feed: Feed; reached: boolean; hidden: boolean; nowMs: number }) {
  const [stored, setStored] = useState<{ flow: Flow; joined: Joined } | null>(null);
  const flow = stored === null ? null : stored.flow;
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => {
    if (hidden) return undefined;
    return startFlow(sym, (next) => setStored((before) => ({ flow: next, joined: join(before?.joined ?? null, next) })));
  }, [sym, hidden]);
  // It opens under the chart, below the fold: bring it into view, and again when its rows replace the skeleton.
  const box = useRef<HTMLDivElement>(null);
  const drawn = flow !== null;
  useEffect(() => {
    box.current?.scrollIntoView?.({ block: 'nearest' }); // braces: Chrome returns a promise here, and React would call it
  }, [drawn]);

  const days = flow === null ? [] : expiries(flow);
  const exp = picked !== null && days.includes(picked) ? picked : days[0];
  const five = stored === null ? '5 min' : fiveLabel(stored.flow, stored.joined, exp);
  const feedOff = reached && feed.state !== 'live';
  const asof = flow === null ? null : flow.ts * 1000;

  const behindS = asof === null ? 0 : Math.round((nowMs - asof) / 1000);
  let banner;
  if (flow !== null && days.length > 0) {
    const last = stamp(flow.ts * 1000, nowMs);
    if (feedOff) banner = <Banner>The live feed is not running. These are the last figures, from {last}.</Banner>;
    else if (isOld(flow, nowMs)) banner = <Banner>Old figures: the last update came at {last}, {behindS < 60 ? `${behindS}s ago` : age(asof, nowMs)}.</Banner>;
    else if (!flow.open) banner = <Banner tone="sky">Options are closed. These are the last figures, from {last}.</Banner>;
  }

  return (
    <div ref={box}>
      <Panel
        title="Options flow"
        scope={sym}
        count={flow === null ? undefined : flow.contracts.length}
        description="What traded in the options of the opened ticker: premium, contracts, and the side the last five minutes leaned to."
        honestScope="The 10 strikes nearest the price in the 4 nearest expiries. The day's premium is volume times the average price; 'partial' is only what traded while this was open."
        segmented={
          exp === undefined
            ? undefined
            : { label: 'Expiry', options: days.map(dayOf), selected: dayOf(exp), onSelect: (d) => setPicked(days.find((e) => dayOf(e) === d) ?? null) }
        }
        banner={banner}
        subsetNote="Contracts near the money, not the whole chain. No single prints, sweeps or blocks. Ask or bid is an estimate: above or below the midpoint. Most watch list prices pause while this is on screen; they return about a minute later."
        footer={{ source: 'IBKR', asof: asof === null ? null : new Date(asof).toISOString(), nowMs, build: 'live, batched' }}
      >
        {flow?.error !== undefined && <Notice tone="amber" detail={flow.error}>IBKR gives no option figures for {sym} now.</Notice>}
        {flow !== null && exp !== undefined && gaps(flow) !== '' && <Notice tone="amber">{gaps(flow)}</Notice>}
        {flow !== null && exp !== undefined ? (
          <table className="rc-flow-table">
            <thead>
              <tr>
                <th className="l">Calls $<small>{five}</small></th>
                <th className="c">Calls $<small>today</small></th>
                <th className="c">Strike</th>
                <th className="c">Puts $<small>today</small></th>
                <th className="r">Puts $<small>{five}</small></th>
              </tr>
            </thead>
            <tbody>
              {strikes(flow, exp).map((row) => (
                <tr key={row.strike}>
                  <FlowCell side="l" cell={lastFive(row.call)} />
                  <FlowCell side="c" cell={wholeDay(row.call)} />
                  <th scope="row" className="c num">{num(row.strike, Number.isInteger(row.strike) ? 0 : 2)}</th>
                  <FlowCell side="c" cell={wholeDay(row.put)} />
                  <FlowCell side="r" cell={lastFive(row.put)} />
                </tr>
              ))}
            </tbody>
          </table>
        ) : flow?.error !== undefined ? null : flow !== null && !flow.open ? (
          <Notice>Options are closed. The figures start when the US option market opens.</Notice>
        ) : feedOff ? (
          <Notice tone="amber" detail={feed.last_error || undefined}>No option figures for {sym} yet: the live feed is not running.</Notice>
        ) : (
          <SkeletonRows widths={['21%', '21%', '16%', '21%', '21%']} rows={10} running={`Waiting for the first option figures of ${sym}`} />
        )}
      </Panel>
    </div>
  );
}
