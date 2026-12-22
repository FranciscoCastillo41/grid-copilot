import { useQuery } from '@tanstack/react-query';
import type { IncidentAction } from '@/api/actions';
import { latestAnswer } from '@/api/explanation';
import { incidentQuery } from '@/api/incidents';
import type { components } from '@/gen/alerts-api';
import { logEntry } from '@/lib/messages';
import { shortcuts } from '@/lib/shortcuts';
import { Button } from '@/ui/Button';
import { usePlantTime } from '@/ui/plantTime';
import styles from './IncidentActions.module.css';
import { ResolvePopup } from './ResolvePopup';
import { VerdictPopup } from './VerdictPopup';

type Props = {
  incident: components['schemas']['Incident'];
  popup: 'verdict' | 'resolve' | null;
  onPopup: (popup: 'verdict' | 'resolve' | null) => void;
  onRecord: (action: (operator: string) => IncidentAction) => void;
};

/** What can be recorded about this incident now. A step that is not possible yet is not offered. */
export function IncidentActions({ incident, popup, onPopup, onRecord }: Props) {
  const time = usePlantTime();
  const { data: full } = useQuery(incidentQuery(incident.id));
  const answer = latestAnswer(full?.events ?? []);
  return (
    <div className={styles.actions}>
      {incident.status === 'open' ? (
        <Button
          shortcut={shortcuts.acknowledge.keys}
          onClick={() => onRecord((operator) => ({ kind: 'ack', incident, body: { operator } }))}
        >
          Acknowledge
        </Button>
      ) : null}
      {incident.status === 'cleared' ? (
        <ResolvePopup
          key={incident.reopens}
          open={popup === 'resolve'}
          onOpenChange={(open) => onPopup(open ? 'resolve' : null)}
          draftName={`resolve ${incident.id} ${incident.reopens}`}
          draft={logEntry(incident, answer.kind === 'answer' ? answer : null, time)}
          verdict={incident.verdict}
          onResolve={(body) =>
            onRecord((operator) => ({ kind: 'resolve', incident, body: { ...body, operator } }))
          }
        />
      ) : null}
      <VerdictPopup
        open={popup === 'verdict'}
        onOpenChange={(open) => onPopup(open ? 'verdict' : null)}
        current={incident.verdict}
        onVerdict={(verdict) =>
          onRecord((operator) => ({ kind: 'verdict', incident, body: { operator, verdict } }))
        }
      />
    </div>
  );
}
