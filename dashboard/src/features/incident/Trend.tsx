import { queryOptions, useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { historyQuery } from '@/api/plants';
import type { components } from '@/gen/alerts-api';
import { whenIdle } from '@/lib/idle';
import { formatDateTime } from '@/lib/time';
import { trendTags } from '@/lib/trend';
import { Failure } from '@/ui/Failure';
import { Message } from '@/ui/Message';
import { TrendSkeleton } from './TrendSkeleton';

type Schemas = components['schemas'];
type Props = {
  incident: Schemas['Incident'];
  tags: ReadonlyMap<string, Schemas['Tag']> | undefined;
};

// The chart library loads with the first trend, not with the console. A query, so a failure stays inside this section.
const chartQuery = queryOptions({
  queryKey: ['trend-chart'],
  queryFn: () => import('./TrendStrips'),
  staleTime: Number.POSITIVE_INFINITY,
});

/** What the score and the top tags did before, during and after the alarm (DESIGN.md 8.3, 8.4). */
export function Trend({ incident, tags }: Props) {
  // Asks and draws only after the alarm itself is on screen: moving through the feed must stay instant.
  const [enabled, setEnabled] = useState(false);
  useEffect(() => whenIdle(() => setEnabled(true)), []);
  const readings = useQuery({ ...historyQuery(incident), enabled });
  const chart = useQuery({ ...chartQuery, enabled });
  const history = readings.data;
  if (!history && readings.error) {
    return (
      <Failure
        title="The trend could not be loaded"
        error={readings.error}
        onRetry={() => readings.refetch()}
      />
    );
  }
  if (chart.error) {
    // Some browsers remember a module that failed to load, and a new release may have removed it: only a new page helps.
    return (
      <Failure
        title="The chart could not be loaded"
        error={chart.error}
        action="Reload the page"
        onRetry={() => window.location.reload()}
      />
    );
  }
  if (!history || !chart.data) return <TrendSkeleton strips={1 + trendTags(incident).length} />;
  if (history.oldest_ts_ms === null) {
    return (
      <Message>
        The service holds no readings for this plant yet. They start again after each restart.
      </Message>
    );
  }
  if (history.start_ts_ms === null) {
    return (
      <Message>
        This alarm is older than the readings the service keeps, which start at{' '}
        {formatDateTime(history.oldest_ts_ms)}.
      </Message>
    );
  }
  const { TrendStrips } = chart.data;
  return (
    <TrendStrips
      history={history}
      start={history.start_ts_ms}
      incident={incident}
      tags={tags}
      // One failed request is a hiccup; the next try is a second away.
      outdated={readings.error !== null || readings.failureCount > 1}
    />
  );
}
