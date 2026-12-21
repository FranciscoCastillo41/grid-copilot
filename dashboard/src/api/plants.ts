import { queryOptions } from '@tanstack/react-query';
import { PLANTS_POLL_MS } from '@/lib/freshness';
import { request } from './client';
import { keys } from './keys';
import { plantListSchema, tagListSchema } from './schemas';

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
