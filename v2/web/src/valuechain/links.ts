/** The Value Chain board's link rules, ported from v1 (`module_value_chain/report.py`'s page script) as pure functions.
 *
 * Same names, same order of operations, same strings: `links.test.ts` runs v1's own functions, read out of
 * `report.py` at test time, beside these on the same fixtures (plan v7, G5 V5). The evidence list is
 * `rankLinks(links)`; the chart is `capForChart(dropReverseDuplicates(rankLinks(links)))` (plan section 8, G3).
 * Nothing here touches the DOM; every string is plain text.
 */

/** A registered funds' mark of a private counterparty (#1674, `engine.private_marks`). */
export type PrivateMark = {
  value_usd: number;
  funds: number;
  period_from?: string | null;
  period_to?: string | null;
  filed_last?: string | null;
  issuer_names?: string | null;
};

/** One link as `engine.focal_graph` writes it into a `graph-<xx>` part. */
export type Link = {
  src: string;
  dst: string;
  dst_ticker: string;
  relation: string;
  focal_relation?: string;
  snippet: string;
  share_pct: number | null;
  hop: number;
  incoming: boolean;
  private_mark?: PrivateMark;
  source?: string;
};

/** v1: hub companies draw at most this many links; past it the chart is a wall of labels (#1159). */
export const SANKEY_MAX = 40;
/** v1: evidence rows put on the page before "Show the other N links". */
export const EVIDENCE_PAGE = 25;
/** v1: a node's label is cut here; the evidence row carries the full name. */
export const NODE_LABEL_MAX = 18;

/** The relationship seen from the focal company (#405); an edge stored before the field reads the filing's own. */
export function focalRelation(l: Link): string {
  return l.focal_relation || l.relation;
}

export function sentence(l: Link): string {
  if (l.source === 'compustat') return `${l.dst} is a customer of ${l.src}`;
  if (l.relation === 'supplier') return `${l.src}'s filing names ${l.dst} as a possible supplier`;
  if (l.relation === 'customer') return `${l.src}'s filing names ${l.dst} as a possible customer`;
  return `${l.src} mentions ${l.dst}`;
}

/** Only a quote stands in quotation marks: an XBRL or Compustat line is written by the job (#2637). */
export function snippetText(l: Link): string {
  return l.source === 'xbrl' || l.source === 'compustat' ? l.snippet : `“${l.snippet}”`;
}

/** DF60: the chip names the list the snippet reads like. */
export function suspicious(l: Link): string {
  const s = (l.snippet || '').toLowerCase();
  if (l.relation === 'supplier' && s.includes('customer')) return 'may be a customer list';
  if (l.relation === 'customer' && (s.includes('supplier') || s.includes('purchase'))) return 'may be a supplier list';
  return '';
}

export function hasShare(l: Link): boolean {
  // Only a customer's share is stated (#2261 M3-w); a supplier row stored before it may still carry one.
  return l.relation === 'customer' && typeof l.share_pct === 'number' && Number.isFinite(l.share_pct);
}

export function shareText(l: Link): string {
  if (!hasShare(l)) return '';
  return `${l.share_pct}% of ${l.src}'s sales`;
}

export function usd(v: number): string {
  return v >= 1e9 ? `$${(v / 1e9).toFixed(1)}bn` : `$${Math.round(v / 1e6)}m`;
}

export function fundText(m: PrivateMark): string {
  return `Registered funds: ${usd(m.value_usd)} · ${m.funds} funds`;
}

export function fundTitle(m: PrivateMark): string {
  const period = m.period_from && m.period_from !== m.period_to ? `${m.period_from} to ${m.period_to}` : m.period_to;
  return (
    `Registered funds' own mark: ${usd(m.value_usd)}, ${m.funds} funds, reports ${period}` +
    `, filed ${m.filed_last}. Not a revenue share. As the funds write it: ${m.issuer_names}`
  );
}

/** v1 `edgeRows`' provenance line; `filing` is the filer's form and date from its picker row. */
export function sourceLine(l: Link, filing: { form?: string | null; filed?: string | null } | undefined): string {
  if (l.source === 'compustat') return 'from Compustat customer data, not the filing';
  const how =
    l.source === 'profile'
      ? 'from the company profile (LLM reading)'
      : l.source === 'xbrl'
        ? "from the filing's XBRL"
        : 'auto-extracted, unverified';
  return `${how} · source: ${filing?.form || 'annual report'}, ${filing?.filed || ''}`;
}

