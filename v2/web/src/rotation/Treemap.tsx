/** The stock heatmap (v1 `heatmap.py` `PANEL_JS`): area is market cap, colour the move of the period; a sector opens alone,
 * a tile picks its stock. The same names as a list. */
import { useEffect, useMemo, useRef, useState } from 'react';

import { Notice, SegmentedControl, SymbolTile } from '../components';
import { useWidth } from '../components/width';
import { plainDays } from '../format/format';
import { cap, heatGroups, heatView, moved, pct2, ramp, strength, type Heat, type HeatView, type Place, type Stock } from './data';
import { squarify, type Box } from './geometry';

const HEIGHT = 640;
/** How many names of a sector the list shows before "Show all". */
const FIRST = 6;
const tone = (v: number | null) => (v === null || v === 0 ? undefined : v > 0 ? 'pos' : 'neg');
function shade(v: number | null, stop: number): string {
  const s = strength(v, stop);
  return s === null ? 'var(--card-2)' : `color-mix(in oklab, var(--heat-${s.tone}) ${s.share}%, var(--card-2))`;
}
const boxed = ({ x, y, w, h }: Box) => ({ left: x, top: y, width: w, height: h });

export type HeatPanelProps = { heat: Heat | null; failed: string | null; place: Place; go: (to: Partial<Place>) => void; lists: (ticker: string) => number; onLists: (ticker: string) => void };

export function HeatPanel({ heat, failed, place, go, lists, onLists }: HeatPanelProps) {
  const [open, setOpen] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const v = useMemo(() => (heat === null ? null : heatView(heat, place, open)), [heat, place, open]);
  const known = v?.names.length ?? 0;
  // A sector the universe has no name of is not a page: back to all of them (v1 starts over at a new universe).
  useEffect(() => {
    if (open !== null && v !== null && known === 0) setOpen(null);
  }, [open, v, known]);
  const stock = heat?.stocks.find((s) => s[0] === picked);
  const universe = heat?.universes.find((u) => u.id === place.universe) ?? heat?.universes[0];
  return (
    <section className="rc-ro-panel" data-rc="rotation-heatmap" aria-label="Stock heatmap">
      <header>
        <h2>Stock heatmap</h2>
        {heat !== null && <p className="rc-ro-quiet">{`Area is the market cap of the share class, colour is the price change over the period (closes of ${plainDays(heat.as_of)}). Click a sector to open it alone, a tile to pick the stock.`}</p>}
      </header>
      {failed !== null && <Notice tone="amber">{`The heatmap could not be read (${failed}). Press Refresh to try again.`}</Notice>}
      {heat === null && failed === null && <p className="rc-ro-quiet" role="status">Reading the heatmap…</p>}
      {heat !== null && v !== null && universe !== undefined && (
        <>
          <div className="rc-ro-pick">
            <label>
              Universe{' '}
              <select
                className="rc-input"
                aria-label="Universe"
                value={universe.id}
                onChange={(e) => {
                  setOpen(null);
                  go({ universe: e.target.value === heat.universes[0].id ? null : e.target.value });
                }}
              >
                {heat.universes.map((u) => <option key={u.id} value={u.id}>{`${u.name} · ${u.idx.length}`}</option>)}
              </select>
            </label>
            <SegmentedControl label="Period" options={heat.periods} selected={heat.periods[v.period]} onSelect={(period) => go({ period })} />
            <SegmentedControl label="Colour scale" options={['Fixed', 'By spread']} selected={place.scale} onSelect={(scale) => go({ scale: scale as Place['scale'] })} />
            <SegmentedControl label="View" options={['Map', 'List']} selected={place.look} onSelect={(look) => go({ look: look as Place['look'] })} />
          </div>
          <p className="rc-ro-crumb">
            {open === null ? (
              `All sectors · ${v.names.length} names`
            ) : (
              <>
                <button type="button" className="rc-button" onClick={() => setOpen(null)}>‹ All sectors</button> <b>{open}</b> · grouped by industry
              </>
            )}
          </p>
          {stock !== undefined && (
            <p className="rc-ro-picked" role="status" data-rc="heat-picked">
              <SymbolTile ticker={stock[0]} lists={lists(stock[0])} onOpen={() => onLists(stock[0])} />
              <b>{stock[0]}</b> <span>{stock[1]}</span>
              <b data-tone={tone(moved(stock, v.period))}>{`${pct2(moved(stock, v.period))} ${heat.periods[v.period]}`}</b>
              <span className="rc-ro-quiet">{`${stock[2]} › ${stock[3]} · ${cap(stock[4])}`}</span>
            </p>
          )}
          {place.look === 'Map' ? (
            <HeatMap view={v} period={heat.periods[v.period]} picked={picked} onPick={setPicked} onOpen={setOpen} />
          ) : (
            <HeatList view={v} onOpen={setOpen} lists={lists} onLists={onLists} />
          )}
          <HeatLegend view={v} scale={place.scale} periods={heat.periods} />
        </>
      )}
    </section>
  );
}

