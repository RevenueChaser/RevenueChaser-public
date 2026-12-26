import { describe, expect, it } from 'vitest';

import type { TableBody } from '../board/envelope';
import {
  ALL_GOOD_TEXT,
  auditLines,
  LOADING_TEXT,
  NO_FILTER_MATCH_TEXT,
  NO_MATCH_TEXT,
  NO_TURN_TEXT,
  PRE_V6_TEXT,
  didNotLoadText,
  fundFooter,
  geoMark,
  leapsLine,
  mergerDay,
  money,
  noDataText,
  poolButton,
  preV6,
  problems,
  provenance,
  scanTiles,
  summaryProse,
} from './fund';
import { FUND_DATA } from './fundSelect';
import { selectScreener } from './select';

/** Fundamentals plan step 5: v1's texts (`module_fundamentals/report.py`, `core/reporting_common.py`,
 * `core/scan_quality.py`), copied here by hand so a drift in the port is red. */
const NOW = Date.parse('2026-12-10T09:00:00Z');

describe('states (W18): each sentence is v1\'s', () => {
  it('loading, no match, empty filter, no turnaround list, pre-v6', () => {
    expect(LOADING_TEXT).toBe('Loading the scan…');
    expect(NO_MATCH_TEXT).toBe('No names matched the rules.');
    expect(NO_FILTER_MATCH_TEXT).toBe('No names match the current filters.');
    expect(NO_TURN_TEXT).toBe('No turnaround list yet: run a Fetch.');
    expect(PRE_V6_TEXT).toBe('Scored before v6 (data-health gates and the rule toggles). Run a Fetch to rescore.');
  });

  it('did not load: v1\'s line without "Press Refresh."', () => {
    expect(didNotLoadText('door answered 503')).toBe('The scan did not load (door answered 503).');
  });

  it('no data: the message, then the hint unless the message already says what to do', () => {
    expect(noDataText({ no_data: false })).toBeNull();
    expect(noDataText({ no_data: true, no_data_reason: 'no_scan_stored', no_data_message: 'No stored scan yet.' })).toBe(
      'No stored scan yet.',
    );
    expect(noDataText({ no_data: true, no_data_reason: 'all_failed', no_data_message: 'No data: x.' })).toBe(
      'No data: x. Run Fetch again once the price source is reachable; the demo fixture is not shown for real runs.',
    );
  });

  it('pre-v6 only when the head names another selection version', () => {
    expect(preV6(null)).toBe(false);
    expect(preV6({ selection_version: '17' })).toBe(false);
    expect(preV6({ selection_version: '5' })).toBe(true);
    expect(preV6({ selection_version: '18', scorer_version: '18' })).toBe(false);
    expect(preV6({ selection_version: '17', scorer_version: '18' })).toBe(true);
  });

  it('the pool button', () => {
    expect(poolButton(false, 92)).toBe('Show the pool (92)');
    expect(poolButton(true, 92)).toBe('Hide the pool (92)');
  });
});

describe('SCAN (W2) and problems first (W3)', () => {
  it('two tiles in v1 order; a missing value is "—"', () => {
    expect(scanTiles({ universe_total: 4210, distorted_count: 3 }).map((t) => [t.label, t.value, t.comparison])).toEqual([
      ['Universe', '4210', 'US-listed · all caps'],
      ['DISTORTED', '3', 'manual review'],
    ]);
    expect(scanTiles(null).map((t) => t.value)).toEqual(['—', '—']);
  });

  it('a clean run has no problem line', () => {
    expect(problems({ summary: {}, data_quality: { non_usd_measured: 12 } })).toEqual([]);
    expect(ALL_GOOD_TEXT).not.toBe('');
  });

  it('each problem in v1 words and order', () => {
    const lines = problems({
      provider_health: { provider: 'yfinance', calls: 10, failed: 2, failures: [{ endpoint: 'quote', status: 429 }] },
      summary: { stale_ohlc: 1200, spy_stale: true, spy_missing: true, ifrs_quality_unjudged: 4, top_n: 555 },
      data_quality: { no_cik: 2, dropped: { non_usd_currency: 1 }, non_usd_units: ['EUR'] },
    });
    expect(lines).toEqual([
      'Data incomplete. 2 of 10 Yahoo Finance calls failed (e.g. quote: 429). This board may be missing rows — run Fetch again later.',
      'Prices store behind (no bar of the latest session; last stored bars used): 1,200 tickers + SPY.',
      'Quality not judged for 4 IFRS filers (a Quality input, usually debt, is not read).',
      'SPY has no bar of the latest session: the 6-month RS rule is unknown, so no name passes Momentum on this Fetch.',
      'No corporate-event check of the 555 shown: 2 with no CIK (a card without an amber event line is not proven event-free for these).',
      '1 name reports in a currency other than USD and could not be scored (EUR).',
    ]);
  });

  it('the summary prose for the fold', () => {
    expect(
      summaryProse({
        summary: { regime: 'RISK-ON', spy_price: 612.3, spy_sma200: 580.1, filtered_universe: 2100, passing: { rule_of_40: 300 }, top_n: 555, distorted_count: 3 },
      }),
    ).toBe(
      'Regime RISK-ON (SPY 612 > 200DMA 580) — momentum in its favor. 2,100 stocks in the filtered universe; 300 pass the ' +
        'Rule of 40. Layer 1: three quality-growth methods (Rule of 40 / Quality / Momentum) filter. Layer 2: survivors ' +
        'ranked by rules passed, then Rule of 40; DISTORTED last at an equal count. Strongest 555 names. [DISTORTED] 3.',
    );
    const zero = '0 names report in a currency other than USD and could not be scored.';
    expect(summaryProse({ data_quality: { non_usd_measured: 12 } })).toContain(zero);
    expect(summaryProse({ data_quality: { non_usd_measured: 12, dropped: { non_usd_currency: 1 } } })).not.toContain('currency');
    expect(summaryProse({ data_quality: {} })).not.toContain('currency');
  });
});

