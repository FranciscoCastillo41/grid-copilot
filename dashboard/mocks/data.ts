import type { components } from '@/gen/alerts-api';
import type { components as explanationContract } from '@/gen/explanation';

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
  /** Null for a tag the detector does not use. */
  mean: number | null,
  std: number | null,
): Schemas['Tag'] => ({
  tag: name,
  process,
  used_by_model: mean !== null,
  normal_mean: mean,
  normal_std: std,
  description,
  unit,
  range: null,
});

// Descriptions follow serve/alerts/configs/tags-hai.json; the levels are near the training data's, rounded, except P3_LIT01,
// which the data does not hold in the unit the manual gives.
export const tags: readonly Schemas['Tag'][] = [
  tag('P1_FT03', 'P1 boiler', 'Measured flowrate of the return water tank', 'mmH2O', 280, 34),
  tag('P1_FCV03Z', 'P1 boiler', 'Current position of the FCV03 valve', '%', 58.9, 6.8),
  tag('P1_LIT01', 'P1 boiler', 'Water level of the return water tank', 'mm', 403.3, 14.5),
  tag('P1_PIT01', 'P1 boiler', 'Heat-exchanger outlet pressure', 'bar', 1.38, 0.06),
  tag('P1_TIT01', 'P1 boiler', 'Heat-exchanger outlet temperature', '°C', 35.7, 0.6),
  tag('P2_VT01', 'P2 turbine', 'Phase lag signal of the key phasor probe', 'rad/s', 11.92, 0.07),
  tag('P2_SIT01', 'P2 turbine', 'Current turbine RPM measured by speed probe', 'RPM', 783.5, 5.2),
  tag('P3_LIT01', 'P3 water treatment', 'Water level of the upper water tank', '%', 62, 4),
  tag('P1_FT01', 'P1 boiler', 'Measured flowrate of the return water tank', 'mmH2O', 192.8, 27.81),
  tag('P1_FT02', 'P1 boiler', 'Measured flowrate of heating water tank', 'mmH2O', 1155, 889.7),
  tag('P1_PIT02', 'P1 boiler', 'Water supply pressure of the heating water pump', 'bar', 0.48, 0.49),
  tag('P1_TIT02', 'P1 boiler', 'Temperature of the heating water tank', '°C', 36.53, 1.23),
  tag('P1_FCV01Z', 'P1 boiler', 'Current position of the FCV01 valve', '%', 56.15, 43.49),
  tag('P1_FCV02Z', 'P1 boiler', 'Current position of the FCV02 valve', '%', 24.39, 40.23),
  tag('P1_LCV01Z', 'P1 boiler', 'Current position of the LCV01 valve', '%', 11.75, 3.04),
  tag('P1_PCV01Z', 'P1 boiler', 'Current position of the PCV01 valve', '%', 66.18, 23.82),
  tag('P1_PCV02Z', 'P1 boiler', 'Current position of the PCV02 valve', '%', 11.85, 0.1),
  tag('P1_PP01AR', 'P1 boiler', 'Running state of the main water pump PP01A', 'boolean', null, null),
  tag('P1_PP01BR', 'P1 boiler', 'Running state of the main water pump PP01B', 'boolean', null, null),
  tag('P1_PP02R', 'P1 boiler', 'Running state of the heating water pump PP02', 'boolean', null, null),
  tag('P1_B3004', 'P1 boiler', 'Water level setpoint (return water tank)', 'mm', 402.6, 14.29),
  tag('P1_FCV03D', 'P1 boiler', 'Position command for the FCV03 valve', '%', 58.17, 6.7),
];

const reading = (name: string, sigmas: number, z = Math.abs(sigmas)): Reading => {
  const known = tags.find((t) => t.tag === name);
  const [mean, std] = [known?.normal_mean ?? 0, known?.normal_std ?? 1];
  return { tag: name, z, value: mean + sigmas * std, normal_mean: mean, normal_std: std };
};

type Explanation = explanationContract['schemas']['Explanation'];
/** What differs between explanations; the rest is the same for every one. */
type ExplanationSpec = Pick<Explanation, 'summary' | 'evidence' | 'cause' | 'checks' | 'rule_out'>;

const TOOLS = ['get_alert', 'get_plant_status', 'get_tag_metadata', 'get_similar_incidents'] as const;

