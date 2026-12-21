import { useVirtualizer } from '@tanstack/react-virtual';
import { useLayoutEffect, useRef, useState } from 'react';
import type { components } from '@/gen/alerts-api';
import { density } from '@/gen/tokens';
import { type FeedRow, rowIncident } from '@/lib/feed';
import { topTag } from '@/lib/incidents';
import { AlertRow } from './AlertRow';
import styles from './FeedList.module.css';
import { GroupRow } from './GroupRow';

type Tag = components['schemas']['Tag'];
type Props = {
  rows: readonly FeedRow[];
  selected: string | null;
  clocks: ReadonlyMap<string, number>;
  tags: ReadonlyMap<string, ReadonlyMap<string, Tag>>;
  onSelect: (id: string) => void;
  onToggleGroup: (key: string) => void;
};

const SECTION_NAMES = { open: 'New', acknowledged: 'Acknowledged', cleared: 'Cleared' } as const;
const heightOf = (row: FeedRow | undefined) =>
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
function scrollShift(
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

/** The feed's rows, virtualised: 5,000 alarms scroll like 50. */
export function FeedList({ rows, selected, clocks, tags, onSelect, onToggleGroup }: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const pointed = useRef<string | null>(null);
  const previous = useRef(rows);
  const [above, setAbove] = useState(false);
  const list = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scroller.current,
    estimateSize: (index) => heightOf(rows[index]),
    getItemKey: (index) => rows[index]?.key ?? index,
    overscan: 8,
  });

  useLayoutEffect(() => {
    const element = scroller.current;
    if (element) element.scrollTop += scrollShift(previous.current, rows, element.scrollTop, pointed.current);
    previous.current = rows;
  }, [rows]);

  const selectedIndex = rows.findIndex((row) => rowIncident(row)?.id === selected);
  // biome-ignore lint/correctness/useExhaustiveDependencies: follow the selection, not every change of the list
  useLayoutEffect(() => {
    if (selectedIndex !== -1) list.scrollToIndex(selectedIndex, { align: 'auto' });
  }, [selected]);

  return (
    <div className={styles.frame}>
      <div
        ref={scroller}
        className={styles.scroller}
        onScroll={(event) => setAbove(event.currentTarget.scrollTop > density['row.feed'])}
        onPointerOver={(event) => {
          const row = event.target instanceof Element ? event.target.closest('[data-key]') : null;
          pointed.current = row?.getAttribute('data-key') ?? null;
        }}
        onPointerLeave={() => {
          pointed.current = null;
        }}
      >
        <ul className={styles.list} style={{ height: list.getTotalSize() }}>
          {list.getVirtualItems().map((item) => {
            const row = rows[item.index];
            if (!row) return null;
            return (
              <li
                key={item.key}
                data-key={row.key}
                className={styles.item}
                style={{ transform: `translateY(${item.start}px)` }}
              >
                {row.type === 'section' ? (
                  <h3 className={styles.section}>
                    {SECTION_NAMES[row.key]} <span className={styles.count}>{row.count}</span>
                  </h3>
                ) : row.type === 'group' ? (
                  <GroupRow
                    incidents={row.incidents}
                    expanded={row.expanded}
                    selected={rowIncident(row)?.id === selected}
                    onToggle={() => onToggleGroup(row.key)}
                  />
                ) : (
                  <AlertRow
                    incident={row.incident}
                    description={
                      tags.get(row.incident.plant)?.get(topTag(row.incident) ?? '')?.description ?? null
                    }
                    now={clocks.get(row.incident.plant) ?? null}
                    selected={row.incident.id === selected}
                    grouped={row.grouped}
                    onSelect={onSelect}
                  />
                )}
              </li>
            );
          })}
        </ul>
      </div>
      {above ? (
        <button type="button" className={styles.top} onClick={() => list.scrollToOffset(0)}>
          Back to the newest
        </button>
      ) : null}
    </div>
  );
}
