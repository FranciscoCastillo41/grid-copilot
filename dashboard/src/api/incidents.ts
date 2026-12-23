import { type QueryClient, queryOptions } from '@tanstack/react-query';
import type { components } from '@/gen/alerts-api';
import { isActive, sharesTag } from '@/lib/incidents';
import { request } from './client';
import { keys } from './keys';
import { incidentPageSchema, incidentSchema } from './schemas';

type Incident = components['schemas']['Incident'];

/** `head`: the newest log position the list is known to include; the live stream resumes after it. */
export type ActiveIncidents = {
  incidents: readonly Incident[];
  head: number;
  /** There are more cleared alarms than the console reads. */
  moreCleared: boolean;
};

const PAGE = 1000;
/** Alarms still going are read to the last page: an old one must never fall off the end. Cleared ones are not. */
const CLEARED_LIMIT = 200;

async function readAll(status: 'open' | 'acknowledged', signal: AbortSignal): Promise<Incident[]> {
  const found: Incident[] = [];
  let cursor: string | null = null;
  do {
    const after: string = cursor === null ? '' : `&cursor=${encodeURIComponent(cursor)}`;
    const page = await request(`/incidents?status=${status}&limit=${PAGE}${after}`, incidentPageSchema, {
      signal,
    });
    found.push(...page.incidents);
    cursor = page.next_cursor;
  } while (cursor !== null);
  return found;
}

async function readActive(signal: AbortSignal): Promise<ActiveIncidents> {
  // Newest first across every status, read before the rest: anything that happens after it has a higher seq and
  // comes back through the stream, so a change between these requests is never lost.
  const newest = await request('/incidents?limit=50', incidentPageSchema, { signal });
  const [open, acknowledged, cleared] = await Promise.all([
    readAll('open', signal),
    readAll('acknowledged', signal),
    request(`/incidents?status=cleared&limit=${CLEARED_LIMIT}`, incidentPageSchema, { signal }),
  ]);
  const latest = new Map<string, Incident>();
  for (const incident of [...open, ...acknowledged, ...cleared.incidents]) {
    if ((latest.get(incident.id)?.last_seq ?? -1) < incident.last_seq) latest.set(incident.id, incident);
  }
  return {
    incidents: [...latest.values()],
    moreCleared: cleared.next_cursor !== null,
    head: Math.max(0, ...newest.incidents.map((incident) => incident.last_seq)),
  };
}

/**
 * Every incident not yet resolved. The stream keeps it current. Only `followStream` may read it again: it then
 * resumes from the new `head`, while a refetch beside a live stream could overwrite an alarm that just arrived.
 */
export const activeIncidentsQuery = queryOptions({
  queryKey: keys.active,
  queryFn: ({ signal }) => readActive(signal),
  staleTime: Number.POSITIVE_INFINITY,
});

/**
 * One incident with its full history. Not called off when its pane closes: the stream may be waiting for the same
 * answer, and would take the cancellation for a lost connection.
 */
export const incidentQuery = (id: string) =>
  queryOptions({
    queryKey: keys.incident(id),
    queryFn: () => request(`/incidents/${id}`, incidentSchema),
    staleTime: Number.POSITIVE_INFINITY,
  });

/**
 * Puts one incident into the active list: replaced, added if new, dropped once resolved. An older reading than the
 * one already there is ignored, so answers that arrive out of order cannot undo each other.
 */
export function putActive(client: QueryClient, incident: Incident): void {
  client.setQueryData<ActiveIncidents>(keys.active, (list) => {
    if (!list) return list;
    const known = list.incidents.find((i) => i.id === incident.id);
    if (known && known.last_seq > incident.last_seq) return list;
    const others = list.incidents.filter((i) => i.id !== incident.id);
    return { ...list, incidents: isActive(incident) ? [...others, incident] : others };
  });
}

/** Reads one incident again, up to at least one position of the log, and brings the active list up to it. */
export async function readIncident(client: QueryClient, id: string, seq: number): Promise<void> {
  const read = () => client.fetchQuery({ ...incidentQuery(id), staleTime: 0 });
  let incident = await read();
  // A read that was already in flight can predate that position: ask once more.
  if (incident.last_seq < seq) incident = await read();
  putActive(client, incident);
}

/** How far back to look for earlier incidents, and how many of them to show. */
const SIMILAR_SEARCHED = 50;
const SIMILAR_SHOWN = 5;

/** Earlier incidents on the same plant with a top tag in common, newest first, as the copilot looks them up. */
export const similarQuery = (incident: Incident) =>
  queryOptions({
    queryKey: keys.similar(incident.id),
    queryFn: async ({ signal }) => {
      const search = new URLSearchParams({
        plant: incident.plant,
        opened_until_ms: String(incident.start_ts_ms),
        limit: String(SIMILAR_SEARCHED),
      });
      const page = await request(`/incidents?${search}`, incidentPageSchema, { signal });
      return page.incidents
        .filter((earlier) => earlier.id !== incident.id && sharesTag(incident, earlier))
        .slice(0, SIMILAR_SHOWN);
    },
    staleTime: 60_000,
  });

const RESOLVED_SHOWN = 200;

/** The newest resolved incidents, of one plant or all. Read again when the view opens or one of them changes. */
export const resolvedQuery = (plant: string | null) =>
  queryOptions({
    queryKey: keys.resolved(plant),
    queryFn: async ({ signal }) => {
      const search = new URLSearchParams({
        status: 'resolved',
        limit: String(RESOLVED_SHOWN),
        ...(plant === null ? {} : { plant }),
      });
      const page = await request(`/incidents?${search}`, incidentPageSchema, { signal });
      return { incidents: page.incidents, more: page.next_cursor !== null };
    },
  });
