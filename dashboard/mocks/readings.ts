import type { components } from '@/gen/alerts-api';
import { NOW, tags } from './data';
import type { Memory } from './history';

type Incident = components['schemas']['Incident'];

const HOUR = 3_600_000;
/** How long a sample reading takes to reach what its alarm says, and to come back. */
const RAMP_MS = 8_000;

/** The same small wobble every time: a sum of waves that never line up, between -1 and 1. */
const wobble = (seconds: number, seed: number) =>
  (Math.sin(seconds / 7 + seed) + Math.sin(seconds / 2.3 + 2 * seed) + Math.sin(seconds / 31 + seed)) / 3;

/** Readings that agree with the sample alarms: normal until one starts, at its evidence while it lasts. */
export function memoryOf(
  incidents: readonly Incident[],
  plant: string,
  newest: number,
  line: number,
): Memory {
  const own = incidents.filter((i) => i.plant === plant);
  /** How far into its alarm a reading is, 0 to 1. */
  const depth = ({ start_ts_ms: start, end_ts_ms: end }: Incident, ts: number) =>
    Math.max(0, Math.min(1, (ts - start) / RAMP_MS, end === undefined ? 1 : (end + RAMP_MS - ts) / RAMP_MS));
  return {
    oldest: NOW - 4 * HOUR,
    newest,
    line,
    read(name, ts) {
      const seconds = ts / 1000;
      if (name === null) {
        const peaks = own.map((i) => {
          // At its peak once fully in alarm, then a little under it.
          const since = Math.min(1, Math.max(0, (ts - i.start_ts_ms - RAMP_MS) / RAMP_MS));
          return i.peak_score * depth(i, ts) * (1 - since * (0.1 - 0.05 * wobble(seconds, 2)));
        });
        return Math.max(1.1 + 0.3 * wobble(seconds, 1), ...peaks);
      }
      const index = tags.findIndex((t) => t.tag === name);
      // Pumps, the only tags with no normal: the standby one stands still.
      if (tags[index]?.unit === 'boolean') return name === 'P1_PP01BR' ? 0 : 1;
      const [mean, std] = [tags[index]?.normal_mean ?? 0, tags[index]?.normal_std ?? 1];
      const shift = own.reduce((sum, i) => {
        const reading = i.evidence?.top_tags?.find((t) => t.tag === name);
        return sum + ((reading?.value ?? mean) - mean) * depth(i, ts);
      }, 0);
      return mean + shift + 0.5 * std * wobble(seconds, index);
    },
  };
}
