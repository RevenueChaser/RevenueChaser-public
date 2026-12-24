import { describe, expect, it } from 'vitest';

import sample from './alerts.sample.json';
import { distance, money, phoneLine, priceFrom, watchLine, type Alert, type Watch } from './data';

const watch = sample.watch as unknown as Watch;
const [above, below] = sample.kept.alerts as unknown as Alert[];
const NOW = 1893598800_000;

describe('the words of the Alerts screen', () => {
  it('writes a price as the messages do', () => {
    expect([150, 1234.5, 0.0532, 12.125].map(money)).toEqual(['150.00', '1,234.50', '0.0532', '12.125']);
  });

  it('says how far the price has to go, and nothing without a price', () => {
    expect(distance(above, 148.2)).toBe('1.2%');
    expect(distance(below, 1300.25)).toBe('5.1%');
    expect(distance(above, 150)).toBe('reached');
    expect(distance(above, undefined)).toBe('—');
  });

  it('reads a typed price, and refuses what is none', () => {
    expect(['150', ' $12.50 ', '12,5', '1,234.50', '.5'].map(priceFrom)).toEqual([150, 12.5, 12.5, 1234.5, 0.5]);
    expect(['', '0', '-3', 'abc', '1.2.3', '1e5', '12,34,5'].map(priceFrom)).toEqual([null, null, null, null, null, null, null]);
  });

  it('says whether the alerts are watched: live, late, closed, or by nobody', () => {
    expect(watchLine(3, watch, null, NOW)).toEqual({ tone: 'pos', text: '3 alerts watched live until 22:00.' });
    expect(watchLine(1, { ...watch, watched: false, why: 'dropped' }, null, NOW)).toEqual({ tone: 'amber', text: '1 alert armed, not watched now: dropped.' });
    expect(watchLine(3, watch, null, (watch.open - 3600) * 1000).text).toBe('3 alerts armed. New York is closed; watching starts 15:30.');
    expect(watchLine(3, null, 'HTTP 502', NOW).tone).toBe('amber');
    expect(watchLine(0, null, 'HTTP 502', NOW)).toEqual({ tone: 'neutral', text: 'No alert is armed.' });
  });

  it('says when the phone last asked', () => {
    expect(phoneLine(watch.phone_asked, NOW)).toBe('The phone last asked for messages at 16:39.');
    expect(phoneLine(null, NOW)).toContain('has not asked');
  });
});
