/** `Fetch and build per DuckDB`: the v2 Settings section that mirrors the Grafana RC group (#1318).
 *
 * Six columns on one grid of fixed tracks — DuckDB, Fetch, Build, Order, Last run, On — so every value of a kind
 * stands in the same place in every row (avo, 5 Dec 2026 14:33). The switch is drawn, not pressed: the file
 * switches are class-Write presses and come with the Write wiring of this board.
 */
import { lastText, type StoreRow } from './stores';
import './settings.css';

const HEAD = ['DuckDB', 'Fetch', 'Build', 'Order', 'Last run', 'On'] as const;

export function StoresPanel({ rows, asof }: { rows: readonly StoreRow[]; asof: string }) {
  return (
    <section className="rc-panel" data-rc="stores-panel">
      <div className="rc-panel-head">
        <span className="rc-panel-tick" aria-hidden="true" />
        <h2 className="rc-panel-title">
          Fetch and build per DuckDB <span className="rc-panel-scope">· Amsterdam</span>
        </h2>
      </div>
      <div className="rc-panel-body">
        <div className="rc-stores" role="table" aria-label="Fetch and build per DuckDB">
          <div className="rc-stores-row" role="row">
            {HEAD.map((label) => (
              <span key={label} className="rc-stores-head" role="columnheader">
                {label}
              </span>
            ))}
          </div>
          {rows.map((row) => (
            <div className="rc-stores-row" role="row" key={row.kind} data-kind={row.kind} title={row.title}>
              <span className="rc-stores-name" role="cell">
                {row.kind}
              </span>
              <span role="cell">{row.fetch}</span>
              <span role="cell">{row.build}</span>
              <span className="rc-stores-order" role="cell">
                {row.order}
              </span>
              <span className="rc-stores-last" role="cell" data-tone={row.last.tone}>
                {lastText(row.last)}
              </span>
              <span className="rc-stores-on" role="cell">
                {row.on === null ? (
                  <span className="rc-stores-none">—</span>
                ) : (
                  <span
                    className="rc-stores-switch"
                    role="switch"
                    aria-checked={row.on}
                    aria-readonly="true"
                    aria-label={`${row.kind}.duckdb ${row.on ? 'on' : 'off'}`}
                  />
                )}
              </span>
            </div>
          ))}
        </div>
      </div>
      <p className="rc-panel-footer">{asof}</p>
    </section>
  );
}