describe('footer (W19, avo D6 = A)', () => {
  it('the provenance line: the identity spine and its caps, as v1; the old store without one (SH10, FU2)', () => {
    const run = { universe_refreshed_by: 'Fundamentals', universe_generated_at: '2026-12-22T10:33:05+00:00', universe_partial: true };
    const spine = { built_at: '2026-12-23 04:10 UTC', source_as_of: '2026-12-22', market_caps: true };
    const names = 'Universe: identity spine (SEC company tickers, OpenFIGI, Compustat, index fund files)';
    expect(provenance({ ...run, universe_spine: spine })).toBe(
      `${names} · SEC file of 2026-12-22 · built 2026-12-23 04:10 UTC · market caps refreshed by Fundamentals Dec 22, 2026 10:33 UTC · market caps partly stale`,
    );
    expect(provenance({ universe_spine: { ...spine, built_at: null, market_caps: false } })).toBe(`${names} · SEC file of 2026-12-22 · market caps: none loaded yet`);
    expect(provenance(run)).toBe('Universe refreshed by Fundamentals · Dec 22, 2026 10:33 UTC · partial fetch');
    expect(provenance({})).toBeNull();
  });

  it('N of C names · source · as of <date> · <age in days> · build <8> · disclaimer', () => {
    const line = fundFooter({ shown: 40, total: 555, head: { statements_source: 'layer' }, asof: '2026-12-08', nowMs: NOW, runId: '64a92a3992bbff' });
    expect(line).toBe(
      '40 of 555 names · Fundamentals: SEC company facts (10-K + 10-Q), the fundamentals layer · as of 8 Dec · 2 days ago · build 64a92a39 · For information only, not financial advice.',
    );
  });

  it('EDGAR source, one day, another year, unknown date', () => {
    expect(fundFooter({ shown: 1, total: 1, head: null, asof: '2026-12-09', nowMs: NOW, runId: 'abc' })).toBe(
      '1 of 1 names · Fundamentals: SEC EDGAR (10-K + 10-Q) · as of 9 Dec · 1 day ago · build abc · For information only, not financial advice.',
    );
    expect(fundFooter({ shown: 1, total: 1, head: null, asof: '2025-12-31', nowMs: NOW, runId: 'abc' })).toContain('as of 31 Dec 2025 · 344 days ago');
    expect(fundFooter({ shown: 1, total: 1, head: null, asof: null, nowMs: NOW, runId: 'abc' })).toContain('as of unknown · build abc');
  });

  it('the Long-term rail says what the LEAPS part rests on', () => {
    expect(leapsLine({ l_net: 12500, l_sessions: 12 })).toBe('12,500 more far calls than puts opened, over 12 sessions.');
    expect(leapsLine({ l_net: -5, l_sessions: 6 })).toBe('5 more far puts than calls opened, over 6 sessions.');
    expect(leapsLine({ l_net: 0, l_sessions: 6 })).toBe('As many far calls as far puts opened, over 6 sessions.');
    expect(leapsLine({})).toContain('No reading');
    expect([mergerDay({ merger_filed: '2026-11-16' }, NOW), mergerDay({ merger_filed: '2025-12-31' }, NOW), mergerDay({}, NOW)]).toEqual(['16 Nov', '31 Dec 2025', null]);
  });

  it('the Long-term tab (#61) counts the ranked names and says each source its own day', () => {
    const head = { long_term_summary: { ranked: 1735 }, long_term_dates: 'Statements build 25 Dec 2026 · Prices 23 Dec 2026' };
    expect(fundFooter({ from: 'long_term', shown: 200, total: 200, head, asof: '2026-12-23', nowMs: NOW, runId: '64a92a3992bbff' })).toBe(
      '200 of 1,735 ranked names · Statements build 25 Dec 2026 · Prices 23 Dec 2026 · build 64a92a39 · For information only, not financial advice.',
    );
    expect(fundFooter({ from: 'long_term', shown: 200, total: 200, head: null, asof: null, nowMs: NOW, runId: '64a92a3992bbff' })).toBe(
      '200 names shown · build 64a92a39 · For information only, not financial advice.',      // the head part is not there yet
    );
  });
});

