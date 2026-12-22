import { describe, expect, it } from 'vitest';
import { timeIn } from '@/lib/time';

const AT = Date.UTC(2026, 11, 21, 14, 30);

describe('times of a plant', () => {
  it('are written as the clock on site shows them, with the day it is there', () => {
    const [seoul, chicago] = [timeIn('Asia/Seoul'), timeIn('America/Chicago')];
    expect(seoul.dateTime(AT)).toBe('21 Dec 2026, 23:30:00');
    expect(chicago.clock(AT)).toBe('08:30:00');
    // An hour later it is tomorrow in Seoul, and still today in Chicago.
    const later = AT + 3_600_000;
    expect(seoul.moment(later, AT)).toBe('22 Dec 2026, 00:30:00');
    expect(chicago.moment(later, AT)).toBe('09:30:00');
  });

  it('say whose time it is, unless this console shows the same one', () => {
    expect(timeIn('Asia/Seoul').whose).toBe('Seoul time');
    expect(timeIn('America/New_York').whose).toBe('New York time');
    expect(timeIn(Intl.DateTimeFormat().resolvedOptions().timeZone).whose).toBe('');
  });

  it('are labelled wherever the zone is another, also when both clocks read the same today', () => {
    expect(timeIn('Europe/London').clock(AT)).toBe(timeIn('UTC').clock(AT));
    expect(timeIn('Europe/London').whose).toBe('London time');
  });

  it('follow the change to summer time', () => {
    const berlin = timeIn('Europe/Berlin');
    expect(berlin.clock(Date.UTC(2026, 2, 29, 0, 59, 59))).toBe('01:59:59');
    expect(berlin.clock(Date.UTC(2026, 2, 29, 1))).toBe('03:00:00');
  });

  it('always have a zone to give to a reader elsewhere', () => {
    expect(timeIn('Asia/Seoul').zoneAt(AT)).toBe('Seoul time');
    // The sign in this name is the other way round.
    expect(timeIn('Etc/GMT-9').zoneAt(AT)).toBe('GMT+09:00');
    expect(timeIn('Etc/GMT-9').whose).toBe('GMT+09:00');
    expect(timeIn(null).zoneAt(AT)).toMatch(/^GMT(\+00:00)?$/);
  });

  it('are this console’s own, and say so, when the zone is unknown', () => {
    for (const zone of [null, 'Mars/Olympus']) {
      expect(timeIn(zone).whose).toBe('this console’s time');
      expect(timeIn(zone).dateTime(AT)).toMatch(/Dec 2026, \d\d:\d\d:00$/);
    }
  });
});
