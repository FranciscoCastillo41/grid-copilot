import { useQuery } from '@tanstack/react-query';
import type { RefObject } from 'react';
import { streamQuery } from '@/api/stream';
import type { SectionKey } from '@/lib/feed';
import { Button } from '@/ui/Button';
import { Failure } from '@/ui/Failure';
import { Message } from '@/ui/Message';
import { Panel } from '@/ui/Panel';
import { Skeleton } from '@/ui/Skeleton';
import { AckFailures } from './AckFailures';
import styles from './AlertFeed.module.css';
import { FeedList } from './FeedList';
import { FeedStatus } from './FeedStatus';
import type { useFeed } from './useFeed';

type Props = {
  feed: ReturnType<typeof useFeed>;
  /** What the feed is narrowed to, or null for every active alarm. */
  view: SectionKey | null;
  filter: string;
  filterInput: RefObject<HTMLInputElement | null>;
  selected: string | null;
  onFilter: (filter: string) => void;
  onShowAll: () => void;
  onSelect: (id: string) => void;
  onToggleGroup: (key: string) => void;
};

const TITLES = {
  all: 'Alarms',
  open: 'New alarms',
  acknowledged: 'Acknowledged alarms',
  cleared: 'Cleared alarms',
};
const NOTHING = {
  all: 'No active alarms.',
  open: 'No new alarms.',
  acknowledged: 'No acknowledged alarms.',
  cleared: 'No cleared alarms waiting to be resolved.',
};

/** Every alarm not yet resolved, most urgent first. Always on screen: nothing in the console covers it. */
export function AlertFeed({
  feed,
  view,
  filter,
  filterInput,
  selected,
  onFilter,
  onShowAll,
  onSelect,
  onToggleGroup,
}: Props) {
  const { data: stream } = useQuery(streamQuery);
  const { active, rows, burst } = feed;
  const meta =
    burst === null ? (stream?.kind === 'live' ? 'Live' : '') : `Burst: ${burst} alarms in 10 min, grouped`;
  return (
    <Panel title={TITLES[view ?? 'all']} meta={meta}>
      <input
        ref={filterInput}
        type="search"
        className={styles.filter}
        aria-label="Filter alarms"
        placeholder="Filter by tag, plant or priority"
        value={filter}
        onChange={(event) => onFilter(event.currentTarget.value)}
        onKeyDown={(event) => {
          if (event.key === 'Escape' || event.key === 'Enter') event.currentTarget.blur();
        }}
      />
      <FeedStatus />
      {feed.hiddenNew > 0 ? (
        <p className={styles.hidden}>
          {feed.hiddenNew} new {feed.hiddenNew === 1 ? 'alarm is' : 'alarms are'} outside this view.
          <Button quiet onClick={onShowAll}>
            Show all
          </Button>
        </p>
      ) : null}
      {active.isPending ? (
        <Skeleton rows={12} label="Loading alarms" />
      ) : active.isError && !active.data ? (
        <Failure title="Alarms could not be loaded" error={active.error} onRetry={() => active.refetch()} />
      ) : rows.length === 0 ? (
        <Message>
          {filter.trim() === '' ? NOTHING[view ?? 'all'] : `No active alarm matches "${filter}".`}
        </Message>
      ) : (
        <FeedList
          rows={rows}
          selected={selected}
          clocks={feed.clocks}
          tags={feed.tags}
          onSelect={onSelect}
          onToggleGroup={onToggleGroup}
        />
      )}
      <AckFailures />
    </Panel>
  );
}
