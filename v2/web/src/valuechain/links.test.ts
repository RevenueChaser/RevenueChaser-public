/** V5 (plan v7 G5): the TS port against v1's own functions, read out of `module_value_chain/report.py` at test
 * time and run on the same synthetic fixtures. No live data in the repo (plan step 9). */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

import {
  capForChart,
  chartOf,
  dropReverseDuplicates,
  dualRole,
  EVIDENCE_PAGE,
  focalRelation,
  fundText,
  fundTitle,
  missingReason,
  moreText,
  nodeLabel,
  rankLinks,
  sentence,
  shareText,
  snippetText,
  sourceLine,
  suspicious,
  type Link,
} from './links';

const REPORT = fileURLToPath(new URL('../../../../module_value_chain/report.py', import.meta.url));

/** The body of `function name(...) { ... }` in v1's page script, by brace count (v1's strings hold no braces). */
function v1Source(name: string): string {
  const text = readFileSync(REPORT, 'utf8');
  const start = text.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`v1 has no function ${name}`);
  let depth = 0;
  for (let i = text.indexOf('{', start); i < text.length; i++) {
    if (text[i] === '{') depth++;
    if (text[i] === '}' && --depth === 0) return text.slice(start, i + 1);
  }
  throw new Error(`unbalanced ${name}`);
}

type V1 = Record<string, (...args: unknown[]) => unknown>;
const v1: V1 = new Function(
  [
    'var SANKEY_MAX = 40; var NODE_LABEL_MAX = 18;',
    ...[
      'focalRelation', 'sentence', 'suspicious', 'hasShare', 'shareText', 'usd', 'fundText', 'fundTitle', 'snippetText',
      'rankLinks', 'capForChart', 'nodeLabel', 'dropReverseDuplicates',
    ].map(v1Source),
    'return { focalRelation, sentence, suspicious, hasShare, shareText, usd, fundText, fundTitle, snippetText, rankLinks, capForChart, nodeLabel, dropReverseDuplicates };',
  ].join('\n'),
)() as V1;

function link(p: Partial<Link> & Pick<Link, 'src' | 'dst'>): Link {
  return {
    dst_ticker: p.dst,
    relation: 'customer',
    snippet: '',
    share_pct: null,
    hop: 1,
    incoming: false,
    ...p,
  };
}

/** A hub: 200 suppliers naming FOC, 5 customers, some with a share; a reverse pair; a hop-2 link. */
function hub(): Link[] {
  const out: Link[] = [];
  for (let i = 0; i < 200; i++)
    out.push(link({ src: `S${i}`, dst: 'FOC', relation: 'customer', focal_relation: 'supplier', incoming: true, share_pct: i % 7 === 0 ? (i % 30) + 0.5 : null }));
  for (let i = 0; i < 5; i++) out.push(link({ src: 'FOC', dst: `C${i}`, relation: 'customer', share_pct: i === 2 ? 12 : null }));
  // C1's own filing names FOC as a customer: C1 is a supplier too, so it is on both sides (dual role).
  out.push(link({ src: 'C1', dst: 'FOC', relation: 'customer', focal_relation: 'supplier', incoming: true }));
  out.push(link({ src: 'C0', dst: 'Z9 Holdings, Inc.', dst_ticker: '', relation: 'supplier', hop: 2 }));
  return out;
}

const tricky: Link[] = [
  link({ src: 'A', dst: 'B', relation: 'supplier', snippet: 'Our customers include B', share_pct: 0 }),
  link({ src: 'B', dst: 'A', relation: 'customer', snippet: 'We purchase from A', incoming: true, focal_relation: 'supplier' }),
  link({ src: 'A', dst: '<script>x</script> Co., Ltd. and a very long name', relation: 'other' }),
  link({ src: 'A', dst: 'A', relation: 'customer' }),
  link({
    src: 'A',
    dst: 'Private Co',
    dst_ticker: '',
    relation: 'supplier',
    private_mark: { value_usd: 1.25e9, funds: 3, period_from: '2026-03-31', period_to: '2026-06-30', filed_last: '2026-08-01', issuer_names: 'PRIVATE CO LLC' },
  }),
];

