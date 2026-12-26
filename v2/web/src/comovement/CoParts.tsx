/** The Co-movement screen's own drawings: the settings rows, a group's bars, the detail rail that is v1's card, and the
 * "About this data" fold (`ComovementScreen.tsx` says how they stand together). Every sentence comes from `data.ts` or
 * from the run's `head`. */
import { useEffect, useState, type ReactNode } from 'react';

import { Chip, SegmentedControl } from '../components';
import { V2_BOARDS } from '../components/boards';
import type { FilterMeta } from '../screener/filters';
import {
  barWidth, CATCH_TAIL, catchText, chipsOf, composition, joined, LOOSE_NOTE, looseText, marked, moveAgainst, moveText, nameLines, narrows, noiseText,
  optionText, plural, rText, segmentText, stability, tickAt, tightAbout, whyText,
  type Control, type FunnelRow, type Group, type Head, type Member, type Name, type Segment,
} from './data';
import type { FilterState } from '../screener/filters';

/** v1 shows this many names; the rest are under "show all N names". */
const FIRST_CHIPS = 18;

/* ── settings ──────────────────────────────────────────────────────────── */
/** A control's name with its (i), over the control; the text opens under the row (`InfoLine`). */
export function Labelled({ control, open, onInfo, children }: { control: Control; open: boolean; onInfo: (key: string | null) => void; children: ReactNode }) {
  return (
    <div className="rc-filter-ctrl" data-rc={`co-${control.key}`}>
      <div className="rc-filter-lbl">
        <span className="rc-filter-label">{control.label}</span>
        <button type="button" className="rc-filter-info" aria-label={`About ${control.label}`} aria-expanded={open} onClick={() => onInfo(open ? null : control.key)}>
          i
        </button>
      </div>
      {children}
    </div>
  );
}

export function InfoLine({ control }: { control: Control | undefined }) {
  if (control === undefined) return null;
  return (
    <p className="rc-filter-about" role="note">
      {control.info}
      {control.now !== null && <strong> {control.now}</strong>}
    </p>
  );
}

/** One of the four settings as v1's segmented row; `busy` greys every choice while another setting is computed. */
export function SettingControl({ control, busy, onPick }: { control: Control; busy: string | null; onPick: (value: string) => void }) {
  const options = control.options ?? [];
  const of = (text: string) => options.find((o) => optionText(o) === text);
  const selected = options.find((o) => o.value === control.selected);
  return (
    <SegmentedControl
      label={control.label}
      options={options.map(optionText)}
      selected={selected === undefined ? '' : optionText(selected)}
      off={Object.fromEntries(options.filter((o) => o.disabled || busy !== null).map((o) => [optionText(o), o.disabled ? (o.title ?? 'Not available with these settings') : (busy as string)]))}
      titles={Object.fromEntries(options.filter((o) => o.title !== null).map((o) => [optionText(o), o.title as string]))}
      onSelect={(text) => {
        const option = of(text);
        if (option !== undefined && option.value !== control.selected) onPick(option.value);
      }}
    />
  );
}

/** What a press is doing, with the time since it: the job may stand behind another one in the queue. */
export function Computing({ words, status, since }: { words: string; status: string; since: number }) {
  const [now, setNow] = useState(since);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <p className="rc-co-strip" role="status" data-rc="co-computing">
      <strong>{words}</strong> {`· ${status} · ${Math.max(0, Math.round((now - since) / 1000))} s. The groups below are the last setting's.`}
    </p>
  );
}

/* ── a group's bars ────────────────────────────────────────────────────── */
export function MixBar({ segments }: { segments: readonly Segment[] }) {
  return (
    <span className="rc-co-mix" role="img" aria-label={segments.map(segmentText).join(', ')}>
      {segments.map((s) => (
        <span key={s.key} data-seg={s.key} style={{ flexGrow: s.n }} title={s.title} />
      ))}
    </span>
  );
}

/** The tick is the noise level of a board with the market removed; raw returns have none, as on v1's card. */
export function TightBar({ group, residual }: { group: Group; residual: boolean }) {
  const tick = residual ? group.noise : null;
  const noise = tick === null ? '' : `, noise level ${tick.toFixed(2)}`;
  return (
    <span className="rc-co-tight" role="img" aria-label={`Correlation ${rText(group)} on a 0 to 1 scale${noise}`}>
      <i style={{ width: `${barWidth(group.mean)}%` }} />
      {tick !== null && <s style={{ left: `${tickAt(tick)}%` }} />}
    </span>
  );
}

