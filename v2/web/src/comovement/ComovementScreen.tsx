/** The Co-movement board in v2 (claude-coordinator `repos/revenuechaser/board_comovement/plans/2026-12-23_2005_claude-a_
 * v2-comovement-board-plan.md`, PR B). v1 (`module_comovement/report.py`) is the input: groups of names whose returns
 * moved together, one row a group, and v1's card in the rail.
 *
 * The envelope is always the board's default setting; the four controls ask for another one, which is a part of the same
 * run (`co-v-…`). Only a press may start the job that writes a missing part: an address or a saved view that names one
 * that is not there says so and shows the default.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import type { ColumnSpec, Row } from '../board/envelope';
import { providerHealth } from '../board/health';
import {
  AppBar, Chip, CommandBox, DataTable, DetailRail, FilterBar, Notice, ScreenToolbar, SegmentedControl, Shell, SkeletonRows, StatusLine, SymbolTile,
} from '../components';
import { askedFrom, nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { useNarrow } from '../components/table';
import { SuggestBox } from '../components/suggest';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { useJobEnds } from '../components/jobs';
import { footerLine, plainDays } from '../format/format';
import { FilterEditor } from '../screener/editors';
import { useBoardFilters } from '../screener/filterState';
import { barFilters, defaults, facetCounts, filtersFrom, gicsKeys, gicsNodes, themeNodes, without } from '../screener/filters';
import { runRefresh } from '../screener/refresh';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import { searchWithSort, sortFromSearch, type Sort } from '../state/url';
import {
  betaWarning, catchText, chipsOf, cleanSetting, composition, countText, findList, foundText, isResidual, levelFrom, levelOf, looseText, moveText, movesWith,
  narrows, noiseText, NO_MATCH, onlyFrom, oosText, partKey, passes, pressed, sameSetting, searchWith, settingFrom, settingWords, stability, unpack, variantRoute,
  type CoData, type Group, type Head, type Level, type Name, type Segment, type Setting,
} from './data';
import { AboutData, Computing, GroupRail, InfoLine, Labelled, LooseRail, MixBar, SettingControl, TightBar } from './CoParts';
import './comovement.css';

const BOARD = 'module_comovement';
/** The row of the names that share no move: not a group, so its id is no group's. */
const LOOSE = ':loose';
/** The groups, then that row, whatever the sort. */
const ROW_GROUPS = [{ key: '', label: '' }, { key: 'loose', label: '' }];
/** The columns that step aside beside the open rail, which says them in full. */
const BESIDE_RAIL = ['same', 'mix', 'first'];
const FIRST_NAMES = 4;

type Envelope = { run_id: string; data_asof: string | null; data: CoData };
type Loaded = { status: 'loading' } | { status: 'no data' } | { status: 'down'; detail: string } | { status: 'ready'; env: Envelope };
/** A run's groups with everything the page says about them. */
type View = { data: CoData; head: Head; asof: string | null };
type Variant = { setting: Setting; run: string; view: View };
type Job = { setting: Setting; status: string; since: number };

const url = (path: string) => new URL(`/api/v1/boards/${BOARD}${path}`, window.location.href).href;

