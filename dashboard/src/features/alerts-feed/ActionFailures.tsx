import { type QueryClient, useMutationState, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import type { IncidentAction } from '@/api/actions';
import type { ActiveIncidents } from '@/api/incidents';
import { keys } from '@/api/keys';
import type { components } from '@/gen/alerts-api';
import { requestIdOf } from '@/lib/errors';
import { topTag } from '@/lib/incidents';
import { Button } from '@/ui/Button';
import styles from './ActionFailures.module.css';

type Incident = components['schemas']['Incident'];

const REFUSED = {
  ack: 'not acknowledged',
  verdict: 'verdict not recorded',
  resolve: 'not resolved',
} as const;

/** Whether what a failed action wanted is known to be true now. Not knowing is no reason to hide the failure. */
function settled(client: QueryClient, { kind, incident, body }: IncidentAction): boolean {
  const { id } = incident;
  const now =
    client.getQueryData<ActiveIncidents>(keys.active)?.incidents.find((i) => i.id === id) ??
    client.getQueryData<Incident>(keys.incident(id));
  if (!now) return false;
  if (kind === 'verdict') return now.verdict === body.verdict;
  if (kind === 'resolve') return now.resolved;
  // A comeback is a new alarm, shown as new: the old acknowledgement no longer matters.
  return now.acknowledged || now.reopens !== incident.reopens;
}

/**
 * Drops each failure once it is settled, until the returned function is called. For good: once the alarm has left the
 * cache, nothing could tell any more that it was.
 */
function dropSettled(client: QueryClient): () => void {
  const failures = client.getMutationCache();
  const drop = () => {
    for (const failure of failures.findAll({ mutationKey: keys.action, status: 'error' })) {
      if (settled(client, failure.state.variables as IncidentAction)) failures.remove(failure);
    }
  };
  drop();
  // The alarm may change after the action has failed, or have changed before.
  const stops = [client.getQueryCache().subscribe(drop), failures.subscribe(drop)];
  return () => {
    for (const stop of stops) stop();
  };
}

/**
 * What the service refused to record: the operator thinks it is done. Each stays until dismissed, or until it is
 * known to be true after all.
 */
export function ActionFailures() {
  const client = useQueryClient();
  useEffect(() => dropSettled(client), [client]);
  const refused = useMutationState({
    filters: { mutationKey: keys.action, status: 'error' },
    select: (mutation) => ({
      mutation,
      action: mutation.state.variables as IncidentAction,
      error: mutation.state.error,
    }),
  });
  if (refused.length === 0) return null;
  return (
    <div role="alert">
      <ul className={styles.list}>
        {[...Map.groupBy(refused, ({ action }) => `${action.kind} ${action.incident.id}`)].map(
          ([key, tries]) => {
            const last = tries.at(-1);
            const request = requestIdOf(last?.error);
            return (
              <li key={key} className={styles.item}>
                <span>
                  <strong>
                    {(last && topTag(last.action.incident)) ?? 'An alarm'}:{' '}
                    {last && REFUSED[last.action.kind]}.
                  </strong>{' '}
                  {last?.error?.message ?? 'Unknown error'}. {request ? `Request ${request}` : ''}
                </span>
                <Button
                  quiet
                  onClick={() => {
                    for (const { mutation } of tries) client.getMutationCache().remove(mutation);
                  }}
                >
                  Dismiss
                </Button>
              </li>
            );
          },
        )}
      </ul>
    </div>
  );
}
