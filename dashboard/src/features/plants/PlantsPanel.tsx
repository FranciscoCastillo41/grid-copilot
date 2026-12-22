import type { UseQueryResult } from '@tanstack/react-query';
import type { components } from '@/gen/alerts-api';
import { plantFreshness } from '@/lib/freshness';
import { timeIn } from '@/lib/time';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import { Failure } from '@/ui/Failure';
import { LinkButton } from '@/ui/LinkButton';
import { Message } from '@/ui/Message';
import { Panel } from '@/ui/Panel';
import { PlantFreshness } from '@/ui/PlantFreshness';
import { Skeleton } from '@/ui/Skeleton';
import { StaleBanner } from '@/ui/StaleBanner';
import { useNow } from '@/ui/useNow';
import styles from './PlantsPanel.module.css';

type Schemas = components['schemas'];
type Props = {
  plants: UseQueryResult<Schemas['Plant'][]>;
  /** Undefined until the list has been read. */
  incidents: readonly Schemas['Incident'][] | undefined;
  /** Opens a plant's diagram. */
  onOpen: (plant: string) => void;
};

/** Every plant at a glance: alarms still going, by priority, and whether its data is arriving. */
export function PlantsPanel({ plants, incidents, onOpen }: Props) {
  const now = useNow();
  if (plants.isPending) {
    return (
      <Panel title="Plants">
        <Skeleton rows={3} label="Loading plants" />
      </Panel>
    );
  }
  if (!plants.data) {
    return (
      <Panel title="Plants">
        <Failure title="Plants could not be loaded" error={plants.error} onRetry={() => plants.refetch()} />
      </Panel>
    );
  }
  const inAlarm = incidents?.filter((i) => i.status === 'open' || i.status === 'acknowledged');
  return (
    <Panel title="Plants">
      {plants.isError ? (
        <StaleBanner what="Plant status is not updating" detail={plants.error.message} />
      ) : null}
      {plants.data.length === 0 ? (
        <Message>The alert service is watching no plants.</Message>
      ) : (
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">Plant</th>
              <th scope="col">In alarm</th>
              <th scope="col">Data</th>
              <th scope="col">Last reading</th>
            </tr>
          </thead>
          <tbody>
            {plants.data.map((plant) => {
              const own = (inAlarm ?? []).filter((i) => i.plant === plant.id);
              const time = timeIn(plant.time_zone);
              const high = own.filter((i) => i.severity === 'high').length;
              const low = own.length - high;
              return (
                <tr key={plant.id}>
                  <th scope="row">
                    <LinkButton onClick={() => onOpen(plant.id)}>{plant.id}</LinkButton>
                  </th>
                  <td>
                    <span className={styles.counts}>
                      {high > 0 ? (
                        <span className={styles.count}>
                          <AlarmGlyph alarm="p1" /> {high} high
                        </span>
                      ) : null}
                      {low > 0 ? (
                        <span className={styles.count}>
                          <AlarmGlyph alarm="p2" /> {low} low
                        </span>
                      ) : null}
                      {inAlarm === undefined ? 'Unknown' : own.length === 0 ? 'None' : null}
                    </span>
                  </td>
                  <td>
                    <PlantFreshness freshness={plantFreshness(plant, plants.dataUpdatedAt, now)} />
                  </td>
                  <td>
                    {plant.last_frame_ts_ms > 0
                      ? [time.dateTime(plant.last_frame_ts_ms), time.whose].filter(Boolean).join(', ')
                      : 'No data yet'}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Panel>
  );
}