/** A setting's part, with the run it was written for; null when there is none. */
async function readVariant(setting: Setting): Promise<Variant | null> {
  const r = await fetch(url(`/part/${partKey(setting)}`), { cache: 'no-store' });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  const part = (await r.json()) as Envelope;
  const head = part.data?.head;
  return head === undefined ? null : { setting, run: part.run_id, view: { data: part.data, head, asof: part.data_asof } };
}
const words = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function ComovementScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const now = useMemo(() => new Date(nowMs), [nowMs]);
  const narrow = useNarrow();
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [reload, setReload] = useState(0);
  // The setting asked for; null is the board's default. What is on screen is `view`'s own.
  const [wanted, setWanted] = useState<Setting | null>(() => settingFrom(address));
  const [part, setPart] = useState<Variant | null>(null);
  const [missing, setMissing] = useState<Setting | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [level, setLevel] = useState(() => levelFrom(address));
  const [sort, setSort] = useState<Sort | null>(() => sortFromSearch(address));
  const [only, setOnly] = useState(() => onlyFrom(address));
  const [editing, setEditing] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [aboutOpen, setAboutOpen] = useState(false);
  const [toFunnel, setToFunnel] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const [findText, setFindText] = useState('');
  const [found, setFound] = useState<string | null>(null);
  const [asked, setAsked] = useState(() => askedFrom(address));
  const [away, setAway] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [watchOpen, setWatchOpen] = useState(false);
  const watch = useWatchLists(panelName(BOARD));
  const fold = useRef<HTMLDivElement>(null);
  const bar = useRef<HTMLDivElement>(null);
  const gone = useRef(false);
  useEffect(() => {
    gone.current = false;
    return () => {
      gone.current = true;
    };
  }, []);

  useEffect(() => {
    let live = true;
    fetch(url(''))
      .then((r) => (r.ok || r.status === 404 ? (r.ok ? r.json() : null) : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((env: Envelope | null) => live && setLoaded(env === null ? { status: 'no data' } : { status: 'ready', env }))
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: words(e) }));
    return () => {
      live = false;
    };
  }, [reload]);

  const env = loaded.status === 'ready' ? loaded.env : null;
  const base = useMemo<View | null>(() => (env?.data.head === undefined ? null : { data: env.data, head: env.data.head, asof: env.data_asof }), [env]);
  const own = base?.head.setting;

  // On screen only with the run it was written for: another run was clustered on other prices.
  const variant = part !== null && env !== null && wanted !== null && part.run === env.run_id && sameSetting(part.setting, wanted) ? part : null;

  /** The address keeps the settings, the level, "Only matching names" and the sort; what is not named stays as it is. */
  const write = useCallback((to: Parameters<typeof searchWith>[1] & { sort?: Sort | null }) => {
    let search = searchWith(window.location.search, to);
    if (to.sort !== undefined) search = searchWithSort(search, to.sort);
    window.history.replaceState(window.history.state, '', `${window.location.pathname}${search}${window.location.hash}`);
  }, []);

  /** A part of a run that is not on screen: the board was built again since this page read it, so it is read again, once
   * for each such run. False when that was done and the part is still another run's: it is an old one. */
  const followed = useRef<{ run: string; env: Envelope } | null>(null);
  const follow = useCallback((run: string, from: Envelope): boolean => {
    if (followed.current?.run === run) return followed.current.env === from;
    followed.current = { run, env: from };
    setOpen(null);
    setReload((n) => n + 1);
    return true;
  }, []);

  // A setting from the address or a saved view: its part when this run has one, else the default with a word about it.
  useEffect(() => {
    if (env === null || own === undefined) return;
    if (wanted === null || sameSetting(wanted, own)) return setMissing(null);
    if (variant !== null) return;
    let live = true;
    readVariant(wanted)
      .then((found) => {
        if (!live) return;
        if (found?.run === env.run_id) {
          setPart(found);
          setMissing(null);
        } else if (found === null || !follow(found.run, env)) setMissing(wanted);
      })
      .catch((e: unknown) => {
        if (!live) return;
        setMissing(null);
        setNote(`Could not read ${settingWords(wanted, env.data.head?.controls ?? [])} (${words(e)}); the board's own setting is shown. Reload the page to try again.`);
      });
    return () => {
      live = false;
    };
  }, [env, own, wanted, variant, follow]);

  useEffect(() => {
    if (toFunnel > 0) fold.current?.querySelector('[data-rc="co-about-funnel"]')?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' });
  }, [toFunnel]);

  const view = variant?.view ?? base;
  const head = view?.head ?? null;
  const catalogue = base?.head.filters;
  const board = useMemo(() => (view === null ? null : unpack(view.data)), [view]);

  /** A press: the setting's part when the run has it, else the job that writes it, then the part. */
  async function compute(setting: Setting) {
    if (env === null || own === undefined || job !== null) return;
    setNote(null);
    if (sameSetting(setting, own)) return show(setting, null);
    const step = (status: string) => {
      if (!gone.current) setJob((j) => ({ setting, since: j?.since ?? Date.now(), status }));
    };
    step('asking');
    let refused: string | null = null;
    try {
      let found = await readVariant(setting);
      // No part, or an old run's that `follow` has already looked up.
      if (found === null || (found.run !== env.run_id && followed.current?.run === found.run)) {
        step('queued');
        refused = await runRefresh(variantRoute(setting), fetch, undefined, 'Compute', step);
        if (refused === null) found = await readVariant(setting);
      }
      if (gone.current) return;
      if (found !== null) show(setting, found);
      else if (refused === null) refused = 'The board was built again meanwhile. Press the setting once more.';
    } catch (e) {
      refused = `Compute failed: ${words(e)}`;
    }
    if (gone.current) return;
    setJob(null);
    setNote(refused);
  }

  /** `found` null: the board's own setting. A part of a newer run is drawn once the effect above has read that run. */
  function show(setting: Setting, found: Variant | null) {
    const next = found === null ? null : setting;
    setPart(found);
    setMissing(null);
    setWanted(next);
    setOpen(null);
    write({ setting: next });
  }

  function refresh() {
    setRefreshing(true);
    setNote(null);
    void runRefresh('module_comovement/refresh').then((refused) => {
      if (gone.current) return;
      setRefreshing(false);
      setNote(refused);
      if (refused === null) reread();
    });
  }
  /** A new run dropped every setting's part: the one on screen is asked for again, and said to be missing. */
  function reread() {
    setOpen(null);
    setReload((n) => n + 1);
  }
  useJobEnds(BOARD, reread);

  const sectors = useMemo(() => (board === null ? undefined : gicsNodes(board.names)), [board]);
  const themes = useMemo(() => (catalogue === undefined ? undefined : themeNodes(catalogue.themes)), [catalogue]);
  const { filters, change, linked, setLinked, notes } = useBoardFilters(BOARD, null, sectors, themes);
  const filtered = narrows(filters);
  const pass = useMemo(() => (filtered ? (row: Name) => passes(row, filters, now) : null), [filtered, filters, now]);
  const counts = useMemo(() => {
    if (editing === null || board === null) return undefined;
    const rest = without(filters, editing);
    return facetCounts(editing, board.names.filter((r) => passes(r, rest, now)), catalogue ?? {}, now);
  }, [editing, board, filters, catalogue, now]);

  const residual = head !== null && isResidual(head);
  const cuts = head?.cuts ?? [];
  const at = level < cuts.length ? level : 0;
  const cut = cuts[at] ?? '';
  const shown = useMemo(() => (board === null ? null : levelOf(board, cut, residual, pass)), [board, cut, residual, pass]);
  const rows = useMemo(() => (shown === null || head === null ? [] : rowsOf(shown, head, pass)), [shown, head, pass]);
  const drawn = useMemo(() => (shown === null ? new Map<string, Drawn>() : drawnOf(shown, pass)), [shown, pass]);

  // Saved views: the shared filters, the four settings, the level, "Only matching names" and the sort.
  const views = useScreenViews(
    BOARD,
    () => ({ filters: { ...filters, q: '' }, setting: wanted, level: at, only, sort }),
    (state: ScreenState | null) => {
      const s = state ?? {};
      const setting = cleanSetting(s.setting);
      const to = typeof s.level === 'number' ? s.level : 0;
      const by = s.sort as Sort | null | undefined;
      const sorted = typeof by?.key === 'string' && (by.direction === 'asc' || by.direction === 'desc') ? { key: by.key, direction: by.direction } : null;
      change({ ...filtersFrom(s.filters), q: '' }, true);
      setWanted(setting);
      setLevel(to);
      setOnly(s.only === true);
      setSort(sorted);
      setOpen(null);
      write({ setting, level: to, only: s.only === true, sort: sorted });
    },
  );

  const group = shown?.shown.find((g) => g.id === open);
  const looseOpen = open === LOOSE && (shown?.loose.length ?? 0) > 0;
  const railOpen = group !== undefined || looseOpen;
  const foundRow = found === null ? undefined : board?.names.find((r) => r.ticker === found);
  const foundGroup = found === null ? undefined : board?.groups.find((g) => g.cut === cut && g.members.some((m) => m.row.ticker === found));

  const find = useMemo(() => {
    const typed = findText === found ? '' : findText.trim();
    return board === null ? { suggestions: [], foot: [] } : findList(board, cut, pass, typed);
  }, [board, cut, pass, findText, found]);

  function pick(ticker: string) {
    setAway(null);
    setFindText(ticker);
    setFound(ticker);
    setWatchOpen(false);
    const g = board?.groups.find((x) => x.cut === cut && x.members.some((m) => m.row.ticker === ticker));
    setOpen(g === undefined ? null : residual && g.noShared ? LOOSE : g.id);
  }

  // The company of the address, once the groups are there.
  useEffect(() => {
    if (asked === null || board === null) return;
    setAsked(null);
    if (board.names.some((r) => r.ticker === asked)) pick(asked);
    else setAway(asked);
  }, [asked, board]);

  function toIndustry(row: Name) {
    // v1 `setGics(row, 2)`: the industry's place in the sector tree, or the finest one the name has.
    const keys = gicsKeys(row);
    const to = Math.min(2, keys.length);
    const key = keys[to - 1];
    change({ ...filters, gics: { key, label: key.split('›').pop() ?? key, level: to } });
    bar.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
  }

  const busy = job !== null ? 'Another setting is being computed' : refreshing ? 'A refresh is running' : null;
  const controls = head?.controls ?? [];
  const four = controls.filter((c) => c.options !== undefined);
  const cutControl = controls.find((c) => c.key === 'cut');
  const findControl = controls.find((c) => c.key === 'find');
  const cutLabels = cuts.map((c, i) => `${head?.cut_words[i] ?? c} ${plainCount(board === null ? 0 : levelOf(board, c, residual, null).groups)} groups`);
  const warning = shown === null || head === null ? null : betaWarning(shown.shown, residual, head.beta_share);
  const oos = head === null ? null : oosText(head, cut);
  const health = providerHealth(head?.provider_health);
  const empty = board !== null && board.names.length === 0;
  const scope = shown === null || empty ? '' : countText(shown);
  const build = env === null ? 'build —' : `build ${env.run_id.slice(0, 8)}`;
  const columns = useMemo(() => columnsOf(head?.setting.horizon ?? 1).filter((c) => !railOpen || narrow || !BESIDE_RAIL.includes(c.key)), [head, railOpen, narrow]);
  const rail = head === null ? null : { head, filters, pass, only, themes: catalogue?.themes, now, found, onIndustry: toIndustry };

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
            name="Co-movement"
            state={refreshing || job !== null ? 'running' : loaded.status}
            count={shown?.groups ?? 0}
            scope={scope}
            off={{ ADD: ADD_LATER, ...views.off, ...(busy === null ? {} : { REFRESH: busy, LAYOUTS: busy, RESET: busy }) }}
            layouts={views.layouts}
            onRefused={setNote}
            onAction={(action) => {
              if (action === 'REFRESH') refresh();
              else views.onPress(action);
            }}
          />
          {views.dialog}
        </>
      }
      statusBar={
        <StatusLine rows={shown?.groups ?? 0} running={loaded.status === 'loading' ? 'Loading the groups…' : undefined} build={build} asof={view?.asof ?? 'unknown'} />
      }
      detail={
        rail === null || !railOpen || shown === null ? undefined : (
          <DetailRail title={group?.label ?? 'No shared move'} onClose={() => setOpen(null)}>
            {group !== undefined ? <GroupRail key={group.id} group={group} {...rail} /> : <LooseRail members={shown.loose} {...rail} />}
          </DetailRail>
        )
      }
    >
      <div className="rc-co" data-rc="comovement">
        {note !== null && <Notice tone="neg">{note}</Notice>}
        {views.note !== null && <Notice tone="neg">{views.note}</Notice>}
        {health !== null && <Notice tone="amber">{health}</Notice>}
        {head?.alerts.map((text) => <Notice key={text} tone="amber">{plainDays(text)}</Notice>)}
        {missing !== null && head !== null && (
          <Notice tone="amber">
            {`${settingWords(missing, controls)} is not computed for this run; the board's own setting is shown. `}
            <button type="button" className="rc-button" disabled={busy !== null} title={busy ?? undefined} onClick={() => void compute(missing)}>
              Compute this setting
            </button>{' '}
            <button type="button" className="rc-button" disabled={busy !== null} title={busy ?? undefined} onClick={() => show(missing, null)}>
              Stay on the board's own setting
            </button>
          </Notice>
        )}
        {loaded.status === 'loading' && <SkeletonRows widths={['30%', '10%', '30%', '30%']} rows={10} running="Loading the groups…" />}
        {loaded.status === 'down' && <Notice tone="neg">{`Could not load the groups (${loaded.detail}). Reload the page.`}</Notice>}
        {loaded.status === 'no data' && <Notice>No clusters yet. Press REFRESH to cluster the stored prices.</Notice>}
        {env !== null && base === null && <Notice tone="amber">The stored run is older than this screen. Press REFRESH to build it again.</Notice>}
        {head !== null && (
          <>
            <div className="rc-co-head" data-rc="co-head">
              <p>
                <strong>{head.sync_text}</strong>
                {head.funnel_line.map((f) => (
                  <span key={f.label}>
                    {f.label} <b>{f.n === null ? '—' : plainCount(f.n)}</b>
                    {f.after !== null && ` · ${f.after}`}
                  </span>
                ))}
                {filtered && shown !== null && (
                  <span data-rc="co-showing">
                    showing <b>{plainCount(shown.names)}</b>
                  </span>
                )}
                {head.clustered !== null && (
                  <button
                    type="button"
                    className="rc-co-why"
                    onClick={() => {
                      setAboutOpen(true);
                      setToFunnel((n) => n + 1);
                    }}
                  >
                    {`Why ${plainCount(head.clustered)}?`}
                  </button>
                )}
              </p>
              <p className="rc-co-quiet">{head.sub}</p>
              {head.limits !== '' && <p className="rc-co-quiet">{head.limits}</p>}
            </div>
            <div className="rc-co-settings" data-rc="co-settings">
              {four.map((c) => (
                <Labelled key={c.key} control={c} open={info === c.key} onInfo={setInfo}>
                  <SettingControl control={c} busy={busy} onPick={(value) => void compute(pressed(head.setting, c.key, value, head.short_window))} />
                </Labelled>
              ))}
            </div>
            <InfoLine control={four.find((c) => c.key === info)} />
            {job !== null && <Computing words={settingWords(job.setting, controls)} status={job.status} since={job.since} />}
          </>
        )}
        {head !== null && empty && <Notice>{head.empty_text}</Notice>}
        {head !== null && shown !== null && !empty && (
          <>
            <div className="rc-co-settings">
              {cutControl !== undefined && (
                <Labelled control={cutControl} open={info === 'cut'} onInfo={setInfo}>
                  <SegmentedControl
                    label={cutControl.label}
                    options={cutLabels}
                    selected={cutLabels[at]}
                    onSelect={(text) => {
                      const to = cutLabels.indexOf(text);
                      setLevel(to);
                      setOpen(null);
                      write({ level: to });
                    }}
                  />
                </Labelled>
              )}
              {findControl !== undefined && (
                <Labelled control={findControl} open={info === 'find'} onInfo={setInfo}>
                  <SuggestBox
                    value={findText}
                    onChange={(text) => {
                      setFindText(text);
                      if (text === '') setFound(null);
                    }}
                    suggestions={find.suggestions}
                    foot={find.foot}
                    onPick={(s) => pick(s.id)}
                    label="Find ticker or company"
                    placeholder="Ticker or company"
                  />
                </Labelled>
              )}
              <label className="rc-check rc-co-only">
                <input
                  type="checkbox"
                  checked={only}
                  onChange={(e) => {
                    setOnly(e.target.checked);
                    write({ only: e.target.checked });
                  }}
                />{' '}
                Only matching names
              </label>
            </div>
            <InfoLine control={info === 'cut' ? cutControl : info === 'find' ? findControl : undefined} />
            <div ref={bar}>
              <FilterBar
                filters={barFilters(filters, catalogue ?? {}, now).filter((f) => f.id !== 'search')}
                scope={scope}
                onRemove={(id) => change(without(filters, id))}
                linked={linked}
                onLinked={setLinked}
                notes={notes}
                onClear={() => {
                  change(defaults(), true);
                  setEditing(null);
                }}
                onOpen={(id) => setEditing(editing === id ? null : id)}
                openId={editing}
                onClose={() => setEditing(null)}
              >
                {editing !== null && (
                  <FilterEditor id={editing} state={filters} onChange={change} meta={catalogue ?? {}} now={now} sectors={sectors ?? {}} themes={themes ?? {}} counts={counts} onDone={() => setEditing(null)} />
                )}
              </FilterBar>
            </div>
            {oos !== null && (
              <p className="rc-co-line" data-rc="co-oos">
                {oos}
                <button type="button" className="rc-filter-info" aria-label="About the out-of-sample test" aria-expanded={info === 'oos'} onClick={() => setInfo(info === 'oos' ? null : 'oos')}>
                  i
                </button>
              </p>
            )}
            {info === 'oos' && <p className="rc-filter-about" role="note">{head.oos_info}</p>}
            {head.oos_note !== null && <p className="rc-co-line">{head.oos_note}</p>}
            {warning !== null && <Notice tone="amber">{warning}</Notice>}
            {away !== null && <Notice>{`${away} is in no group of this run.`}</Notice>}
            {foundRow !== undefined && foundGroup !== undefined && (
              <div className="rc-co-found" role="status" data-rc="co-found">
                <SymbolTile ticker={foundRow.ticker} lists={watch.count(foundRow.ticker)} onOpen={() => setWatchOpen(!watchOpen)} />
                <span>
                  <span>{foundText(foundRow, foundGroup, head.cut_words[at] ?? cut)}</span>
                  <span>{movesWith(board as NonNullable<typeof board>, foundRow.ticker, head)}</span>
                </span>
              </div>
            )}
            {watchOpen && found !== null && <WatchSheet key={found} ticker={found} watch={watch} onClose={() => setWatchOpen(false)} />}
            <div className="rc-co-table" data-busy={busy !== null}>
              {rows.length === 0 ? (
                <Notice>{NO_MATCH}</Notice>
              ) : (
                <DataTable
                  columns={columns}
                  rows={rows}
                  groups={ROW_GROUPS}
                  sort={sort}
                  onSortChange={(next) => {
                    setSort(next);
                    write({ sort: next });
                  }}
                  onRowClick={setOpen}
                  caption={`Groups at the ${head.cut_words[at] ?? cut} level`}
                  fill
                  renderCell={(column, row, text) => cellOf(column, row, text, head, drawn.get(row.id), open)}
                />
              )}
            </div>
          </>
        )}
        {head !== null && (
          <div ref={fold}>
            <AboutData head={head} open={aboutOpen} onToggle={setAboutOpen} />
          </div>
        )}
        {env !== null && (
          <p className="rc-panel-footer" data-rc="panel-footer">
            {footerLine({ source: 'Daily closes · Co-movement job', asof: view?.asof ?? env.data_asof, nowMs, build })}
          </p>
        )}
      </div>
    </Shell>
  );
}

