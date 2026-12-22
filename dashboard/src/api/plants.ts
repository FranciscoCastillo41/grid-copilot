import { queryOptions } from '@tanstack/react-query';
import type { components } from '@/gen/alerts-api';
import { PLANTS_POLL_MS } from '@/lib/freshness';
import { trendRange, trendTags } from '@/lib/trend';
import { request } from './client';
import { keys } from './keys';
import { plantHistorySchema, plantListSchema, tagListSchema } from './schemas';

/** Every plant and how fresh its data is. Polled: freshness is the one thing silence cannot push. */
export const plantsQuery = queryOptions({
  queryKey: keys.plants,
  queryFn: async ({ signal }) => (await request('/plants', plantListSchema, { signal })).plants,
  refetchInterval: PLANTS_POLL_MS,
  refetchIntervalInBackground: true,
});

/** What each tag of a plant measures, by tag name. Fixed while the service runs. */
export const tagsQuery = (plant: string) =>
  queryOptions({
    queryKey: keys.tags(plant),
    queryFn: async ({ signal }) => {
      const list = await request(`/plants/${encodeURIComponent(plant)}/tags`, tagListSchema, { signal });
      return new Map(list.tags.map((tag) => [tag.tag, tag]));
    },
    staleTime: Number.POSITIVE_INFINITY,
  });

/** How often a trend that is still growing asks again. */
const TREND_POLL_MS = 2_000;

/** What the score and an alarm's top tags read around it. Asks again until the whole range is there. */
export const historyQuery = (incident: components['schemas']['Incident']) => {
  const { from, to } = trendRange(incident);
  const tags = trendTags(incident);
  const search = new URLSearchParams({ tags: tags.join(','), from_ts_ms: String(from) });
  if (tags.length === 0) search.delete('tags');
  if (to !== null) search.set('to_ts_ms', String(to));
  return queryOptions({
    // By incident, not by question: its end or a new top tag must not blank what is drawn.
    queryKey: keys.history(incident.plant, incident.id),
    queryFn: ({ signal }) =>
      request(`/plants/${encodeURIComponent(incident.plant)}/history?${search}`, plantHistorySchema, {
        signal,
      }),
    refetchInterval: ({ state: { data, error } }) => {
      // With nothing drawn, asking again would swap the reason and its Retry for the skeleton every time.
      if (error && !data) return false;
      return to !== null && (data?.newest_ts_ms ?? 0) >= to ? false : TREND_POLL_MS;
    },
  });
};
