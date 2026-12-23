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
import { nowFromSearch, openBoard, useSearch, V2_BOARDS } from '../components/boards';
import { useNarrow } from '../components/table';
import { SuggestBox } from '../components/suggest';
import { ADD_LATER, useScreenViews, type ScreenState } from '../components/views';
import { footerLine } from '../format/format';
import { FilterEditor } from '../screener/editors';
import { useBoardFilters } from '../screener/filterState';
import { barFilters, defaults, facetCounts, filtersFrom, gicsKeys, gicsNodes, themeNodes, without } from '../screener/filters';
import { runRefresh } from '../screener/refresh';
import { panelName, useWatchLists, WatchSheet } from '../screener/watch';
import { searchWithSort, sortFromSearch, type Sort } from '../state/url';
import {
  betaWarning, catchText, chipsOf, cleanSetting, composition, countText, findList, foundText, isResidual, levelFrom, levelOf, looseText, moveText, movesWith,
  narrows, noiseText, NO_MATCH, oosText, partKey, passes, pressed, rText, sameSetting, searchWith, settingFrom, settingWords, stability, unpack, variantRoute,
  type CoData, type Group, type Head, type Level, type Name, type Setting,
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
type Variant = { setting: Setting; view: View };
type Job = { setting: Setting; status: string; since: number };

const url = (path: string) => new URL(`/api/v1/boards/${BOARD}${path}`, window.location.href).href;

/** A setting's part, when it is there and of the run on screen; an older run's part was clustered on other prices. */
async function readVariant(setting: Setting, runId: string): Promise<Variant | null> {
  const r = await fetch(url(`/part/${partKey(setting)}`), { cache: 'no-store' });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  const part = (await r.json()) as Envelope;
  const head = part.data?.head;
  return part.run_id === runId && head !== undefined ? { setting, view: { data: part.data, head, asof: part.data_asof } } : null;
}

export default function ComovementScreen() {
  const address = useSearch();
  const nowMs = useMemo(() => nowFromSearch(address), [address]);
  const now = useMemo(() => new Date(nowMs), [nowMs]);
  const narrow = useNarrow();
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  const [reload, setReload] = useState(0);
  // The setting asked for; null is the board's default. What is on screen is `view`'s own.
  const [wanted, setWanted] = useState<Setting | null>(() => settingFrom(address));
  const [variant, setVariant] = useState<Variant | null>(null);
  const [missing, setMissing] = useState<Setting | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [level, setLevel] = useState(() => levelFrom(address));
  const [sort, setSort] = useState<Sort | null>(() => sortFromSearch(address));
  const [only, setOnly] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [aboutOpen, setAboutOpen] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [findText, setFindText] = useState('');
  const [found, setFound] = useState<string | null>(null);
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
      .catch((e: unknown) => live && setLoaded({ status: 'down', detail: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [reload]);

  const env = loaded.status === 'ready' ? loaded.env : null;
  const base = useMemo<View | null>(() => (env?.data.head === undefined ? null : { data: env.data, head: env.data.head, asof: env.data_asof }), [env]);
  const own = base?.head.setting;

  const write = useCallback((setting: Setting | null, at: number, by: Sort | null) => {
    const search = searchWithSort(searchWith(window.location.search, setting, at), by);
    window.history.replaceState(window.history.state, '', `${window.location.pathname}${search}${window.location.hash}`);
  }, []);

  // A setting from the address or a saved view: its part when this run has one, else the default with a word about it.
  useEffect(() => {
    if (env === null || own === undefined) return;
    if (wanted === null || sameSetting(wanted, own)) {
      setVariant(null);
      setMissing(null);
      return;
    }
    if (variant !== null && sameSetting(variant.setting, wanted)) return;
    let live = true;
    readVariant(wanted, env.run_id)
      .catch(() => null)
      .then((part) => {
        if (!live) return;
        setVariant(part);
        setMissing(part === null ? wanted : null);
      });
    return () => {
      live = false;
    };
  }, [env, own, wanted, variant]);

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
    let words: string | null = null;
    try {
      let part = await readVariant(setting, env.run_id);
      if (part === null) {
        step('queued');
        words = await runRefresh(variantRoute(setting), fetch, undefined, 'Compute', step);
        if (words === null) {
          part = await readVariant(setting, env.run_id);
          if (part === null) words = 'The board was built again meanwhile. Press REFRESH, then the setting once more.';
        }
      }
      if (gone.current) return;
      if (part !== null) show(setting, part);
    } catch (error) {
      words = `Compute failed: ${error instanceof Error ? error.message : String(error)}`;
    }
    if (gone.current) return;
    setJob(null);
    setNote(words);
  }

  function show(setting: Setting, part: Variant | null) {
    const next = part === null ? null : setting;
    setVariant(part);
    setMissing(null);
    setWanted(next);
    write(next, level, sort);
  }

  function refresh() {
    setRefreshing(true);
    setNote(null);
    void runRefresh('module_comovement/refresh').then((words) => {
      if (gone.current) return;
      setRefreshing(false);
      setNote(words);
      // The new run dropped every setting's part: the one on screen is asked for again, and said to be missing.
      if (words === null) {
        setVariant(null);
        setReload((n) => n + 1);
      }
    });
  }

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
      write(setting, to, sorted);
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
    setFindText(ticker);
    setFound(ticker);
    setWatchOpen(false);
    const g = board?.groups.find((x) => x.cut === cut && x.members.some((m) => m.row.ticker === ticker));
    setOpen(g === undefined ? null : residual && g.noShared ? LOOSE : g.id);
  }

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
  const cutLabels = cuts.map((c, i) => `${head?.cut_words[i] ?? c} ${plainCount(board?.groups.filter((g) => g.cut === c).length ?? 0)} groups`);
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
            off={{ ADD: ADD_LATER, ...views.off, ...(busy === null ? {} : { REFRESH: busy }) }}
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
        {head?.alerts.map((text) => <Notice key={text} tone="amber">{text}</Notice>)}
        {missing !== null && head !== null && (
          <Notice tone="amber">
            {`${settingWords(missing, controls)} is not computed for this run; the board's own setting is shown. `}
            <button type="button" className="rc-button" onClick={() => void compute(missing)}>
              Compute this setting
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
                    className="rc-button"
                    onClick={() => {
                      setAboutOpen(true);
                      fold.current?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' });
                    }}
                  >
                    {`why ${plainCount(head.clustered)}?`}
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
                      write(wanted, to, sort);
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
                <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Only matching names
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
                    write(wanted, at, next);
                  }}
                  onRowClick={setOpen}
                  caption={`Groups at the ${head.cut_words[at] ?? cut} level`}
                  fill
                  renderCell={(column, row, text) => cellOf(column, row, text, head, shown, pass, open)}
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
        // v1 sorts a group without a figure as 0.
        r: g.mean ?? 0,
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

function cellOf(column: ColumnSpec, row: Row, text: string, head: Head, level: Level, pass: ((row: Name) => boolean) | null, open: string | null) {
  const group: Group | undefined = level.shown.find((g) => g.id === row.id);
  const members = group === undefined ? level.loose : chipsOf(group, pass, false);
  if (column.key === 'label') {
    const tight = group !== undefined && isResidual(head) && group.mean !== null && group.mean >= head.tight_r;
    return (
      // The row takes the click; this is the same press for the keyboard.
      <button type="button" className="rc-co-open" aria-expanded={open === row.id} data-tight={tight} title={tight ? `r is ${head.tight_r} or more` : undefined}>
        {String(row.cells.label)}
      </button>
    );
  }
  if (column.key === 'mix') return <MixBar segments={composition(members)} />;
  if (column.key === 'first') {
    const more = members.length - FIRST_NAMES;
    return `${members.slice(0, FIRST_NAMES).map((m) => m.row.ticker).join(' ')}${more > 0 ? ` +${more}` : ''}`;
  }
  if (group === undefined) return undefined;
  if (column.key === 'r')
    return (
      <span className="rc-co-r">
        {rText(group)} <TightBar group={group} />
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