const plainCount = (n: number) => n.toLocaleString('en-US');

function columnsOf(horizon: number): ColumnSpec[] {
  return [
    { key: 'label', label: 'Group', kind: 'text', detailKey: 'catch' },
    { key: 'n', label: 'Names', kind: 'number', detailKey: 'match' },
    { key: 'r', label: 'Tightness', kind: 'number', precision: 2, detailKey: 'noise' },
    { key: 'same', label: 'Stability', kind: 'number', detailKey: 'kept' },
    { key: 'last', label: `Last ${horizon}d`, kind: 'number', precision: 1 },
    { key: 'mix', label: 'Mix', kind: 'text', sortable: false },
    { key: 'first', label: 'First names', kind: 'text', sortable: false },
  ];
}

/** The rows as plain values, so the table sorts by them; what a cell draws is `cellOf`. */
function rowsOf(level: Level, head: Head, pass: ((row: Name) => boolean) | null): Row[] {
  const residual = isResidual(head);
  const locked = head.lock_reason !== null;
  const rows = level.shown.map((g): Row => {
    const s = stability(g.persist, locked);
    return {
      id: g.id,
      group: '',
      cells: {
        label: g.label,
        catch: residual && g.catchPct !== null ? catchText(g) : null,
        n: g.members.length,
        match: pass === null ? null : `${g.members.filter((m) => pass(m.row)).length} of ${g.members.length} match`,
        r: g.mean,
        noise: g.noise === null ? (residual ? 'not evaluated' : null) : noiseText(g, residual),
        'title.noise': noiseText(g, residual),
        same: residual ? s.same : null,
        kept: !residual ? null : s.badge === null && s.same === null ? (locked ? 'not evaluated' : 'not checked') : s.badge !== null && s.same !== null ? `${s.same}% same names` : null,
        'title.kept': s.text,
        last: g.last,
        mix: null,
        first: null,
      },
    };
  });
  if (level.loose.length === 0) return rows;
  return [...rows, { id: LOOSE, group: 'loose', muted: true, cells: { label: looseText(level.loose.length, head.etf_used), n: level.loose.length, r: null, same: null, last: null, mix: null, first: null } }];
}

