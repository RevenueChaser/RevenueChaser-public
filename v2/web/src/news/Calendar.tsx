/** The Calendar page of the News board: the week strip, then Economic, FDA, Earnings and IPO, with the highlight beside
 * them. The strip filters the first two; the other two stand by their own week and month, as in v1. */
import { Legend, SegmentedControl } from '../components';
import { useNow } from './clock';
import { clock, TABS, type Calendar, type Catalyst, type Dots, type Highlight, type Release, type Tab } from './data';

const Level = ({ of }: { of: Dots }) => (
  <span className="rc-nw-dots" role="img" title={of.dots_label} aria-label={of.dots_label}>
    {of.dots}
  </span>
);
function Pair({ a, b }: { a: [label: string, value: string]; b: [label: string, value: string] }) {
  return (
    <>
      {[a, b].map(([label, value]) => (
        <span key={label} className="rc-nw-value">
          <small>{label}</small> {value}
        </span>
      ))}
    </>
  );
}

export type CalendarPageProps = {
  c: Calendar;
  highlight: Highlight | null;
  noHighlight: string;
  today: string;
  day: string;
  onDay: (day: string) => void;
  tab: Tab;
  onTab: (tab: Tab) => void;
  /** The pinned clock of a screenshot, or null. */
  pinned: number | null;
};

export function CalendarPage({ c, highlight, noHighlight, today, day, onDay, tab, onTab, pinned }: CalendarPageProps) {
  const releases = c.econ.rows.filter((e) => e.day === day);
  const catalysts = c.fda.rows.filter((e) => e.day === day);
  const count: Record<Tab, number> = { econ: releases.length, fda: catalysts.length, earn: c.earnings.names, ipo: c.ipo.count };
  const label = (key: Tab) => `${TABS.find(([k]) => k === key)?.[1]} ${count[key]}`;
  return (
    <div className="rc-nw-cal">
      <section className="rc-nw-panel" data-rc="news-calendar">
        <div className="rc-nw-week" role="group" aria-label="This week">
          {c.week.map((d) => (
            <button
              key={d.day}
              type="button"
              aria-pressed={d.day === day}
              aria-label={`${d.label}: ${d.econ} releases, ${d.fda} FDA catalysts`}
              data-today={d.day === today || undefined}
              onClick={() => onDay(d.day)}
            >
              <small>{d.wd}</small>
              <b>{d.dn}</b>
              <span>
                {d.econ > 0 && <i data-of="econ">{d.econ}</i>}
                {d.fda > 0 && <i data-of="fda">{d.fda}</i>}
                {d.econ + d.fda === 0 && '·'}
              </span>
            </button>
          ))}
        </div>
        <Legend entries={[{ name: 'economic releases', token: '--accent' }, { name: 'FDA catalysts', token: '--amber' }]} />
        <SegmentedControl label="Calendar" options={TABS.map(([key]) => label(key))} selected={label(tab)} onSelect={(v) => onTab(TABS.find(([key]) => label(key) === v)?.[0] ?? tab)} />
        {tab === 'econ' && (
          <>
            <p className="rc-nw-next">{c.econ.next === null ? c.econ.none_left : <>Coming in <Countdown ts={c.econ.next.ts} pinned={pinned} /> · <span>{c.econ.next.event}</span> {c.econ.next.when}</>}</p>
            {releases.length === 0 ? <p className="rc-nw-quiet">{c.econ.empty}</p> : <ul className="rc-nw-rows">{releases.map((e) => <ReleaseRow key={`${e.t} ${e.event}`} e={e} />)}</ul>}
          </>
        )}
        {tab === 'fda' && (
          <>
            <p className="rc-nw-next">{c.fda.next === null ? c.fda.none_left : <>Coming in <b>{c.fda.next.clock}</b> · <span>{c.fda.next.event}</span> {c.fda.next.when}</>}</p>
            {catalysts.length === 0 ? <p className="rc-nw-quiet">{c.fda.empty}</p> : <ul className="rc-nw-rows">{catalysts.map((e) => <CatalystRow key={e.event} e={e} />)}</ul>}
            {c.fda.undated.length > 0 && (
              <>
                <h3>{c.fda.later}</h3>
                <ul className="rc-nw-rows">{c.fda.undated.map((e) => <CatalystRow key={`${e.day} ${e.event}`} e={e} />)}</ul>
              </>
            )}
          </>
        )}
        {tab === 'earn' && <Earnings e={c.earnings} />}
        {tab === 'ipo' && <Ipos i={c.ipo} />}
      </section>
      <section className="rc-nw-panel" data-rc="news-highlight">
        <h2>Highlight</h2>
        {highlight === null ? (
          <p className="rc-nw-quiet">{noHighlight}</p>
        ) : (
          <>
            <p className="rc-nw-name">{highlight.event}</p>
            <p className="rc-nw-quiet">
              {highlight.at} · <Level of={highlight} />
            </p>
            <p className="rc-nw-pair">
              <Pair a={['Forecast', highlight.forecast]} b={['Previous', highlight.prev]} />
            </p>
            <p>{highlight.text}</p>
          </>
        )}
      </section>
    </div>
  );
}

