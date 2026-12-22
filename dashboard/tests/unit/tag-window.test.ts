import { describe, expect, it } from 'vitest';
import { moveView, SPANS, viewOf } from '@/lib/tagWindow';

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
