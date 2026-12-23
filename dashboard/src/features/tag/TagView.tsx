import { type UseQueryResult, useQuery } from '@tanstack/react-query';
import type { ReactNode, Ref } from 'react';
import { tagsQuery } from '@/api/plants';
import type { components } from '@/gen/alerts-api';
import type { Silence } from '@/lib/freshness';
import type { TagWindow } from '@/lib/tagWindow';
import { DetailPane } from '@/ui/DetailPane';
import { Failure } from '@/ui/Failure';
import { Message } from '@/ui/Message';
import { PlantProcess } from '@/ui/PlantProcess';
import { usePlantTime } from '@/ui/plantTime';
import { SilenceBanner } from '@/ui/SilenceBanner';
import { Skeleton } from '@/ui/Skeleton';
import { Readings } from './Readings';
import { TagAlarms } from './TagAlarms';
import { TagTrend, type TrendMover } from './TagTrend';
import styles from './TagView.module.css';
import { useTagAlarms } from './useTagAlarms';

type Schemas = components['schemas'];
type Props = {
  plant: string;
  tag: string;
  plants: UseQueryResult<Schemas['Plant'][]>;
  /** Alarms not resolved yet; undefined until they have been read. */
  incidents: readonly Schemas['Incident'][] | undefined;
  /** The plant's own time, or null before its first frame. */
  clock: number | null;
  silence: Silence | null;
  window: TagWindow;
  mover: Ref<TrendMover>;
  /** Where closing leads. */
  back: string;
  onWindow: (window: TagWindow) => void;
  onSelect: (id: string) => void;
  /** Opens the diagram of the process it is in. */
  onOpenDiagram: () => void;
  onClose: () => void;
};

/** One tag on its own: a long trend, its alarms, and its readings second by second (DESIGN.md 4.1, level 4). */
export function TagView(props: Props) {
  const time = usePlantTime();
  const { plant, tag, plants, incidents, clock, silence, window, mover, back } = props;
  const own = plants.data?.find(({ id }) => id === plant);
  const tags = useQuery({ ...tagsQuery(plant), enabled: own !== undefined });
  const known = tags.data?.get(tag);
  const ended = own?.state === 'done';
  const alarms = useTagAlarms(plant, tag, incidents);

  const body = (): ReactNode => {
    if (plants.isPending) return <Skeleton rows={6} label="Loading plants" />;
    if (!plants.data) {
      return (
        <Failure title="Plants could not be loaded" error={plants.error} onRetry={() => plants.refetch()} />
      );
    }
    if (!own) {
      return <Message>The alert service is watching no plant called {plant}.</Message>;
    }
    if (tags.data && !known) {
      return (
        <Message>
          {plant} sends no tag called {tag}.
        </Message>
      );
    }
    return (
      <>
        {tags.error ? (
          <Failure
            title="What this tag measures could not be loaded"
            error={tags.error}
            onRetry={() => tags.refetch()}
          />
        ) : null}
        <TagTrend
          ref={mover}
          data={ended ? 'ended' : silence ? 'stopped' : 'arriving'}
          plant={plant}
          tag={tag}
          known={known}
          clock={clock}
          window={window}
          alarms={alarms.list}
          onWindow={props.onWindow}
        />
        <div className={styles.columns}>
          <TagAlarms
            tag={tag}
            alarms={alarms}
            now={silence || ended ? null : clock}
            onSelect={props.onSelect}
          />
          <Readings plant={plant} tag={tag} known={known} until={window.until} clock={clock} ended={ended} />
        </div>
      </>
    );
  };

  return (
    <DetailPane
      label="Tag"
      title={
        <>
          <span className={styles.tag}>{tag}</span> {known?.description}
        </>
      }
      meta={
        <>
          <PlantProcess plant={plant} tag={tag} onOpenDiagram={props.onOpenDiagram} />
          {ended && clock !== null ? ` · data ended ${time.dateTime(clock)}` : ''}
          {time.whose ? ` · ${time.whose}` : ''}
          {known && !known.used_by_model ? ' · not used by the detector' : ''}
        </>
      }
      warning={silence ? <SilenceBanner silence={silence} plant={plant} what="This tag" /> : null}
      back={back}
      onClose={props.onClose}
    >
      {body()}
    </DetailPane>
  );
}
