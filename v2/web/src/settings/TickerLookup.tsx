/** The Database page's first part (#1318, S2): type a ticker, see what every served file holds for it. */
import { useRef, useState, type FormEvent } from 'react';

import { Chip, Notice, SkeletonRows } from '../components';
import { PlainTable } from './PlainTable';
import { cleanTicker, emptyFiles, LOOKUP_COLUMNS, lookupRows, lookupTicker, type Lookup, type LookupState } from './lookup';

function Identity({ data }: { data: Lookup }) {
  const ids: [string, string | null][] = [
    ['CIK', data.cik], ['id', data.security_id], ['FIGI', data.figi], ['CUSIP', data.cusip], ['ISIN', data.isin],
    ['Sector', data.sector], ['Industry', data.industry],
  ];
  return (
    <div className="rc-lookup-identity">
      <Chip label={data.ticker} value={data.name} />
      {ids.map(([label, value]) => value !== null && value !== undefined && <Chip key={label} label={label} value={String(value)} />)}
    </div>
  );
}

function Answer({ state }: { state: LookupState }) {
  switch (state.status) {
    case 'idle':
      return <Notice>Type a ticker and press Look up.</Notice>;
    case 'loading':
      return <SkeletonRows widths={['18%', '30%', '10%', '14%', '14%']} rows={8} running={`Reading the served files for ${state.ticker}`} />;
    case 'unknown':
      return <Notice>No served file holds a row for {state.ticker}.</Notice>;
    case 'down':
      return <Notice tone="amber" detail={state.detail}>The lookup is not available right now.</Notice>;
    case 'failed':
      return <Notice tone="neg" detail={state.detail}>The lookup failed.</Notice>;
    case 'ready': {
      const empty = emptyFiles(state.data);
      return (
        <>
          <Identity data={state.data} />
          {state.data.errors.length > 0 && <Notice tone="amber" detail={state.data.errors.join(' · ')}>Some files could not be read.</Notice>}
          <PlainTable columns={LOOKUP_COLUMNS} rows={lookupRows(state.data)} caption={`Rows for ${state.data.ticker}, by served file and table`} />
          {empty.length > 0 && <p className="rc-setting-about">Nothing for this name in: {empty.join(' · ')}</p>}
        </>
      );
    }
  }
}

export function TickerLookup() {
  const [typed, setTyped] = useState('');
  const [state, setState] = useState<LookupState>({ status: 'idle' });
  const inFlight = useRef<AbortController | null>(null);

  function submit(event: FormEvent) {
    event.preventDefault();
    const ticker = cleanTicker(typed);
    if (ticker === null) {
      inFlight.current?.abort();
      setState({ status: 'unknown', ticker: typed.trim() || 'that name' });
      return;
    }
    // One read at a time, asked on submit and never per key: a new press cancels the one still in flight.
    inFlight.current?.abort();
    const mine = (inFlight.current = new AbortController());
    setState({ status: 'loading', ticker });
    lookupTicker(ticker, fetch, mine.signal).then(setState, () => undefined);
  }

  return (
    <section className="rc-panel rc-settings-page" data-rc="settings-lookup">
      <h2 className="rc-settings-heading">Ticker lookup</h2>
      <form className="rc-lookup-form" onSubmit={submit}>
        <input
          className="rc-input"
          aria-label="Ticker"
          placeholder="AAPL"
          autoCapitalize="characters"
          spellCheck={false}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
        />
        <button className="rc-button" data-variant="primary" type="submit">Look up</button>
      </form>
      <p className="rc-setting-about">Read from the served DuckDB files, read-only: rows for this name, first and last day.</p>
      <div className="rc-lookup-answer">
        <Answer state={state} />
      </div>
    </section>
  );
}
