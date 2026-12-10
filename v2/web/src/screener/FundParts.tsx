/** Fundamentals' parts around the table (plan step 5): the SCAN panel (W2), problems first (W3), the "About these
 * figures" fold (W4), the detail rail's fixed sections (W14, W15) and the footer line (W19). Texts: `fund.ts`. */
import { useState, type ReactNode } from 'react';

import type { ColumnSpec, PriceCell, Row } from '../board/envelope';
import { Banner, Chip, PriceStack, Tile } from '../components';
import {
  ALL_GOOD_TEXT,
  AUDIT_TITLE,
  COUNTRIES_NOTE,
  DISCLAIMER,
  PRICE_LINE,
  RAIL_SECTIONS,
  RULE_LINES,
  SUB_LINE,
  WEAK_TITLE,
  auditLines,
  countriesSub,
  countrySummary,
  eventLine,
  fmtVal,
  funnelRows,
  geoMark,
  geoTip,
  helpText,
  money,
  problems,
  provenance,
  qualityAsOf,
  regime,
  ruleMark,
  scanTiles,
  statementsLine,
  summaryProse,
} from './fund';
import { cellTone, COMMODITY, COMMODITY_TITLE, gateChip, GATES, gateVerdict, move, periodAge } from './select';

type Obj = Record<string, unknown>;
type Rule = { label?: unknown; threshold?: unknown; actual?: unknown; unit?: unknown; passed?: boolean | null };
type Gate = { name?: unknown; passed?: boolean; score?: unknown; rules?: Rule[] };

/** The SCAN panel: the regime chip in the header, v1's two tiles, then the problems or one "all good" line. */
export function ScanPanel({ head }: { head: Obj | null }) {
  const r = regime(head?.regime ?? (head?.summary as Obj | undefined)?.regime);
  const lines = problems(head);
  return (
    <section className="rc-panel" data-rc="scan" aria-label="Scan">
      <header className="rc-panel-head">
        <span className="rc-panel-tick" data-tone={lines.length ? 'amber' : 'neutral'} aria-hidden="true" />
        <h2 className="rc-panel-title">SCAN</h2>
        <span className="rc-panel-spacer" />
        <Chip label="Regime" value={r.label} tone={r.tone} />
      </header>
      <div className="rc-panel-body">
        <div className="rc-tile-strip">
          {scanTiles(head).map((t) => (
            <Tile key={t.label} label={t.label} value={t.value} comparison={t.comparison} />
          ))}
        </div>
        {head !== null &&
          (lines.length ? lines.map((line) => <Banner key={line}>{line}</Banner>) : <p data-rc="all-good">{ALL_GOOD_TEXT}</p>)}
      </div>
    </section>
  );
}

/** One closed fold at the bottom: sub-line, provenance, summary, country line, funnel, help, sources, disclaimer. */
export function AboutFold({ head }: { head: Obj | null }) {
  const prov = provenance(head);
  const geo = countrySummary(head);
  const funnel = funnelRows(head?.funnel_steps);
  return (
    <details className="rc-about" data-rc="about">
      <summary>About these figures</summary>
      <p>{SUB_LINE}</p>
      {prov && <p>{prov}</p>}
      <p>{summaryProse(head)}</p>
      {geo && <p>{geo}</p>}
      {funnel.length > 0 && (
        <ul data-rc="funnel">
          {funnel.map((f, i) => (
            <li key={i}>
              {f.label} {f.count}
              {f.note && ` · ${f.note}`}
              {f.names && ` — ${f.names}`}
            </li>
          ))}
        </ul>
      )}
      <p>{helpText(head)}</p>
      <p>{PRICE_LINE}</p>
      <p>{DISCLAIMER}</p>
    </details>
  );
}

const TONE = { PASS: 'pos', FAIL: 'neg', UNKNOWN: 'amber' } as const;

/** One gate: the window's verdict word, score and period, then three rules and "Show all rules" (avo D5 = B). */
function GateBlock({ gate, period }: { gate: Gate; period: string }) {
  const [all, setAll] = useState(false);
  const rules = gate.rules ?? [];
  const verdict = gateVerdict(gate);
  return (
    <div className="rc-rail-item" data-rc="gate">
      <span className="rc-rail-label">{String(gate.name ?? '')}</span>
      <span>
        <Chip label={verdict} tone={TONE[verdict]} /> {String(gate.score ?? '')}
        {period && ` · ${period}`}
      </span>
      {(all ? rules : rules.slice(0, RULE_LINES)).map((r, i) => (
        <span className="rc-rule" data-rc="rule" key={i}>
          {ruleMark(r.passed)} {String(r.label ?? '')} · {String(r.threshold ?? '')} · {fmtVal(r.unit, r.actual)}
        </span>
      ))}
      {!all && rules.length > RULE_LINES && (
        <button type="button" className="rc-button" onClick={() => setAll(true)}>
          Show all rules
        </button>
      )}
    </div>
  );
}