/** What the Mix and First names cells draw, once a level and filter: the table draws its cells again on every key in Find. */
type Drawn = { group: Group | undefined; segments: Segment[]; first: string };
function drawnOf(level: Level, pass: ((row: Name) => boolean) | null): Map<string, Drawn> {
  const of = (group: Group | undefined, members: ReadonlyArray<{ row: Name; core: boolean | null }>): Drawn => {
    const more = members.length - FIRST_NAMES;
    return { group, segments: composition(members), first: `${members.slice(0, FIRST_NAMES).map((m) => m.row.ticker).join(' ')}${more > 0 ? ` +${more}` : ''}` };
  };
  return new Map([...level.shown.map((g) => [g.id, of(g, chipsOf(g, pass, false))] as const), [LOOSE, of(undefined, level.loose)]]);
}

function cellOf(column: ColumnSpec, row: Row, text: string, head: Head, drawn: Drawn | undefined, open: string | null) {
  const group = drawn?.group;
  if (column.key === 'label') {
    const tight = group !== undefined && isResidual(head) && group.mean !== null && group.mean >= head.tight_r;
    return (
      // The row takes the click; this is the same press for the keyboard.
      <button type="button" className="rc-co-open" aria-expanded={open === row.id} data-tight={tight} title={tight ? `r is ${head.tight_r} or more` : undefined}>
        {String(row.cells.label)}
      </button>
    );
  }
  if (column.key === 'mix') return <MixBar segments={drawn?.segments ?? []} />;
  if (column.key === 'first') return drawn?.first;
  if (group === undefined) return undefined;
  if (column.key === 'r')
    return (
      <span className="rc-co-r">
        {group.mean === null ? '—' : group.mean.toFixed(2)} <TightBar group={group} residual={isResidual(head)} />
      </span>
    );
  if (column.key === 'same') {
    const s = stability(group.persist, head.lock_reason !== null);
    if (!isResidual(head)) return undefined;
    if (s.badge === null) return s.same === null ? undefined : `${s.same}% same names`;
    return <Chip label={SHORT[s.badge] ?? s.badge} tone={s.tone} title={`${s.badge}: ${s.text}`} />;
  }
  if (column.key === 'last' && group.last !== null)
    return (
      <span className="rc-td-tone" data-tone={group.last >= 0 ? 'pos' : 'neg'}>
        {moveText(group.last)}
      </span>
    );
  return text;
}

/** The badges as the column writes them; the rail and the chip's title keep v1's words. */
const SHORT: Record<string, string> = { '✓ held out-of-sample': '✓ held', '✗ did not hold out-of-sample': '✗ did not hold', 'new this quarter': 'new' };