describe('countries (W12): v1 money and marks', () => {
  it("each row's own currency symbol", () => {
    expect(money('CAD', 1.5e9)).toBe('C$1.50B');
    expect(money('HKD', -2.5e6)).toBe('-HK$2.5M');
    expect(money('CHF', 900)).toBe('CHF 900');
    expect(money('USD', null)).toBe('—');
  });

  it('agree / near / far / not compared', () => {
    expect(geoMark({ kind: 'agree', diff: 0.012 })).toEqual({ text: '✓ 1.2%', kind: 'agree' });
    expect(geoMark({ kind: 'differ', diff: 0.08 })).toEqual({ text: '+8.0%', kind: 'near' });
    expect(geoMark({ kind: 'differ', diff: -0.3 })).toEqual({ text: '-30.0%', kind: 'far' });
    expect(geoMark({ kind: 'region' })).toEqual({ text: 'region', kind: 'nc' });
  });
});

describe('select: Turnaround pool (W16) and DISTORTED / OLD YEAR marks (W17)', () => {
  const env = {
    layout: {
      layout_version: 1 as const,
      title: 'F',
      scope: '',
      source: '',
      panels: [
        { id: 'quality-growth', title: 'Q', description: '', honestScope: '', body: {
          kind: 'table' as const, rows: [], rowsFrom: 'rows',
          columns: [{ key: 'ticker', label: 'Ticker', kind: 'text' as const }, { key: 'period', label: 'Period', kind: 'text' as const },
            { key: 'rev_growth_ttm', label: 'Growth', kind: 'percent' as const }] } },
        { id: 'turnaround', title: 'T', description: '', honestScope: '', body: {
          kind: 'table' as const, rows: [], rowsFrom: 'turnaround',
          columns: [{ key: 'ticker', label: 'Ticker', kind: 'text' as const }, { key: 'status', label: 'Status', kind: 'text' as const }] } },
      ],
    },
    data: {
      rows: [{ ticker: 'AAA', period: 'FY2018', rev_growth_ttm: 0.5, distorted: true, old_period: true, sector: 'Tech', price: 9 }, { ticker: 'BBB' }],
      turnaround: [{ ticker: 'TTT' }],
      turnaround_pool: [{ ticker: 'PPP', reasons: ['oneoff', 'base'] }],
    },
  };
  const view = selectScreener(env, NOW, FUND_DATA)!;
  const main = view.panels[0].body as TableBody;

  it('marks the cell and stars the header', () => {
    expect(main.rows[0].partial).toEqual(['rev_growth_ttm', 'period']);
    expect(main.rows[1].partial).toBeUndefined();
    expect(main.columns.map((c) => c.label)).toEqual(['Ticker', 'Period *', 'Growth *']);
  });

  it('pool rows are muted, "Pool" with the reasons as the second line', () => {
    const [p] = view.pools.turnaround;
    expect(p.muted).toBe(true);
    expect(p.cells.status).toBe('Pool');
    expect(p.cells._reasons).toBe('one-off, growth base');
    expect((view.panels[1].body as TableBody).rows[0].cells.status).toBe('Selected');
  });

  it('the rail keeps only the keys it reads', () => {
    // rev_growth_ttm is a rail key now: the Rules tab's growth slider reads it; price is not.
    expect(view.rails['quality-growth'].AAA).toEqual({ ticker: 'AAA', period: 'FY2018', rev_growth_ttm: 0.5, distorted: true, old_period: true, sector: 'Tech' });
  });
});

describe('audit events (W14)', () => {
  it('an event with no date prints none, as v1 `rcEsc(e.date)`, never "undefined"', () => {
    expect(auditLines({ audit: [{ kind: 'late_filing', form: 'NT 10-K' }] }).events).toEqual([' NT 10-K']);
  });
});
