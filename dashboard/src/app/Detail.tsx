import { type UseQueryResult, useQuery } from '@tanstack/react-query';
import { type RefObject, useEffect, useRef, useState } from 'react';
import type { IncidentAction } from '@/api/actions';
import { streamQuery } from '@/api/stream';
import type { useFeed } from '@/features/alerts-feed/useFeed';
import { CopilotPane } from '@/features/copilot/CopilotPane';
import { IncidentActions } from '@/features/incident/IncidentActions';
import { IncidentPane } from '@/features/incident/IncidentPane';
import type { components } from '@/gen/alerts-api';
import { silenceOf } from '@/lib/freshness';
import { timeIn } from '@/lib/time';
import { PaneBoundary } from '@/ui/PaneBoundary';
import { PlantTimeContext } from '@/ui/plantTime';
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
  /** The alarm whose title should take the focus when it opens. */
  focusOn: RefObject<string | null>;
  headings: Record<'incident' | 'trend' | 'copilot', RefObject<HTMLHeadingElement | null>>;
  onPopup: (popup: PopupName | null) => void;
  onRecord: (action: (operator: string) => IncidentAction) => void;
  onSelect: (id: string) => void;
  onOpenTag: (plant: string, tag: string) => void;
  onOpenDiagram: () => void;
};

/** The selected incident and, beside it, the copilot. */
export function Detail(props: Props) {
  const { incident, query, feed, operator, popup, headings, focusOn } = props;
  const { onPopup, onRecord, onSelect, onOpenTag, onOpenDiagram } = props;
  const { data: stream } = useQuery(streamQuery);
  const silence = incident ? silenceOf(incident.plant, feed, stream) : null;
  const plant = feed.plants.data?.find(({ id }) => id === incident?.plant);
  // Once it has slid in it stays put: coming back to it from a tag is instant.
  const [arriving, setArriving] = useState(true);
  const shown = useRef(false);
  const { incident: heading } = headings;
  useEffect(() => {
    // Back from what was in front of it, with nothing left to give the focus back to.
    if (shown.current && document.activeElement === document.body)
      heading.current?.focus({ preventScroll: true });
    shown.current = true;
  }, [heading]);
  // After whatever led here has closed and given the focus back.
  useEffect(() => {
    if (incident === undefined || focusOn.current !== incident.id || !heading.current) return;
    focusOn.current = null;
    heading.current.focus({ preventScroll: true });
  });
  return (
    <PlantTimeContext value={incident ? feed.times(incident.plant) : timeIn(null)}>
      <div
        className={`${styles.detail} ${arriving ? styles.arriving : ''}`}
        onAnimationEnd={(event) => event.target === event.currentTarget && setArriving(false)}
      >
        <PaneBoundary name="Incident" key={incident?.id}>
          <IncidentPane
            incident={incident}
            query={query}
            tags={feed.tags}
            clocks={feed.clocks}
            ended={plant?.state === 'done'}
            silence={silence}
            headingRef={headings.incident}
            trendRef={headings.trend}
            onOpenTag={(tag) => incident && onOpenTag(incident.plant, tag)}
            onOpenDiagram={onOpenDiagram}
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
    </PlantTimeContext>
  );
}
