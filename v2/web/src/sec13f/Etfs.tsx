/** The ETFs tab (v1's `ETFS_JS`): one ETF's stock holdings from its Form N-PORT report of a quarter, the change in shares
 * against the quarter before, and what it sold out of. A live read of the store. */
import { useMemo, useState, type ReactNode } from 'react';

import { useLookup } from './load';
import { Answer, Card, DrawnTable, Finder, Tiles, TopTable, type Watch } from './parts';
import { money, type Head } from './data';
import { ETF_COLUMNS, etfRows, etfTiles, remember, SOLD_COLUMNS, type Etf, type Place } from './tabs';

const NOTE =
  "From the fund's quarterly SEC Form N-PORT report: long stock positions only, the lines of one security added up. The ticker is the one 13F uses for the CUSIP in that quarter; a holding with no US ticker (a foreign or private share) shows its name, ISIN and country. Value is the whole fund series (every share class); weight is the share of its net assets. SPY, QQQ, DIA and MDY are unit trusts and file no N-PORT.";

export function Etfs({ head, noBoard, watch, place, go }: { head: Head | null; noBoard: ReactNode; watch: Watch; place: Place; go: (to: Partial<Place>) => void }) {
  const etf = place.etf ?? head?.defaults.etf ?? null;
  const { got, retry } = useLookup(etf === null ? null : `etfs/${encodeURIComponent(etf)}${place.etfQuarter === null ? '' : `?quarter=${encodeURIComponent(place.etfQuarter)}`}`);
  // The box and the quarters stay while another quarter of the same ETF is read.
  const [last, setLast] = useState<Etf | null>(null);
  const body = got.status === 'ready' ? (got.body as Etf | null) : null;
  if (body !== null && body !== last) setLast(body);
  const known = body ?? (last?.etf === etf ? last : null);
  return (
    <>
      <div className="rc-13f-pick">
        <Finder<{ etfs?: Array<{ ticker: string; name: string | null; aum: number | null }> }>
          key={etf}
          shown={known === null ? (etf ?? '') : known.etf + (known.name ? ` — ${known.name}` : '')}
          label="ETF"
          placeholder="Find an ETF by ticker or name"
          min={1}
          path="etfs"
          read={(d) => (d.etfs ?? []).map((f) => ({ id: f.ticker, label: f.ticker + (f.name ? ` — ${f.name}` : ''), detail: money(f.aum) }))}
          none="No ETF found."
          onPick={(ticker) => {
            remember('etf', ticker);
            go({ etf: ticker, etfQuarter: null });
          }}
        />
        {known !== null && (
          <select className="rc-input" aria-label="Quarter" value={place.etfQuarter ?? known.quarter} onChange={(e) => go({ etfQuarter: e.target.value })}>
            {known.quarters.map((q) => <option key={q.quarter} value={q.quarter}>{`${q.quarter} (${q.report_date})`}</option>)}
          </select>
        )}
      </div>
      {etf === null ? (
        noBoard
      ) : (
        <Answer<Etf> got={got} retry={retry} loading={`Loading ${etf}…`} none={`No N-PORT holdings stored for ${etf}.`} failed="The ETF could not be loaded">
          {(d) => <EtfView key={`${d.etf} ${d.quarter}`} d={d} watch={watch} />}
        </Answer>
      )}
    </>
  );
}

function EtfView({ d, watch }: { d: Etf; watch: Watch }) {
  const v = d.view;
  const rows = useMemo(() => etfRows(v.holdings), [v]);
  const sold = useMemo(() => etfRows(v.exited), [v]);
  const count = (n: number) => n.toLocaleString('en-US');
  return (
    <>
      <Tiles tiles={etfTiles(d)} />
      <Card title={`Holdings, ${d.quarter}`}>
        <TopTable top={40} columns={ETF_COLUMNS} rows={rows} first={{ key: 'value', direction: 'desc' }} watch={watch} caption={`${count(v.positions)} stock positions; ${count(v.no_ticker)} with no US ticker.`} />
        <p className="rc-13f-quiet" data-rc="13f-nport">{NOTE}</p>
      </Card>
      <Card title="Sold out this quarter">
        {sold.length === 0 ? (
          <p>{v.new === null ? 'The first quarter held: nothing to compare.' : 'None.'}</p>
        ) : (
          <DrawnTable columns={SOLD_COLUMNS} rows={sold} first={{ key: 'value', direction: 'desc' }} show={sold.length} watch={watch} caption="The largest holdings of the quarter before that are gone." />
        )}
      </Card>
    </>
  );
}
