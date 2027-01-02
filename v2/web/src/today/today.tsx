/** The "today" panels of Welcome (v1 `module_welcome/report.py`): the market's last closes, today's economic calendar, the
 * newest headlines, who reports, and the builder's files. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';

import { readLive } from '../board/live';
import { Notice, Panel, RawError, SkeletonRows, Sparkline } from '../components';
import { openBoard } from '../components/boards';
import { plainDays } from '../format/format';
import { linkOf } from '../news/data';
import { sessionClock, TODAY_PANELS, type Answer, type Headline, type Release, type TodayId } from './data';
import './today.css';

/** v1 asks for new headlines every minute; here the minute reads the five cards again. */
export const READ_MS = 60_000;
export type Today = { answer: Answer | null; down: string | null; read: () => void };

export function useToday(): Today {
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [down, setDown] = useState<string | null>(null);
  const last = useRef(0);
  const read = useCallback(() => {
    const mine = ++last.current; // a slow answer never lands over a newer one
    readLive<Answer>('welcome/v2')
      .then((body) => {
        if (mine !== last.current) return;
        setAnswer(body);
        setDown(null);
      })
      .catch((e: unknown) => mine === last.current && setDown(e instanceof Error ? e.message : String(e)));
  }, []);
  useEffect(() => {
    read();
    const seen = () => document.visibilityState === 'visible' && read();
    const t = setInterval(seen, READ_MS);
    document.addEventListener('visibilitychange', seen);
    return () => {
      last.current += 1;
      clearInterval(t);
      document.removeEventListener('visibilitychange', seen);
    };
  }, [read]);
  return { answer, down, read };
}

/** v1's header: the date, when the page was built, and the US session; and why the page is still that one, if a later read failed. */
export function TodayHeader({ today: { answer, down }, nowMs }: { today: Today; nowMs: number }) {
  if (answer === null) return null;
  const session = sessionClock(answer.sessions, nowMs / 1000);
  return (
    <header className="rc-day-header" data-rc="today">
      <span className="rc-day-quiet">Today</span>
      <h1>{answer.title}</h1>
      <span className="rc-day-quiet">{answer.sub}</span>
      <span className="rc-day-session" data-state={session.state} role="status">{session.text}</span>
      {down !== null && <div className="rc-day-old"><Notice tone="amber" detail={down}>The last read failed; the day below is the one read before it.</Notice></div>}
    </header>
  );
}

export function TodayFooter({ answer }: { answer: Answer | null }) {
  if (answer === null) return null;
  return (
    <details className="rc-day-foot">
      <summary>{answer.foot}</summary>
      <p>{answer.help}</p>
    </details>
  );
}

function Open({ board, children }: { board: string; children: string }) {
  return <button type="button" className="rc-button rc-day-open" onClick={() => openBoard(board)}>{children} →</button>;
}
const Quiet = ({ children }: { children: ReactNode }) => <p className="rc-day-quiet">{children}</p>;
const Dots = ({ of }: { of: Release }) => <span className="rc-day-dots" role="img" title={of.dots_label} aria-label={of.dots_label}>{of.dots}</span>;

function Market({ market: { tiles, empty, note } }: Answer) {
  return (
    <>
      {empty !== '' && <Quiet>{empty}</Quiet>}
      <div className="rc-tile-strip">
        {tiles.map((t) => (
          <div key={t.key} className="rc-tile" data-rc="tile">
            <span className="rc-tile-label">{t.label}</span>
            <span className="rc-tile-value">{t.value}</span>
            {t.delta !== '' && <span className="rc-day-delta" data-dir={t.dir}>{t.delta}</span>}
            {t.spark_label !== '' && <span className="rc-day-spark" title={t.spark_label}><Sparkline points={t.spark} width={140} height={28} label={t.spark_label} /></span>}
            <span className="rc-tile-comparison">{t.day}</span>
          </div>
        ))}
      </div>
      <Quiet>{note}</Quiet>
    </>
  );
}

function Calendar({ calendar: c }: Answer) {
  return (
    <>
      {c.empty === '' ? <p className="rc-day-big">{c.head}</p> : <Quiet>{c.empty}</Quiet>}
      {c.highlight !== null && (
        <div className="rc-day-highlight">
          <Quiet>Highlight · {c.highlight.t} <Dots of={c.highlight} /></Quiet>
          <p>{c.highlight.event}</p>
          <Quiet>Forecast <b>{c.highlight.forecast}</b> · Previous <b>{c.highlight.prev}</b></Quiet>
        </div>
      )}
      {c.next.length > 0 && <Quiet>Next up</Quiet>}
      <ul className="rc-day-list">
        {c.next.map((e) => <li key={`${e.t} ${e.event}`}><b>{e.t}</b><span className="rc-day-grow">{e.event}</span><Dots of={e} /></li>)}
      </ul>
      {c.ipo !== '' && <Quiet>{c.ipo}</Quiet>}
      {c.open !== '' && <Open board="module_news">{c.open}</Open>}
    </>
  );
}

