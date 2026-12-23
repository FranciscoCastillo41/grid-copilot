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

/** How often a trend that is still growing asks again, at most. */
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

/**
 * Asks again until everything up to `to` is there; forever when it is null and the plant still sends. Less often when
 * the answer's steps are long: the service fills the last one up to the newest second, but that moves the drawing by
 * less than a step. Never less often than plant status, or the trend would fall behind what counts as live.
 */
export const untilComplete =
  (to: number | null, endedAt: number | null) =>
  ({ state: { data, error } }: { state: { data: History | undefined; error: Error | null } }) => {
    // With nothing drawn, asking again would swap the reason and its Retry for the skeleton every time.
    if (error && !data) return false;
    const last = endedAt === null ? to : Math.min(to ?? endedAt, endedAt);
    if (last !== null && (data?.newest_ts_ms ?? 0) >= last) return false;
    return Math.min(PLANTS_POLL_MS, Math.max(TREND_POLL_MS, (data?.step_s ?? 0) * 1000));
  };

/** What the score and an alarm's top tags read around it. */
export const historyQuery = (
  incident: components['schemas']['Incident'],
  /** The plant's last frame, once no more will come. */
  endedAt: number | null,
) => {
  const range = trendRange(incident);
  return queryOptions({
    // By incident, not by question: its end or a new top tag must not blank what is drawn.
    queryKey: keys.history(incident.plant, incident.id),
    queryFn: ({ signal }) => readHistory(incident.plant, trendTags(incident), range, signal),
    refetchInterval: untilComplete(range.to, endedAt),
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
  /** No more data will come. */
  ended: boolean,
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
      untilComplete(range.to, ended ? now : null)({ state: { data: data?.history, error } }),
  });
};

const READINGS_MS = 60_000;

/** One tag's last minute before `until`, or up to now when it is null, every second on its own. */
export const readingsQuery = (
  plant: string,
  tag: string,
  until: number | null,
  /** The plant's own time as last heard of; null before its first frame. */
  now: number | null,
  /** No more data will come. */
  ended: boolean,
) =>
  queryOptions({
    queryKey: keys.readings(plant, tag, until),
    queryFn: ({ signal }) => {
      const end = until ?? now;
      const from = end === null ? null : Math.max(0, end - READINGS_MS + 1000);
      return readHistory(plant, [tag], { from, to: until }, signal);
    },
    refetchInterval: untilComplete(until, ended ? now : null),
  });

/** The most tags the service reads in one answer. */
const TAGS_PER_ANSWER = 16;
/** How far back a reading still counts as the current one: some sensors report less often than every second. */
const CURRENT_MS = 15_000;

/** Every tag's newest reading, by name, unless it is older than `CURRENT_MS`. */
async function readNewest(
  plant: string,
  tags: readonly string[],
  /** The plant's own time as last heard of; null before its first frame. */
  now: number | null,
  signal: AbortSignal,
) {
  const since = (ms: number | null) => ({
    from: ms === null ? null : Math.max(0, ms - CURRENT_MS),
    to: null,
  });
  const heard = await readHistory(plant, tags, since(now), signal);
  // So far behind that readings came in groups: asked again from where the plant really is.
  const history =
    heard.step_s === 1 ? heard : await readHistory(plant, tags, since(heard.newest_ts_ms), signal);
  const { start_ts_ms: start, newest_ts_ms: newest, step_s } = history;
  const readings = history.tags.flatMap(({ tag, max }): [string, number][] => {
    const last = max.findLastIndex((each) => each !== null);
    const value = max[last] ?? null;
    if (value === null || start === null || newest === null) return [];
    return start + last * step_s * 1000 < newest - CURRENT_MS ? [] : [[tag, value]];
  });
  return { newest, readings };
}

/** What each of these tags reads now. One that has said nothing lately is left out. */
export const currentQuery = (
  plant: string,
  tags: readonly string[],
  now: number | null,
  /** No more data will come. */
  ended: boolean,
) =>
  queryOptions({
    queryKey: keys.current(plant, tags),
    queryFn: async ({ signal }) => {
      const asked = Array.from({ length: Math.ceil(tags.length / TAGS_PER_ANSWER) }, (_, i) =>
        tags.slice(i * TAGS_PER_ANSWER, (i + 1) * TAGS_PER_ANSWER),
      );
      const answers = await Promise.all(asked.map((some) => readNewest(plant, some, now, signal)));
      return {
        newest: answers[0]?.newest ?? null,
        readings: new Map(answers.flatMap(({ readings }) => readings)),
      };
    },
    refetchInterval: ({ state: { data, error } }) => {
      if (error && !data) return false;
      // The last readings may have come after they were last asked for.
      const complete =
        ended && !error && (data?.newest ?? null) !== null && (data?.newest ?? 0) >= (now ?? 0);
      return complete ? false : TREND_POLL_MS;
    },
  });
