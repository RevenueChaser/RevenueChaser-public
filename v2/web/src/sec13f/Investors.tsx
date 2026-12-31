/** The Investors tab (v1's `INVESTORS_JS`): one filer, or a group of them by type, and under both the filers another
 * manager reports for and the late reveals. A filer is a live read of the store; a group comes with the board's draw. */
import { useEffect, useMemo, useState, type ReactNode } from 'react';

import { ChartBlock, Chip, Notice, SegmentedControl } from '../components';
import { loadTickerNames } from '../components/tickers';
import { asofText, DAY_ONLY } from '../format/format';
import { money, quarterOf, type Envelope, type Head } from './data';
import { List } from './Extras';
import { useLookup, usePart, type useBoard } from './load';
import { Answer, Card, Finder, Tiles, TopTable, useSettled, type Watch } from './parts';
import {
  DEFAULTS, FILER_COLUMNS, filerRows, filerTiles, flowBodies, holdingsBody, managersOf, remember, reportedCaption, sectorBodies, styleLines, WINDOWS,
  type Filer, type Place, type ReportedBy, type Reveal, type TypePart,
} from './tabs';

type Props = {
  env: Envelope | null;
  part: ReturnType<typeof useBoard>['part'];
  /** Before a retry of a part. */
  again: () => void;
  /** What stands where the board's own draw is not there; null when it is. A filer is read without it. */
  noBoard: ReactNode;
  watch: Watch;
  place: Place;
  go: (to: Partial<Place>) => void;
};
const MODES = ['Filer', 'Group'];

export function Investors(props: Props) {
  const { place, go } = props;
  const mode = (
    <SegmentedControl label="Show" options={MODES} selected={place.mode === 'group' ? MODES[1] : MODES[0]} onSelect={(m) => go({ mode: m === MODES[1] ? 'group' : 'filer' })} />
  );
  return (
    <>
      {place.mode === 'group' ? <Group {...props} mode={mode} /> : <OneFiler {...props} mode={mode} />}
      <div className="rc-13f-two">
        <Reported />
        <Reveals />
      </div>
    </>
  );
}

/** Company names for the holdings: the same list the ticker boxes read, once a page. */
function useNames(): (ticker: string) => string {
  const [names, setNames] = useState<ReadonlyMap<string, string>>(new Map());
  useEffect(() => {
    let live = true;
    void loadTickerNames().then((rows) => live && setNames(new Map(rows.map((r) => [r.ticker, r.name]))));
    return () => {
      live = false;
    };
  }, []);
  return useMemo(() => (ticker: string) => names.get(ticker) ?? '', [names]);
}

const markOf = (head: Head | undefined) => head?.arriving_mark ?? '*';

