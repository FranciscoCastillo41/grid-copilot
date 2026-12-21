import { useMutation, useQueryClient } from '@tanstack/react-query';
import type { components } from '@/gen/alerts-api';
import { request } from './client';
import { type ActiveIncidents, activeIncidentsQuery, incidentQuery, putActive } from './incidents';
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
      if (before) putActive(client, before);
    },
    onSuccess: async (_event, { incident }) => {
      const query = { ...incidentQuery(incident.id), staleTime: 0 };
      // If this read fails the stream still brings the same change; the acknowledgement itself is recorded.
      await client.fetchQuery(query).then(
        (fresh) => putActive(client, fresh),
        () => client.invalidateQueries(activeIncidentsQuery),
      );
    },
  });
}