function HeatLegend({ view, scale, periods }: { view: HeatView; scale: Place['scale']; periods: readonly string[] }) {
  const { steps, words } = ramp(view, scale, periods);
  return (
    <p className="rc-ro-legend rc-ro-quiet">
      <span className="rc-ro-ramp">{steps.map((s) => <span key={s.v} style={{ background: shade(s.v, view.stop) }}>{s.text}</span>)}</span>
      {words}
    </p>
  );
}

type HeatMapProps = { view: HeatView; period: string; picked: string | null; onPick: (ticker: string) => void; onOpen: (sector: string) => void };
function HeatMap({ view, period, picked, onPick, onOpen }: HeatMapProps) {
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box, 1000);
  const [tip, setTip] = useState<{ x: number; y: number; stock: Stock } | null>(null);
  const sectors = useMemo(
    () =>
      squarify(heatGroups(view), { x: 0, y: 0, w: width, h: HEIGHT }).map((g) => {
        const head = g.h > 40 && g.w > 60 ? 24 : 0;
        return { ...g, head, tiles: squarify(g.members.map((stock) => ({ v: stock[4], stock })), { x: 1, y: head, w: g.w - 2, h: g.h - head - 1 }) };
      }),
    [view, width],
  );
  return (
    <div className="rc-ro-heat" ref={box} style={{ height: HEIGHT }} role="group" aria-label="Treemap: area is market cap, colour is the change" onPointerLeave={() => setTip(null)}>
      {sectors.map((g) => (
        <div key={g.name} className="rc-ro-sector" style={boxed(g)}>
          {g.head > 0 && (
            <button type="button" className="rc-ro-sector-head" title={`${g.name} ${pct2(g.avg)}`} disabled={view.open !== null} onClick={() => onOpen(g.name)}>
              {g.name}
              {/* About 7 px a letter: where the move does not fit whole, the name stands alone. */}
              {g.w >= 7 * (g.name.length + 10) && <>{view.open === null ? ' › ' : ' '}<span>{pct2(g.avg)}</span></>}
            </button>
          )}
          {g.tiles.map(({ stock, ...t }) => {
            const size = Math.max(10, Math.min(30, Math.min(t.w, t.h) / 4.2));
            const change = moved(stock, view.period);
            return (
              <button
                key={stock[0]}
                type="button"
                className="rc-ro-tile"
                style={{ ...boxed(t), background: shade(change, view.stop) }}
                aria-current={stock[0] === picked ? 'true' : undefined}
                aria-label={`${stock[0]} ${stock[1]}, ${pct2(change)}`}
                onClick={() => onPick(stock[0])}
                onPointerMove={(e) => setTip({ x: e.clientX, y: e.clientY, stock })}
              >
                {t.w >= 34 && t.h >= 22 && <b style={{ fontSize: size }}>{stock[0]}</b>}
                {t.w >= 44 && t.h >= 38 && <span style={{ fontSize: Math.max(10, size * 0.62) }}>{pct2(change)}</span>}
              </button>
            );
          })}
        </div>
      ))}
      {tip !== null && (
        <div className="rc-ro-tip" role="tooltip" style={{ left: Math.min(tip.x + 14, window.innerWidth - 270), top: tip.y + 14 }}>
          <b>{`${tip.stock[0]} ${tip.stock[1]}`}</b>
          <span data-tone={tone(moved(tip.stock, view.period))}>{`${pct2(moved(tip.stock, view.period))} ${period} · ${cap(tip.stock[4])}`}</span>
          <span>{tip.stock[3]}</span>
        </div>
      )}
    </div>
  );
}

type HeatListProps = { view: HeatView; onOpen: (sector: string) => void; lists: (ticker: string) => number; onLists: (ticker: string) => void };
function HeatList({ view, onOpen, lists, onLists }: HeatListProps) {
  const all = view.open !== null;
  return (
    <div className="rc-ro-list" data-rc="heat-list">
      {heatGroups(view)
        .sort((a, b) => b.v - a.v)
        .map((g) => {
          const rows = [...g.members].sort((a, b) => b[4] - a[4]);
          return (
            <section key={g.name} aria-label={g.name}>
              <h3>
                {all ? g.name : <button type="button" className="rc-ro-link" onClick={() => onOpen(g.name)}>{`${g.name} ›`}</button>}
                <span data-tone={tone(g.avg)}>{pct2(g.avg)}</span>
              </h3>
              {(all ? rows : rows.slice(0, FIRST)).map((s) => (
                <p key={s[0]}>
                  <SymbolTile ticker={s[0]} lists={lists(s[0])} onOpen={() => onLists(s[0])} />
                  <b>{s[0]}</b> <span className="rc-ro-quiet">{`${s[1]} · ${cap(s[4])}`}</span>
                  <span className="rc-ro-swatch" style={{ background: shade(moved(s, view.period), view.stop) }}>{pct2(moved(s, view.period))}</span>
                </p>
              ))}
              {!all && rows.length > FIRST && <button type="button" className="rc-ro-link" onClick={() => onOpen(g.name)}>{`Show all ${rows.length}`}</button>}
            </section>
          );
        })}
    </div>
  );
}
