/** The parts every screener board's kit draws the same way: the SCAN strip (W2, W3), the funnel's list in the fold
 * (W4), one gate of the detail rail and the rail's fixed sections (W14, W15). The words come from the board's kit. */
import { useState, type ReactNode } from 'react';

import { plainDays } from '../format/format';

import type { Tone } from '../board/envelope';
import { Banner, Chip } from '../components';
import { ALL_GOOD_TEXT, funnelRows, RULE_LINES, type ScanTile } from './scan';

/** `RISK-ON` as `Risk-on`, `PASS` as `Pass`: a code word is drawn as a word. */
const word = (code: string) => (/^[A-Z][A-Z-]+$/.test(code) ? code.charAt(0) + code.slice(1).toLowerCase() : code);

/** The SCAN strip (avo 10 Dec 2026: "more compact for upper panels, similar to Fincept"): one thin line, title,
 * the board's counts in v1's order, the regime chip, then the problems as one note at the line's end (opens to every
 * banner) or the one "all good" line (W2, W3). A count's v1 comparison text is its title. */
export function ScanStrip({ tiles, regime, lines, ready }: {
  tiles: readonly ScanTile[];
  /** Absent on a board that shows no market regime. */
  regime?: { label: string; tone: Tone };
  lines: readonly string[];
  /** Whether the head part is in: without it nothing is known, so neither a problem nor "all good" is said. */
  ready: boolean;
}) {
  const more = lines.length > 1 ? ` +${lines.length - 1} more` : '';
  return (
    <section className="rc-scan-strip" data-rc="scan" aria-label="Scan">
      <span className="rc-panel-tick" data-tone={lines.length ? 'amber' : 'neutral'} aria-hidden="true" />
      <h2 className="rc-panel-title">Scan</h2>
      {tiles.map((t) => (
        <span key={t.label} className="rc-scan-item" data-rc="scan-item" title={t.comparison}>
          <span className="rc-scan-label">{t.label}</span> <span className="rc-scan-value">{t.value}</span>
        </span>
      ))}
      {regime !== undefined && <Chip label="Regime" value={word(regime.label)} tone={regime.tone} />}
      {ready &&
        (lines.length ? (
          <details className="rc-scan-note" data-rc="scan-notes">
            <summary title={lines[0]}>
              {lines[0]}
              {more}
            </summary>
            {lines.map((line) => (
              <Banner key={line}>{line}</Banner>
            ))}
          </details>
        ) : (
          <span className="rc-scan-note" data-rc="all-good">
            {ALL_GOOD_TEXT}
          </span>
        ))}
    </section>
  );
}

/** One threshold (avo 11 Dec 2026, "click to expand"): a line with its name and value; a click opens the track. */
export function SliderLine({ label, text, count, name, min, max, step, value, onChange, children }: {
  label: string;
  /** The value as the board writes it. */
  text: string;
  count?: { text: string; title: string };
  /** The track's name for a screen reader. */
  name: string;
  min: number;
  max: number;
  step: number;
  value: number;
  onChange: (value: number) => void;
  /** What stands under the track. */
  children?: ReactNode;
}) {
  return (
    <details className="rc-slider" data-rc="slider">
      <summary className="rc-slider-head">
        <span className="rc-slider-label">{label}</span>
        <span className="rc-slider-value" data-rc="slider-value">{text}</span>
        {count !== undefined && (
          <span className="rc-slider-count" data-rc="slider-count" title={count.title}>
            {count.text}
          </span>
        )}
      </summary>
      <input type="range" min={min} max={max} step={step} value={value} aria-label={name} onChange={(e) => onChange(Number(e.target.value))} />
      {children}
    </details>
  );
}

/** v1's funnel panel as a list: each step, its count, and the names it dropped; nothing for a run without one. */
export function FunnelList({ steps }: { steps: unknown }) {
  const funnel = funnelRows(steps);
  if (funnel.length === 0) return null;
  return (
    <ul data-rc="funnel">
      {funnel.map((f, i) => (
        <li key={i}>
          {f.label} {f.count}
          {f.note && ` · ${f.note}`}
          {f.names && ` — ${f.names}`}
        </li>
      ))}
    </ul>
  );
}

/** A rule line (`✓ label · threshold · figure`) in its three parts. The threshold is drawn only where the label does not
 * already say its number: "Gross margin ≥30%" needs no "≥ 30%" after it. */
export function ruleParts(text: string): { mark: string; label: string; threshold: string; actual: string } | null {
  const m = /^(\S) (.*) · (.*?) · (.*?)$/s.exec(text);
  if (m === null) return null;
  const numbers = (s: string) => (s.match(/\d+(\.\d+)?/g) ?? []).map(Number);
  const said = numbers(m[2]);
  return { mark: m[1], label: m[2], threshold: numbers(m[3]).every((n) => said.includes(n)) ? '' : m[3], actual: m[4] };
}
const MARK_TONE: Record<string, Tone> = { '✓': 'pos', '✗': 'neg', '?': 'amber' };

function RuleLine({ text }: { text: string }) {
  const p = ruleParts(text);
  if (p === null) return <span className="rc-rule" data-rc="rule">{text}</span>;
  return (
    <span className="rc-rule rc-rule-line" data-rc="rule" title={text}>
      <span className="rc-td-tone" data-tone={MARK_TONE[p.mark]}>{p.mark}</span>
      <span>
        {p.label}
        {p.threshold !== '' && <span className="rc-rule-threshold"> {p.threshold}</span>}
      </span>
      <span className="rc-rule-actual">{p.actual}</span>
    </span>
  );
}

/** One gate: its name, the window's verdict word and score, then three rule lines and "Show all rules" (avo D5 = B). */
export function GateBlock({ name, verdict, tone, score, rules }: {
  name: string;
  verdict: string;
  tone: Tone;
  /** What stands after the verdict: the score, and the period where the board has one. */
  score: string;
  rules: readonly string[];
}) {
  const [all, setAll] = useState(false);
  return (
    <div className="rc-rail-item" data-rc="gate">
      <span className="rc-gate-head">
        <span className="rc-gate-name">{name}</span> <Chip label={word(verdict)} tone={tone} /> <span className="rc-gate-score">{plainDays(score)}</span>
      </span>
      {(all ? rules : rules.slice(0, RULE_LINES)).map((text, i) => (
        <RuleLine key={i} text={text} />
      ))}
      {!all && rules.length > RULE_LINES && (
        <button type="button" className="rc-button" onClick={() => setAll(true)}>
          Show all rules
        </button>
      )}
    </div>
  );
}

/** The rail's sections, always in one order; an empty one keeps its place and shows "—" (W14). */
export function RailList<T extends string>({ titles, body }: { titles: readonly T[]; body: Record<T, ReactNode> }) {
  return (
    <>
      {titles.map((title) => (
        <section className="rc-rail-section" data-rc="rail-section" key={title} aria-label={title}>
          <h3 className="rc-rail-title">{title}</h3>
          {body[title] ?? <p>—</p>}
        </section>
      ))}
    </>
  );
}