describe('v1 parity (V5)', () => {
  it('ranks, drops reverse pairs and caps exactly as v1', () => {
    for (const links of [hub(), tricky, tricky.slice().reverse()]) {
      const ours = rankLinks(links);
      expect(ours).toEqual(v1.rankLinks(links));
      expect(dropReverseDuplicates(ours)).toEqual(v1.dropReverseDuplicates(ours));
      const deduped = dropReverseDuplicates(ours);
      expect(capForChart(deduped)).toEqual(v1.capForChart(deduped));
    }
  });

  it('writes every evidence string as v1', () => {
    for (const l of [...tricky, ...hub().slice(0, 30)]) {
      expect(sentence(l)).toBe(v1.sentence(l));
      expect(suspicious(l)).toBe(v1.suspicious(l));
      expect(shareText(l)).toBe(v1.shareText(l));
      expect(nodeLabel(l.dst)).toBe(v1.nodeLabel(l.dst));
      if (l.private_mark) {
        expect(fundText(l.private_mark)).toBe(v1.fundText(l.private_mark));
        expect(fundTitle(l.private_mark)).toBe(v1.fundTitle(l.private_mark));
      }
    }
    expect(nodeLabel(null)).toBe(v1.nodeLabel(null));
  });

  it('keeps the hub split v1 draws: the 4 customers left after the pair drop, suppliers fill the rest', () => {
    const { links, note } = chartOf(rankLinks(hub()));
    expect(links).toHaveLength(40);
    expect(links.filter((l) => (l.focal_relation || l.relation) === 'customer')).toHaveLength(4);
    expect(note).toBe(
      'Showing the 40 strongest of 207 links: the ones whose filing states a share, largest first, both directions kept. Every one is in the evidence list.',
    );
  });

  it('says why a row has no edge: the pair note or the cap note', () => {
    const ranked = rankLinks(hub());
    const drawn = new Set(chartOf(ranked).links);
    const pair = ranked.find((l) => l.src === 'FOC' && l.dst === 'C1') as Link;
    const capped = ranked.find((l) => l.src === 'S199') as Link;
    expect(missingReason(pair, ranked, drawn)).toBe('pair');
    expect(missingReason(capped, ranked, drawn)).toBe('cap');
    expect(missingReason(ranked[0], ranked, drawn)).toBeNull();
  });

  it('a small graph draws everything and says nothing', () => {
    const ranked = rankLinks([link({ src: 'A', dst: 'B' })]);
    expect(chartOf(ranked)).toEqual({ links: ranked, note: '' });
  });

  it('marks a company named on both sides, before the pair drop', () => {
    expect([...dualRole('FOC', rankLinks(hub()))]).toEqual(['C1']);
  });

  it('writes v1 provenance on the source line', () => {
    expect(sourceLine(link({ src: 'A', dst: 'B', source: 'profile' }), { form: '10-K', filed: '2026-02-06' })).toBe(
      'from the company profile (LLM reading) · source: 10-K, 2026-02-06',
    );
    expect(sourceLine(link({ src: 'A', dst: 'B', source: 'xbrl' }), undefined)).toBe("from the filing's XBRL · source: annual report, ");
    expect(sourceLine(link({ src: 'A', dst: 'B' }), undefined)).toBe('auto-extracted, unverified · source: annual report, ');
  });

  it('puts quotation marks around a quote only, as v1 (#2637)', () => {
    const shown = (source?: string) => link({ src: 'A', dst: 'B', snippet: 'words', source });
    expect(['profile', 'xbrl', 'compustat', undefined].map((s) => snippetText(shown(s)))).toEqual(['“words”', 'words', 'words', '“words”']);
    for (const s of ['profile', 'xbrl', 'compustat', undefined]) expect(snippetText(shown(s))).toBe(v1.snippetText(shown(s)));
  });

  it('never says the filing names a customer that Compustat states (#1863)', () => {
    const l = link({ src: 'ACME', dst: 'US government', dst_ticker: '', source: 'compustat', share_pct: 30 });
    expect(sentence(l)).toBe('US government is a customer of ACME');
    expect(sentence(l)).toBe(v1.sentence(l));
    expect(sourceLine(l, undefined)).toBe('from Compustat customer data, not the filing');
  });
});

describe('the first page of evidence', () => {
  it('names the side the page does not reach on the button (#2391)', () => {
    const ranked = rankLinks(hub());
    const customers = ranked.filter((l) => focalRelation(l) !== 'supplier');
    const page = ranked.filter((l) => focalRelation(l) === 'supplier').slice(0, EVIDENCE_PAGE);
    const left = ranked.length - page.length;
    expect(moreText(page, ranked)).toBe(`Show the other ${left} links · ${customers.length} customers among them`);
    expect(moreText([...page, customers[0]], ranked)).toBe(`Show the other ${left - 1} links`);
    expect(moreText(page, [...page, page[0], customers[0]])).toBe('Show the other 2 links · 1 customer among them');
  });
});

it('draws each kind in one colour: the legend, the evidence and the graph (#3078)', () => {
  const css = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), 'utf8');
  const [board, graph] = [css('./valuechain.css'), css('../components/components.css')];
  const token = (sheet: string, rule: string) => sheet.split(rule)[1]?.match(/var\((--[\w-]+)\)/)?.[1];
  for (const kind of ['supplier', 'customer']) {
    const legend = token(board, `.rc-vc-mark[data-kind='${kind}']`);
    expect(legend).toMatch(/^--data-/);
    expect(token(board, `.rc-vc-rel[data-kind='${kind}']`)).toBe(legend);
    expect(token(graph, `.rc-vc-graph path[data-rel='${kind}']`)).toBe(legend);
  }
  expect(token(graph, ".rc-vc-graph g[data-kind='focal'] rect")).toBe(token(board, ".rc-vc-mark[data-kind='focal']"));
});