function HeadlineItem({ r }: { r: Headline }) {
  const to = linkOf(r.url);
  return (
    <li data-id={r.headline_id}>
      <div className="rc-day-grow">
        <Quiet>{[r.hm, r.source, r.kind, ...r.tickers].filter((part) => part !== '').join(' · ')}{r.badge !== null && <span className="rc-day-badge" data-of={r.badge[0]} title={r.badge[3]}><b aria-hidden="true">{r.badge[1]}</b> {r.badge[2]}</span>}</Quiet>
        <p>{to === undefined ? r.headline : <a href={to} target="_blank" rel="noopener noreferrer">{r.headline}</a>}</p>
        {[r.option, r.move].filter((line) => line !== '').map((line) => <Quiet key={line}>{line}</Quiet>)}
      </div>
    </li>
  );
}
function Headlines({ headlines: { rows, empty } }: Answer) {
  return (
    <>
      {empty !== '' && <Quiet>{empty}</Quiet>}
      <ul className="rc-day-list">{rows.map((r) => <HeadlineItem key={r.headline_id} r={r} />)}</ul>
    </>
  );
}

function Earnings({ earnings: e }: Answer) {
  return (
    <>
      {e.empty !== '' && <Quiet>{e.empty}</Quiet>}
      {e.days.map((day) => (
        <section key={day.title} aria-label={day.title}>
          <h3>{day.title}</h3>
          <ul className="rc-day-list">
            {day.rows.map((r) => (
              <li key={`${r.ticker} ${r.session}`}>
                <b className="rc-day-ticker">{r.ticker}</b>
                {r.mine && <span className="rc-day-mine">on my list</span>}
                <span className="rc-day-grow rc-day-name" title={r.name}>{r.name}</span>
                <span className="rc-day-quiet">{r.session}</span>
                <span className="rc-day-move">{r.move}</span>
              </li>
            ))}
          </ul>
          {day.more !== '' && <Quiet>{day.more}</Quiet>}
        </section>
      ))}
      <Quiet>{plainDays(e.note)}</Quiet>
      <Open board="module_earnings_radar">Earnings Radar</Open>
    </>
  );
}

function Files({ files: f }: Answer) {
  return (
    <>
      {f.empty === '' ? <p className="rc-day-big">{f.head}</p> : <Quiet>{f.empty}</Quiet>}
      <ul className="rc-day-list">
        {f.rows.map((r) => (
          <li key={r.name}>
            <div className="rc-day-grow"><p>{r.name}</p>{r.error !== '' && <RawError words={r.tone === 'bad' ? 'The last build did not finish' : 'An earlier build did not finish'}>{r.error}</RawError>}</div>
            <span className="rc-day-state" data-tone={r.tone}>{r.state}</span>
            <span className="rc-day-quiet">{r.ago}</span>
          </li>
        ))}
      </ul>
      <Open board="module_settings">Settings</Open>
    </>
  );
}

const BODIES: Record<TodayId, (a: Answer) => ReactNode> = {
  'today-market': Market, 'today-calendar': Calendar, 'today-headlines': Headlines, 'today-earnings': Earnings, 'today-files': Files,
};
const ABOUT: Record<TodayId, string> = {
  'today-market': 'The S&P 500, the VIX, the US 10-year yield and MOVE, with their last 20 closes.',
  'today-calendar': "Today's releases: the highlight, the next two and the IPOs.",
  'today-headlines': 'The three newest headlines of the last 24 hours, read again every minute.',
  'today-earnings': 'Who reports today and on the next trading day: the names on your lists first, then by expected move.',
  'today-files': 'When each file of the builder was last written; one with a problem stands first.',
};

export function TodayPanel({ id, today, nowMs }: { id: TodayId; today: Today; nowMs: number }) {
  const panel = TODAY_PANELS.find((p) => p.id === id) as (typeof TODAY_PANELS)[number];
  const { answer, down } = today;
  return (
    <Panel
      title={panel.title}
      description={ABOUT[id]}
      honestScope="Read from what is stored; opening it asks no provider."
      footer={{ source: 'Welcome', asof: answer === null ? null : new Date(answer.now * 1000).toISOString(), nowMs, build: 'read live' }}
    >
      {answer !== null && <div className="rc-day-body">{BODIES[id](answer)}</div>}
      {answer === null && (down === null ? <SkeletonRows widths={['20%', '55%', '15%']} rows={4} /> : <Notice detail={down}>The dashboard did not answer.</Notice>)}
    </Panel>
  );
}
