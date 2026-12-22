import type { components } from '@/gen/alerts-api';
import { formatReading } from './format';
import { formatDuration } from './time';

type Schemas = components['schemas'];
type Incident = Schemas['Incident'];
/** From an alert's evidence, or a tag of the plant with a reading of its own. */
type ReadingAgainstNormal = {
  value?: number | null | undefined;
  normal_mean?: number | null | undefined;
  normal_std?: number | null | undefined;
};

/** What happened, in one or two sentences, from the alert's own numbers. */
export function whatHappened(incident: Incident, now: number | null): string {
  const times = (incident.peak_score / incident.line).toFixed(1);
  // The service writes an open alarm's peak at its events, so the score may be past it by now.
  const reached = incident.end_ts_ms === undefined ? 'has reached at least' : 'peaked at';
  const peak = `The anomaly score ${reached} ${incident.peak_score.toFixed(2)}, ${times} times its alarm line of ${incident.line.toFixed(2)}.`;
  const until = incident.end_ts_ms ?? now;
  if (until === null) return peak;
  const lasted = formatDuration(until - incident.start_ts_ms);
  const reopened =
    incident.reopens > 0
      ? ` It has come back ${incident.reopens} ${incident.reopens === 1 ? 'time' : 'times'}.`
      : '';
  const ending: Record<NonNullable<Incident['end_reason']>, string> = {
    below_line: `It was in alarm for ${lasted}, then went back below the line.`,
    stream_gap: `It was in alarm for ${lasted}, then the data stopped. Nobody knows whether it recovered.`,
    model_changed: `It was in alarm for ${lasted}, then closed because the detector was replaced.`,
  };
  const state = incident.end_reason ? ending[incident.end_reason] : 'It is still in alarm.';
  return `${peak} ${state}${reopened}`;
}

type Check = NonNullable<Schemas['Evidence']['checks']>[number];

/** What a failed control check found, in numbers: "P1_PCV01D read 66.3 %, expected 72.2 %". Say when, beside it. */
export function foundAgainstExpected(check: Check, unit: string | null | undefined): string {
  return `${check.tag} read ${formatReading(check.value, unit)}, expected ${formatReading(check.expected, unit)}`;
}

/** Half-width of the normal band drawn for a tag, in its training standard deviations. */
const NORMAL_BAND_SIGMAS = 2;

/** Where a tag normally is; null when the model never saw it move. */
export function normalBand(
  mean: number | null | undefined,
  std: number | null | undefined,
): { low: number; high: number } | null {
  if (mean == null || !std) return null;
  const half = NORMAL_BAND_SIGMAS * std;
  return { low: mean - half, high: mean + half };
}

export type Deviation = { sigmas: number; low: number; high: number; inBand: boolean };

/** Where a reading sits against its own normal band; null when the alert carries no reading or band (before 1.1). */
export function deviation({
  value,
  normal_mean,
  normal_std,
}: ReadingAgainstNormal): (Deviation & { value: number }) | null {
  const band = normalBand(normal_mean, normal_std);
  if (value == null || normal_mean == null || !normal_std || !band) return null;
  const sigmas = (value - normal_mean) / normal_std;
  return {
    value,
    sigmas,
    ...band,
    inBand: Math.abs(sigmas) <= NORMAL_BAND_SIGMAS,
  };
}

export type Verdict = NonNullable<Incident['verdict']>;
export const verdicts: Record<Verdict, string> = {
  real: 'Real alarm',
  false_alarm: 'False alarm',
  unsure: 'Not sure',
};
export const isVerdict = (value: unknown): value is Verdict =>
  Object.keys(verdicts).some((verdict) => verdict === value);

/** One log event as a line of history. */
export function describeEvent({ event }: Schemas['StoredEvent']): string {
  const who = event.operator ?? 'an operator';
  const verdict = event.verdict ? `, verdict: ${verdicts[event.verdict].toLowerCase()}` : '';
  const reasons = {
    below_line: 'score back below the line',
    stream_gap: 'data stopped',
    model_changed: 'detector replaced',
  } as const;
  switch (event.kind) {
    case 'opened':
      return `Opened, ${event.severity}`;
    case 'reopened':
      return `Came back, ${event.severity}`;
    case 'escalated':
      return 'Escalated to high';
    case 'cleared':
      return `Cleared: ${event.reason ? reasons[event.reason] : 'reason not given'}`;
    case 'acknowledged':
      return `Acknowledged by ${who}${verdict}`;
    case 'verdict':
      return `Verdict by ${who}: ${event.verdict ? verdicts[event.verdict].toLowerCase() : 'none'}`;
    case 'resolved':
      return `Resolved by ${who}${verdict}`;
    case 'explained':
      return 'Explanation added';
  }
}
