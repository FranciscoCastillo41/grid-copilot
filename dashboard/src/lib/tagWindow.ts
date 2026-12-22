import type { components } from '@/gen/alerts-api';
import type { Span } from './trend';

const MINUTE = 60_000;
/** How much time the tag view shows. The service holds four hours unless told otherwise (ADR 0024). */
export const SPANS = { '10m': 10 * MINUTE, '1h': 60 * MINUTE, '4h': 240 * MINUTE } as const;
export type SpanKey = keyof typeof SPANS;
export const isSpanKey = (value: unknown): value is SpanKey =>
  Object.keys(SPANS).some((key) => key === value);

/** What the tag view looks at. `until` is where it ends, plant time in ms; null follows the newest reading. */
export type TagWindow = { span: SpanKey; until: number | null };

/** The stretch of time on screen, given the newest reading there is. */
export function viewOf({ span, until }: TagWindow, newest: number): Span {
  const to = Math.min(until ?? newest, newest);
  return { from: to - SPANS[span], to };
}

/** Where the view ends once moved by `by` ms: never past what is held, and null when that is the newest reading. */
export function moveView(
  { from, to }: Span,
  by: number,
  held: { oldest: number; newest: number },
): number | null {
  const first = Math.min(held.oldest + to - from, held.newest);
  // On a whole second: that is what readings are taken on.
  const end = Math.round(Math.max(first, to + by) / 1000) * 1000;
  return end >= held.newest ? null : end;
}

/** Whether an answer reaches over everything a window shows that is held at all. */
export function covers(history: components['schemas']['PlantHistory'], window: TagWindow): boolean {
  const { start_ts_ms: start, oldest_ts_ms: oldest, newest_ts_ms: newest, step_s, score } = history;
  if (start === null || oldest === null || newest === null) return false;
  const step = step_s * 1000;
  const view = viewOf(window, newest);
  return start < Math.max(view.from, oldest) + step && start + score.min.length * step >= view.to;
}
