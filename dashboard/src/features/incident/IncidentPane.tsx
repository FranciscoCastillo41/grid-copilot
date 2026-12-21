import { type UseQueryResult, useQuery } from '@tanstack/react-query';
import type { Ref } from 'react';
import { streamQuery } from '@/api/stream';
import type { components } from '@/gen/alerts-api';
import { formatClock, formatDateTime } from '@/lib/time';
import { Failure } from '@/ui/Failure';
import { Panel } from '@/ui/Panel';
import { Skeleton } from '@/ui/Skeleton';
import { StaleBanner } from '@/ui/StaleBanner';
import { IncidentPanel } from './IncidentPanel';

type Schemas = components['schemas'];
type Props = {
  incident: Schemas['Incident'] | undefined;
  /** The read of this one incident, for its loading and failed states. */
  query: UseQueryResult<Schemas['Incident']>;
  tags: ReadonlyMap<string, ReadonlyMap<string, Schemas['Tag']>>;
  clocks: ReadonlyMap<string, number>;
  stalePlants: ReadonlySet<string>;
  headingRef: Ref<HTMLHeadingElement>;
  onAcknowledge: () => void;
};

/** The selected incident, with a warning when its data or the live feed has stopped. */
export function IncidentPane({
  incident,
  query,
  tags,
  clocks,
  stalePlants,
  headingRef,
  onAcknowledge,
}: Props) {
  const { data: stream } = useQuery(streamQuery);
  if (!incident) {
    return (
      <Panel title="Incident">
        {query.isPending ? (
          <Skeleton rows={6} label="Loading incident" />
        ) : (
          <Failure
            title="This incident could not be loaded"
            error={query.error}
            onRetry={() => query.refetch()}
          />
        )}
      </Panel>
    );
  }
  const clock = clocks.get(incident.plant) ?? null;
  const stale = stalePlants.has(incident.plant);
  const warning = stale ? (
    <StaleBanner
      what={`No data from ${incident.plant}`}
      detail={clock === null ? 'None has arrived yet.' : `Since ${formatDateTime(clock)}, plant time.`}
    />
  ) : stream?.kind === 'down' ? (
    <StaleBanner what="This incident is not updating" detail={`Since ${formatClock(stream.since)}.`} />
  ) : null;
  return (
    <IncidentPanel
      incident={incident}
      tags={tags.get(incident.plant)}
      now={warning === null ? clock : null}
      warning={warning}
      headingRef={headingRef}
      onAcknowledge={onAcknowledge}
    />
  );
}
