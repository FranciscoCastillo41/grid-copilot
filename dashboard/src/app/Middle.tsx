import { Activity, type ReactNode, type Ref } from 'react';
import type { useFeed } from '@/features/alerts-feed/useFeed';
import { PlantsPanel } from '@/features/plants/PlantsPanel';
import type { TrendMover } from '@/features/tag/TagTrend';
import { PaneBoundary } from '@/ui/PaneBoundary';
import styles from './Console.module.css';
import { DiagramDetail } from './DiagramDetail';
import { HandoverDetail } from './HandoverDetail';
import { TagDetail } from './TagDetail';
import type { usePlace } from './usePlace';

type Props = {
  place: ReturnType<typeof usePlace>;
  feed: ReturnType<typeof useFeed>;
  operator: string;
  mover: Ref<TrendMover>;
  /** Opens an alarm from the handover. */
  onSelect: (incident: string) => void;
  /** Opens the diagram of what is in front. */
  onDiagram: () => void;
  /** The selected alarm. */
  children: ReactNode;
};

/**
 * Beside the feed: every plant, or the selected alarm, with a diagram and then a tag, or the handover, in front of it.
 * What is behind keeps its place: closing what is in front shows it as it was left.
 */
export function Middle({ place, feed, operator, mover, onSelect, onDiagram, children }: Props) {
  const { selected, diagram, tag, handover, window, front, openTag, openDiagram } = place;
  const behind = selected === null ? 'Close' : 'Back to the alarm';
  return (
    <>
      {selected === null && !front ? (
        <div className={styles.overview}>
          <PaneBoundary name="Plants">
            <PlantsPanel
              plants={feed.plants}
              incidents={feed.incidents}
              onOpen={(id) => openDiagram(id, 'P1')}
            />
          </PaneBoundary>
        </div>
      ) : null}
      {selected === null ? null : <Activity mode={front ? 'hidden' : 'visible'}>{children}</Activity>}
      {diagram ? (
        <Activity mode={tag ? 'hidden' : 'visible'}>
          <DiagramDetail
            diagram={diagram}
            feed={feed}
            back={behind}
            onOpenDiagram={openDiagram}
            onOpenTag={openTag}
            onClose={place.closeFront}
          />
        </Activity>
      ) : null}
      {handover ? (
        <HandoverDetail
          shift={handover}
          feed={feed}
          operator={operator}
          back={behind}
          onShift={place.openHandover}
          onSelect={onSelect}
          onClose={place.closeFront}
        />
      ) : null}
      {tag ? (
        <TagDetail
          key={`${tag.plant}/${tag.name}`}
          tag={tag}
          window={window}
          feed={feed}
          mover={mover}
          back={diagram ? 'Back to the diagram' : behind}
          onWindow={place.setWindow}
          onSelect={place.select}
          onOpenDiagram={onDiagram}
          onClose={place.closeTag}
        />
      ) : null}
    </>
  );
}
