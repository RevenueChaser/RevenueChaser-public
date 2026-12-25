/** The "Fed & CPI" view (#1819): what Kalshi's contracts say about the next two Fed decisions and the next CPI and core CPI. */
import { Notice, SkeletonRows } from '../components';
import type { Block, OddsRead } from './odds';

function OddsBlock({ block, columns }: { block: Block; columns: string[] }) {
  return (
    <div>
      <h3>{block.title}</h3>
      {block.about !== null && <p className="rc-op-quiet">{block.about}</p>}
      {block.line !== null && <p className="rc-op-even">{block.line}</p>}
      {block.rows.length > 0 && (
        <table className="rc-op-map rc-op-chances">
          <thead>
            <tr>
              {columns.map((c) => <th key={c} scope="col">{c}</th>)}
            </tr>
          </thead>
          <tbody>
            {block.rows.map(([outcome, ...cells], n) => (
              <tr key={n}>
                <th scope="row">{outcome}</th>
                {cells.map((text, i) => <td key={columns[i + 1]}>{text}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export function OddsView({ odds, failed, refused, loading }: OddsRead) {
  return (
    <>
      {failed !== null && !loading && (
        <Notice tone="neg">
          {refused ? `${failed}.` : odds === null ? `The odds did not load (${failed}). Press REFRESH to try again.` : `The odds below were read before; they could not be read now (${failed}).`}
        </Notice>
      )}
      {odds === null && loading && <SkeletonRows widths={['24%', '26%', '24%', '26%']} rows={10} running="Reading the stored odds…" />}
      {odds !== null && (
        <section className="rc-op-panel" data-rc="oipd-odds">
          <header>
            <h2>Fed &amp; CPI</h2>
            <p className="rc-op-quiet" data-tone={odds.old ? 'amber' : undefined}>{odds.read}</p>
          </header>
          <p className="rc-op-quiet">{odds.note}</p>
          {[odds.fed, odds.inflation].map((blocks, i) => blocks.length > 0 && (
            <div key={i === 0 ? 'fed' : 'inflation'} className="rc-op-halves">
              {blocks.map((b, n) => <OddsBlock key={n} block={b} columns={odds.columns} />)}
            </div>
          ))}
        </section>
      )}
    </>
  );
}
