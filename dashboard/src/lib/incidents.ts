import type { components } from '@/gen/alerts-api';

type Incident = components['schemas']['Incident'];
type Plant = components['schemas']['Plant'];

export type AlarmKey = 'p1' | 'p2';

/** ADR 0020: severity high is priority 1, low is priority 2. */
export const alarmKey = (severity: Incident['severity']): AlarmKey => (severity === 'high' ? 'p1' : 'p2');

/** The testbed's processes, by the prefix of their tags. */
export const PROCESSES = {
  P1: 'Boiler',
  P2: 'Turbine',
  P3: 'Water treatment',
  P4: 'Power simulation',
} as const;
export type ProcessKey = keyof typeof PROCESSES;
export const isProcessKey = (value: unknown): value is ProcessKey =>
  Object.keys(PROCESSES).some((key) => key === value);

/** Null for a tag with no process prefix. */
export function processOf(tag: string | null): ProcessKey | null {
  const prefix = tag?.split('_')[0];
  return isProcessKey(prefix) ? prefix : null;
}

/** The process a HAI tag belongs to, from its prefix: P1_FT03 is the boiler. */
export function processName(tag: string | null): string {
  const process = processOf(tag);
  return process ? PROCESSES[process] : 'Unknown process';
}

/** The tag that stood out most, or that the worst failed check is about, when the incident last changed; null when its evidence has none. */
export const topTag = (incident: Incident): string | null => incident.evidence?.top_tags?.[0]?.tag ?? null;

/**
 * Sensor time "now" for each plant: its latest frame. Ages are measured against this and not the browser's clock,
 * so a replay reads correctly and a wrong PC clock cannot make an alarm look old.
 */
export const plantClocks = (plants: readonly Plant[]): ReadonlyMap<string, number> =>
  new Map(plants.filter((p) => p.last_frame_ts_ms > 0).map((p) => [p.id, p.last_frame_ts_ms]));

/** When the readings in an incident's evidence were taken: the last second of its score window. */
export const readingsAt = ({ evidence }: Incident): number | null =>
  evidence ? evidence.from_ts_ms + (evidence.scores.length - 1) * 1000 : null;

/** When an alarm lasted and how it is marked; one that goes on lasts to `now`. */
export const alarmSpan = (incident: Incident, now: number) => ({
  id: incident.id,
  alarm: alarmKey(incident.severity),
  cleared: incident.end_reason !== undefined,
  from: incident.start_ts_ms,
  to: incident.end_ts_ms ?? now,
});

export const isActive = (incident: Incident): boolean => incident.status !== 'resolved';

/** Whether two incidents have a top tag in common: the copilot's own test for "seen before". */
export function sharesTag(a: Incident, b: Incident): boolean {
  const tags = new Set(a.evidence?.top_tags?.map((t) => t.tag));
  return b.evidence?.top_tags?.some((t) => tags.has(t.tag)) ?? false;
}
