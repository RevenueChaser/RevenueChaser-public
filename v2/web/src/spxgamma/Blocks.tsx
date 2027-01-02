/** Draws the blocks of a group. The words are the server's; this file only says how each kind looks. */
import type { Tone, Row } from '../board/envelope';
import { Badge, ChartBlock, Chip, DataTable, Legend, Tile } from '../components';
import { LevelMap, PriceLine, token, WeekMap } from './Charts';
import { cumulativeBody, strikeText, tagText, tornadoBody, type Block, type Card, type Cell, type Mark, type Tornado } from './data';

export const chipTone = (tone: Mark): Tone => (tone === 'pos' || tone === 'neg' || tone === 'amber' ? tone : 'neutral');
const textOf = (cell: Cell) => (typeof cell === 'string' ? cell : cell.t);
const toneOf = (cell: Cell) => (typeof cell === 'string' ? undefined : cell.tone);

export function Blocks({ blocks, day }: { blocks: readonly Block[]; day: string }) {
  return blocks.map((b, i) => <Part key={i} b={b} day={day} />);
}

function Part({ b, day }: { b: Block; day: string }) {
  switch (b.kind) {
    case 'note':
      return <p className={b.tone === 'foot' ? 'rc-spx-quiet' : 'rc-spx-note'}>{b.text}</p>;
    case 'head':
      return <h3>{b.text}</h3>;
    case 'pairs':
      return (
        <dl className="rc-pairs">
          {b.rows.map((r) => (
            <div key={r.k}>
              <dt>{r.k}</dt>
              <dd>
                <span data-tone={r.tone || undefined}>{r.v}</span>
                {r.more}
              </dd>
            </div>
          ))}
        </dl>
      );
    case 'table':
      return <Table head={b.head} rows={b.rows} note={b.note} />;
    case 'cards':
      return <div className="rc-spx-cards" data-count={Math.min(b.cards.length, 4)}>{b.cards.map((c) => <CardBox key={c.title} c={c} day={day} />)}</div>;
    case 'list':
      return <ul className="rc-spx-list">{b.items.map((item) => <li key={item}>{item}</li>)}</ul>;
    case 'fold':
      return (
        <details className="rc-spx-fold">
          <summary>{b.title}</summary>
          <Blocks blocks={b.blocks} day={day} />
        </details>
      );
    case 'steps':
      return (
        <ol className="rc-spx-steps">
          {b.rows.map((r) => (
            <li key={r.step} data-on={r.on || undefined}>
              <span className="rc-spx-n">{r.n}</span>
              <span>
                <b>{r.step}</b> · {r.reading}
              </span>
              <Badge kind="state" tone={chipTone(r.tone)}>{r.state}</Badge>
            </li>
          ))}
        </ol>
      );
    case 'verdict':
      return (
        <div className="rc-spx-verdict">
          <span className="rc-spx-quiet">{b.label}</span>
          <strong>{b.value}</strong>
          <span className="rc-spx-quiet">{b.note}</span>
        </div>
      );
    case 'hero':
      return (
        <p className="rc-spx-hero">
          <span className="rc-spx-quiet">{b.label}</span> <strong>{b.value}</strong> <span className="rc-spx-quiet">{b.note}</span>
        </p>
      );
    case 'levels':
      return <PriceLine c={b} />;
    case 'tiles':
      return (
        <div className="rc-tile-strip">
          {b.tiles.map((t) => (
            <div key={t.label} className="rc-spx-tile" data-tone={t.tone || undefined}>
              <Tile label={t.label} value={t.value} comparison={t.note === '' ? undefined : t.note} />
            </div>
          ))}
        </div>
      );
    case 'expiries':
      return <Expiries rows={b.rows} total={b.total} />;
    case 'grid':
      return <Grid g={b} />;
    case 'rules':
      return (
        <dl className="rc-spx-rules">
          {b.rows.map((r) => (
            <div key={r.k}>
              <dt>{r.k}</dt>
              <dd>{r.v}</dd>
            </div>
          ))}
        </dl>
      );
    case 'odds':
      return (
        <div className="rc-spx-odds">
          {b.rows.map((r) => (
            <div key={r.name}>
              <span data-tone={r.tone || undefined}>{r.name}</span>
              <strong>{r.pct}</strong>
              <span className="rc-spx-quiet">{r.text}</span>
              {r.hourly !== '' && <span className="rc-spx-quiet">{r.hourly}</span>}
              <span className="rc-spx-bar" aria-hidden="true">
                <i data-tone={r.tone || undefined} style={{ width: r.pct }} />
              </span>
            </div>
          ))}
        </div>
      );
    case 'legend':
      return <Legend entries={b.rows.map((r) => ({ name: textOf(r), token: token(toneOf(r) ?? '') }))} />;
    case 'zones':
      return <Zones rows={b.rows} />;
    case 'bands':
      return (
        <div className="rc-spx-cards" data-count={2}>
          {b.rows.map((r) => (
            <div key={r.title} className="rc-spx-card">
              <h4>
                <span data-tone={r.tone}>{r.title}</span> <small>{r.tag}</small>
              </h4>
              <strong className="rc-spx-big">{r.value}</strong>
              <span>{r.text}</span>
            </div>
          ))}
        </div>
      );
    case 'chain':
      return (
        <ol className="rc-spx-chain">
          {b.rows.map((r) => (
            <li key={r.label}>
              <b>{r.icon}</b>
              <strong>{r.label}</strong>
              <span>{r.text}</span>
            </li>
          ))}
        </ol>
      );
    case 'scale':
      return (
        <ol className="rc-spx-scale">
          {b.rows.map(([zone, ...means]) => (
            <li key={zone}>
              <b>{zone}</b> <span>{means.join(' → ')}</span>
            </li>
          ))}
        </ol>
      );
    case 'bias':
      return (
        <div className="rc-spx-bias">
          <Chip label={b.text} tone={chipTone(b.tone)} />
          {b.facts.map((f) => (
            <span key={f.label}>
              <span className="rc-spx-quiet">{f.label}</span> <b>{f.value}</b>
            </span>
          ))}
        </div>
      );
    case 'week':
      return <WeekMap c={b} />;
    case 'map':
      return <LevelMap c={b} />;
    case 'tornado':
      return (
        <>
          <ChartBlock body={tornadoBody(b)} dataAsof={day} height={300} label={b.title} />
          <Strikes t={b} />
        </>
      );
    case 'cumulative':
      return <ChartBlock body={cumulativeBody(b)} dataAsof={day} height={260} label={b.title} />;
  }
}

