import { useVirtualizer } from '@tanstack/react-virtual';
import { type RefObject, useCallback, useLayoutEffect, useRef } from 'react';
import type { components } from '@/gen/alerts-api';
import { type FeedRow, rowIncident } from '@/lib/feed';
import type { Silence } from '@/lib/freshness';
import { topTag } from '@/lib/incidents';
import { heightOf, scrollShift } from '@/lib/scroll';
import type { PlantTime } from '@/lib/time';
import { AlertRow } from './AlertRow';
import styles from './FeedList.module.css';
import { GroupRow } from './GroupRow';

type Tag = components['schemas']['Tag'];
type Props = {
  rows: readonly FeedRow[];
  selected: string | null;
  followFocus: RefObject<boolean>;
  clocks: ReadonlyMap<string, number>;
  /** How a plant's times are written. */
  times: (plant: string) => PlantTime;
  /** There are more than the list holds, so its count is a minimum. */
  more: boolean;
  /** Why what is known about a plant's alarms may be out of date; null while it is not. */
  silenceOf: (plant: string) => Silence | null;
  tags: ReadonlyMap<string, ReadonlyMap<string, Tag>>;
  onSelect: (id: string) => void;
  onToggleGroup: (group: Extract<FeedRow, { type: 'group' }>) => void;
};

const SECTION_NAMES = {
  open: 'New',
  acknowledged: 'Acknowledged',
  cleared: 'Cleared',
  resolved: 'Resolved',
} as const;
/** Unacknowledged alarms in these rows. */
const countNew = (rows: readonly FeedRow[]) =>
  rows
    .flatMap((row) =>
      row.type === 'alert' ? [row.incident] : row.type === 'group' && !row.expanded ? row.incidents : [],
    )
    .filter((incident) => incident.status === 'open').length;

/** The feed's rows, virtualised: 5,000 alarms scroll like 50. */
export function FeedList({
  rows,
  selected,
  followFocus,
  clocks,
  times,
  more,
  silenceOf,
  tags,
  onSelect,
  onToggleGroup,
}: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const pointed = useRef<string | null>(null);
  const previous = useRef(rows);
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

  // Runs when a row becomes the selected one, or is first drawn as it after a long jump.
  const takeFocus = useCallback(
    (row: HTMLLIElement | null) => {
      if (!row || !followFocus.current) return;
      followFocus.current = false;
      row.querySelector('button')?.focus({ preventScroll: true });
    },
    [followFocus],
  );
  const firstInView = list.range?.startIndex ?? 0;
  const newAbove = countNew(rows.slice(0, firstInView));

  return (
    <div className={styles.frame}>
      <div
        ref={scroller}
        className={styles.scroller}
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
                ref={rowIncident(row)?.id === selected ? takeFocus : undefined}
                className={styles.item}
                style={{ transform: `translateY(${item.start}px)` }}
              >
                {row.type === 'section' ? (
                  <h3 className={styles.section}>
                    {SECTION_NAMES[row.key]}{' '}
                    <span className={styles.count}>
                      {row.count}
                      {more ? '+' : ''}
                    </span>
                  </h3>
                ) : row.type === 'group' ? (
                  <GroupRow
                    incidents={row.incidents}
                    expanded={row.expanded}
                    selected={rowIncident(row)?.id === selected}
                    onToggle={() => onToggleGroup(row)}
                  />
                ) : (
                  <AlertRow
                    incident={row.incident}
                    description={
                      tags.get(row.incident.plant)?.get(topTag(row.incident) ?? '')?.description ?? null
                    }
                    silence={silenceOf(row.incident.plant)}
                    now={clocks.get(row.incident.plant) ?? null}
                    time={times(row.incident.plant)}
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
      {firstInView > 1 ? (
        <button type="button" className={styles.top} onClick={() => list.scrollToOffset(0)}>
          {newAbove > 0 ? `${newAbove} new above` : 'Back to top'}
        </button>
      ) : null}
    </div>
  );
}
