import { describe, expect, it, vi } from 'vitest';
import { describeEvent, deviation, foundAgainstExpected, whatHappened } from '@/lib/describe';
import { formatSigma, formatValue } from '@/lib/format';
import { plantFreshness } from '@/lib/freshness';
import { fuzzyScore } from '@/lib/fuzzy';
import { formatAgo, formatDuration } from '@/lib/time';
import { incident, NOW, plant, shift } from '../../mocks/data';

describe('time', () => {
  it.each([
    [-5000, 'just now'],
    [59_000, '59 s ago'],
    [60_000, '1 min ago'],
    [3_600_000, '1 h ago'],
    [90_000_000, '1 d ago'],
  ])('%d ms ago reads %s', (ms, text) => expect(formatAgo(ms)).toBe(text));

  it.each([
    [94_000, '94 s'],
    [180_000, '3 min'],
    [7_500_000, '2 h 5 min'],
    [7_200_000, '2 h'],
  ])('%d ms lasts %s', (ms, text) => expect(formatDuration(ms)).toBe(text));
});

it('shows readings at a precision an operator can use', () => {
  expect([1204.4, 310.25, 88, 4.213, -0.5].map(formatValue)).toEqual([
    '1,204',
    '310.3',
    '88.0',
    '4.21',
    '-0.50',
  ]);
  expect([8.18, -0.4, 99.9, 100, -4000, -0.01].map(formatSigma)).toEqual([
    '+8.2 σ',
    '−0.4 σ',
    '+99.9 σ',
    '>+99 σ',
    '>−99 σ',
    '0.0 σ',
  ]);
});

describe('deviation', () => {
  it('measures a reading against its own normal band', () => {
    expect(deviation({ value: 412.5, normal_mean: 310, normal_std: 12.5 })).toEqual({
      value: 412.5,
      sigmas: 8.2,
      low: 285,
      high: 335,
      inBand: false,
    });
  });

  it.each([
    [7.9, false],
    [8, true],
    [12, true],
    [12.1, false],
  ])('%d against 8 to 12: in its band is %s', (value, inBand) => {
    expect(deviation({ value, normal_mean: 10, normal_std: 1 })?.inBand).toBe(inBand);
  });

  it('has nothing to say without a reading or a spread', () => {
    expect(deviation({})).toBeNull();
    expect(deviation({ value: 1, normal_mean: 1, normal_std: 0 })).toBeNull();
  });
});

describe('whatHappened', () => {
  const [open] = shift();
  if (!open) throw new Error('no alarm');

  it('uses the alert numbers and the plant clock', () => {
    expect(whatHappened(open, NOW)).toBe(
      'The anomaly score has reached at least 8.42, 2.9 times its alarm line of 2.95. It is still in alarm.',
    );
    expect(whatHappened(open, null)).toBe(
      'The anomaly score has reached at least 8.42, 2.9 times its alarm line of 2.95.',
    );
  });

  it('never calls a data gap a recovery', () => {
    const gap = {
      ...open,
      end_ts_ms: open.start_ts_ms + 60_000,
      end_reason: 'stream_gap' as const,
      reopens: 2,
    };
    expect(whatHappened(gap, NOW)).toContain('score peaked at 8.42');
    expect(whatHappened(gap, NOW)).toContain('Nobody knows whether it recovered. It has come back 2 times.');
  });
});

it('says what a failed check read and what it expected, in the tag’s unit', () => {
  const check = { check: 'pressure command', loop: 'P1-PC', meaning: 'It does not follow', ratio: 5.2 };
  const found = { ...check, tag: 'P1_PCV01D', value: 66.30647, expected: 72.17042 };
  expect(foundAgainstExpected(found, '%')).toBe('P1_PCV01D read 66.3 %, expected 72.2 %');
  expect(foundAgainstExpected(found, null)).toBe('P1_PCV01D read 66.3, expected 72.2');
});

it('writes the log in words', () => {
  const done = incident({
    id: 1,
    status: 'cleared',
    severity: 'high',
    openedMinutesAgo: 9,
    peak: 5,
    readings: [],
    acknowledgedBy: 'Dana',
  });
  expect(done.events?.map(describeEvent)).toEqual([
    'Opened, low',
    'Escalated to high',
    'Acknowledged by Dana',
    'Cleared: score back below the line',
  ]);
});

describe('plantFreshness', () => {
  it('is live, then stale once data is older than two status answers', () => {
    expect(plantFreshness(plant('a'), NOW, NOW + 5000).kind).toBe('live');
    expect(plantFreshness(plant('a'), NOW, NOW + 10_000).kind).toBe('stale');
    // An answer from the future, by this console's clock, makes nothing younger.
    expect(plantFreshness(plant('a', { last_frame_age_s: 11 }), NOW, NOW - 5_000).kind).toBe('stale');
  });

  it('tells ended, starting and failed apart', () => {
    expect(plantFreshness(plant('a', { state: 'done' }), NOW, NOW + 99_000).kind).toBe('ended');
    expect(plantFreshness(plant('a', { last_frame_age_s: null }), NOW, NOW).kind).toBe('starting');
    expect(plantFreshness(plant('a', { state: 'failed: disk' }), NOW, NOW).kind).toBe('stale');
  });
});

it('ranks a word-start match above scattered letters', () => {
  const [start, scattered] = [fuzzyScore('ft', 'P1_FT03'), fuzzyScore('ft', 'safe setpoint')];
  expect(start).toBeLessThan(scattered ?? 0);
  // Any word's start, wherever that word stands.
  expect(fuzzyScore('t', 'far away t')).toBeLessThan(fuzzyScore('t', 'xt') ?? 0);
  expect(fuzzyScore('xyz', 'P1_FT03')).toBeNull();
});

it.each([
  ['{"theme":"neon","operator":7,"sidebar":"left"}', { theme: 'system', operator: '', sidebar: 'auto' }],
  ['{"theme":"dark","operator":"Ana"}', { theme: 'dark', operator: 'Ana', sidebar: 'auto' }],
  ['not json', { theme: 'system', operator: '', sidebar: 'auto' }],
])('stored preferences %s are read as far as they make sense', async (stored, expected) => {
  localStorage.setItem('grid-console', stored);
  vi.resetModules();
  const { getPreferences } = await import('@/lib/preferences');
  expect(getPreferences()).toEqual(expected);
});