const explained = (
  incident: Incident,
  spec: ExplanationSpec,
  kind: Explanation['generator']['kind'] = 'llm',
): Explanation => ({
  schema: 'explanation.v1',
  incident_id: incident.id,
  trace_id: incident.id.padEnd(32, '0'),
  plant: incident.plant,
  processes: ['P1 boiler'],
  tags: incident.evidence?.top_tags?.map((t) => t.tag) ?? [],
  priority: 'medium',
  tool_calls: TOOLS.map((tool, i) => ({ id: `T${i + 1}`, tool, args: {}, ok: true })),
  generator: {
    kind,
    copilot_version: '0.1.0',
    prompt_sha256: '5bba91e7bbe513fb157d67b8b867e4e09ebb108a0c229c7b6519932571870c37',
    models: { explainer: 'local-model' },
  },
  ...spec,
});

// Piping as in the published HAI graph (ADR 0016): P1_FT01 flows into the return tank, P1_FT03 out through the valve
// P1_FCV03Z, and P1_LIT01 is the level between them.
const SENSOR_FAULT: ExplanationSpec = {
  summary:
    'The flow out of the return tank, P1_FT03, reads 558.8 mmH2O, twice its normal 280.0. The outlet valve has not opened further and the tank level has barely moved, so the flow sensor is the likelier fault.',
  cause: {
    class: 'sensor_fault',
    confidence: 'medium',
    reasoning:
      'A real outflow this high would need a wider valve and would lower the level. Neither happened.',
  },
  evidence: [
    { claim: 'P1_FT03 read 558.8 mmH2O against a normal of 280.0 give or take 34.0.', sources: ['T1', 'T3'] },
    { claim: 'The outlet valve P1_FCV03Z is at 63.0 %, inside its normal band.', sources: ['T1', 'T3'] },
    { claim: 'The tank level P1_LIT01 read 397.5 mm, inside its normal band.', sources: ['T1', 'T3'] },
    { claim: 'An earlier alarm on P1_FT03 was judged a false alarm.', sources: ['T4'] },
  ],
  checks: ['Compare P1_FT03 with the local flow gauge.', 'Look for a matching fall in the P1_LIT01 trend.'],
  rule_out: 'A high local gauge and a falling tank level would mean the flow is real.',
};

const CYBER: ExplanationSpec = {
  summary:
    'The upper tank level P3_LIT01 dropped to 46.8 % with no matching change elsewhere. The pattern fits a changed signal as well as a real drop.',
  cause: {
    class: 'possible_cyberattack',
    confidence: 'low',
    reasoning: 'The level changed in one step, and nothing that feeds the tank moved.',
  },
  evidence: [
    { claim: 'P3_LIT01 read 46.8 % against a normal of 62.0 give or take 4.0.', sources: ['T1', 'T3'] },
  ],
  checks: ['Read the tank level at the site glass.', 'Escalate to OT security.'],
  rule_out: 'A site glass that agrees with P3_LIT01 would mean the level really dropped.',
};

// Worded as the copilot's own fallback (contracts/fixtures/explanation/fallback.json).
const FALLBACK: ExplanationSpec = {
  summary:
    'The detector raised a high severity alarm on hai-01. The copilot could not produce a checked explanation, so this shows the raw alert.',
  cause: {
    class: 'unknown',
    confidence: 'low',
    reasoning: "No checked analysis is available; only the detector's evidence is shown.",
  },
  evidence: [{ claim: 'P1_FT03 read 558.8 against a normal of 280.0 give or take 34.0.', sources: ['T1'] }],
  checks: ['Compare P1_FT03 with a local gauge or a redundant sensor, and with its trend on the HMI.'],
  rule_out: 'If the reading agrees with the local gauge, a sensor glitch is the likelier cause.',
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
  verdict?: Incident['verdict'];
  explanation?: ExplanationSpec;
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
    last_seq: seq + 4,
    resolved: spec.status === 'resolved',
    explanations: spec.explanation ? 1 : 0,
    ...(cleared ? { end_ts_ms: end, end_reason: 'below_line' as const } : {}),
    ...(spec.acknowledgedBy === undefined ? {} : { acknowledged_by: spec.acknowledgedBy }),
    ...(spec.verdict ? { verdict: spec.verdict, verdict_by: spec.acknowledgedBy ?? 'Dana' } : {}),
  };
  const events = [logged(base, 'opened', seq, opened, { severity: 'low' })];
  // As in the service: every alarm opens low, and becomes high when its score keeps climbing.
  if (spec.severity === 'high') events.push(logged(base, 'escalated', seq + 1, opened + 20_000));
  if (spec.explanation) {
    const explanation = explained(base, spec.explanation);
    events.push(logged(base, 'explained', seq + 2, opened + 29_000, { explanation }));
  }
  if (spec.acknowledgedBy !== undefined) {
    events.push(logged(base, 'acknowledged', seq + 3, opened + MINUTE, { operator: spec.acknowledgedBy }));
  }
  if (cleared) events.push(logged(base, 'cleared', seq + 4, end, { reason: 'below_line' }));
  return { ...base, events };
}

