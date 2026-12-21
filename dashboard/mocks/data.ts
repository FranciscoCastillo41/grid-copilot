import type { components } from '@/gen/alerts-api';

type Schemas = components['schemas'];
type Incident = Schemas['Incident'];
type Reading = NonNullable<Schemas['Evidence']['top_tags']>[number];
type EventKind = Schemas['Alert']['kind'];

/** "Now" in every mocked screen, wall clock and plants alike. The Playwright tests pin the browser to it. */
export const NOW = Date.UTC(2026, 11, 21, 14, 30, 0);
const MINUTE = 60_000;

const model: Schemas['ModelRef'] = {
  artifact_sha256: '2c69d04abf3786cc21555d14fe502374f907b01447455a9770e0728ad56a7b82',
  params_sha256: '45030e1a923a5d38da49de428e75ae9a008de696b4e71d3a6be3c56521677d53',
  frozen_run_id: 'hai-21.03-20261219T222456Z',
  dataset_version: '21.03',
  k: 0.7937005259840997,
  anchor: 3.720572698892121,
};
const LINE = 2.953;

const tag = (
  name: string,
  process: string,
  description: string,
  unit: string,
  mean: number,
  std: number,
): Schemas['Tag'] => ({
  tag: name,
  process,
  used_by_model: true,
  normal_mean: mean,
  normal_std: std,
  description,
  unit,
  range: null,
});

// Descriptions follow serve/alerts/configs/tags-hai.json; the levels are made up for the mock.
export const tags: readonly Schemas['Tag'][] = [
  tag('P1_FT03', 'P1 boiler', 'Measured flowrate of the return water tank', 'l/h', 310.25, 12.5),
  tag('P1_FCV03Z', 'P1 boiler', 'Current position of the FCV03 valve', '%', 48.2, 3.1),
  tag('P1_LIT01', 'P1 boiler', 'Water level of the return water tank', 'mm', 470.5, 6.25),
  tag('P1_PIT01', 'P1 boiler', 'Heat-exchanger outlet pressure', 'bar', 1.32, 0.05),
  tag('P1_TIT01', 'P1 boiler', 'Heat-exchanger outlet temperature', '°C', 35.4, 0.4),
  tag('P2_VT01', 'P2 turbine', 'Phase lag signal of the key phasor probe', 'rad/s', 11.8, 0.2),
  tag('P2_SIT01', 'P2 turbine', 'Current turbine RPM measured by the speed probe', 'RPM', 780, 6),
  tag('P3_LT01', 'P3 water treatment', 'Water level of the upper reservoir', '%', 62, 4),
];

const reading = (name: string, sigmas: number, z = Math.abs(sigmas)): Reading => {
  const known = tags.find((t) => t.tag === name);
  const [mean, std] = [known?.normal_mean ?? 0, known?.normal_std ?? 1];
  return { tag: name, z, value: mean + sigmas * std, normal_mean: mean, normal_std: std };
};

type Spec = {
  id: number;
  plant?: string;
  status: Incident['status'];
  severity: Incident['severity'];
  openedMinutesAgo: number;
  lastedSeconds?: number;
  peak: number;
  readings: Reading[];
  acknowledgedBy?: string;
};

/** One event on an incident, as the service would log it. */
export function logged(
  incident: Incident,
  kind: EventKind,
  seq: number,
  at: number,
  extra: Partial<Schemas['Alert']> = {},
): Schemas['StoredEvent'] {
  const event: Schemas['Alert'] = {
    schema: 'alert.v1',
    incident_id: incident.id,
    kind,
    plant: incident.plant,
    ts_ms: at,
    start_ts_ms: incident.start_ts_ms,
    severity: incident.severity,
    score: incident.peak_score,
    peak_score: incident.peak_score,
    line: incident.line,
    model,
    ...extra,
  };
  return { seq, recorded_at_ms: at, event };
}

