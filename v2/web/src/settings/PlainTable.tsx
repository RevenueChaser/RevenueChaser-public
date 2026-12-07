/** A table of names (#1318): every cell written in full and wrapped, never cut.
 *
 * The contract's `DataTable` is for figures and cuts a text cell at 15 characters; a served table's name or a
 * model's name is the thing being looked up, so Settings writes it whole. Not sortable.
 */
import type { ColumnSpec, Row } from '../board/envelope';
import { cellText } from '../components';

export function PlainTable({ columns, rows, caption }: { columns: readonly ColumnSpec[]; rows: readonly Row[]; caption: string }) {
  const tracks = columns.map((column) => (column.kind === 'text' ? 'minmax(0, auto)' : 'max-content')).join(' ');
  return (
    <div className="rc-plain-table" role="table" aria-label={caption} style={{ gridTemplateColumns: tracks }}>
      <div className="rc-plain-row" role="row">
        {columns.map((column) => (
          <span className="rc-plain-head" role="columnheader" data-kind={column.kind} key={column.key}>{column.label}</span>
        ))}
      </div>
      {rows.map((row) => (
        <div className="rc-plain-row" role="row" key={row.id}>
          {columns.map((column) => (
            <span className="rc-plain-cell" role="cell" data-kind={column.kind} data-label={column.label} key={column.key}>{cellText(column, row.cells[column.key] ?? null)}</span>
          ))}
        </div>
      ))}
    </div>
  );
}
