/** The VIX board in v2 (part 2 of 2): session positioning by strike and expiry, term structure, and the front-expiry
 * history. The envelope (`module_vix/report.py`) carries every number; this screen draws it with the shared chart
 * block's bar mode, the shared filters and panel frames, and the format helpers.
 */
import { useEffect, useMemo, useState } from 'react';

import type { ChartBody } from '../board/envelope';
import {
  AppBar,
  ChartBlock,
  CommandBox,
  Notice,
  Panel,
  ScreenToolbar,
  SegmentedControl,
  SkeletonRows,
  StatusLine,
} from '../components';
import { Shell } from '../components/shell';
import { ADD_LATER } from '../components/views';
import { V2_BOARDS, openBoard, useSearch } from '../components/boards';
import { MISSING, num, plainDays, price } from '../format/format';
import {
  atmPercent,
  categoryIndex,
  changeSeries,
  expiryLabel,
  GREEKS_NOTE,
  indices,
  isEmptyVix,
  negate,
  sessionSeconds,
  shortExpiry,
  signedCount,
  strikeLabel,
  sumDefined,
  termSentences,
  vixTab,
  type VixData,
  type VixPositioningExpiry,
  type VixTermExpiry,
  type VixTab,
} from './data';
import './vix.css';

const BOARD = 'module_vix';

type Envelope = { run_id: string; data_asof: string | null; data: VixData };
type Loaded = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'ready'; env: Envelope };

/** The screen's chart bodies, built from the payload so every rule sentence names the payload's own words. */
function positioningBodies(
  expiry: VixPositioningExpiry,
  session: string | null,
  priorSession: string | null,
  spot: number | null,
): { oi: ChartBody; change: ChartBody | null } {
  // Strikes are uneven (0.5 apart near the money, 5 apart in the wings): category bars keep one bar width.
  const at = spot === null ? null : categoryIndex(expiry.strikes, spot);
  const markers = spot === null || at === null ? [] : [{ x: at, label: `VIX ${price(spot)}` }];
  const name = shortExpiry(expiry.expiry);
  const axis = { categories: expiry.strikes.map(strikeLabel), t: indices(expiry.strikes.length) };
  const oi: ChartBody = {
    kind: 'chart',
    xKind: 'value',
    yLabel: 'Contracts',
    method: `Open interest per strike for the ${name} expiry at the close of ${plainDays(session ?? MISSING)} (ThetaData reports open interest one trading day late); calls above the line, puts below. VIX and VIXW summed.`,
    mark: 'bars',
    mirrored: true,
    markers,
    ...axis,
    series: [
      { name: 'Calls', c: expiry.call_oi },
      { name: 'Puts', c: negate(expiry.put_oi) },
    ],
  };
  const change = changeSeries(expiry);
  if (change === null) return { oi, change: null };
  return {
    oi,
    change: {
      kind: 'chart',
      xKind: 'value',
      yLabel: 'Contracts',
      method: `Change in open interest per strike for the ${name} expiry, ${plainDays(session ?? MISSING)} against ${plainDays(priorSession ?? MISSING)}; a bar above the line is contracts added, below the line contracts closed. VIX and VIXW summed.`,
      mark: 'bars',
      compactTicks: true,
      markers,
      ...axis,
      series: [
        { name: 'Calls Δ', c: expiry.call_oi_change },
        { name: 'Puts Δ', c: expiry.put_oi_change },
      ],
    },
  };
}

function termBodies(
  expiries: readonly VixTermExpiry[],
  data: VixData,
): { atm: ChartBody; oi: ChartBody; front: ChartBody; close: ChartBody } {
  const atm: ChartBody = {
    kind: 'chart',
    xKind: 'value',
    yLabel: 'ATM IV (%)',
    decimals: 1,
    // The last point is the farthest expiry, not today: the sentence under the chart says which value is whose (#3452).
    legend: 'names',
    method: "IV at the strike nearest the expiry's own forward, against calendar days to expiry; forward and IV both come from the call and put quotes at the close.",
    series: [
      {
        name: 'ATM IV',
        points: expiries.map((expiry) => [expiry.dte_days, atmPercent(expiry.atm_iv)]),
      },
    ],
  };
  const oi: ChartBody = {
    kind: 'chart',
    xKind: 'value',
    yLabel: 'Contracts',
    method: 'Open interest per expiry at the close; calls above the line, puts below.',
    mark: 'bars',
    mirrored: true,
    categories: expiries.map((expiry) => shortExpiry(expiry.expiry)),
    t: indices(expiries.length),
    series: [
      { name: 'Calls', c: expiries.map((expiry) => expiry.call_oi) },
      { name: 'Puts', c: expiries.map((expiry) => -expiry.put_oi) },
    ],
  };
  const sessions = sessionSeconds(data.history.sessions);
  const front: ChartBody = {
    kind: 'chart',
    xKind: 'time',
    yLabel: 'Contracts',
    method: 'Call open interest of the front monthly expiry, last 1 year, one point per session (ThetaData reports it as of the trading day before; weeklies left out: their open interest restarts every week).',
    decimals: 0,
    compactTicks: true,
    series: [
      {
        name: 'Front-month call OI',
        points: sessions.map((t, index) => [t, data.history.front_call_oi[index] ?? null]),
      },
    ],
  };
  const close: ChartBody = {
    kind: 'chart',
    xKind: 'time',
    yLabel: 'VIX',
    method: 'VIX close at each session, last 1 year.',
    series: [
      {
        name: 'VIX close',
        points: sessions.map((t, index) => [t, data.history.vix_close[index] ?? null]),
      },
    ],
  };
  return { atm, oi, front, close };
}

