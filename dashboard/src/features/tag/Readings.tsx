import { useQuery } from '@tanstack/react-query';
import { readingsQuery } from '@/api/plants';
import type { components } from '@/gen/alerts-api';
import { deviation } from '@/lib/describe';
import { formatSigma, formatValue } from '@/lib/format';
import { Failure } from '@/ui/Failure';
import { Message } from '@/ui/Message';
import { usePlantTime } from '@/ui/plantTime';
import { Skeleton } from '@/ui/Skeleton';
import { StaleBanner } from '@/ui/StaleBanner';
import styles from './Readings.module.css';

type Props = {
  plant: string;
  tag: string;
  known: components['schemas']['Tag'] | undefined;
  until: number | null;
  /** The plant's own time, or null before its first frame. */
  clock: number | null;
  /** No more readings will come. */
  ended: boolean;
};

const SECONDS = 60;

/** The last minute on screen as numbers, one row per second, newest first. A second without a reading says so. */
export function Readings({ plant, tag, known, until, clock, ended }: Props) {
  const time = usePlantTime();
  const history = useQuery({
    ...readingsQuery(plant, tag, until, clock, ended),
    // Its rows carry their own times, so the last minute can stay until the next is there.
    placeholderData: (last) => last,
  });
  const { start_ts_ms: start, step_s = 1 } = history.data ?? {};
  const rows = (history.data?.tags[0]?.max ?? [])
    .map((value, i) => ({ at: (start ?? 0) + i * step_s * 1000, value }))
    .slice(-SECONDS)
    .reverse();
  return (
    <section>
      <h3 className={styles.heading}>Second by second</h3>
      {history.data && (history.error || history.failureCount > 1) ? (
        <StaleBanner
          what="These readings are not updating"
          detail={`They stop at ${time.clock(history.data.newest_ts_ms ?? 0)}. Trying again.`}
        />
      ) : null}
      {history.isPending ? (
        <Skeleton rows={6} label="Loading readings" />
      ) : !history.data ? (
        <Failure
          title="The readings could not be loaded"
          error={history.error}
          onRetry={() => history.refetch()}
        />
      ) : rows.length === 0 ? (
        <Message>No readings are held for this minute.</Message>
      ) : (
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">Time</th>
              <th scope="col">Reading{known?.unit ? `, ${known.unit}` : ''}</th>
              <th scope="col">Off by</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ at, value }) => {
              const place = deviation({ ...known, value });
              return (
                <tr key={at}>
                  <th scope="row">{time.clock(at)}</th>
                  <td>{value === null ? 'No reading' : formatValue(value)}</td>
                  <td>{place ? formatSigma(place.sigmas) : ''}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
