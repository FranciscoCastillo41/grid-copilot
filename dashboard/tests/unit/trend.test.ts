import { describe, expect, it } from 'vitest';
import { timeIn } from '@/lib/time';
import {
  describeStrip,
  isolated,
  labelledMarks,
  lastReading,
  readingAt,
  type Strip,
  scaleOf,
  trendRange,
  trendStrips,
  trendTags,
} from '@/lib/trend';
import { NOW, shift, tags } from '../../mocks/data';
import { historyOf } from '../../mocks/history';

const strip = (change: Partial<Strip> = {}): Strip => ({
  name: 'P1_FT03',
  meaning: 'Flow',
  unit: ' mmH2O',
  min: [280, 281, null, 500],
  max: [280, 283, null, 560],
  band: { low: 212, high: 348 },
  ...change,
});
const [first, , , cleared] = shift();
if (!first || !cleared) throw new Error('no sample alarms');

describe('what is asked for', () => {
  it('starts ten minutes before the alarm and has no end while it lasts', () => {
    expect(trendRange(first)).toEqual({ from: first.start_ts_ms - 600_000, to: null });
    expect(trendRange(cleared).to).toBe((cleared.end_ts_ms ?? 0) + 300_000);
  });

  it('is the top tags; an alarm without evidence still has its score', () => {
    expect(trendTags(first)).toEqual(['P1_FT03', 'P1_FCV03Z', 'P1_LIT01']);
    const { evidence: _, ...bare } = first;
    expect(trendTags(bare)).toEqual([]);
  });
});

describe('a strip', () => {
  it('carries its meaning, unit and normal band; the score its alarm line', () => {
    const line = { min: [1], max: [2] };
    const history = {
      plant: 'hai-01',
      oldest_ts_ms: NOW,
      newest_ts_ms: NOW,
      start_ts_ms: NOW,
      step_s: 1,
      line: 2.953,
      score: line,
      tags: [{ tag: 'P1_FT03', ...line }],
    };
    const [score, flow] = trendStrips(history, first, new Map(tags.map((t) => [t.tag, t])));
    expect(score).toMatchObject({ name: 'Score', line: 2.953 });
    expect(score).not.toHaveProperty('band');
    expect(flow).toMatchObject({ unit: ' mmH2O', band: { low: 212, high: 348 } });
  });

  it('reads one value, or the lowest and highest of a longer step, or nothing in a gap', () => {
    expect(readingAt(strip(), 0)).toBe('280.0 mmH2O');
    expect(readingAt(strip(), 1)).toBe('281.0 to 283.0 mmH2O');
    expect(readingAt(strip(), 2)).toBeNull();
    expect(lastReading(strip({ max: [1, 2, null, null] }))).toBe(1);
  });

  it('labels normal and what went beyond it, never two values on top of each other', () => {
    const scale = scaleOf(strip());
    expect(labelledMarks(strip(), scale, 0.25)).toEqual([212, 348, 560]);
    expect(labelledMarks(strip(), scale, 0.4)).toEqual([348, 560]);
    const inside = strip({ min: [280], max: [290] });
    expect(labelledMarks(inside, scaleOf(inside), 0.25)).toEqual([212, 348]);
  });

  it('has a scale even with nothing or one flat value on it', () => {
    const { band: _, ...bare } = strip({ min: [null], max: [null] });
    expect(scaleOf(bare)).toEqual([0, 1]);
    const [low, high] = scaleOf({ ...bare, min: [0], max: [0] });
    expect(high).toBeGreaterThan(low);
  });

  it('knows the readings no line can be drawn to', () => {
    expect(isolated(strip({ max: [1, null, 2, 3, null, 4] }))).toEqual([0, 5]);
  });

  it('is told in a few sentences to whoever cannot see it', () => {
    const times = [0, 1, 2, 3].map((s) => Date.UTC(2026, 11, 21, 14, 0, s));
    const alarm = { start_ts_ms: times[1] ?? 0 };
    expect(describeStrip(strip(), times, [alarm], timeIn(null))).toMatch(
      /^P1_FT03 went from 280\.0 mmH2O at \d\d:00:00 to 500\.0 to 560\.0 mmH2O at \d\d:00:03, lowest 280\.0, highest 560\.0 mmH2O\. Normal 212\.0 to 348\.0 mmH2O\. In alarm since \d\d:00:01\.$/,
    );
    expect(describeStrip(strip(), times, [{ ...alarm, end_ts_ms: times[2] ?? 0 }], timeIn(null))).toMatch(
      /In alarm from \d\d:00:01 to \d\d:00:02\.$/,
    );
    expect(describeStrip(strip({ min: [null], max: [null] }), times, [alarm], timeIn(null))).toBe(
      'P1_FT03: no readings.',
    );
  });
});

// The same cases as serve/alerts/internal/history/history_test.go, so the mock cannot drift from the service.
describe('the mocked service', () => {
  const ask = (query: string, read: (ts: number) => number | null) =>
    historyOf(
      'p1',
      { oldest: 0, newest: 3_599_000, line: 2, read: (_, ts) => read(ts) },
      new URLSearchParams(query),
    );

  it('keeps a one-second spike in an hour of 61 points', () => {
    const { step_s, tags: lines } = ask('tags=A&from_ts_ms=0&max_points=61', (ts) =>
      ts === 1_801_000 ? 99 : 1,
    );
    expect(step_s).toBe(60);
    expect(lines[0]?.max).toHaveLength(60);
    expect([lines[0]?.min[30], lines[0]?.max[30]]).toEqual([1, 99]);
  });

  it('says null where nothing was read, and nothing at all outside what it holds', () => {
    const gap = ask('from_ts_ms=1000&to_ts_ms=3000', (ts) => (ts === 2000 ? null : 5));
    expect(gap.score).toEqual({ min: [5, null, 5], max: [5, null, 5] });
    expect(ask('from_ts_ms=4000000&to_ts_ms=5000000', () => 5)).toMatchObject({ start_ts_ms: null });
  });
});
