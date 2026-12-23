import { describe, expect, it } from 'vitest';
import { covers, moveView, SPANS, viewOf } from '@/lib/tagWindow';

const HOUR = SPANS['1h'];
const held = { oldest: 0, newest: 4 * HOUR };

describe('the window of the tag view', () => {
  it('follows the newest reading, or stays where it was put', () => {
    expect(viewOf({ span: '1h', until: null }, held.newest)).toEqual({ from: 3 * HOUR, to: 4 * HOUR });
    expect(viewOf({ span: '1h', until: 2 * HOUR }, held.newest)).toEqual({ from: HOUR, to: 2 * HOUR });
    // A link to a time that has not come yet.
    expect(viewOf({ span: '1h', until: 9 * HOUR }, held.newest).to).toBe(4 * HOUR);
  });

  it('moves in whole seconds, no further than what is held', () => {
    const view = { from: 2 * HOUR, to: 3 * HOUR };
    expect(moveView(view, -1_400, held)).toBe(3 * HOUR - 1_000);
    expect(moveView(view, -9 * HOUR, held)).toBe(HOUR);
  });

  it('follows the newest reading again once moved up to it', () => {
    const view = { from: 2 * HOUR, to: 3 * HOUR };
    expect(moveView(view, HOUR, held)).toBeNull();
    expect(moveView(view, 9 * HOUR, held)).toBeNull();
  });

  it('has nowhere to go when less is held than it shows', () => {
    expect(moveView({ from: -HOUR, to: HOUR / 2 }, -HOUR, { oldest: 0, newest: HOUR / 2 })).toBeNull();
  });
});

describe('whether an answer covers a window', () => {
  const MINUTE = 60_000;
  /** One step a minute, up to two hours in. */
  const answer = (start: number, minutes: number) => ({
    plant: 'hai-01',
    oldest_ts_ms: 0,
    newest_ts_ms: 2 * HOUR,
    start_ts_ms: start,
    step_s: 60,
    line: 1,
    score: { min: Array<number>(minutes).fill(1), max: Array<number>(minutes).fill(1) },
    tags: [],
  });

  it.each([
    { what: 'all of it', start: HOUR, minutes: 60, covered: true },
    {
      what: 'its first step begins inside the window',
      start: HOUR + MINUTE - 1000,
      minutes: 61,
      covered: true,
    },
    { what: 'a whole step missing at the start', start: HOUR + MINUTE, minutes: 60, covered: false },
    { what: 'a step missing at the end', start: HOUR, minutes: 59, covered: false },
  ])('$what: $covered', ({ start, minutes, covered }) => {
    expect(covers(answer(start, minutes), { span: '1h', until: null })).toBe(covered);
  });

  it('asks for no more than is held', () => {
    expect(covers({ ...answer(HOUR, 60), oldest_ts_ms: HOUR }, { span: '4h', until: null })).toBe(true);
  });
});
