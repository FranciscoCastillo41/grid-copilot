import { useQuery } from '@tanstack/react-query';
import { similarQuery } from '@/api/incidents';
import type { components } from '@/gen/alerts-api';
import { verdicts } from '@/lib/describe';
import { formatDuration } from '@/lib/time';
import { Failure } from '@/ui/Failure';
import { usePlantTime } from '@/ui/plantTime';
import { Skeleton } from '@/ui/Skeleton';
import styles from './CopilotPane.module.css';

type Incident = components['schemas']['Incident'];
type Props = { incident: Incident; onSelect: (id: string) => void };

const tagsOf = (incident: Incident) => incident.evidence?.top_tags?.map(({ tag }) => tag) ?? [];

/** Earlier alarms on the same plant that share a top tag, and what people made of them. Works without the copilot. */
export function SimilarIncidents({ incident, onSelect }: Props) {
  const time = usePlantTime();
  const similar = useQuery(similarQuery(incident));
  const mine = new Set(tagsOf(incident));
  return (
    <section>
      <h3 className={styles.heading}>Seen before</h3>
      {similar.isPending ? (
        <Skeleton rows={2} label="Loading earlier alarms" />
      ) : !similar.data ? (
        <Failure
          title="Earlier alarms could not be loaded"
          error={similar.error}
          onRetry={() => similar.refetch()}
        />
      ) : similar.data.length === 0 ? (
        <p className={styles.quiet}>No earlier alarm on {incident.plant} involves these tags.</p>
      ) : (
        <ul className={styles.list}>
          {similar.data.map((earlier) => (
            <li key={earlier.id}>
              <button type="button" className={styles.earlier} onClick={() => onSelect(earlier.id)}>
                <span className={styles.line}>
                  <span>{time.dateTime(earlier.start_ts_ms)}</span>
                  <span>{earlier.verdict ? verdicts[earlier.verdict] : 'No verdict'}</span>
                </span>
                <span className={`${styles.line} ${styles.source}`}>
                  <span className={styles.tags}>
                    {tagsOf(earlier)
                      .filter((tag) => mine.has(tag))
                      .join(', ')}
                  </span>
                  <span className={styles.lasted}>
                    {earlier.end_ts_ms === undefined
                      ? 'no end recorded'
                      : `lasted ${formatDuration(earlier.end_ts_ms - earlier.start_ts_ms)}`}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