function Countdown({ ts, pinned }: { ts: number; pinned: number | null }) {
  return <b data-rc="news-countdown">{clock(ts, useNow(1000, pinned) / 1000)}</b>;
}

const ReleaseRow = ({ e }: { e: Release }) => (
  <li data-past={e.past || undefined} data-highlight={e.highlight || undefined}>
    <time>{e.t}</time>
    <div>
      <span className="rc-nw-kind">{e.kind}</span> <Level of={e} />
      <p>{e.event}</p>
    </div>
    <Pair a={['Forecast', e.forecast]} b={['Previous', e.prev]} />
  </li>
);

const CatalystRow = ({ e }: { e: Catalyst }) => (
  <li data-past={e.past || undefined}>
    <time>{e.t}</time>
    <div>
      <span className="rc-nw-kind">FDA</span> <Level of={e} /> {!e.dated && <span className="rc-chip">no day yet</span>}
      <p>{e.event}</p>
      {e.sub !== '' && <p className="rc-nw-quiet">{e.sub}</p>}
    </div>
    <Pair a={['Indication', e.indication]} b={['Status', e.status]} />
  </li>
);

function Earnings({ e }: { e: Calendar['earnings'] }) {
  return (
    <>
      <header>
        <h3>{e.title}</h3>
        <span className="rc-nw-quiet">{e.count}</span>
      </header>
      <p className="rc-nw-quiet">{e.note}</p>
      {e.empty !== '' && <p className="rc-nw-quiet">{e.empty}</p>}
      {e.days.map((d) => (
        <div key={d.label}>
          <header>
            <h3>{d.label}</h3>
            <span className="rc-nw-quiet">{d.count}</span>
          </header>
          {d.rows.length === 0 ? (
            <p className="rc-nw-quiet">{e.empty_day}</p>
          ) : (
            <ul className="rc-nw-rows" data-of="earnings">
              {d.rows.map((r) => (
                <li key={r.ticker}>
                  <b>{r.ticker}</b>
                  <span>{r.company}</span>
                  <span className="rc-chip">{r.when}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </>
  );
}

const IpoRow = ({ r }: { r: Calendar['ipo']['groups'][number]['rows'][number] }) => (
  <li>
    <time>{r.t}</time>
    <div>
      <span className="rc-nw-kind">IPO</span>
      <p>{r.name}</p>
      {r.sub !== '' && <p className="rc-nw-quiet">{r.sub}</p>}
    </div>
    <Pair a={['Price', r.price]} b={['Deal', r.deal]} />
  </li>
);

function Ipos({ i }: { i: Calendar['ipo'] }) {
  const list = (rows: Calendar['ipo']['groups'][number]['rows']) => <ul className="rc-nw-rows">{rows.map((r) => <IpoRow key={`${r.t} ${r.name}`} r={r} />)}</ul>;
  return (
    <>
      {i.empty !== '' && <p className="rc-nw-quiet">{i.empty}</p>}
      {i.groups.map((g) => (
        <div key={g.title}>
          <h3>{g.title}</h3>
          {list(g.rows.slice(0, i.shown))}
          {g.rows.length > i.shown && (
            <details className="rc-nw-more">
              <summary>{`+ ${g.rows.length - i.shown} more`}</summary>
              {list(g.rows.slice(i.shown))}
            </details>
          )}
        </div>
      ))}
      {i.note !== '' && <p className="rc-nw-quiet">{i.note}</p>}
    </>
  );
}