function Countries({ g }: { g: Obj }) {
  const unit = typeof g.unit === 'string' ? g.unit : 'USD';
  const rows = Array.isArray(g.rows) ? (g.rows as Obj[]) : [];
  return (
    <>
      <p>{countriesSub(g)}</p>
      <table className="rc-geo">
        <thead>
          <tr>
            <th>Area</th>
            <th>Annual report</th>
            <th>Compustat</th>
            <th>Difference</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const mark = geoMark(r);
            return (
              <tr key={i}>
                <td title={String(r.member ?? '')}>{String(r.label ?? '')}</td>
                <td>{money(unit, r.value)}</td>
                <td>{r.compustat === null || r.compustat === undefined ? '—' : money(unit, r.compustat)}</td>
                <td data-kind={mark.kind} title={geoTip(r)}>
                  {mark.text}
                  {r.weak ? <span title={WEAK_TITLE}> weak</span> : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p>{COUNTRIES_NOTE}</p>
    </>
  );
}

/** The rail's five sections, always in one order; an empty one shows "—" (W14). `row` is the payload row (or
 * null), `countries` its `fund-countries` entry. */
export function RailSections({ row, countries, nowMs }: { row: Obj | null; countries: Obj | null; nowMs: number }) {
  const c: Obj = row ?? {};
  const gates = (c.gates ?? {}) as Record<string, Gate | undefined>;
  const period = qualityAsOf(c) || String(c.period ?? '');
  const gateList = GATES.map((k) => gates[k]).filter((g): g is Gate => g !== undefined);
  const age = periodAge(c, nowMs);
  const periodLines = [c.period ? `${String(c.period)}${age ? ` · ${age}` : ''}` : null, statementsLine(c)].filter(Boolean);
  const audit = auditLines(c);
  const event = eventLine(c);
  const badges = [
    ...(c.sector ? [String(c.sector)] : []),
    ...(Array.isArray(c.index) ? c.index.map(String) : []),
    ...(c.distorted ? ['DISTORTED'] : []),
    ...(c.old_period ? ['OLD YEAR'] : []),
  ];
  const body: Record<(typeof RAIL_SECTIONS)[number], ReactNode> = {
    // Keyed by the row's ticker: another row's gates start with three rules again, never with this one's "all" (D5).
    Gates: gateList.length ? <>{gateList.map((g, i) => <GateBlock key={`${String(c.ticker ?? '')}:${i}`} gate={g} period={period} />)}</> : null,
    'Period and statements': periodLines.length ? <>{periodLines.map((l) => <p key={l}>{l}</p>)}</> : null,
    Countries: countries && Array.isArray(countries.rows) && countries.rows.length ? <Countries g={countries} /> : null,
    'Events and audit':
      event || audit.badges.length ? (
        <>
          {event && <p>{event}</p>}
          {audit.badges.map((b) => (
            <Chip key={b} label={b} tone="amber" title={AUDIT_TITLE} />
          ))}
          {audit.events.map((e, i) => (
            <p key={i}>{e}</p>
          ))}
        </>
      ) : null,
    Badges: badges.length ? <>{badges.map((b) => <Chip key={b} label={b} tone={b === 'DISTORTED' || b === 'OLD YEAR' ? 'amber' : 'neutral'} />)}</> : null,
  };
  return (
    <>
      {RAIL_SECTIONS.map((title) => (
        <section className="rc-rail-section" data-rc="rail-section" key={title} aria-label={title}>
          <h3 className="rc-rail-label">{title}</h3>
          {body[title] ?? <p>—</p>}
        </section>
      ))}
    </>
  );
}

/** The screener's own cells (`DataTable`'s `renderCell`): W10's gate chips, W16's commodity badge on the Sector cell
 * and its negative FY0 EBIT margin; undefined leaves the text. The same rules as Android's `RowCardView`. */
export function screenerCell(column: ColumnSpec, row: Row, text: string): ReactNode | undefined {
  const raw = row.cells[column.key];
  if (column.kind === 'price' && typeof raw === 'object' && raw !== null)
    return <PriceStack cell={raw as PriceCell} symbol={column.symbol ?? ''} precision={column.precision} move={move} />;
  const chip = gateChip(column, row);
  if (chip !== null) return <Chip label={chip.label} tone={chip.tone} />;
  if (column.key === 'sector' && row.cells.commodity === COMMODITY)
    return (
      <>
        {text} <Chip label={COMMODITY} tone="amber" title={COMMODITY_TITLE} />
      </>
    );
  const tone = cellTone(column, row);
  if (tone !== null)
    return (
      <span className="rc-td-tone" data-tone={tone}>
        {text}
      </span>
    );
  return undefined;
}