function OneFiler({ env, watch, place, go, mode }: Props & { mode: ReactNode }) {
  const cik = place.filer ?? (env?.data.head.defaults ?? DEFAULTS).filer;
  const { got, retry } = useLookup(`v2/filers/${encodeURIComponent(cik)}?quarters=${place.window}`);
  const nameOf = useNames();
  // The box keeps the filer's name while another window of the same filer is read.
  const [named, setNamed] = useState<{ cik: string; name: string } | null>(null);
  const body = got.status === 'ready' ? (got.body as Filer | null) : null;
  if (body !== null && (named?.cik !== cik || named.name !== body.name)) setNamed({ cik, name: body.name });
  return (
    <>
      <div className="rc-13f-pick">
        {mode}
        <Finder<{ filers?: Array<{ cik: string; name: string | null; value: number | null }> }>
          key={cik}
          shown={named !== null && named.cik === cik ? named.name : ''}
          label="13F filer"
          placeholder="Find a 13F filer by name or CIK"
          min={2}
          path="filers"
          read={(d) => (d.filers ?? []).map((f) => ({ id: f.cik, label: f.name || `CIK ${f.cik}`, detail: money(f.value) }))}
          none="No filer found."
          onPick={(filer) => {
            remember('filer', filer);
            go({ filer });
          }}
        />
        <select className="rc-input" aria-label="Window" value={place.window} onChange={(e) => go({ window: e.target.value })}>
          {WINDOWS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </div>
      <Answer<Filer> got={got} retry={retry} loading="Loading the filer…" none="No 13F holdings stored for this filer." failed="The filer could not be loaded">
        {(d) => <FilerView key={d.cik} d={d} mark={markOf(env?.data.head)} asof={env?.data_asof ?? null} nameOf={nameOf} watch={watch} />}
      </Answer>
    </>
  );
}

function FilerView({ d, mark, asof, nameOf, watch }: { d: Filer; mark: string; asof: string | null; nameOf: (ticker: string) => string; watch: Watch }) {
  const chart = useMemo(() => (d.series === null ? null : holdingsBody(d.series, d.note, mark)), [d, mark]);
  const rows = useMemo(() => filerRows(d, nameOf), [d, nameOf]);
  const style = styleLines(d);
  return (
    <>
      <Tiles tiles={filerTiles(d)} />
      <div className="rc-13f-two" data-wide="first">
        <Card title="Top holdings over time">{chart === null ? <p>{d.note}</p> : <ChartBlock body={chart} dataAsof={asof} height={300} label={`${d.name}: top holdings over time`} />}</Card>
        <Card title="Style profile" note="Measured from our own 13F history, not a label we import.">
          {style.length === 0 ? (
            <p>No style row: the filer is not in the newest settled quarter, or holds too few names.</p>
          ) : (
            <dl className="rc-13f-stats">
              {style.map((s) => (
                <div key={s.label}>
                  <dt>{s.label}</dt>
                  <dd>{s.value}</dd>
                  <dd className="rc-13f-quiet">{s.note}</dd>
                </div>
              ))}
            </dl>
          )}
          <p className="rc-13f-tags">
            {'Unusual Whales tags: '}
            {d.tags.length === 0 ? 'none' : d.tags.map((t) => <Chip key={t} label={t} />)}
          </p>
        </Card>
      </div>
      <Card title={`Holdings${d.period ? `, ${quarterOf(d.period)}` : ''}`}>
        {rows.length === 0 ? (
          <p>No named holding in a settled quarter.</p>
        ) : (
          <TopTable
            top={10}
            columns={FILER_COLUMNS}
            rows={rows}
            first={{ key: 'value', direction: 'desc' }}
            watch={watch}
            caption="Its largest named holdings in the newest settled quarter; shares against the quarter before (— where the name was not among that quarter's stored largest). Dotted line: the build corrected the number; what was filed stands under it."
          />
        )}
      </Card>
    </>
  );
}

function Group({ env, part, again, noBoard, place, go, mode }: Props & { mode: ReactNode }) {
  const head = env?.data.head;
  const tag = place.type !== null && head?.types.some((t) => t.tag === place.type) ? place.type : (head?.defaults.type ?? null);
  const { got, retry } = usePart(env, part, tag === null ? null : `type-${tag}`);
  return (
    <>
      <div className="rc-13f-pick">
        {mode}
        {head !== undefined && tag !== null && (
          <label>
            {'Investor type '}
            <select
              className="rc-input"
              value={tag}
              onChange={(e) => {
                remember('type', e.target.value);
                go({ type: e.target.value });
              }}
            >
              {head.types.map((t) => (
                <option key={t.tag} value={t.tag} disabled={t.filers === 0}>
                  {t.filers === null ? t.label : `${t.label} (${t.filers.toLocaleString('en-US')})`}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {env === null ? (
        noBoard
      ) : (
        <Answer<{ data: TypePart }> got={got} retry={() => (again(), retry())} loading="Loading the investor type…" none="Nothing stored yet." failed="The investor type did not load">
          {({ data }) => <GroupView d={data} mark={markOf(head)} asof={env.data_asof} />}
        </Answer>
      )}
    </>
  );
}

function GroupView({ d, mark, asof }: { d: TypePart; mark: string; asof: string | null }) {
  const holdings = useMemo(() => (d.holdings === null ? null : holdingsBody(d.holdings, d.note, mark)), [d, mark]);
  const sectors = useMemo(() => (d.sectors === null ? [] : sectorBodies(d.sectors, mark)), [d, mark]);
  const flow = useMemo(() => (d.flow === null ? null : flowBodies(d.flow, mark)), [d, mark]);
  if (holdings === null) return <Notice>{d.note}</Notice>;
  return (
    <>
      <Card title={`Top holdings: ${d.label}`}>
        <ChartBlock body={holdings} dataAsof={asof} height={300} label={`${d.label}: top holdings`} />
      </Card>
      {sectors.length > 0 && (
        <Card title={`${d.label}: share of the 13F portfolio by sector`} note={`Per quarter, every chart on one scale; the number is the last settled quarter's. Data as of ${asofText(asof, Date.now())}${DAY_ONLY.test(asof ?? '') ? '' : ' Amsterdam'}.`}>
          <div className="rc-13f-small">
            {sectors.map((s) => (
              <figure key={s.name}>
                <figcaption>{s.name}</figcaption>
                <ChartBlock body={s.body} dataAsof={null} height={140} label={`${d.label}: ${s.name}`} />
              </figure>
            ))}
          </div>
        </Card>
      )}
      {flow !== null && (
        <div className="rc-13f-two">
          <Card title={`${d.label}: bought and sold ($)`}>
            <ChartBlock body={flow.gross} dataAsof={asof} height={220} label={`${d.label}: bought and sold`} />
          </Card>
          <Card title="Net ($)">
            <ChartBlock body={flow.net} dataAsof={asof} height={220} label={`${d.label}: net`} />
          </Card>
        </div>
      )}
    </>
  );
}

function Reported() {
  const [typed, setTyped] = useState('');
  const query = useSettled(typed.trim(), 250);
  const { got, retry } = useLookup(`reported_by?q=${encodeURIComponent(query)}`);
  return (
    <Card title="Reported by another manager">
      <input className="rc-input" type="search" aria-label="Search a filer or manager" placeholder="Search a filer or manager" value={typed} onChange={(e) => setTyped(e.target.value)} />
      <Answer<ReportedBy> got={got} retry={retry} loading="Loading the filers…" none="Nothing stored yet." failed="The filers did not load">
        {(d, old) => (
          <>
            {!old && <p className="rc-13f-quiet" role="status">{reportedCaption(d, query)}</p>}
            {d.filers.length > 0 && (
              <List
                head={['Filer', 'Also reported by']}
                rows={d.filers.map((f) => [{ main: f.filer_name || f.cik, tag: f.partial ? 'partial' : undefined }, { main: managersOf(f.managers) }])}
              />
            )}
          </>
        )}
      </Answer>
      <p className="rc-13f-quiet">
        A combination report holds only part of the filer’s book: other managers report the rest. The other names come from its cover page. On a plain holdings
        report, that list only names who else files, not how much. Filers that send a 13F notice instead of a report are not here yet; they follow with the 13F-NT
        fetch.
      </p>
    </Card>
  );
}

function Reveals() {
  const { got, retry } = useLookup('reveals');
  return (
    <Card
      title="Late reveals (confidential treatment ended)"
      note="A filer that left holdings out in confidence later filed a new-holdings amendment after the deadline. The amendment's own lines are what it revealed."
    >
      <Answer<{ reveals: Reveal[] }> got={got} retry={retry} loading="Loading the late reveals…" none="None stored yet." failed="The late reveals did not load">
        {({ reveals }) =>
          reveals.length === 0 ? (
            <p>None stored yet.</p>
          ) : (
            <List
              head={['Filer', 'Held / revealed', 'Value']}
              rows={reveals.map((r) => [
                { main: r.filer_name || r.cik, sub: r.top_issuer ? `Biggest: ${r.top_issuer}` : null },
                { main: quarterOf(r.period), sub: `${r.filed} · ${r.days_late} days late` },
                { main: money(r.value), sub: `${r.names} ${r.names === 1 ? 'name' : 'names'}` },
              ])}
            />
          )
        }
      </Answer>
    </Card>
  );
}
