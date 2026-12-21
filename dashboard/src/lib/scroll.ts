import { density } from '@/gen/tokens';
import type { FeedRow } from './feed';

/** Every row's height is known without measuring it (DESIGN.md 7). */
export const heightOf = (row: FeedRow | undefined) =>
  row?.type === 'section' ? density['row.compact'] : density['row.feed'];

type Place = { top: number; section: string };

/** Where each row sits, by key. */
function places(rows: readonly FeedRow[]): Map<string, Place> {
  let top = 0;
  let section = '';
  return new Map(
    rows.map((row) => {
      if (row.type === 'section') section = row.key;
      const place = { top, section };
      top += heightOf(row);
      return [row.key, place];
    }),
  );
}

/**
 * How far to scroll so that the row the operator is looking at stays still when others land above it: the row
 * under the pointer, else the first one in view. A row that changed section was moved on purpose and is not followed.
 */
export function scrollShift(
  before: readonly FeedRow[],
  after: readonly FeedRow[],
  scrollTop: number,
  pointed: string | null,
): number {
  const [was, is] = [places(before), places(after)];
  const inView = [...was].filter(([, place]) => place.top >= scrollTop).map(([key]) => key);
  const candidates = pointed === null ? (scrollTop === 0 ? [] : inView) : [pointed, ...inView];
  for (const key of candidates) {
    const [old, current] = [was.get(key), is.get(key)];
    if (old && current && old.section === current.section) return current.top - old.top;
  }
  return 0;
}