const flow = [reading('P1_FT03', 8.2), reading('P1_FCV03Z', 0.6, 3.4), reading('P1_LIT01', -0.4, 2.6)];
const speed = [reading('P2_VT01', 4.6), reading('P2_SIT01', -3.1)];
const level = [reading('P3_LIT01', -3.8)];

/** A normal shift: one urgent, one low, one in hand, two that cleared. */
export const shift = (): Incident[] => [
  incident({
    id: 105,
    status: 'open',
    severity: 'high',
    openedMinutesAgo: 2,
    peak: 8.42,
    readings: flow,
    explanation: SENSOR_FAULT,
  }),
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
    explanation: CYBER,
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

/** As a detector made of control checks raises it (ADR 0030): a command inside its normal band, but unasked for. */
export const failedCheck = (): Incident[] => {
  const readings = [
    reading('P1_FCV03D', 0.6, 3.9),
    reading('P1_FT03', -3.1, 3.2),
    reading('P1_FCV03Z', 0.4, 3.2),
  ];
  const alarm = incident({
    id: 106,
    status: 'open',
    severity: 'low',
    openedMinutesAgo: 1,
    peak: 3.9,
    readings,
  });
  const checks: Schemas['Evidence']['checks'] = [
    {
      check: 'flow command',
      loop: 'P1-FC',
      meaning: 'The outflow valve command does not follow from the flow setpoint and reading',
      ratio: 3.9,
      tag: 'P1_FCV03D',
      value: 62.19,
      expected: 51.02,
    },
    {
      check: 'outflow',
      loop: 'P1-FC',
      meaning: 'The outflow reading does not match the valve opening',
      ratio: 3.2,
      tag: 'P1_FT03',
      value: 174.6,
      expected: 296.4,
    },
  ];
  return alarm.evidence ? [{ ...alarm, evidence: { ...alarm.evidence, checks } }, ...shift()] : [];
};

/** The copilot's models are unreachable, and one answer comes from a newer copilot than this console. */
export const copilotDown = (): Incident[] => {
  const [first, second, ...rest] = shift();
  if (!first || !second) return [];
  const answer = (at: Incident, explanation: Schemas['Alert']['explanation'] & object): Incident => ({
    ...at,
    explanations: 1,
    events: [
      ...(at.events ?? []).filter(({ event }) => event.kind !== 'explained'),
      logged(at, 'explained', at.last_seq, at.opened_ts_ms + 30_000, { explanation }),
    ],
  });
  return [
    answer(first, explained(first, FALLBACK, 'fallback')),
    answer(second, { schema: 'explanation.v2' }),
    ...rest,
  ];
};

/** From earlier days: in the resolved view and beside alarms like them, not in the feed. */
export const resolved = (): Incident[] =>
  (
    [
      [100, 1700, 'false_alarm'],
      [99, 9800, 'real'],
    ] as const
  ).map(([id, openedMinutesAgo, verdict]) => ({
    ...incident({
      id,
      status: 'resolved',
      severity: 'high',
      openedMinutesAgo,
      peak: 6.2,
      readings: flow,
      acknowledgedBy: 'Dana',
      verdict,
    }),
    resolved_by: 'Dana',
  }));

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

/** Two plants far apart, and one whose service was not told where it stands. */
const ZONES: Record<string, string> = { 'hai-01': 'Asia/Seoul', 'hai-02': 'Europe/Berlin' };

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
  time_zone: ZONES[id] ?? null,
  ...change,
});
