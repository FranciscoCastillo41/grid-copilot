import type { components } from '@/gen/alerts-api';

type Plant = components['schemas']['Plant'];

/** How often the console asks for plant status. */
export const PLANTS_POLL_MS = 5_000;
/** DESIGN.md 8.8: data is stale past twice its expected interval, here the time between two status answers. */
const STALE_AFTER_MS = 2 * PLANTS_POLL_MS;

export type Freshness =
  | { kind: 'live'; ageMs: number }
  | { kind: 'stale'; ageMs: number | null; reason: string }
  | { kind: 'ended' }
  | { kind: 'starting' };

/** Whether a plant's data is arriving. `answeredAt` is when /plants answered; its ages grow from there. */
export function plantFreshness(plant: Plant, answeredAt: number, now: number): Freshness {
  if (plant.state === 'done') return { kind: 'ended' };
  const ageMs =
    plant.last_frame_age_s === null ? null : plant.last_frame_age_s * 1000 + Math.max(0, now - answeredAt);
  if (plant.state.startsWith('failed')) return { kind: 'stale', ageMs, reason: plant.state };
  if (ageMs === null) return { kind: 'starting' };
  if (ageMs > STALE_AFTER_MS) return { kind: 'stale', ageMs, reason: 'no data arriving' };
  return { kind: 'live', ageMs };
}
