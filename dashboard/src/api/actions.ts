import { type QueryClient, useMutation, useMutationState, useQueryClient } from '@tanstack/react-query';
import type { components } from '@/gen/alerts-api';
import { request } from './client';
import { type ActiveIncidents, incidentQuery, putActive, readIncident } from './incidents';
import { keys } from './keys';
import { storedEventSchema } from './schemas';

type Schemas = components['schemas'];
type Incident = Schemas['Incident'];

/** What an operator can record about an incident. Each writes only to the alert service's own log. */
export type IncidentAction =
  | { kind: 'ack'; incident: Incident; body: Schemas['AckRequest'] }
  | { kind: 'verdict'; incident: Incident; body: Schemas['VerdictRequest'] }
  | { kind: 'resolve'; incident: Incident; body: Schemas['AckRequest'] };

/**
 * The incident as it will read once the service has recorded the action. Judged against what the incident is now, not
 * what it was when the operator decided: an alarm that came back meanwhile must not look resolved.
 */
function after(now: Incident, { kind, incident: seen, body }: IncidentAction): Incident {
  const needs = { ack: 'open', resolve: 'cleared', verdict: now.status } as const;
  if (now.status !== needs[kind] || (kind !== 'verdict' && now.reopens !== seen.reopens)) return now;
  const judged =
    body.verdict === undefined ? now : { ...now, verdict: body.verdict, verdict_by: body.operator };
  if (kind === 'verdict') return judged;
  const acknowledged = {
    ...judged,
    acknowledged: true,
    acknowledged_by: judged.acknowledged_by ?? body.operator,
  };
  return kind === 'ack'
    ? { ...acknowledged, status: 'acknowledged' }
    : { ...acknowledged, status: 'resolved', resolved: true, resolved_by: body.operator };
}

/** The incident with every action still on its way to the service already in it. */
export const withPending = (incident: Incident, pending: readonly IncidentAction[]): Incident =>
  pending.filter((action) => action.incident.id === incident.id).reduce(after, incident);

/**
 * Actions on their way to the service, oldest first. The cache holds only what the service has said; these are laid
 * over it for display, so one that fails takes back its own effect and nothing else.
 */
export const usePendingActions = (): readonly IncidentAction[] =>
  useMutationState({
    filters: { mutationKey: keys.action, status: 'pending' },
    select: (mutation) => mutation.state.variables as IncidentAction,
  });

/** Recorded, but the service could not be read afterwards: what it confirmed goes into the cache by itself. */
function keepConfirmed(client: QueryClient, action: IncidentAction): void {
  const { id } = action.incident;
  client.setQueryData<Incident>(keys.incident(id), (now) => now && after(now, action));
  const list = client.getQueryData<ActiveIncidents>(keys.active);
  const listed = list?.incidents.find((i) => i.id === id);
  if (listed) putActive(client, after(listed, action));
}

/**
 * Records an action. It stays pending until the incident has been read again, so nothing flickers in between. Failures
 * stay in the mutation cache until the operator dismisses them, because a lost acknowledgement must not vanish by
 * itself.
 */
export function useIncidentAction() {
  const client = useQueryClient();
  return useMutation({
    mutationKey: keys.action,
    gcTime: Number.POSITIVE_INFINITY,
    mutationFn: ({ kind, incident, body }: IncidentAction) =>
      request(`/incidents/${incident.id}/${kind}`, storedEventSchema, { body }),
    onSuccess: async ({ seq }, action) => {
      await readIncident(client, action.incident.id, seq).catch(() => keepConfirmed(client, action));
      void client.invalidateQueries({ queryKey: keys.pastIncidents });
    },
    // A timed-out request may still have been recorded, so the service has the last word. If this read fails too,
    // the stream brings the change.
    onError: (_error, { incident: { id } }) =>
      client.fetchQuery({ ...incidentQuery(id), staleTime: 0 }).then(
        (fresh) => putActive(client, fresh),
        () => undefined,
      ),
  });
}
