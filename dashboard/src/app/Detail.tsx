import { type UseQueryResult, useQuery } from '@tanstack/react-query';
import type { RefObject } from 'react';
import type { IncidentAction } from '@/api/actions';
import { streamQuery } from '@/api/stream';
import type { useFeed } from '@/features/alerts-feed/useFeed';
import { CopilotPane } from '@/features/copilot/CopilotPane';
import { IncidentActions } from '@/features/incident/IncidentActions';
import { IncidentPane } from '@/features/incident/IncidentPane';
import type { components } from '@/gen/alerts-api';
import { silenceOf } from '@/lib/freshness';
import { PaneBoundary } from '@/ui/PaneBoundary';
import type { PopupName } from './commands';
import styles from './Detail.module.css';

type Incident = components['schemas']['Incident'];
type Props = {
  /** Undefined until it has been read. */
  incident: Incident | undefined;
  query: UseQueryResult<Incident>;
  feed: ReturnType<typeof useFeed>;
  operator: string;
  popup: PopupName | null;
  headings: Record<'incident' | 'trend' | 'copilot', RefObject<HTMLHeadingElement | null>>;
  onPopup: (popup: PopupName | null) => void;
  onRecord: (action: (operator: string) => IncidentAction) => void;
  onSelect: (id: string) => void;
};

/** The selected incident and, beside it, the copilot. */
export function Detail(props: Props) {
  const { incident, query, feed, operator, popup, headings, onPopup, onRecord, onSelect } = props;
  const { data: stream } = useQuery(streamQuery);
  const silence = incident ? silenceOf(incident.plant, feed, stream) : null;
  return (
    <div className={styles.detail}>
      <PaneBoundary name="Incident" key={incident?.id}>
        <IncidentPane
          incident={incident}
          query={query}
          tags={feed.tags}
          clocks={feed.clocks}
          silence={silence}
          headingRef={headings.incident}
          trendRef={headings.trend}
          actions={
            incident ? (
              <IncidentActions
                incident={incident}
                popup={popup === 'verdict' || popup === 'resolve' ? popup : null}
                onPopup={onPopup}
                onRecord={onRecord}
              />
            ) : null
          }
        />
      </PaneBoundary>
      {incident ? (
        <PaneBoundary name="Copilot" key={`copilot ${incident.id}`}>
          <CopilotPane
            incident={incident}
            tags={feed.tags.get(incident.plant)}
            silence={silence}
            operator={operator}
            popup={popup === 'fieldMessage' || popup === 'securityPack' ? popup : null}
            onPopup={onPopup}
            onSelect={onSelect}
            headingRef={headings.copilot}
          />
        </PaneBoundary>
      ) : null}
    </div>
  );
}
