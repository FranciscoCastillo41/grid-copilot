import { useMutationState, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Acknowledgement } from '@/api/actions';
import { activeIncidentsQuery } from '@/api/incidents';
import { keys } from '@/api/keys';
import { requestIdOf } from '@/lib/errors';
import { topTag } from '@/lib/incidents';
import { Button } from '@/ui/Button';
import styles from './AckFailures.module.css';

/**
 * Acknowledgements that did not get through: the operator thinks these alarms are in hand. They stay until dismissed,
 * or until somebody's acknowledgement does get through.
 */
export function AckFailures() {
  const client = useQueryClient();
  const { data: active } = useQuery(activeIncidentsQuery);
  const refused = useMutationState({
    filters: { mutationKey: keys.acknowledge, status: 'error' },
    select: (mutation) => ({
      mutation,
      incident: (mutation.state.variables as Acknowledgement).incident,
      error: mutation.state.error,
    }),
  });
  // Shown until this same episode is known to be acknowledged or resolved. Not knowing is no reason to hide it.
  const waiting = refused.filter(({ incident }) => {
    if (!active) return true;
    const now = active.incidents.find(({ id }) => id === incident.id);
    return now !== undefined && !now.acknowledged && now.reopens === incident.reopens;
  });
  if (waiting.length === 0) return null;
  return (
    <div role="alert">
      <ul className={styles.list}>
        {[...Map.groupBy(waiting, ({ incident }) => incident.id)].map(([id, tries]) => {
          const last = tries.at(-1);
          const request = requestIdOf(last?.error);
          return (
            <li key={id} className={styles.item}>
              <span>
                <strong>{(last && topTag(last.incident)) ?? 'An alarm'} is not acknowledged.</strong>{' '}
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
        })}
      </ul>
    </div>
  );
}