/** v1: hop 1 first, then a stated share, largest first, then supplier before customer. Stable; a new array. */
export function rankLinks(links: readonly Link[]): Link[] {
  const order: Record<string, number> = { supplier: 0, customer: 1 };
  const share = (l: Link) => (hasShare(l) ? 1 : 0);
  return links
    .map((l, i) => ({ l, i }))
    .sort((a, b) => {
      const x = a.l;
      const y = b.l;
      return (
        x.hop - y.hop ||
        share(y) - share(x) ||
        (hasShare(x) && hasShare(y) ? (y.share_pct as number) - (x.share_pct as number) : 0) ||
        // v1 subtracts `undefined` for another relation (NaN): JS sort reads NaN as 0, so does this.
        (order[focalRelation(x)] - order[focalRelation(y)] || 0) ||
        a.i - b.i
      );
    })
    .map((p) => p.l);
}

/** The words on v1's button under the first page. A hub's first page can be all suppliers, so the words name how many
 * customers (or suppliers) wait behind it when the page shows none (#2391). */
export function moreText(page: readonly Link[], ranked: readonly Link[]): string {
  const sides = (links: readonly Link[]) => {
    const suppliers = links.filter((l) => focalRelation(l) === 'supplier').length;
    return { supplier: suppliers, customer: links.length - suppliers };
  };
  const [shown, all] = [sides(page), sides(ranked)];
  const kept = (['supplier', 'customer'] as const).filter((side) => shown[side] === 0 && all[side] > 0);
  const waiting = kept.map((side) => ` · ${all[side]} ${side}${all[side] === 1 ? '' : 's'} among them`).join('');
  return `Show the other ${ranked.length - page.length} links${waiting}`;
}

/** v1: a pair both companies state is drawn once, the first the ranking puts. */
export function dropReverseDuplicates(links: readonly Link[]): Link[] {
  const seen = new Set<string>();
  const kept: Link[] = [];
  for (const l of links) {
    const a = String(l.src);
    const b = String(l.dst);
    if (seen.has(`${b}>${a}`)) continue;
    seen.add(`${a}>${b}`);
    kept.push(l);
  }
  return kept;
}

/** v1: past SANKEY_MAX each direction gets half the budget and what the other does not use; ranked order kept. */
export function capForChart(links: readonly Link[]): Link[] {
  if (links.length <= SANKEY_MAX) return links.slice();
  const sup: Link[] = [];
  const cus: Link[] = [];
  for (const l of links) (focalRelation(l) === 'supplier' ? sup : cus).push(l);
  const half = Math.floor(SANKEY_MAX / 2);
  const nSup = Math.min(sup.length, SANKEY_MAX - Math.min(cus.length, half));
  const nCus = Math.min(cus.length, SANKEY_MAX - nSup);
  const kept = new Set([...sup.slice(0, nSup), ...cus.slice(0, nCus)]);
  return links.filter((l) => kept.has(l));
}

export function nodeLabel(name: unknown): string {
  const s = String(name == null ? '' : name);
  if (s.length <= NODE_LABEL_MAX) return s;
  return `${s.slice(0, NODE_LABEL_MAX - 1).replace(/[\s,.]+$/, '')}…`;
}

/** The chart's links and v1's note under it ('' when every link is drawn). */
export function chartOf(ranked: readonly Link[]): { links: Link[]; note: string } {
  const total = ranked.length;
  let links = dropReverseDuplicates(ranked);
  const capped = links.length > SANKEY_MAX;
  if (capped) links = capForChart(links);
  if (links.length >= total) return { links, note: '' };
  // v1's sentence; "below" became "in the evidence list": the list sits beside the graph (plan G6).
  const note = capped
    ? `Showing the ${links.length} strongest of ${total} links: the ones whose filing states a share, largest first, both directions kept. `
    : `Showing ${links.length} of ${total} links: a pair both companies' filings state is drawn once. `;
  return { links, note: `${note}Every one is in the evidence list.` };
}

/** Why an evidence row has no edge on the chart: the reverse-pair note, the cap note, or none (plan step 8). */
export function missingReason(link: Link, ranked: readonly Link[], drawn: ReadonlySet<Link>): 'pair' | 'cap' | null {
  if (drawn.has(link)) return null;
  return dropReverseDuplicates(ranked).includes(link) ? 'cap' : 'pair';
}

/** Companies named on both sides of the focal company in the evidence list (plan G3: before the pair drop). */
export function dualRole(focal: string, ranked: readonly Link[]): Set<string> {
  const sides = new Map<string, Set<string>>();
  for (const l of ranked) {
    if (l.hop !== 1) continue;
    const node = l.incoming ? l.src : l.dst;
    if (node === focal) continue;
    const s = sides.get(node) ?? new Set<string>();
    s.add(focalRelation(l));
    sides.set(node, s);
  }
  return new Set([...sides].filter(([, s]) => s.has('supplier') && s.has('customer')).map(([n]) => n));
}
