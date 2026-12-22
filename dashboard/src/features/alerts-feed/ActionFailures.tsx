import { useMutationState, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import type { IncidentAction } from '@/api/actions';
import { activeIncidentsQuery } from '@/api/incidents';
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
function settled({ kind, incident, body }: IncidentAction, now: Incident | undefined): boolean {
  if (!now) return false;
  if (kind === 'verdict') return now.verdict === body.verdict;
  if (kind === 'resolve') return now.resolved;
  // A comeback is a new alarm, shown as new: the old acknowledgement no longer matters.
  return now.acknowledged || now.reopens !== incident.reopens;
}

/**
 * What the service refused to record: the operator thinks it is done. Each stays until dismissed, or until it is
 * known to be true after all.
 */
export function ActionFailures() {
  const client = useQueryClient();
  const { data: active } = useQuery(activeIncidentsQuery);
  const refused = useMutationState({
    filters: { mutationKey: keys.action, status: 'error' },
    select: (mutation) => ({
      mutation,
      action: mutation.state.variables as IncidentAction,
      error: mutation.state.error,
    }),
  });
  const isSettled = ({ action }: (typeof refused)[number]) => {
    const { id } = action.incident;
    const own = client.getQueryData<Incident>(keys.incident(id));
    return settled(action, active?.incidents.find((i) => i.id === id) ?? own);
  };
  const waiting = refused.filter((each) => !isSettled(each));
  // For good: once the alarm has left the cache, nothing here could tell any more that it was settled.
  useEffect(() => {
    for (const each of refused) if (isSettled(each)) client.getMutationCache().remove(each.mutation);
  });
  if (waiting.length === 0) return null;
  return (
    <div role="alert">
      <ul className={styles.list}>
        {[...Map.groupBy(waiting, ({ action }) => `${action.kind} ${action.incident.id}`)].map(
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
