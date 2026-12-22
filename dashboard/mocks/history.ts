import type { components } from '@/gen/alerts-api';

type Schemas = components['schemas'];
type History = Schemas['PlantHistory'];

/** What a service remembers of one plant: seconds `oldest` to `newest`, and what each line read. */
export type Memory = {
  oldest: number;
  newest: number;
  line: number;
  /** A tag's reading, or the score for null, at one second; null where there was none. */
  read: (tag: string | null, ts: number) => number | null;
};

const LAST_MS = 600_000;
const POINTS = 600;

/** The service's own grid (serve/alerts/internal/history, `grid`): lowest and highest reading per step. */
export function historyOf(plant: string, memory: Memory, search: URLSearchParams): History {
  const { oldest, newest, line, read } = memory;
  const asked = search.get('tags')?.split(',') ?? [];
  const wantedTo = Number(search.get('to_ts_ms') ?? newest);
  const wantedFrom = Number(search.get('from_ts_ms') ?? wantedTo - LAST_MS + 1000);
  const [from, to] = [Math.max(wantedFrom, oldest), Math.min(wantedTo, newest)].map((ms) =>
    Math.floor(ms / 1000),
  ) as [number, number];
  const held = { plant, oldest_ts_ms: oldest, newest_ts_ms: newest, line };
  if (from > to) {
    const none = { min: [], max: [] };
    return {
      ...held,
      start_ts_ms: null,
      step_s: 1,
      score: none,
      tags: asked.map((tag) => ({ tag, ...none })),
    };
  }
  const points = Number(search.get('max_points') ?? POINTS);
  const step = to - from < points ? 1 : Math.ceil((to - from) / (points - 1));
  const start = from - (from % step);
  const lineOf = (tag: string | null): Schemas['Extremes'] => {
    const steps = Array.from({ length: Math.floor((to - start) / step) + 1 }, (_, i) =>
      Array.from({ length: step }, (_, s) => start + i * step + s)
        .filter((second) => second <= to)
        .map((second) => read(tag, second * 1000))
        .filter((value) => value !== null),
    );
    return {
      min: steps.map((values) => (values.length > 0 ? Math.min(...values) : null)),
      max: steps.map((values) => (values.length > 0 ? Math.max(...values) : null)),
    };
  };
  return {
    ...held,
    start_ts_ms: start * 1000,
    step_s: step,
    score: lineOf(null),
    tags: asked.map((tag) => ({ tag, ...lineOf(tag) })),
  };
}
