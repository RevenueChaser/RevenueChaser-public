/** The Insiders tab (#3259): the insiders' own trades of every name we keep, as the ticker page lists them for one company.
 * The screen holds the answer, so the tab does not read it again when it is opened again. */
import { useMemo } from 'react';

import { SegmentedControl } from '../components';
import type { useLookup } from './load';
import { Answer, Card, SteppedTable, useNames, useSettled, type Watch } from './parts';
import { INSIDER_COLUMNS, insiderCaption, insiderRows, matchInsiders, type FiledTrades, type Place } from './tabs';

const KINDS = ['Buys and sales', 'All'] as const;
const NOTE =
  "From the officers', directors' and 10% owners' Form 4 filings, due within two business days of the trade. One row per insider, day and kind of trade. All adds the grants, option exercises, shares kept for tax, gifts and the like. Shares and prices as filed, before any later split; the price is the average of the day.";

export function Insiders({ answer, now, watch, place, go }: { answer: ReturnType<typeof useLookup>; now: Date; watch: Watch; place: Place; go: (to: Partial<Place>) => void }) {
  const query = useSettled(place.insiderQuery, 150);
  return (
    <Card title="Trades by insiders">
      <div className="rc-13f-pick">
        <SegmentedControl label="Trades shown" options={KINDS} selected={place.insiderTrades === 'all' ? KINDS[1] : KINDS[0]} onSelect={(k) => go({ insiderTrades: k === KINDS[1] ? 'all' : 'sided' })} />
        <input
          className="rc-input"
          type="search"
          aria-label="Search a ticker, company or insider"
          placeholder="Search a ticker, company or insider"
          maxLength={60}
          value={place.insiderQuery}
          onChange={(e) => go({ insiderQuery: e.target.value })}
        />
      </div>
      <Answer<FiledTrades> got={answer.got} retry={answer.retry} loading="Loading the trades…" none="No trade to list." failed="The insiders' trades could not be read">
        {(d) => <Trades d={d} query={query} all={place.insiderTrades === 'all'} now={now} watch={watch} />}
      </Answer>
      <p className="rc-13f-quiet">{NOTE}</p>
    </Card>
  );
}

function Trades({ d, query, all, now, watch }: { d: FiledTrades; query: string; all: boolean; now: Date; watch: Watch }) {
  const nameOf = useNames();
  const shown = useMemo(() => matchInsiders(d.rows, query, all, nameOf), [d, query, all, nameOf]);
  const rows = useMemo(() => insiderRows(shown, nameOf, now), [shown, nameOf, now]);
  return <SteppedTable query={`${all} ${query}`} columns={INSIDER_COLUMNS} rows={rows} first={{ key: 'filed', direction: 'desc' }} watch={watch} caption={insiderCaption(d, shown, query, now)} />;
}