export function incident(spec: Spec): Incident {
  const opened = NOW - spec.openedMinutesAgo * MINUTE;
  const start = opened - 4000;
  const cleared = spec.status === 'cleared' || spec.status === 'resolved';
  const end = start + (spec.lastedSeconds ?? 90) * 1000;
  const seq = spec.id * 10;
  const base: Incident = {
    id: spec.id.toString(16).padStart(24, '0'),
    plant: spec.plant ?? 'hai-01',
    status: spec.status,
    acknowledged: spec.acknowledgedBy !== undefined,
    severity: spec.severity,
    start_ts_ms: start,
    opened_ts_ms: opened,
    last_event_ts_ms: cleared ? end : opened,
    reopens: 0,
    peak_score: spec.peak,
    line: LINE,
    model,
    evidence: {
      from_ts_ms: start - 40_000,
      scores: Array.from({ length: 45 }, (_, s) =>
        s < 40 ? 1.1 + 0.3 * Math.sin(s) : spec.peak * (0.4 + (s - 39) / 10),
      ),
      top_tags: spec.readings,
    },
    last_seq: seq + 3,
    resolved: spec.status === 'resolved',
    explanations: 0,
    ...(cleared ? { end_ts_ms: end, end_reason: 'below_line' as const } : {}),
    ...(spec.acknowledgedBy === undefined ? {} : { acknowledged_by: spec.acknowledgedBy }),
  };
  const events = [logged(base, 'opened', seq, opened, { severity: 'low' })];
  // As in the service: every alarm opens low, and becomes high when its score keeps climbing.
  if (spec.severity === 'high') events.push(logged(base, 'escalated', seq + 1, opened + 20_000));
  if (spec.acknowledgedBy !== undefined) {
    events.push(logged(base, 'acknowledged', seq + 2, opened + MINUTE, { operator: spec.acknowledgedBy }));
  }
  if (cleared) events.push(logged(base, 'cleared', seq + 3, end, { reason: 'below_line' }));
  return { ...base, events };
}

const flow = [reading('P1_FT03', 8.2), reading('P1_FCV03Z', 3.4), reading('P1_LIT01', -0.4, 2.6)];
const speed = [reading('P2_VT01', 4.6), reading('P2_SIT01', -3.1)];
const level = [reading('P3_LT01', -3.8)];

/** A normal shift: one urgent, one low, one in hand, two that cleared. */
export const shift = (): Incident[] => [
  incident({ id: 105, status: 'open', severity: 'high', openedMinutesAgo: 2, peak: 8.42, readings: flow }),
  incident({ id: 104, status: 'open', severity: 'low', openedMinutesAgo: 6, peak: 3.9, readings: speed }),
  incident({
    id: 103,
    plant: 'hai-02',
    status: 'acknowledged',
    severity: 'low',
    openedMinutesAgo: 14,
    peak: 4.4,
    readings: level,
    acknowledgedBy: 'Dana',
  }),
  incident({
    id: 102,
    status: 'cleared',
    severity: 'high',
    openedMinutesAgo: 95,
    lastedSeconds: 94,
    peak: 7.1,
    readings: flow,
    acknowledgedBy: 'Dana',
  }),
  incident({
    id: 101,
    plant: 'hai-02',
    status: 'cleared',
    severity: 'low',
    openedMinutesAgo: 210,
    lastedSeconds: 380,
    peak: 3.3,
    readings: speed,
  }),
];

/** From the day before: not in the feed, but a link to it still works. */
export const resolved = (): Incident => ({
  ...incident({
    id: 100,
    status: 'resolved',
    severity: 'high',
    openedMinutesAgo: 1700,
    peak: 6.2,
    readings: flow,
    acknowledgedBy: 'Dana',
  }),
  resolved_by: 'Dana',
});

/** An alarm flood: 14 alarms in 10 minutes, most of them from one boiler. */
export const flood = (): Incident[] => [
  ...shift(),
  ...Array.from({ length: 12 }, (_, i) =>
    incident({
      id: 200 + i,
      status: 'open',
      severity: i % 5 === 0 ? 'high' : 'low',
      openedMinutesAgo: 1 + i * 0.7,
      peak: 3.2 + i / 4,
      readings: i % 4 === 3 ? speed : flow,
    }),
  ),
];

/** `count` cleared alarms, for the long-list performance test. */
export const many = (count: number): Incident[] =>
  Array.from({ length: count }, (_, i) =>
    incident({
      id: 1000 + i,
      status: 'open',
      severity: i % 7 === 0 ? 'high' : 'low',
      openedMinutesAgo: 20 + i * 11,
      peak: 3.5,
      readings: i % 2 === 0 ? flow : speed,
    }),
  );

export const plant = (id: string, change: Partial<Schemas['Plant']> = {}): Schemas['Plant'] => ({
  id,
  state: 'running',
  last_frame_ts_ms: NOW,
  last_frame_at: new Date(NOW - 800).toISOString(),
  last_frame_age_s: 0.8,
  frames: 86_400,
  frames_unscored: 0,
  frames_shed: 0,
  model,
  line: LINE,
  ...change,
});
