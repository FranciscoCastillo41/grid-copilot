import { queryOptions, type UseQueryResult, useQuery } from '@tanstack/react-query';
import type { TagHistory } from '@/api/plants';
import type { components } from '@/gen/alerts-api';
import type { TagWindow } from '@/lib/tagWindow';
import { ChartFailure } from '@/ui/ChartFailure';
import { Failure } from '@/ui/Failure';
import { Message } from '@/ui/Message';
import { usePlantTime } from '@/ui/plantTime';
import { StaleBanner } from '@/ui/StaleBanner';
import styles from './TagPlot.module.css';

type Schemas = components['schemas'];
type Props = {
  tag: string;
  known: Schemas['Tag'] | undefined;
  readings: UseQueryResult<TagHistory>;
  /** Whether the chart may load yet. */
  enabled: boolean;
  /** The ends of what the service keeps; null while unknown, or when it keeps nothing. */
  held: { oldest: number; newest: number } | null;
  window: TagWindow;
  /** Whether another stretch of time is on its way. */
  waiting: boolean;
  data: 'arriving' | 'stopped' | 'ended';
  alarms: readonly Schemas['Incident'][];
  onWindow: (window: TagWindow) => void;
};

const chartQuery = queryOptions({
  queryKey: ['tag-chart'],
  queryFn: () => import('./TagChart'),
  staleTime: Number.POSITIVE_INFINITY,
});

/** The trend itself, or why there is none. */
export function TagPlot({ readings, enabled, held, ...rest }: Props) {
  const time = usePlantTime();
  const chart = useQuery({ ...chartQuery, enabled });
  const history = readings.data?.history;
  if (!history && readings.error) {
    return (
      <Failure
        title="The trend could not be loaded"
        error={readings.error}
        onRetry={() => readings.refetch()}
      />
    );
  }
  if (chart.error) return <ChartFailure error={chart.error} />;
  if (!history || !chart.data) {
    return (
      <div className={styles.waiting} role="status" aria-label="Loading trend">
        <span className={styles.reading} />
        <span className={styles.plot} />
      </div>
    );
  }
  if (!held) {
    return (
      <Message>
        The service holds no readings for this plant yet. They start again after each restart.
      </Message>
    );
  }
  const { until } = rest.window;
  if (history.start_ts_ms === null || (until !== null && until < held.oldest)) {
    return (
      <Message>
        No readings are kept from this time. They run from {time.dateTime(held.oldest)} to{' '}
        {time.dateTime(held.newest)}.
      </Message>
    );
  }
  const { TagChart } = chart.data;
  return (
    <>
      {readings.error !== null || readings.failureCount > 1 ? (
        <StaleBanner
          what="The trend is not updating"
          detail={`Readings stop at ${time.clock(history.newest_ts_ms ?? held.newest)}. Trying again.`}
        />
      ) : null}
      <TagChart {...rest} history={history} held={{ ...held, start: history.start_ts_ms }} />
    </>
  );
}
