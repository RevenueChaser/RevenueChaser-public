/** The Congress tab (v1's `CONGRESS_JS`): the trades members of Congress reported in the last year, searched here in the
 * browser. The screen holds the answer, so the tab does not read it again when it is opened again. */
import { useMemo, useState } from 'react';

import type { useLookup } from './load';
import { Answer, Card, DrawnTable, useSettled, type Watch } from './parts';
import { CONGRESS_COLUMNS, congressCaption, congressRows, dayOf, matchTrades, type Congress as CongressBody, type Place } from './tabs';

const STEP = 50;
const NOTE =
  'From the Periodic Transaction Reports of the House Clerk and the Senate eFD. A report is due within 45 days of the trade, and many are late. Amounts are the bands on the report, not exact figures. Sometimes the owner is a spouse or a child, or an adviser made the trade. A trade that a later report changes is listed under both. The Senate site may refuse a link opened outside the US. The law forbids commercial use of these reports (5 U.S.C. § 13107(c)).';

export function Congress({ answer, now, watch, place, go }: { answer: ReturnType<typeof useLookup>; now: Date; watch: Watch; place: Place; go: (to: Partial<Place>) => void }) {
  const query = useSettled(place.congressQuery, 150);
  return (
    <Card title="Trades by members of Congress">
      <input
        className="rc-input"
        type="search"
        aria-label="Search a ticker, company or member"
        placeholder="Search a ticker, company or member"
        maxLength={60}
        value={place.congressQuery}
        onChange={(e) => go({ congressQuery: e.target.value })}
      />
      <Answer<CongressBody> got={answer.got} retry={answer.retry} loading="Loading the trades…" none="No trade to list." failed="The Congress trades could not be read">
        {(d) => <Trades d={d} query={query} now={now} watch={watch} />}
      </Answer>
      <p className="rc-13f-quiet" data-rc="13f-law">{NOTE}</p>
    </Card>
  );
}

function Trades({ d, query, now, watch }: { d: CongressBody; query: string; now: Date; watch: Watch }) {
  const [show, setShow] = useState(STEP);
  // Another search starts at its first rows and keeps the sort.
  const [shownFor, setShownFor] = useState(query);
  if (shownFor !== query) {
    setShownFor(query);
    setShow(STEP);
  }
  const rows = useMemo(() => congressRows(matchTrades(d.rows, query), now), [d, query, now]);
  const caption = congressCaption(d, rows.length, query, now);
  const left = rows.length - show;
  return (
    <>
      <p role="status" className={rows.length === 0 ? undefined : 'rc-visually-hidden'}>{caption}</p>
      {rows.length > 0 && <DrawnTable columns={CONGRESS_COLUMNS} rows={rows} first={{ key: 'filed', direction: 'desc' }} show={show} watch={watch} caption={caption} />}
      {left > 0 && (
        <div className="rc-13f-more">
          <button type="button" className="rc-button" onClick={() => setShow(show + STEP)}>
            {`Show ${Math.min(STEP, left)} more of ${rows.length.toLocaleString('en-US')}`}
          </button>
        </div>
      )}
      {d.paper.length > 0 && (
        <details className="rc-13f-help" data-rc="13f-paper">
          <summary>{`Paper or scanned reports, not read (${d.paper.length})`}</summary>
          <ul>
            {d.paper.map((p, i) => (
              <li key={i}>
                {`${p.member || 'Unnamed'} (${p.office}), `}
                {p.url === null ? `filed ${dayOf(p.filed, now)}` : <a href={p.url} target="_blank" rel="noopener noreferrer">{`filed ${dayOf(p.filed, now)}`}</a>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
