import type { UseQueryResult } from '@tanstack/react-query';
import type { ReactNode, Ref } from 'react';
import type { components } from '@/gen/alerts-api';
import type { Silence } from '@/lib/freshness';
import { Failure } from '@/ui/Failure';
import { Panel } from '@/ui/Panel';
import { SilenceBanner } from '@/ui/SilenceBanner';
import { Skeleton } from '@/ui/Skeleton';
import { IncidentPanel } from './IncidentPanel';

type Schemas = components['schemas'];
type Props = {
  incident: Schemas['Incident'] | undefined;
  /** The read of this one incident, for its loading and failed states. */
  query: UseQueryResult<Schemas['Incident']>;
  tags: ReadonlyMap<string, ReadonlyMap<string, Schemas['Tag']>>;
  clocks: ReadonlyMap<string, number>;
  /** Its plant will send no more data. */
  ended: boolean;
  /** Why the incident may be out of date, or null while its data is arriving. */
  silence: Silence | null;
  headingRef: Ref<HTMLHeadingElement>;
  trendRef: Ref<HTMLHeadingElement>;
  actions: ReactNode;
  onOpenTag: (tag: string) => void;
  onOpenDiagram: () => void;
};

/** The selected incident, with a warning when its data or the live feed has stopped. */
export function IncidentPane(props: Props) {
  const { incident, query, tags, clocks, ended, silence, actions } = props;
  const { headingRef, trendRef, onOpenTag, onOpenDiagram } = props;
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
  return (
    <IncidentPanel
      incident={incident}
      tags={tags.get(incident.plant)}
      now={silence === null ? (clocks.get(incident.plant) ?? null) : null}
      endedAt={ended ? (clocks.get(incident.plant) ?? null) : null}
      warning={
        silence ? <SilenceBanner silence={silence} plant={incident.plant} what="This incident" /> : null
      }
      headingRef={headingRef}
      trendRef={trendRef}
      actions={actions}
      onOpenTag={onOpenTag}
      onOpenDiagram={onOpenDiagram}
    />
  );
}
