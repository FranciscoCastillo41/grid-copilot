import { useMutationState, useQueryClient } from '@tanstack/react-query';
import type { Acknowledgement } from '@/api/actions';
import { keys } from '@/api/keys';
import { topTag } from '@/lib/incidents';
import { Button } from '@/ui/Button';
import styles from './AckFailures.module.css';

/** Acknowledgements the service refused. They stay until dismissed: the operator thinks this alarm is in hand. */
export function AckFailures() {
  const client = useQueryClient();
  const failures = useMutationState({
    filters: { mutationKey: keys.acknowledge, status: 'error' },
    select: (mutation) => ({
      mutation,
      tag: topTag((mutation.state.variables as Acknowledgement).incident) ?? 'an alarm',
      reason: mutation.state.error?.message ?? 'Unknown error',
    }),
  });
  if (failures.length === 0) return null;
  return (
    <div role="alert">
      <ul className={styles.list}>
        {failures.map(({ mutation, tag, reason }) => (
          <li key={mutation.mutationId} className={styles.item}>
            <span>
              <strong>{tag} is not acknowledged.</strong> {reason}
            </span>
            <Button quiet onClick={() => client.getMutationCache().remove(mutation)}>
              Dismiss
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}
