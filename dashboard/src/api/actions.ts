import { useMutation, useQueryClient } from '@tanstack/react-query';
import type { components } from '@/gen/alerts-api';
import { request } from './client';
import { type ActiveIncidents, incidentQuery, putActive } from './incidents';
import { keys } from './keys';
import { storedEventSchema } from './schemas';

type Incident = components['schemas']['Incident'];
type AckRequest = components['schemas']['AckRequest'];

export type Acknowledgement = { incident: Incident; operator: string };

/**
 * Acknowledges an incident: shown at once, taken back if the service refuses. Failures stay in the mutation cache
 * until the operator dismisses them, because a lost acknowledgement must not vanish by itself.
 */
export function useAcknowledge() {
  const client = useQueryClient();
  return useMutation({
    mutationKey: keys.acknowledge,
    gcTime: Number.POSITIVE_INFINITY,
    mutationFn: ({ incident, operator }: Acknowledgement) =>
      request(`/incidents/${incident.id}/ack`, storedEventSchema, {
        body: { operator } satisfies AckRequest,
      }),
    onMutate: ({ incident, operator }) => {
      const before = client
        .getQueryData<ActiveIncidents>(keys.active)
        ?.incidents.find((i) => i.id === incident.id);
      if (before?.status === 'open') {
        putActive(client, {
          ...before,
          status: 'acknowledged',
          acknowledged: true,
          acknowledged_by: operator,
        });
      }
      return before;
    },
    onError: (_error, _variables, before) => {
      // Only if it is still listed and nothing newer arrived: a resolved alarm must not come back, and putActive keeps
      // whichever reading is further along the log.
      const listed = client.getQueryData<ActiveIncidents>(keys.active)?.incidents;
      if (before && listed?.some((i) => i.id === before.id)) putActive(client, before);
    },
    // Success or not, the service has the last word: a timed-out request may still have been recorded. If this read
    // fails too, the stream brings the change.
    onSettled: (_event, _error, { incident }) =>
      client.fetchQuery({ ...incidentQuery(incident.id), staleTime: 0 }).then(
        (fresh) => putActive(client, fresh),
        () => undefined,
      ),
  });
}
