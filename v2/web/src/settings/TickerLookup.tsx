/** The Database page's first part (#1318, S2): pick a name as you type, see what every served file holds for it.
 *
 * A shell over v1 (avo, 8 Dec 2026: "V2 sadece bir kabuk olacak"): the names are v1's `/api/settings/tickers`, the
 * answer is v1's `/api/settings/lookup/<ticker>`, and it is drawn as v1 draws it (`module_settings/report.py`
 * `drillFill`): the ids on one line, one group a served file with its title, one line a table, then one group for
 * the files that hold nothing.
 */
import { useMemo, useRef, useState } from 'react';

import { Chip, Notice, SkeletonRows } from '../components';
import { SuggestBox, type Suggestion } from '../components/suggest';
import { matchTickers, useTickerNames } from '../components/tickers';
import { cleanTicker, emptyLine, lookupSince, lookupTicker, splitFiles, type Lookup, type LookupState } from './lookup';

function Identity({ data }: { data: Lookup }) {
  // v1's order (`lookupIdentity`): names first, then the ids, then sector, industry and SIC
  const ids: [string, string | number | null | undefined][] = [
    ['CIK', data.cik], ['id', data.security_id], ['FIGI', data.figi], ['CUSIP', data.cusip], ['ISIN', data.isin],
    ['Sector', data.sector], ['Industry', data.industry], ['SEC industry code', data.sic],
  ];
  return (
    <div className="rc-lookup-identity">
      <Chip label={data.ticker} value={data.name} />
      {ids.map(([label, value]) => value !== null && value !== undefined && value !== '' && <Chip key={label} label={label} value={String(value)} />)}
    </div>
  );
}

function Group({ title, lines }: { title: string; lines: [string, string][] }) {
  return (
    <div className="rc-lookup-group">
      <h3 className="rc-lookup-head">{title}</h3>
      {lines.map(([label, value]) => (
        <div className="rc-lookup-line" key={label}>
          <span className="rc-lookup-label">{label}</span>
          <span className="rc-lookup-value">{value}</span>
        </div>
      ))}
    </div>
  );
}

function Answer({ state }: { state: LookupState }) {
  switch (state.status) {
    case 'idle':
      return <Notice>Type a ticker or a company name and pick it from the list.</Notice>;
    case 'loading':
      return <SkeletonRows widths={['18%', '30%', '10%', '14%', '14%']} rows={8} running={`Reading the served files for ${state.ticker}`} />;
    case 'unknown':
      return <Notice>No served file holds a row for {state.ticker}.</Notice>;
    case 'down':
      return <Notice tone="amber" detail={state.detail}>The lookup is not available right now.</Notice>;
    case 'failed':
      return <Notice tone="neg" detail={state.detail}>The lookup failed.</Notice>;
    case 'ready': {
      const { held, empty } = splitFiles(state.data);
      return (
        <>
          <Identity data={state.data} />
          {state.data.errors.length > 0 && <Notice tone="amber" detail={state.data.errors.join(' · ')}>Some files could not be read.</Notice>}
          <div className="rc-lookup-files">
            {held.map((file) => (
              <Group key={file.kind} title={file.title || file.name} lines={file.tables.map((table) => [table.table, lookupSince(table)])} />
            ))}
          </div>
          {empty.length > 0 && <Group title="Nothing for this name" lines={empty.map((file) => [file.title || file.name, emptyLine(file)])} />}
          <p className="rc-setting-about">
            Read from the served DuckDB files, read-only: rows for this name, first and last day. A table with no date shows its count alone.
          </p>
        </>
      );
    }
  }
}

export function TickerLookup() {
  const [typed, setTyped] = useState('');
  const [state, setState] = useState<LookupState>({ status: 'idle' });
  const [names, askNames] = useTickerNames();
  const inFlight = useRef<AbortController | null>(null);
  const suggestions = useMemo<Suggestion[]>(
    () => matchTickers(names, typed).map((row) => ({ id: row.ticker, label: row.ticker, detail: row.name })),
    [names, typed],
  );

  function show(ticker: string | null, asTyped: string) {
    // One read at a time: a new pick cancels the one still in flight.
    inFlight.current?.abort();
    if (ticker === null) {
      setState({ status: 'unknown', ticker: asTyped || 'that name' });
      return;
    }
    const mine = (inFlight.current = new AbortController());
    setState({ status: 'loading', ticker });
    lookupTicker(ticker, fetch, mine.signal).then(setState, () => undefined);
  }

  return (
    <section className="rc-panel rc-settings-page" data-rc="settings-lookup">
      <h2 className="rc-settings-heading">Ticker lookup</h2>
      <p className="rc-setting-about">Pick a name to see which served file holds what for it, and since when.</p>
      <div className="rc-lookup-form">
        <SuggestBox
          value={typed}
          onChange={setTyped}
          suggestions={suggestions}
          onPick={(item) => {
            setTyped(`${item.label} — ${item.detail ?? item.label}`);
            show(item.id, item.label);
          }}
          // the names could not be read: the typed text is asked as it is
          onEnterFree={(text) => show(cleanTicker(text), text)}
          onFirstUse={askNames}
          label="Ticker"
          placeholder="AAPL or Apple"
        />
      </div>
      <div className="rc-lookup-answer">
        <Answer state={state} />
      </div>
    </section>
  );
}
