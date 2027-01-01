import { describe, expect, it } from 'vitest';

import sample from './alerts.sample.json';
import { atLastRun, distance, money, phoneLine, priceFrom, watchLine, type Alert, type Watch } from './data';

const watch = sample.watch as unknown as Watch;
const [above, below] = sample.kept.alerts as unknown as Alert[];
const armed = (sample.kept.alerts as unknown as Alert[]).filter((a) => a.armed);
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

  it('says whom a board alert held for, and when', () => {
    expect(sample.kept.boards.map(atLastRun)).toEqual(['12 tickers, data of 31 Dec 2029', 'not true, when set']);
  });

  it('reads a typed price, and refuses what is none', () => {
    expect(['150', ' $12.50 ', '12,5', '1,234.50', '.5'].map(priceFrom)).toEqual([150, 12.5, 12.5, 1234.5, 0.5]);
    expect(['', '0', '-3', 'abc', '1.2.3', '1e5', '12,34,5', '1,234'].map(priceFrom)).toEqual([null, null, null, null, null, null, null, null]);
  });

  it('says whether the alerts are watched: live, late, closed, or by nobody', () => {
    expect(watchLine(armed.slice(0, 2), watch, null, NOW)).toEqual({ tone: 'pos', text: '2 alerts watched live until 22:00.' });
    expect(watchLine(armed.slice(0, 1), { ...watch, watched: false, why: 'dropped' }, null, NOW)).toEqual({ tone: 'amber', text: '1 alert armed, not watched now: dropped.' });
    const early = watch.open - 3600;
    expect(watchLine(armed, { ...watch, at: early }, null, early * 1000).text).toBe('3 alerts armed. New York is closed; watching starts 15:30.');
    expect(watchLine(armed, null, 'HTTP 502', NOW).tone).toBe('amber');
    expect(watchLine([], null, 'HTTP 502', NOW)).toEqual({ tone: 'neutral', text: 'No price alert is armed.' });
  });

  it('counts only what is watched: not a refused ticker, nor one the live lane has not read yet', () => {
    expect(watchLine(armed, watch, null, NOW)).toEqual({ tone: 'amber', text: '2 of 3 alerts watched live until 22:00, 1 not.' });
    expect(watchLine(armed.slice(0, 2), { ...watch, tickers: ['AAA'] }, null, NOW).text).toBe('1 of 2 alerts watched live until 22:00, 1 not.');
  });

  it('never reads an old copy as a closed market', () => {
    const line = watchLine(armed, watch, null, (watch.close + 18 * 3600) * 1000);
    expect(line.tone).toBe('amber');
    expect(line.text).toContain('nothing watches them now: they were last read at');
  });

  it('says when the phone last asked, in amber when a message would not reach it', () => {
    expect(phoneLine(3, watch, NOW)).toEqual({ tone: 'neutral', text: 'The phone last asked for messages at 16:39.' });
    expect(phoneLine(3, { ...watch, phone_asked: NOW / 1000 - 3600 }, NOW)?.tone).toBe('amber');
    expect(phoneLine(3, { ...watch, phone_asked: null }, NOW)?.text).toContain('No message reaches your phone');
    expect(phoneLine(0, { ...watch, phone_asked: null }, NOW)?.tone).toBe('neutral');
    expect(phoneLine(3, null, NOW)).toBeNull();
  });
});
