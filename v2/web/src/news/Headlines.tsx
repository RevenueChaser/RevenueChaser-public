/** The headline lists of the News board: Market and Stocks beside each other, and the X posts by stock. */
import { age, amsterdamTime } from '../format/format';
import { useNow } from './clock';
import { groups, linkOf, sentiment, type Headline, type Lane } from './data';

/** Stored text, a link when the source gave a web address. */
export function Text({ text, url }: { text: string; url: string | null }) {
  const to = linkOf(url);
  return <p>{to === undefined ? text : <a href={to} target="_blank" rel="noopener noreferrer">{text}</a>}</p>;
}

function HeadlineRow({ r }: { r: Headline }) {
  const word = sentiment(r);
  return (
    <li data-id={r.headline_id}>
      <div className="rc-nw-meta">
        {word !== null && <span className="rc-nw-sentiment" data-word={word} role="img" title={`Sentiment: ${word}`} aria-label={`Sentiment: ${word}`} />}
        <span>{r.source === '' ? r.hm : `${r.hm} · ${r.source}`}</span>
        {r.kind !== '' && <span className="rc-nw-kind">{r.kind}</span>}
        {r.tickers.map((t) => <span key={t} className="rc-chip">{t}</span>)}
        {r.badge !== null && <span className="rc-nw-badge" data-of={r.badge[0]} title={r.badge[3]}><b aria-hidden="true">{r.badge[1]}</b> {r.badge[2]}</span>}
      </div>
      <Text text={r.headline} url={r.url} />
      {r.option !== '' && <p className="rc-nw-quiet" data-seen={r.badge?.[0] === 'ok' || undefined}>{r.option}</p>}
      {r.move !== '' && <p className="rc-nw-quiet">{r.move}</p>}
    </li>
  );
}

function LaneHead({ lane, pinned }: { lane: Lane; pinned: number | null }) {
  const now = useNow(30_000, pinned);
  const at = lane.fresh_at === null ? null : lane.fresh_at * 1000;
  return (
    <>
      <h2>{lane.title}</h2>
      <p className="rc-nw-quiet">{at === null ? 'no data in this lane yet' : `last data ${amsterdamTime(at)} · ${age(at, now)}`}</p>
      {lane.rows.length === 0 && <p className="rc-nw-quiet">{lane.empty}</p>}
    </>
  );
}

export function LaneCard({ lane, name, pinned }: { lane: Lane; name: string; pinned: number | null }) {
  return (
    <section className="rc-nw-panel" data-rc={`news-${name}`}>
      <LaneHead lane={lane} pinned={pinned} />
      <ul className="rc-nw-heads">{lane.rows.map((r) => <HeadlineRow key={r.headline_id} r={r} />)}</ul>
    </section>
  );
}

export function XLane({ lane, pinned }: { lane: Lane; pinned: number | null }) {
  return (
    <section className="rc-nw-panel" data-rc="news-x">
      <LaneHead lane={lane} pinned={pinned} />
      {groups(lane.rows).map((g) => (
        <section key={g.key} className="rc-nw-group" aria-label={g.key || 'General'}>
          <header>
            <h3>{g.key || 'General'}</h3>
            <span className="rc-nw-quiet">{g.line}</span>
          </header>
          <ul className="rc-nw-heads">{g.rows.map((r) => <HeadlineRow key={r.headline_id} r={r} />)}</ul>
        </section>
      ))}
    </section>
  );
}
