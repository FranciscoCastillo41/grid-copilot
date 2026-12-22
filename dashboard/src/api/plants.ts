import { queryOptions } from '@tanstack/react-query';
import type { components } from '@/gen/alerts-api';
import { PLANTS_POLL_MS } from '@/lib/freshness';
import { SPANS, type TagWindow } from '@/lib/tagWindow';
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
/** The most steps one answer may hold: finer than a screen is wide. */
const MAX_POINTS = 2_000;

type History = components['schemas']['PlantHistory'];
type Range = { from: number | null; to: number | null };

/** Reads some tags of a plant over a range; without its ends, the last ten minutes and up to now. */
async function readHistory(
  plant: string,
  tags: readonly string[],
  { from, to, points }: Range & { points?: number },
  signal: AbortSignal,
): Promise<History> {
  const search = new URLSearchParams({
    ...(tags.length > 0 ? { tags: tags.join(',') } : {}),
    ...(from === null ? {} : { from_ts_ms: String(from) }),
    ...(to === null ? {} : { to_ts_ms: String(to) }),
    ...(points === undefined ? {} : { max_points: String(points) }),
  });
  return request(`/plants/${encodeURIComponent(plant)}/history?${search}`, plantHistorySchema, { signal });
}

/** Asks again until everything up to `to` is there; forever when it is null. */
const untilComplete =
  (to: number | null) =>
  ({ state: { data, error } }: { state: { data: History | undefined; error: Error | null } }) => {
    // With nothing drawn, asking again would swap the reason and its Retry for the skeleton every time.
    if (error && !data) return false;
    return to !== null && (data?.newest_ts_ms ?? 0) >= to ? false : TREND_POLL_MS;
  };

/** What the score and an alarm's top tags read around it. */
export const historyQuery = (incident: components['schemas']['Incident']) => {
  const range = trendRange(incident);
  return queryOptions({
    // By incident, not by question: its end or a new top tag must not blank what is drawn.
    queryKey: keys.history(incident.plant, incident.id),
    queryFn: ({ signal }) => readHistory(incident.plant, trendTags(incident), range, signal),
    refetchInterval: untilComplete(range.to),
  });
};

/** An answer and the window it was asked for: it can stay on screen a moment longer than that window. */
export type TagHistory = { window: TagWindow; history: History };

/** One tag over a window, with as much again on either side, so that moving it shows readings at once. */
export const tagHistoryQuery = (
  plant: string,
  tag: string,
  { span, until }: TagWindow,
  /** The plant's own time; null before its first frame. */
  now: number | null,
) => {
  const end = until ?? now;
  const range = {
    from: end === null ? null : Math.max(0, end - 2 * SPANS[span]),
    to: until === null ? null : until + SPANS[span],
  };
  return queryOptions({
    queryKey: keys.tagHistory(plant, tag, span, until),
    queryFn: async ({ signal }): Promise<TagHistory> => ({
      window: { span, until },
      history: await readHistory(plant, [tag], { ...range, points: MAX_POINTS }, signal),
    }),
    refetchInterval: ({ state: { data, error } }) =>
      untilComplete(range.to)({ state: { data: data?.history, error } }),
  });
};

const READINGS_MS = 60_000;

/** One tag's last minute before `until`, every second on its own; the last ten minutes when it is null. */
export const readingsQuery = (plant: string, tag: string, until: number | null) =>
  queryOptions({
    queryKey: keys.readings(plant, tag, until),
    queryFn: ({ signal }) => {
      const from = until === null ? null : Math.max(0, until - READINGS_MS + 1000);
      return readHistory(plant, [tag], { from, to: until }, signal);
    },
    refetchInterval: untilComplete(until),
  });
