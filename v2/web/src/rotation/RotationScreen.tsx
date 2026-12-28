/** The Sector Rotation board in v2 (claude-coordinator `repos/revenuechaser/_V2plan/plans/2026-12-24_0425_claude-a_v2-
 * sector-rotation-plan.md`). v1 (`module_sector_rotation/report.py`) is the input: sector, theme and other funds against
 * SPY on one map, the same funds as a table, the stock heatmap, the macro series and the up-volume share. As in v1 the
 * page is read from the stores when it is opened; the map itself is computed by the nightly run. */
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';

import type { ColumnSpec } from '../board/envelope';
import { readLive } from '../board/live';
import { AppBar, CommandBox, DataTable, DetailRail, NextStepCard, Notice, PanelFooter, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine } from '../components';
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { plainDays } from '../format/format';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import { searchWithSort, sortFromSearch, type Sort } from '../state/url';
import { ABOUT, cellOf, columnsOf, HOME, pathsOf, placeFrom, placeToView, shows, signOf, tableRow, title, TRAILS, withExtras, type Answer, type Board, type Extras, type Fund, type Heat, type Place } from './data';
import { Cards, FundRail, Macro, UpVolumePanel } from './Parts';
import { RotationMap } from './RotationMap';
import { TrailPage } from './TrailPage';
import { HeatPanel } from './Treemap';
import './rotation.css';

