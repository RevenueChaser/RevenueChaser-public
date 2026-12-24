import { describe, expect, it } from 'vitest';

import { covers, type FundMatrix, funnelAt, matrixChecked, rulesCoverage, SLIDERS, SLIDER_START } from './fundSelect';
import sample from './fund-rules.sample.json';

const at = (own: object): Record<string, number> => ({ ...SLIDER_START, ...own });
const byId = Object.fromEntries(SLIDERS.map((s) => [s.id, s]));
const PAIR: Record<string, string> = { growth: 'roic', roic: 'growth' };

/** The phone's sliders are held to these answers (`v2/android` `FundRulesTest.kt`), so they must stay what this module gives. */
describe('the answers the phone is held to', () => {
  const matrix = sample.matrix as FundMatrix;
  const cards = Object.fromEntries(sample.cards.map((c) => [c.ticker, c]));

  it('is a matrix that agrees with the scan', () => {
    expect(matrixChecked(matrix)).toBe(matrix);
    expect(sample.answers.map((a) => a.own)).toEqual(sample.moves);
  });

  it.each(sample.answers)('gives them again for $own', (answer) => {
    const now = at(answer.own);
    const funnel = funnelAt(matrix, now);
    expect(funnel.exits).toEqual(answer.exits);
    expect([...funnel.cards]).toEqual(answer.cards);
    expect(funnel.rules).toEqual(answer.rules);
    expect(rulesCoverage(cards, now, SLIDER_START)).toEqual(answer.coverage);
    for (const s of SLIDERS) {
      const other = PAIR[s.id];
      expect(covers(sample.cards, s, now[s.id], other === undefined ? undefined : { slider: byId[other], t: now[other] })).toEqual((answer.covers as Record<string, unknown>)[s.id]);
    }
  });
});
