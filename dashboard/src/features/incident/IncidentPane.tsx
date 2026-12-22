import type { UseQueryResult } from '@tanstack/react-query';
import type { ReactNode, Ref } from 'react';
import type { components } from '@/gen/alerts-api';
import type { Silence } from '@/lib/freshness';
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
  /** Why the incident may be out of date, or null while its data is arriving. */
  silence: Silence | null;
  headingRef: Ref<HTMLHeadingElement>;
  trendRef: Ref<HTMLHeadingElement>;
  actions: ReactNode;
};

/** The selected incident, with a warning when its data or the live feed has stopped. */
export function IncidentPane(props: Props) {
  const { incident, query, tags, clocks, silence, headingRef, trendRef, actions } = props;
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
  const warning =
    silence === null ? null : silence.kind === 'plant' ? (
      <StaleBanner
        what={`No data from ${incident.plant}`}
        detail={
          silence.since === null
            ? 'None has arrived yet.'
            : `Since ${formatDateTime(silence.since)}, plant time.`
        }
      />
    ) : (
      <StaleBanner what="This incident is not updating" detail={`Since ${formatClock(silence.since)}.`} />
    );
  return (
    <IncidentPanel
      incident={incident}
      tags={tags.get(incident.plant)}
      now={silence === null ? (clocks.get(incident.plant) ?? null) : null}
      warning={warning}
      headingRef={headingRef}
      trendRef={trendRef}
      actions={actions}
    />
  );
}