/** Net GEX by expiry on one scale with 0 in it; the one that goes next is striped. */
function Expiries({ rows, total }: { rows: Extract<Block, { kind: 'expiries' }>['rows']; total: string }) {
  const low = Math.min(0, ...rows.map((r) => r.value));
  const span = Math.max(0, ...rows.map((r) => r.value)) - low || 1;
  const at = (v: number) => `${((v - low) / span) * 100}%`;
  return (
    <ul className="rc-spx-expiries">
      {rows.map((r) => (
        <li key={r.name}>
          <span>{r.name}</span>
          <span className="rc-spx-quiet">{r.mark}</span>
          <span className="rc-spx-diverge" aria-hidden="true">
            <i data-tone={r.value < 0 ? 'neg' : 'pos'} data-gone={r.mark !== '' || undefined} style={{ left: at(Math.min(0, r.value)), width: `${(Math.abs(r.value) / span) * 100}%` }} />
            <b style={{ left: at(0) }} />
          </span>
          <b data-tone={r.value < 0 ? 'neg' : 'pos'}>{r.text}</b>
        </li>
      ))}
      <li>
        <span>All expiries</span>
        <span />
        <span />
        <b>{total}</b>
      </li>
    </ul>
  );
}

/** Net GEX by strike and expiry, the highest strike on top and spot where it lies between two of them. */
function Grid({ g }: { g: Extract<Block, { kind: 'grid' }> }) {
  const rows = g.rows.map((r) => (
    <tr key={r.strike} data-outside={r.outside || undefined}>
      <th scope="row">{r.strike}</th>
      {r.cells.map((cell, i) => (
        <td key={g.columns[i].name} data-step={cell.step === 0 ? undefined : cell.step} data-lead={cell.lead || undefined}>
          {cell.lead && <span aria-label="largest of its column">★ </span>}
          {cell.t}
        </td>
      ))}
    </tr>
  ));
  const spot = (
    <tr key="spot" className="rc-spx-spot">
      <td colSpan={g.columns.length + 1}>{g.spot}</td>
    </tr>
  );
  return (
    <table className="rc-spx-grid rc-steps">
      <thead>
        <tr>
          <th scope="col">Strike</th>
          {g.columns.map((c) => (
            <th key={c.name} scope="col">
              {c.name} {c.note !== '' && <small>{c.note}</small>}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{[...rows.slice(0, g.spot_at), spot, ...rows.slice(g.spot_at)]}</tbody>
      <tfoot>
        <tr>
          <th scope="row">All strikes</th>
          {g.totals.map((v, i) => <td key={g.columns[i].name}>{v}</td>)}
        </tr>
      </tfoot>
    </table>
  );
}

/** v1 ends every zone's line in the same words ("of the window's |gamma|"): the head says them once, a row its number. */
function Zones({ rows }: { rows: Extract<Block, { kind: 'zones' }>['rows'] }) {
  const notes = rows.map((z) => /^(\S+%) of the window's (.+)$/.exec(z.note));
  const share = rows.length > 0 && notes.every((n) => n !== null) ? `Share of ${notes[0]?.[2]}` : null;
  return (
    <ul className="rc-spx-zones">
      {share !== null && (
        <li className="rc-spx-quiet">
          <span>Zone</span>
          <span>Strikes</span>
          <span>Net gamma</span>
          <span>{share}</span>
        </li>
      )}
      {rows.map((z, i) => (
        <li key={z.range}>
          <Badge kind="state" tone={chipTone(z.tone)}>{z.name}</Badge>
          <b>{z.range}</b>
          <b data-tone={z.tone === 'amber' ? undefined : z.tone || undefined}>{z.gamma}</b>
          <span className="rc-spx-quiet">{share === null ? z.note : notes[i]?.[1]}</span>
        </li>
      ))}
    </ul>
  );
}

function CardBox({ c, day }: { c: Card; day: string }) {
  return (
    <section className="rc-spx-card">
      <h4>
        {c.title} <small>{tagText(c.tag)}</small>
        {(c.badges ?? []).map((b) => (
          <span key={b.t} title={b.title}>
            <Badge kind="state" tone={chipTone(b.tone)}>{b.t}</Badge>
          </span>
        ))}
      </h4>
      {c.legs.length > 0 && <div className="rc-spx-legs">{c.legs.map((l) => <Chip key={l.t} label={l.t} tone={chipTone(l.tone)} />)}</div>}
      <Blocks blocks={c.blocks} day={day} />
    </section>
  );
}

/** A column whose cells all hold a figure, or nothing, and no word is set to the right. */
const WORD = /[a-z]{3}/i;
const FIGURE = /^(N\/A|n\/a.*|—|[+-]?)$|^[+\-−±$]*\d/;
function Table({ head, rows, note }: { head: string[]; rows: Cell[][]; note: string }) {
  const width = head.length || (rows[0]?.length ?? 0);
  const right = Array.from({ length: width }, (_, i) => i > 0 && rows.length > 0 && rows.every((r) => FIGURE.test(textOf(r[i])) && !WORD.test(textOf(r[i]))));
  return (
    <div>
      <table className="rc-spx-table" data-figures={(width > 1 && right.slice(1).every(Boolean)) || undefined}>
        {head.length > 0 && (
          <thead>
            <tr>{head.map((h, i) => <th key={h} scope="col" data-right={right[i] || undefined}>{h}</th>)}</tr>
          </thead>
        )}
        <tbody>
          {rows.map((r, n) => (
            <tr key={n}>
              {r.map((cell, i) => (i === 0
                ? <th key={i} scope="row">{textOf(cell)}</th>
                : <td key={i} data-right={right[i] || undefined} data-tone={toneOf(cell)}>{textOf(cell)}</td>))}
            </tr>
          ))}
        </tbody>
      </table>
      {note !== '' && <p className="rc-spx-quiet">{note}</p>}
    </div>
  );
}

/** Every bar's value, which v1 shows under the pointer. */
function Strikes({ t }: { t: Tornado }) {
  const rows: Row[] = t.strikes.map((strike, i) => ({ id: String(strike), cells: { strike, gex: t.values[i] } }));
  return (
    <details className="rc-spx-fold">
      <summary>Net GEX by strike</summary>
      <div className="rc-spx-strikes">
        <DataTable
          caption="Net GEX by strike"
          columns={[{ key: 'strike', label: 'Strike', kind: 'number', precision: 0 }, { key: 'gex', label: 'Net GEX', kind: 'number', precision: 0 }]}
          rows={rows}
          drawnText={(column, row) => (column.key === 'gex' ? t.texts[t.strikes.indexOf(Number(row.id))] : strikeText(Number(row.id)))}
          renderCell={(column, row) => (column.key === 'gex' ? <span data-tone={t.values[t.strikes.indexOf(Number(row.id))] >= 0 ? 'pos' : 'neg'}>{t.texts[t.strikes.indexOf(Number(row.id))]}</span> : strikeText(Number(row.id)))}
        />
      </div>
    </details>
  );
}
