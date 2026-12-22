import { useQuery } from '@tanstack/react-query';
import { streamQuery } from '@/api/stream';
import type { useFeed } from '@/features/alerts-feed/useFeed';
import { HandoverView } from '@/features/handover/HandoverView';
import { silenceOf } from '@/lib/freshness';
import type { ShiftKey } from '@/lib/handover';
import { Front } from './Front';

type Props = {
  shift: ShiftKey;
  feed: ReturnType<typeof useFeed>;
  operator: string;
  /** Where closing leads. */
  back: string;
  onShift: (shift: ShiftKey) => void;
  onSelect: (incident: string) => void;
  onClose: () => void;
};

/** What the next shift needs to know, in place of the alarm. */
export function HandoverDetail({ feed, ...rest }: Props) {
  const { data: stream } = useQuery(streamQuery);
  const { plants, active, incidents, moreCleared, tags, times } = feed;
  return (
    <Front name="Shift handover">
      <HandoverView
        source={{
          plants,
          incidents,
          moreCleared,
          tags,
          times,
          deafSince: stream?.kind === 'down' ? stream.since : null,
          silenceOf: (plant) => silenceOf(plant, feed, stream),
        }}
        error={active.data ? null : active.error}
        onRetry={() => {
          if (!active.data) void active.refetch();
          if (!plants.data) void plants.refetch();
        }}
        {...rest}
      />
    </Front>
  );
}
