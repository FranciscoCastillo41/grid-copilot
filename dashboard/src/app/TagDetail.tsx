import { useQuery } from '@tanstack/react-query';
import type { Ref } from 'react';
import { streamQuery } from '@/api/stream';
import type { useFeed } from '@/features/alerts-feed/useFeed';
import type { TrendMover } from '@/features/tag/TagTrend';
import { TagView } from '@/features/tag/TagView';
import { silenceOf } from '@/lib/freshness';
import type { TagWindow } from '@/lib/tagWindow';
import { PaneBoundary } from '@/ui/PaneBoundary';
import styles from './TagDetail.module.css';

type Props = {
  tag: { plant: string; name: string };
  window: TagWindow;
  feed: ReturnType<typeof useFeed>;
  mover: Ref<TrendMover>;
  /** Whether an alarm is waiting behind it. */
  overAlarm: boolean;
  onWindow: (window: TagWindow) => void;
  onSelect: (id: string) => void;
  onClose: () => void;
};

/** One tag, in place of the alarm and the copilot. The feed stays. */
export function TagDetail({ tag, window, feed, mover, overAlarm, onWindow, onSelect, onClose }: Props) {
  const { data: stream } = useQuery(streamQuery);
  return (
    <div className={styles.tag}>
      <PaneBoundary name="Tag">
        <TagView
          plant={tag.plant}
          tag={tag.name}
          plants={feed.plants}
          incidents={feed.incidents}
          clock={feed.clocks.get(tag.plant) ?? null}
          silence={silenceOf(tag.plant, feed, stream)}
          mover={mover}
          window={window}
          back={overAlarm ? 'Back to the alarm' : 'Close'}
          onWindow={onWindow}
          onSelect={onSelect}
          onClose={onClose}
        />
      </PaneBoundary>
    </div>
  );
}