/* ── the rail ──────────────────────────────────────────────────────────── */
export type RailProps = {
  head: Head;
  filters: FilterState;
  pass: ((row: Name) => boolean) | null;
  only: boolean;
  themes: FilterMeta['themes'];
  now: Date;
  /** The name picked in Find: ringed, and shown even when it stands past the first ones. */
  found: string | null;
  onIndustry: (row: Name) => void;
};

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rc-rail-section" data-rc="rail-section" aria-label={title}>
      <h3 className="rc-rail-label">{title}</h3>
      {children}
    </section>
  );
}

function Composition({ segments, onIndustry }: { segments: readonly Segment[]; onIndustry: (row: Name) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const shown = segments.find((s) => s.key === open);
  return (
    <Section title="Composition">
      <MixBar segments={segments} />
      <div className="rc-co-segs">
        {segments.map((s) => (
          <button type="button" key={s.key} className="rc-co-seg" data-seg={s.key} aria-expanded={open === s.key} onClick={() => setOpen(open === s.key ? null : s.key)}>
            {segmentText(s)}
          </button>
        ))}
      </div>
      {shown !== undefined && (
        <div className="rc-co-names" data-rc="co-names">
          <h4>{shown.title}</h4>
          {shown.industries.map((i) => (
            <div key={i.name}>
              <p>
                <span>{`${i.name} · ${i.rows.length}`}</span>
                {i.pick && (
                  <button type="button" className="rc-button" onClick={() => onIndustry(i.rows[0])}>
                    Filter to this industry
                  </button>
                )}
              </p>
              <ul>
                {i.rows.map((r) => (
                  <li key={r.ticker}>
                    <b>{r.ticker}</b> {r.name}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </Section>
  );
}

/** The names of a group (`group` null: the last row's), in the colours of its composition (`segments`, of the whole group). Pointing at one, or stopping on it with Tab, says who it is. */
function Members({ members, segments, group, rail }: { members: ReadonlyArray<Member & { dim: boolean }>; segments: readonly Segment[]; group: Group | null; rail: RailProps }) {
  const [all, setAll] = useState(false);
  const [about, setAbout] = useState<string | null>(null);
  const { head, filters, themes, now, found } = rail;
  const residual = head.setting.benchmark !== 'off' && head.applied;
  const segment = new Map(segments.flatMap((s) => s.industries.flatMap((i) => i.rows.map((r) => [r.ticker, s.key] as const))));
  const whole = all || members.slice(FIRST_CHIPS).some((m) => m.row.ticker === found);
  const shown = whole ? members : members.slice(0, FIRST_CHIPS);
  const told = shown.find((m) => m.row.ticker === about);
  return (
    <>
      <div className="rc-co-chips" data-rc="co-chips">
        {shown.map((m) => {
          const lines = nameLines(m, themes, now);
          return (
            <button
              type="button"
              key={m.row.ticker}
              className="rc-co-chip"
              data-seg={segment.get(m.row.ticker)}
              data-dim={m.dim}
              data-joined={group !== null && joined(m, group, residual)}
              data-found={m.row.ticker === found}
              title={lines.join('\n')}
              aria-label={`${m.row.ticker}, ${m.row.name}`}
              onFocus={() => setAbout(m.row.ticker)}
              onBlur={() => setAbout(null)}
            >
              {m.row.ticker}
              {group !== null && marked(m.row, filters, now) && <span className="rc-co-dot" aria-label="earnings in the chosen week" role="img" />}
            </button>
          );
        })}
      </div>
      {!whole && members.length > FIRST_CHIPS && (
        <button type="button" className="rc-button" onClick={() => setAll(true)}>
          {`show all ${members.length} ${group === null ? 'members' : 'names'}`}
        </button>
      )}
      {told !== undefined && (
        <p className="rc-co-about" role="status" data-rc="co-name">
          {nameLines(told, themes, now).map((line) => (
            <span key={line}>{line}</span>
          ))}
        </p>
      )}
    </>
  );
}

/** v1's card for one group, in the rail and in v1's order. Mount it with `key={group.id}`. */
export function GroupRail({ group, ...rail }: RailProps & { group: Group }) {
  const { head, pass, only, filters } = rail;
  const residual = head.setting.benchmark !== 'off' && head.applied;
  const members = chipsOf(group, pass, only && pass !== null);
  const segments = composition(group.members);
  const matched = pass === null ? null : group.members.filter((m) => pass(m.row)).length;
  const s = stability(group.persist, head.lock_reason !== null);
  const about = tightAbout(group, head);
  const catchAll = residual && group.catchPct !== null;
  return (
    <div className="rc-co-rail" data-rc="co-rail">
      <p>
        {plural(group.members.length, 'name')}
        {matched !== null && ` · ${matched} of ${group.members.length} match filters`}
      </p>
      <p className="rc-co-quiet">{whyText(group.label)}</p>
      <Composition segments={segments} onIndustry={rail.onIndustry} />
      <Section title="Tightness">
        <p className="rc-co-r">
          <strong>{rText(group)}</strong> <span>0</span> <TightBar group={group} residual={residual} /> <span>1</span>
        </p>
        <p className="rc-co-quiet">{noiseText(group, residual)}</p>
        {about !== null && <p className="rc-co-quiet">{about}</p>}
      </Section>
      {catchAll && (
        <Section title="Catch-all">
          <p>{catchText(group) + CATCH_TAIL}</p>
        </Section>
      )}
      {residual && (
        <Section title="Stability">
          {s.badge !== null && <p><Chip label={s.badge} tone={s.tone} /></p>}
          <p className="rc-co-quiet">{s.text}</p>
        </Section>
      )}
      {group.last !== null && (
        <Section title={`Last ${head.setting.horizon}d`}>
          <p>
            <span className="rc-td-tone" data-tone={group.last >= 0 ? 'pos' : 'neg'}>{moveText(group.last)}</span> {moveAgainst(head)}
          </p>
        </Section>
      )}
      <Section title="Names">
        <Members members={members} segments={segments} group={group} rail={rail} />
        <p className="rc-co-quiet">
          {[...(catchAll ? [] : ['Dashed = joined since a quarter ago']), ...(filters.earn !== 'any' ? ['amber dot = earnings in the chosen week'] : [])].join(' · ')}
        </p>
        {narrows(filters) && <p className="rc-co-quiet">Numbers are for the whole group</p>}
      </Section>
    </div>
  );
}

/** The last row's rail: the names that share no move, which v1 keeps on the board as one card. */
export function LooseRail({ members, ...rail }: RailProps & { members: readonly Member[] }) {
  return (
    <div className="rc-co-rail" data-rc="co-rail">
      <p>{looseText(members.length, rail.head.etf_used)}</p>
      <p className="rc-co-quiet">{LOOSE_NOTE}</p>
      <Section title="Names">
        <Members members={members.map((m) => ({ ...m, dim: false }))} segments={composition(members)} group={null} rail={rail} />
      </Section>
    </div>
  );
}

/* ── the fold ──────────────────────────────────────────────────────────── */
/** A row's words; a note ends in a link to the screen where its cause stands. */
function FunnelLabel({ row }: { row: FunnelRow }) {
  const to = V2_BOARDS.find((board) => board.key === row.link?.tab);
  const words = row.link?.label ?? '';
  if (to === undefined || words === '' || !row.label.endsWith(words)) return <span>{row.label}</span>;
  return (
    <span>
      {row.label.slice(0, -words.length)}
      <a href={to.href}>{words}</a>
    </span>
  );
}

export function AboutData({ head, open, onToggle }: { head: Head; open: boolean; onToggle: (open: boolean) => void }) {
  return (
    <details className="rc-co-fold" data-rc="co-about" open={open} onToggle={(e) => onToggle(e.currentTarget.open)}>
      <summary>About this data</summary>
      <p>{head.help}</p>
      {head.about.map((block) => (
        <section key={block.key} data-rc={`co-about-${block.key}`}>
          <h3>{block.title}</h3>
          {block.text !== null && <p>{block.text}</p>}
          {block.funnel !== undefined && (
            <ul>
              {block.funnel.map((row) => (
                <li key={row.label} data-kind={row.kind}>
                  <FunnelLabel row={row} /> <b>{row.n.toLocaleString('en-US').replace('-', '−')}</b>
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </details>
  );
}

