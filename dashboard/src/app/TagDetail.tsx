import { useQuery } from '@tanstack/react-query';
import type { Ref } from 'react';
import { streamQuery } from '@/api/stream';
import type { useFeed } from '@/features/alerts-feed/useFeed';
import type { TrendMover } from '@/features/tag/TagTrend';
import { TagView } from '@/features/tag/TagView';
import { silenceOf } from '@/lib/freshness';
import type { TagWindow } from '@/lib/tagWindow';
import { PlantTimeContext } from '@/ui/plantTime';
import { Front } from './Front';

type Props = {
  tag: { plant: string; name: string };
  window: TagWindow;
  feed: ReturnType<typeof useFeed>;
  mover: Ref<TrendMover>;
  /** Where closing leads. */
  back: string;
  onWindow: (window: TagWindow) => void;
  onSelect: (id: string) => void;
  onOpenDiagram: () => void;
  onClose: () => void;
};

/** One tag, in place of the alarm and the copilot. The feed stays. */
export function TagDetail({ tag, window, feed, mover, back, ...on }: Props) {
  const { data: stream } = useQuery(streamQuery);
  return (
    <PlantTimeContext value={feed.times(tag.plant)}>
      <Front name="Tag">
        <TagView
          plant={tag.plant}
          tag={tag.name}
          plants={feed.plants}
          incidents={feed.incidents}
          clock={feed.clocks.get(tag.plant) ?? null}
          silence={silenceOf(tag.plant, feed, stream)}
          mover={mover}
          window={window}
          back={back}
          {...on}
        />
      </Front>
    </PlantTimeContext>
  );
}