const BOARD = 'module_sector_rotation';
const PAGES = ['Map', 'Trail'] as const;
const TABS: readonly Place['tab'][] = ['Rotation', 'Price, flows, owners'];
type Loaded = { status: 'loading' } | { status: 'down'; detail: string } | { status: 'ready' };
const said = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function RotationScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const [turn, setTurn] = useState(0);
  useJobEnds(BOARD, () => setTurn((n) => n + 1));
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [more, setMore] = useState<Extras | null>(null);
  const [moreFailed, setMoreFailed] = useState<string | null>(null);
  /** Undefined until it is read; null when the stores have nothing to draw, and then the panel stays away, as in v1. */
  const [heat, setHeat] = useState<Heat | null | undefined>(undefined);
  const [heatFailed, setHeatFailed] = useState<string | null>(null);
  const [place, setPlace] = useState<Place>(() => {
    const q = new URLSearchParams(address);
    return placeFrom((key) => q.get(key));
  });
  const [sort, setSort] = useState<Sort | null>(() => sortFromSearch(address));
  const [focus, setFocus] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [under, setUnder] = useState<string | null>(null);
  const [sheet, setSheet] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const watch = useWatchLists(panelName(BOARD));
  const go = useCallback((to: Partial<Place>) => setPlace((was) => ({ ...was, ...to })), []);

  useEffect(() => {
    let live = true;
    setLoaded({ status: 'loading' });
    readLive<Answer>('rotation/v2')
      .then((body) => {
        if (!live) return false;
        setAnswer(body);
        setLoaded({ status: 'ready' });
        return body.as_of !== null;
      })
      .catch((e: unknown) => {
        if (live) setLoaded({ status: 'down', detail: said(e) });
        return true;   // the board read before may still wait for its slow parts
      })
      .then((stored) => live && stored && slowParts());
    // After the board, never beside it: both cost the server more than the board does, and a page without them is still the map.
    const slowParts = () => {
      readLive<Extras>('rotation/v2/extras')
        .then((body) => {
          if (!live) return;
          setMore(body);
          setMoreFailed(null);
        })
        .catch((e: unknown) => live && setMoreFailed(said(e)));
      readLive<{ map: Heat | null }>('rotation/v2/heatmap')
        .then((body) => {
          if (!live) return;
          setHeat(body.map);
          setHeatFailed(null);
        })
        .catch((e: unknown) => live && setHeatFailed(said(e)));
    };
    return () => {
      live = false;
    };
  }, [turn]);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const kept = placeToView(place);
    Object.keys(HOME).forEach((key) => (kept[key] === undefined ? q.delete(key) : q.set(key, String(kept[key]))));
    const to = searchWithSort(`?${q}`, sort);
    if (to !== window.location.search) window.history.replaceState(window.history.state, '', `${window.location.pathname}${to}${window.location.hash}`);
  }, [place, sort]);

  const views = useScreenViews(
    BOARD,
    () => ({ ...placeToView(place), sort }),
    (state: ScreenState | null) => {
      const by = state?.sort as Sort | null | undefined;
      setPlace(placeFrom((key) => state?.[key]));
      setSort(typeof by?.key === 'string' && (by.direction === 'asc' || by.direction === 'desc') ? by : null);
    },
  );

  const d: Board | null = useMemo(() => (answer === null || answer.as_of === null ? null : withExtras(answer, more, moreFailed !== null)), [answer, more, moreFailed]);
  // A group the snapshot does not hold (an old address) shows the first one it does.
  const at = useMemo(() => (d === null || d.groups.includes(place.group) ? place : { ...place, group: d.groups.includes(HOME.group) ? HOME.group : (d.groups[0] ?? HOME.group) }), [d, place]);
  const paths = useMemo(() => (d === null ? [] : pathsOf(d, at)), [d, at]);
  const funds = useMemo(() => (d === null ? [] : d.rows.filter((f) => shows(f, d, at))), [d, at]);
  const byTicker = useMemo(() => new Map((d?.rows ?? []).map((f) => [f.ticker, f])), [d]);
  const rows = useMemo(() => funds.map(tableRow), [funds]);
  const columns = useMemo(() => columnsOf(place.tab), [place.tab]);
  const fund = open === null ? undefined : byTicker.get(open);

  /** A row or a card's name: the path is followed and the fund opens beside the page; the same press again ends both. */
  const press = (ticker: string) => {
    const next = open === ticker ? null : ticker;
    setOpen(next);
    setFocus(next);
  };
  const lists = { lists: watch.count, onLists: setSheet };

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
        <>
          <ScreenToolbar
            name="Sector Rotation"
            state={loaded.status}
            count={funds.length}
            scope={(d?.sub ?? '').replace(' | ', ' · ')}
            off={{ ADD: ADD_LATER, ...views.off, ...(loaded.status === 'loading' ? { REFRESH: 'The board is being read' } : {}) }}
            layouts={views.layouts}
            onRefused={setNote}
            onAction={(action) => {
              setNote(null);
              if (action === 'REFRESH') setTurn((n) => n + 1);
              else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
      }
      statusBar={<StatusLine rows={funds.length} running={loaded.status === 'loading' ? 'Reading the board…' : undefined} build="live read" asof={d?.as_of ?? 'unknown'} />}
      detail={
        fund === undefined ? undefined : (
          <DetailRail title={fund.ticker} ticker={fund.ticker} onClose={() => press(fund.ticker)}>
            <FundRail key={`${fund.ticker} ${turn}`} fund={fund} {...lists} />
          </DetailRail>
        )
      }
    >
      <div className="rc-ro" data-rc="rotation">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {loaded.status === 'down' && (
          <Notice tone="neg">{answer === null ? `The board did not load (${loaded.detail}). Press REFRESH to try again.` : `The board below was read before; it could not be read now (${loaded.detail}).`}</Notice>
        )}
        {d !== null && moreFailed !== null && <Notice tone="neg">{`The flows, the holders and the early-turn record could not be read${more === null ? '' : ' now; the ones below were read before'} (${moreFailed}).`}</Notice>}
        {answer === null && loaded.status === 'loading' && <SkeletonRows widths={['24%', '10%', '26%', '40%']} rows={12} running="Reading the board…" />}
        {answer !== null && answer.as_of === null && <NextStepCard title="Nothing stored yet" what={answer.message} action="Read again" onAction={() => setTurn((n) => n + 1)} />}
        {d !== null && (
          <>
            <Cards d={d} onOpen={press} />
            <div className="rc-ro-pick">
              <SegmentedControl label="Page" options={PAGES} selected={place.page} onSelect={(v) => go({ page: v as Place['page'] })} />
              <SegmentedControl label="Group" options={d.groups.map(cased)} selected={place.theme === null ? cased(at.group) : ''} onSelect={(v) => go({ group: d.groups.find((g) => cased(g) === v), theme: null })} />
              <label>
                Theme{' '}
                <select className="rc-input" aria-label="Theme" value={place.theme ?? ''} onChange={(e) => go({ theme: e.target.value === '' ? null : e.target.value })}>
                  <option value="">All themes</option>
                  {Object.keys(d.themes).map((name) => <option key={name} value={name}>{name}</option>)}
                  {place.theme !== null && d.themes[place.theme] === undefined && <option value={place.theme}>{place.theme}</option>}
                </select>
              </label>
              <span className="rc-ro-quiet">{plainDays(`As of ${d.as_of}${d.fetched === '' ? '' : ` · fetched ${d.fetched}`}`)}</span>
            </div>
            {place.page === 'Trail' ? (
              <TrailPage d={d} place={at} go={go} turn={turn} />
            ) : (
              <div className="rc-ro-two">
                <section className="rc-ro-panel" data-rc="rotation-map" aria-label="Rotation map">
                  <RotationMap
                    lead={<SegmentedControl label="Trail length" options={TRAILS.map((n) => `${n}w`)} selected={`${place.weeks}w`} onSelect={(v) => go({ weeks: Number.parseInt(v, 10) })} />}
                    paths={paths} focus={focus} lit={under} onFocus={(t) => setFocus((was) => (was === t ? null : t))}
                    label="Relative rotation graph: each ETF against its own history vs SPY"
                  />
                  {d.trail_note !== '' && <p className="rc-ro-quiet">{plainDays(d.trail_note)}</p>}
                  <p className="rc-ro-quiet">{d.notes[0]}</p>
                </section>
                <section className="rc-ro-panel" data-rc="rotation-table" aria-label="Funds">
                  <SegmentedControl label="Columns" options={TABS} selected={place.tab} onSelect={(v) => go({ tab: v as Place['tab'] })} />
                  {rows.length === 0 ? (
                    <Notice>No fund of this choice is in the snapshot.</Notice>
                  ) : (
                    <DataTable
                      columns={columns}
                      rows={rows}
                      sort={sort}
                      onSortChange={setSort}
                      onRowClick={press}
                      onOpenWatchLists={setSheet}
                      listCount={watch.count}
                      caption="Funds on the map"
                      fill
                      renderCell={(column, row) => fundCell(column, byTicker.get(row.id), { focus, onOver: setUnder })}
                    />
                  )}
                </section>
              </div>
            )}
            {place.page === 'Map' && (
              <>
                {(heat !== null || heatFailed !== null) && <HeatPanel heat={heat ?? null} failed={heatFailed} place={place} go={go} {...lists} />}
                {d.macro !== null && <Macro macro={d.macro} />}
                <UpVolumePanel up={d.up_volume} />
              </>
            )}
            <details className="rc-ro-help" data-rc="rotation-help">
              <summary>What am I looking at?</summary>
              {[...d.help, ...d.notes.slice(1)].map((p) => <p key={p}>{p}</p>)}
            </details>
            <PanelFooter source="Rotation Engine, stored prices" asof={d.as_of} nowMs={nowMs} build="live read" />
          </>
        )}
        {sheet !== null && <WatchSheet key={sheet} ticker={sheet} watch={watch} onClose={() => setSheet(null)} />}
      </div>
    </Shell>
  );
}

const cased = (word: string) => word.charAt(0).toUpperCase() + word.slice(1);

/** A cell in v1's words, coloured by its sign. The pointer on it lights the fund's path on the map. */
function fundCell(column: ColumnSpec, f: Fund | undefined, { focus, onOver }: { focus: string | null; onOver: (ticker: string | null) => void }): ReactNode {
  if (f === undefined) return undefined;
  const { key } = column;
  const v = signOf(f, key);
  const tip = key === 'flow_1w' || key === 'flow_4w' ? f[key].title || `${ABOUT.flow}. ${ABOUT[key]}` : key === 'holders' || key === 'held' ? f.owners_title || ABOUT[key] : ABOUT[key];
  return (
    <span className="rc-ro-cell" data-on={f.ticker === focus || undefined} data-tone={v === null || v === 0 ? undefined : v > 0 ? 'pos' : 'neg'} title={tip} onPointerEnter={() => onOver(f.ticker)} onPointerLeave={() => onOver(null)}>
      {key === 'quadrant' ? (
        <>
          <span data-quadrant={f.quadrant}>{title(f.quadrant)}</span>
          {f.early && <span title="Early turn"> ⚡</span>}
        </>
      ) : (
        cellOf(f, key)
      )}
    </span>
  );
}
