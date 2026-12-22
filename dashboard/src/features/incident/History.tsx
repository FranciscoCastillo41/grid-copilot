import { useQuery } from '@tanstack/react-query';
import { incidentQuery } from '@/api/incidents';
import { describeEvent } from '@/lib/describe';
import { Failure } from '@/ui/Failure';
import { usePlantTime } from '@/ui/plantTime';
import { Skeleton } from '@/ui/Skeleton';
import styles from './History.module.css';

type Props = {
  id: string;
  /** Plant time now: today's entries show the clock only. */
  now: number | null;
};

/** The incident's log, newest first: what the detector saw and what people did. */
export function History({ id, now }: Props) {
  const time = usePlantTime();
  const incident = useQuery(incidentQuery(id));
  if (incident.isPending) return <Skeleton rows={2} label="Loading history" />;
  if (!incident.data) {
    return (
      <Failure
        title="History could not be loaded"
        error={incident.error}
        onRetry={() => incident.refetch()}
      />
    );
  }
  return (
    <ol className={styles.list}>
      {incident.data.events?.toReversed().map((stored) => (
        <li key={stored.seq} className={styles.item}>
          <time className={styles.time} dateTime={new Date(stored.event.ts_ms).toISOString()}>
            {time.moment(stored.event.ts_ms, now)}
          </time>
          <span>
            {describeEvent(stored)}
            {stored.event.note ? <span className={styles.note}>{stored.event.note}</span> : null}
          </span>
        </li>
      ))}
    </ol>
  );
}
