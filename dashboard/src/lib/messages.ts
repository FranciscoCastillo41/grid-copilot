import type { components } from '@/gen/alerts-api';
import type { components as explanationContract } from '@/gen/explanation';
import { deviation, foundAgainstExpected } from './describe';
import { formatValue } from './format';
import type { Silence } from './freshness';
import { processName, readingsAt, topTag } from './incidents';
import { formatDuration, type PlantTime } from './time';

type Schemas = components['schemas'];
type Incident = Schemas['Incident'];
type Tags = ReadonlyMap<string, Schemas['Tag']>;
type Explanation = Pick<
  explanationContract['schemas']['Explanation'],
  'cause' | 'summary' | 'evidence' | 'checks'
> & { generator: Pick<explanationContract['schemas']['Explanation']['generator'], 'kind'> };
/** The copilot's newest answer, if this console could read one. */
export type Answer = { explanation: Explanation; outdated: boolean };
export type Facts = {
  incident: Incident;
  tags: Tags;
  answer: Answer | null;
  /** Set when the incident may be out of date: then nothing is said to be still going. */
  silence: Silence | null;
  operator: string;
  /** The plant's: whoever reads a message on site goes by the clock there. */
  time: PlantTime;
};

/** Said wherever an answer older than the alarm's last turn is shown. */
export const OUTDATED = 'Written before the alarm last came back or got worse.';

export const CAUSES: Record<Explanation['cause']['class'], string> = {
  sensor_fault: 'Sensor fault',
  process_upset: 'Process upset',
  possible_cyberattack: 'Possible cyberattack',
  unknown: 'Cause unknown',
};

/** "Sensor fault, medium confidence"; an unknown cause has no confidence to speak of. */
export const causeInWords = ({ class: kind, confidence }: Explanation['cause']): string =>
  kind === 'unknown' ? CAUSES[kind] : `${CAUSES[kind]}, ${confidence} confidence`;

type Reading = NonNullable<Schemas['Evidence']['top_tags']>[number];

/** "P1_FT03 (return water flow): 412.8 l/h, normal 285.3 to 335.3 l/h". */
function readingLine(reading: Reading, tags: Tags): string {
  const tag = tags.get(reading.tag);
  const unit = tag?.unit ? ` ${tag.unit}` : '';
  const name = tag?.description ? `${reading.tag} (${tag.description})` : reading.tag;
  const place = deviation(reading);
  if (place === null) return `${name}: no reading with this alarm`;
  return `${name}: ${formatValue(place.value)}${unit}, normal ${formatValue(place.low)} to ${formatValue(place.high)}${unit}`;
}

const readings = (incident: Incident, tags: Tags) =>
  (incident.evidence?.top_tags ?? []).map((reading) => readingLine(reading, tags));

/** What does not add up, for a detector that says so; nothing for one that does not. */
function failedChecks({ evidence }: Incident, tags: Tags, at: string): string[] {
  const checks = evidence?.checks ?? [];
  if (checks.length === 0) return [];
  return [
    `What did not add up at ${at}:`,
    ...checks.map((c) => `- ${c.meaning}: ${foundAgainstExpected(c, tags.get(c.tag)?.unit)}`),
    '',
  ];
}

/** Something to read out to the person in the field: where to go, what we saw and when, what to look at. */
export function fieldMessage({ incident, tags, answer, silence, operator, time }: Facts): string {
  const at = readingsAt(incident);
  const checks = answer?.explanation.checks ?? [
    `Compare ${topTag(incident) ?? 'the sensor'} with its local gauge.`,
  ];
  return [
    `${incident.plant}, ${processName(topTag(incident)).toLowerCase()}. Alarm since ${time.clock(incident.start_ts_ms)}, ${time.zoneAt(incident.start_ts_ms)}.`,
    ...(silence
      ? [`Our data stopped${silence.since === null ? '' : ` at ${time.clock(silence.since)}`}.`]
      : []),
    '',
    ...(at === null ? [] : failedChecks(incident, tags, time.clock(at))),
    at === null ? 'We have no readings.' : `Readings at ${time.clock(at)}:`,
    ...readings(incident, tags).map((line) => `- ${line}`),
    '',
    'Please check:',
    ...checks.map((check, i) => `${i + 1}. ${check}`),
    '',
    `Look only, change nothing. Report back to ${operator || 'the control room'}.`,
  ].join('\n');
}

const utc = (ts: number) => new Date(ts).toISOString();

function until(incident: Incident, silence: Silence | null): string {
  if (incident.end_ts_ms !== undefined) return utc(incident.end_ts_ms);
  if (silence === null) return 'still going';
  return silence.since === null ? 'unknown, no data' : `unknown, no data since ${utc(silence.since)}`;
}

function copilotLines(answer: Answer | null): string[] {
  if (answer === null) return ['Copilot: no explanation.'];
  const { cause, evidence, generator } = answer.explanation;
  if (generator.kind === 'fallback') return ['Copilot: no checked answer.'];
  return [
    `Copilot (advisory): ${causeInWords(cause)}. ${cause.reasoning}`,
    ...(answer.outdated ? [OUTDATED] : []),
    ...evidence.map(({ claim }) => `- ${claim}`),
  ];
}

/** Everything OT security needs to start: times in UTC, readings, and the ids that find the raw data. */
export function securityPack({ incident, tags, answer, silence, operator }: Facts): string {
  const at = readingsAt(incident);
  const people = (incident.events ?? []).filter(({ event }) => event.operator !== undefined);
  return [
    `Suspected cyberattack: ${incident.plant}, ${processName(topTag(incident)).toLowerCase()}`,
    `Raised by ${operator || 'the control room'}. Not confirmed.`,
    '',
    `In alarm from: ${utc(incident.start_ts_ms)}`,
    `In alarm until: ${until(incident, silence)}`,
    `Anomaly score: ${incident.peak_score.toFixed(2)} at its peak, alarm line ${incident.line.toFixed(2)}`,
    '',
    ...(at === null ? [] : failedChecks(incident, tags, utc(at))),
    at === null ? 'No readings.' : `Readings at ${utc(at)}:`,
    ...readings(incident, tags).map((line) => `- ${line}`),
    '',
    ...copilotLines(answer),
    '',
    'What people did:',
    ...(people.length === 0
      ? ['- Nothing recorded yet']
      : people.map(({ event }) => `- ${utc(event.ts_ms)} ${event.kind} by ${event.operator}`)),
    '',
    `Incident id: ${incident.id}`,
    `Trace id: ${incident.trace_id ?? 'none'}`,
    `Detector: ${incident.model.artifact_sha256}`,
  ].join('\n');
}

/** A first draft of the log entry for a resolved incident, from its own facts. The operator edits it. */
export function logEntry(incident: Incident, answer: Answer | null, time: PlantTime): string {
  const times = (incident.peak_score / incident.line).toFixed(1);
  const lasted =
    incident.end_ts_ms === undefined
      ? ''
      : ` to ${time.clock(incident.end_ts_ms)} (${formatDuration(incident.end_ts_ms - incident.start_ts_ms)})`;
  const cause = answer?.explanation.cause;
  const suggested =
    cause && cause.class !== 'unknown'
      ? ` Copilot suggested${answer.outdated ? ', before the alarm last came back or got worse' : ''}: ${causeInWords(cause).toLowerCase()}.`
      : '';
  return `${topTag(incident) ?? 'No tag'} in alarm from ${time.clock(incident.start_ts_ms)}${lasted}, ${time.zoneAt(incident.start_ts_ms)}, peak ${times} times the alarm line.${suggested}`;
}
