/** The board alerts of the Alerts screen (#1238 step 17): a message when a name newly meets a condition on a board. The
 * board's own job checks them (`app/board_alerts.py`), so they are no part of the live watch. */
import { useState, type ReactNode } from 'react';

import { SuggestBox } from '../components/suggest';
import { matchTickers } from '../components/tickers';
import { atLastRun, type BoardAlert, type BoardOption, type Kept } from './data';

type Props = {
  data: Kept;
  options: readonly BoardOption[];
  busy: boolean;
  names: Parameters<typeof matchTickers>[0];
  askNames: () => void;
  /** Sends the alert; `clear` empties the row once it was set. */
  onSave: (body: object, clear: () => void) => void;
  onDelete: (id: string) => void;
  onRefused: (why: string) => void;
  /** A ticker with its tile. */
  nameOf: (ticker: string) => ReactNode;
};

export function BoardAlerts({ data, options, busy, names, askNames, onSave, onDelete, onRefused, nameOf }: Props) {
  const [board, setBoard] = useState(options[0].board);
  const conditions = options.find((b) => b.board === board)!.conditions;
  const [cond, setCond] = useState(conditions[0].cond);
  const [level, setLevel] = useState('');
  const [ticker, setTicker] = useState('');
  const [note, setNote] = useState('');
  const asksLevel = conditions.find((c) => c.cond === cond)!.level;
  const suggestions = matchTickers(names, ticker).map((n) => ({ id: n.ticker, label: n.ticker, detail: n.name }));

  function pickBoard(next: string) {
    setBoard(next);
    setCond(options.find((b) => b.board === next)!.conditions[0].cond);
  }
  function save() {
    const points = /^[1-9]\d*$/.test(level.trim()) ? Number(level) : null;
    if (asksLevel && (points === null || points > data.points_max)) return onRefused(`Type the points, a whole number from 1 to ${data.points_max}.`);
    onSave({ board, cond, ticker: ticker.trim(), level: asksLevel ? points : null, note }, () => (setLevel(''), setTicker(''), setNote('')));
  }
  const row = (a: BoardAlert) => (
    <tr key={a.id}>
      <td>{a.name}</td>
      <td>{a.ticker === '' ? 'Any ticker' : nameOf(a.ticker)}</td>
      <td>{a.words}</td>
      <td>{atLastRun(a)}</td>
      <td>{a.note || '—'}</td>
      <td data-end>
        <button type="button" className="rc-button" disabled={busy} aria-label={`Delete ${a.name}: ${a.ticker || 'any ticker'} ${a.words}`} onClick={() => onDelete(a.id)}>
          DELETE
        </button>
      </td>
    </tr>
  );

  return (
    <section aria-label="On a board">
      <h2>On a board</h2>
      <form
        className="rc-al-form"
        aria-label="New board alert"
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        <select className="rc-input" aria-label="Board" value={board} onChange={(e) => pickBoard(e.target.value)}>
          {options.map((b) => <option key={b.board} value={b.board}>{b.name}</option>)}
        </select>
        <SuggestBox value={ticker} onChange={(t) => setTicker(t.toUpperCase())} suggestions={suggestions} onPick={(s) => setTicker(s.id)} onFirstUse={askNames} label="Board alert ticker" placeholder="Any ticker" unpicked />
        <select className="rc-input" aria-label="Board condition" value={cond} onChange={(e) => setCond(e.target.value)}>
          {conditions.map((c) => <option key={c.cond} value={c.cond}>{c.words}</option>)}
        </select>
        {asksLevel && <input className="rc-input rc-al-points" aria-label="Points" placeholder="N" inputMode="numeric" value={level} onChange={(e) => setLevel(e.target.value)} />}
        <input className="rc-input rc-al-note" aria-label="Board alert note" placeholder="Note (optional)" maxLength={80} value={note} onChange={(e) => setNote(e.target.value)} />
        <button type="submit" className="rc-button" data-variant="primary" disabled={busy}>
          SET ALERT
        </button>
      </form>
      {data.boards.length === 0 ? (
        <p>A message comes when a ticker newly meets the condition after a run of the board, and for insiders and Congress when a new filing is read. The alert stays on until you delete it.</p>
      ) : (
        <table className="rc-al-table rc-al-boards">
          <thead><tr><th>Board</th><th>Ticker</th><th>Condition</th><th>Now</th><th>Note</th><th data-end><span className="rc-visually-hidden">Actions</span></th></tr></thead>
          <tbody>{data.boards.map(row)}</tbody>
        </table>
      )}
    </section>
  );
}
