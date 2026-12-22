import { useQuery } from '@tanstack/react-query';
import { streamQuery } from '@/api/stream';
import type { useFeed } from '@/features/alerts-feed/useFeed';
import { ProcessView } from '@/features/plant-mimic/ProcessView';
import { silenceOf } from '@/lib/freshness';
import type { ProcessKey } from '@/lib/incidents';
import { PlantTimeContext } from '@/ui/plantTime';
import { Front } from './Front';

type Props = {
  diagram: { plant: string; process: ProcessKey };
  feed: ReturnType<typeof useFeed>;
  /** Where closing leads. */
  back: string;
  onOpenDiagram: (plant: string, process: ProcessKey) => void;
  onOpenTag: (plant: string, tag: string) => void;
  onClose: () => void;
};

/** One plant's process, in place of the alarm. */
export function DiagramDetail({ diagram, feed, back, onOpenDiagram, onOpenTag, onClose }: Props) {
  const { data: stream } = useQuery(streamQuery);
  const { plant, process } = diagram;
  return (
    <PlantTimeContext value={feed.times(plant)}>
      <Front name="Plant diagram">
        <ProcessView
          plant={plant}
          process={process}
          plants={feed.plants}
          incidents={feed.incidents}
          clock={feed.clocks.get(plant) ?? null}
          silence={silenceOf(plant, feed, stream)}
          back={back}
          onProcess={(next) => onOpenDiagram(plant, next)}
          onOpenTag={(tag) => onOpenTag(plant, tag)}
          onClose={onClose}
        />
      </Front>
    </PlantTimeContext>
  );
}