export default function VixScreen() {
  const nowMs = useMemo(() => Date.now(), []);
  const search = useSearch();
  const tab = vixTab(search);
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [expiryChoice, setExpiryChoice] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    fetch(new URL(`/api/v1/boards/${BOARD}`, window.location.href).href)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((env: Envelope) => {
        if (live) setLoaded({ status: 'ready', env });
      })
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: String(e) }));
    return () => {
      live = false;
    };
  }, []);

  const env = loaded.status === 'ready' ? loaded.env : null;
  const data = env?.data ?? null;
  const empty = data === null || isEmptyVix(data);
  const expiries = data?.positioning.expiries ?? [];
  const selected =
    expiries.find((expiry) => expiry.expiry === expiryChoice) ?? expiries[0] ?? null;

  const positioning = useMemo(
    () =>
      selected === null || data === null
        ? null
        : positioningBodies(selected, data.oi_date, data.prior_oi_date, data.spot),
    [data, selected],
  );
  const term = useMemo(() => (data === null ? null : termBodies(data.term.expiries, data)), [data]);

  function setTab(next: VixTab) {
    const params = new URLSearchParams(search);
    params.set('tab', next);
    window.history.replaceState(null, '', `${window.location.pathname}?${params.toString()}`);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }

  const footer = {
    source: 'ThetaData VIX and VIXW chain · options build',
    asof: env?.data_asof ?? null,
    nowMs,
    build: env ? `build ${env.run_id.slice(0, 8)}` : 'build —',
  };

  const headline = data === null
    ? null
    : plainDays(` · session ${data.session ?? MISSING} · open interest at the close of ${data.oi_date ?? MISSING}`);

  const body = (() => {
    if (loaded.status === 'down') return <Notice tone="neg">Could not load the VIX board. Reload the page to try again.</Notice>;
    if (loaded.status === 'loading' || data === null) {
      return <SkeletonRows widths={['30%', '40%', '30%']} rows={8} running="Loading the VIX board…" />;
    }
    if (empty) return <Notice>No VIX chain session is served yet.</Notice>;
    if (tab === 'positioning') {
      if (selected === null || positioning === null) {
        return <Notice>No positioning expiries are served for this session.</Notice>;
      }
      const deltaCalls = sumDefined(selected.call_oi_change);
      const deltaPuts = sumDefined(selected.put_oi_change);
      return (
        <div className="rc-vix-panels" data-rc="vix-positioning">
          <div className="rc-vix-expiry" data-rc="vix-expiry">
            <span className="rc-vix-label">Expiry</span>
            <SegmentedControl
              label="Expiry"
              options={expiries.map((expiry) => expiryLabel(expiry.expiry, expiry.dte_days))}
              selected={expiryLabel(selected.expiry, selected.dte_days)}
              onSelect={(option) => {
                const picked = expiries.find((expiry) => expiryLabel(expiry.expiry, expiry.dte_days) === option);
                if (picked) setExpiryChoice(picked.expiry);
              }}
            />
          </div>
          <Panel
            title="Open interest by strike"
            description="Calls and puts held per strike for the chosen expiry at the session close."
            honestScope="Calls above the line, puts below; VIX and VIXW summed at each strike."
            footer={footer}
          >
            {selected.strikes.length === 0 ? (
              <Notice>No open interest at any strike of this expiry.</Notice>
            ) : (
              <div className="rc-vix-chart">
                <ChartBlock body={positioning.oi} dataAsof={data.session} label="Open interest by strike" />
              </div>
            )}
            <p className="rc-vix-sentence" data-rc="vix-oi-sentence">
              {`Calls ${num(selected.call_oi_total)} · Puts ${num(selected.put_oi_total)} contracts.`}
            </p>
          </Panel>
          <Panel
            title={`Change in open interest since ${plainDays(data.prior_oi_date ?? MISSING)}`}
            description="Day-over-day change in open interest per strike for the chosen expiry."
            honestScope="A strike the prior session did not list counts as zero there; a new expiry has no comparison."
            footer={footer}
          >
            {positioning.change === null ? (
              <Notice>New expiry: no prior session to compare.</Notice>
            ) : selected.strikes.length === 0 ? (
              <Notice>No open interest on either session: nothing to compare.</Notice>
            ) : (
              <>
                <div className="rc-vix-chart">
                  <ChartBlock
                    body={positioning.change}
                    dataAsof={data.session}
                    label="Change in open interest"
                  />
                </div>
                <p className="rc-vix-sentence" data-rc="vix-change-sentence">
                  {`Net change: Calls ${signedCount(deltaCalls)} · Puts ${signedCount(deltaPuts)} contracts.`}
                </p>
              </>
            )}
          </Panel>
          <p className="rc-vix-note" data-rc="vix-greeks-note">
            {data.greeks_note || GREEKS_NOTE}
          </p>
        </div>
      );
    }
    if (term === null) return null;
    const emptyTerm = data.term.expiries.length === 0 && data.history.sessions.length === 0;
    if (emptyTerm) return <Notice>No term structure is served for this session.</Notice>;
    const sentences = termSentences(data);
    return (
      <div className="rc-vix-panels" data-rc="vix-term">
        {data.term.expiries.length > 0 && (
          <>
            <Panel
              title="ATM implied volatility by expiry"
              description="At-the-money implied volatility for every expiry, against days to expiry."
              honestScope="IV at the strike nearest the expiry's own forward, from the call and put quotes at the close; no value where those quotes are missing or too wide."
              footer={footer}
            >
              <div className="rc-vix-chart">
                <ChartBlock body={term.atm} dataAsof={data.session} label="ATM implied volatility by expiry" />
              </div>
              <p className="rc-vix-sentence" data-rc="vix-term-atm-sentence">
                {sentences.atm}
              </p>
            </Panel>
            <Panel
              title="Open interest by expiry"
              description="Calls and puts held per expiry at the session close."
              honestScope="Calls above the line, puts below; one pair of bars per expiry, nearest first."
              footer={footer}
            >
              <div className="rc-vix-chart">
                <ChartBlock body={term.oi} dataAsof={data.session} label="Open interest by expiry" />
              </div>
              <p className="rc-vix-sentence" data-rc="vix-term-oi-sentence">
                {sentences.oi}
              </p>
            </Panel>
          </>
        )}
        {data.history.sessions.length > 0 && (
          <>
            <Panel
              title="Front-month call open interest, 1 year"
              description="Front-month call open interest at each close over the last year."
              honestScope="Front monthly expiry only; one point per session at the last year's close."
              footer={footer}
            >
              <div className="rc-vix-chart">
                <ChartBlock body={term.front} dataAsof={data.session} label="Front-month call open interest, 1 year" />
              </div>
              <p className="rc-vix-sentence" data-rc="vix-term-front-sentence">
                {sentences.front}
              </p>
            </Panel>
            <Panel
              title="VIX close, 1 year"
              description="The VIX close at each session over the last year."
              honestScope="One point per session; gaps where no close was stored."
              footer={footer}
            >
              <div className="rc-vix-chart">
                <ChartBlock body={term.close} dataAsof={data.session} label="VIX close, 1 year" />
              </div>
              <p className="rc-vix-sentence" data-rc="vix-term-close-sentence">
                {sentences.close}
              </p>
            </Panel>
          </>
        )}
        <p className="rc-vix-note" data-rc="vix-greeks-note">
          {data.greeks_note || GREEKS_NOTE}
        </p>
      </div>
    );
  })();

  return (
    <Shell
      boards={V2_BOARDS}
      active={BOARD}
      onSelectBoard={openBoard}
      appBar={
        <AppBar
          command={<CommandBox boards={V2_BOARDS} onPickBoard={openBoard} />}
          freshness={{ tone: loaded.status === 'ready' ? 'pos' : loaded.status === 'down' ? 'neg' : 'amber', label: loaded.status }}
          nowMs={nowMs}
          account="avo"
        />
      }
      toolbar={
        <ScreenToolbar
          name="VIX"
          state={loaded.status}
          count={expiries.length + (data?.term.expiries.length ?? 0)}
          scope={data?.session ? `session ${plainDays(data.session)}` : 'no session'}
          off={{ LAYOUTS: ADD_LATER, REFRESH: ADD_LATER, ADD: ADD_LATER, SAVE: ADD_LATER, RESET: ADD_LATER }}
          onAction={() => undefined}
        />
      }
      statusBar={
        <StatusLine
          rows={expiries.length + (data?.term.expiries.length ?? 0)}
          running={loaded.status === 'loading' ? 'Loading the VIX board…' : undefined}
          build={footer.build}
          asof={env?.data_asof ?? 'unknown'}
        />
      }
    >
      <div className="rc-vix" data-rc="vix">
        <header className="rc-vix-head">
          {headline !== null && (
            <span className="rc-vix-headline" data-rc="vix-headline">
              <b>{`VIX ${price(data?.spot ?? null)}`}</b>
              {headline}
            </span>
          )}
        </header>
        <div className="rc-vix-tabs" data-rc="vix-tabs">
          <span className="rc-vix-label">View</span>
          <SegmentedControl
            label="View"
            options={['Positioning', 'Term structure']}
            selected={tab === 'positioning' ? 'Positioning' : 'Term structure'}
            onSelect={(option) => setTab(option === 'Positioning' ? 'positioning' : 'term')}
          />
        </div>
        {body}
      </div>
    </Shell>
  );
}
