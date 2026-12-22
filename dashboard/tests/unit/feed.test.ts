import { describe, expect, it } from 'vitest';
import { density } from '@/gen/tokens';
import {
  buildFeed,
  type FeedRow,
  isBurst,
  matchesFilter,
  moveSelection,
  nextNew,
  recentCount,
} from '@/lib/feed';
import { scrollShift } from '@/lib/scroll';
import { flood, incident, NOW, shift } from '../../mocks/data';

const clocks = new Map([
  ['hai-01', NOW],
  ['hai-02', NOW],
]);
const calm = { burst: false, expanded: new Set<string>(), selected: null };
const outline = (rows: readonly FeedRow[]) =>
  rows.map((row) =>
    row.type === 'section'
      ? row.key
      : row.type === 'group'
        ? `group ${row.incidents.length}`
        : row.key.slice(-2),
  );

describe('buildFeed', () => {
  it('puts new alarms first, then acknowledged, then cleared, each by priority then newest', () => {
    const extra = incident({
      id: 0x99,
      status: 'open',
      severity: 'high',
      openedMinutesAgo: 1,
      peak: 7,
      readings: [],
    });
    expect(outline(buildFeed([...shift(), extra], calm))).toEqual([
      'open',
      '99',
      '69',
      '68',
      'acknowledged',
      '67',
      'cleared',
      '66',
      '65',
    ]);
  });

  it('groups by plant and process during a burst, with the group ranked by its highest priority', () => {
    const rows = buildFeed(flood(), { ...calm, burst: true });
    expect(outline(rows).slice(0, 3)).toEqual(['open', 'group 10', 'group 4']);
    const [, first] = rows;
    expect(first?.type === 'group' && first.incidents[0]?.severity).toBe('high');
  });

  const at = (id: number, minutes: number, change: Partial<Parameters<typeof incident>[0]> = {}) =>
    incident({
      id,
      status: 'open',
      severity: 'low',
      openedMinutesAgo: minutes,
      peak: 4,
      readings: [],
      ...change,
    });

  it('lists resolved alarms newest first, whatever their priority', () => {
    const older = at(1, 20, { status: 'resolved', severity: 'high' });
    expect(outline(buildFeed([older, at(2, 10, { status: 'resolved' })], calm))).toEqual([
      'resolved',
      '02',
      '01',
    ]);
  });

  it('starts a new group only after more than ten quiet minutes', () => {
    expect(outline(buildFeed([at(1, 20), at(2, 10)], { ...calm, burst: true }))).toEqual(['open', 'group 2']);
    const rows = buildFeed([at(1, 40), at(2, 39), at(3, 20), at(4, 12)], { ...calm, burst: true });
    expect(outline(rows)).toEqual(['open', 'group 2', 'group 2']);
  });

  it('opens a group when the selected alarm is inside it, and loses none of its alarms', () => {
    const closed = buildFeed(flood(), { ...calm, burst: true });
    const group = closed.find((row) => row.type === 'group');
    const inside = group?.type === 'group' ? group.incidents[3]?.id : undefined;
    const rows = buildFeed(flood(), { ...calm, burst: true, selected: inside ?? null });
    expect(rows.filter((row) => row.type === 'alert' && row.grouped)).toHaveLength(10);
  });
});

describe('recentCount', () => {
  it('calls more than ten alarms in ten minutes a burst, by plant time', () => {
    expect([10, 11].map(isBurst)).toEqual([false, true]);
    expect(isBurst(recentCount(flood(), clocks))).toBe(true);
    expect(isBurst(recentCount(shift(), clocks))).toBe(false);
    expect(recentCount(flood(), new Map([['hai-01', NOW + 3_600_000]]))).toBe(0);
  });
});

describe('scrollShift', () => {
  const before = buildFeed(shift(), calm);
  const extra = incident({
    id: 1,
    status: 'open',
    severity: 'high',
    openedMinutesAgo: 0,
    peak: 9,
    readings: [],
  });
  const after = buildFeed([...shift(), extra], calm);

  it('keeps the row under the pointer still when an alarm lands above it, and stays at the top otherwise', () => {
    const pointed = before[2]?.key ?? null;
    expect(scrollShift(before, after, 0, pointed)).toBe(density['row.feed']);
    expect(scrollShift(before, after, 0, null)).toBe(0);
  });

  it('keeps the first row in view still when nothing is pointed at', () => {
    expect(scrollShift(before, after, density['row.compact'] + 1, null)).toBe(density['row.feed']);
  });

  it('follows the next row when the one pointed at moved to another section', () => {
    const [flow] = shift();
    if (!flow) throw new Error('no alarm');
    const taken = buildFeed([{ ...flow, status: 'acknowledged' }, ...shift().slice(1)], calm);
    // The row under it moved up into its place.
    expect(scrollShift(before, taken, density['row.compact'], flow.id)).toBe(-density['row.feed']);
  });
});

describe('moving through the feed', () => {
  const rows = buildFeed(shift(), calm);
  const ids = rows.filter((row) => row.type === 'alert').map((row) => row.key);

  it('steps over section headers and stops at both ends', () => {
    expect(moveSelection(rows, null, 1)).toBe(ids[0]);
    expect(moveSelection(rows, ids[1] ?? null, 1)).toBe(ids[2]);
    expect(moveSelection(rows, ids[0] ?? null, -1)).toBe(ids[0]);
    expect(moveSelection(rows, ids.at(-1) ?? null, 1)).toBe(ids.at(-1));
    expect(moveSelection([], null, 1)).toBeNull();
  });

  it('jumps between new alarms only, wrapping round, including inside closed groups', () => {
    expect(nextNew(rows, null)).toBe(ids[0]);
    expect(nextNew(rows, ids[0] ?? null)).toBe(ids[1]);
    expect(nextNew(rows, ids[1] ?? null)).toBe(ids[0]);
    expect(nextNew([], null)).toBeNull();
    const grouped = buildFeed(flood(), { ...calm, burst: true });
    const second = nextNew(grouped, nextNew(grouped, null));
    expect(grouped.some((row) => row.type === 'group' && row.incidents[1]?.id === second)).toBe(true);
  });
});

it('filters on tag, plant, process and priority, all words required', () => {
  const [alarm] = shift();
  if (!alarm) throw new Error('no alarm');
  expect(matchesFilter(alarm, 'ft03 HIGH')).toBe(true);
  expect(matchesFilter(alarm, 'boiler hai-01')).toBe(true);
  expect(matchesFilter(alarm, 'boiler low')).toBe(false);
});
