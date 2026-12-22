import { z } from 'zod';
import type { components } from '@/gen/alerts-api';
import type { components as explanationContract } from '@/gen/explanation';

type Schemas = components['schemas'];

// Unknown fields are dropped, not refused: contracts add fields in minor versions, and an older console must keep
// working next to a newer service. `satisfies` ties each schema to the type generated from the contract.

export const problemSchema = z.object({ detail: z.string(), code: z.string() });

const verdictSchema = z.enum(['real', 'false_alarm', 'unsure']);
const severitySchema = z.enum(['low', 'high']);
const endReasonSchema = z.enum(['below_line', 'stream_gap', 'model_changed']);

const modelSchema = z.object({
  artifact_sha256: z.string(),
  params_sha256: z.string(),
  frozen_run_id: z.string(),
  dataset_version: z.string(),
  k: z.number(),
  anchor: z.number(),
}) satisfies z.ZodType<Schemas['ModelRef']>;

const evidenceSchema = z.object({
  from_ts_ms: z.number(),
  scores: z.array(z.number().nullable()),
  top_tags: z
    .array(
      z.object({
        tag: z.string(),
        z: z.number(),
        value: z.number().exactOptional(),
        normal_mean: z.number().exactOptional(),
        normal_std: z.number().exactOptional(),
      }),
    )
    .nullable(),
  checks: z
    .array(
      z.object({
        check: z.string(),
        loop: z.string(),
        meaning: z.string(),
        ratio: z.number(),
        tag: z.string(),
        value: z.number(),
        expected: z.number(),
      }),
    )
    .exactOptional(),
}) satisfies z.ZodType<Schemas['Evidence']>;

export const alertSchema = z.object({
  schema: z.literal('alert.v1'),
  incident_id: z.string(),
  kind: z.enum([
    'opened',
    'reopened',
    'escalated',
    'cleared',
    'acknowledged',
    'verdict',
    'resolved',
    'explained',
  ]),
  plant: z.string(),
  ts_ms: z.number(),
  start_ts_ms: z.number(),
  end_ts_ms: z.number().exactOptional(),
  severity: severitySchema,
  score: z.number().nullable(),
  peak_score: z.number(),
  line: z.number(),
  reason: endReasonSchema.exactOptional(),
  operator: z.string().exactOptional(),
  note: z.string().exactOptional(),
  verdict: verdictSchema.exactOptional(),
  evidence: evidenceSchema.exactOptional(),
  model: modelSchema,
  client: z.string().exactOptional(),
  explanation: z.looseObject({ schema: z.string() }).exactOptional(),
  trace_id: z.string().exactOptional(),
}) satisfies z.ZodType<Schemas['Alert']>;

export const storedEventSchema = z.object({
  seq: z.number(),
  recorded_at_ms: z.number(),
  event: alertSchema,
}) satisfies z.ZodType<Schemas['StoredEvent']>;

export const incidentSchema = z.object({
  id: z.string(),
  plant: z.string(),
  status: z.enum(['open', 'acknowledged', 'cleared', 'resolved']),
  acknowledged: z.boolean(),
  acknowledged_by: z.string().exactOptional(),
  verdict: verdictSchema.exactOptional(),
  verdict_by: z.string().exactOptional(),
  severity: severitySchema,
  start_ts_ms: z.number(),
  opened_ts_ms: z.number(),
  end_ts_ms: z.number().exactOptional(),
  end_reason: endReasonSchema.exactOptional(),
  last_event_ts_ms: z.number(),
  reopens: z.number(),
  peak_score: z.number(),
  line: z.number(),
  model: modelSchema,
  evidence: evidenceSchema.exactOptional(),
  events: z.array(storedEventSchema).exactOptional(),
  last_seq: z.number(),
  resolved: z.boolean(),
  resolved_by: z.string().exactOptional(),
  explanations: z.number(),
  trace_id: z.string().exactOptional(),
}) satisfies z.ZodType<Schemas['Incident']>;

export const incidentPageSchema = z.object({
  incidents: z.array(incidentSchema),
  next_cursor: z.string().nullable(),
}) satisfies z.ZodType<Schemas['IncidentPage']>;

export const plantListSchema = z.object({
  plants: z.array(
    z.object({
      id: z.string(),
      state: z.string(),
      last_frame_ts_ms: z.number(),
      last_frame_at: z.string().nullable(),
      last_frame_age_s: z.number().nullable(),
      frames: z.number(),
      frames_unscored: z.number(),
      frames_shed: z.number(),
      open_incident: z.string().exactOptional(),
      model: modelSchema,
      line: z.number(),
      time_zone: z.string().nullable(),
    }),
  ),
}) satisfies z.ZodType<Schemas['PlantList']>;

export const tagListSchema = z.object({
  plant: z.string(),
  tags: z.array(
    z.object({
      tag: z.string(),
      process: z.string(),
      used_by_model: z.boolean(),
      normal_mean: z.number().nullable(),
      normal_std: z.number().nullable(),
      description: z.string().nullable(),
      unit: z.string().nullable(),
      range: z.array(z.number()).nullable(),
      same_as: z.string().exactOptional(),
    }),
  ),
}) satisfies z.ZodType<Schemas['TagList']>;

const lineSchema = { min: z.array(z.number().nullable()), max: z.array(z.number().nullable()) };

export const plantHistorySchema = z.object({
  plant: z.string(),
  oldest_ts_ms: z.number().nullable(),
  newest_ts_ms: z.number().nullable(),
  start_ts_ms: z.number().nullable(),
  step_s: z.number(),
  line: z.number(),
  score: z.object(lineSchema),
  tags: z.array(z.object({ tag: z.string(), ...lineSchema })),
}) satisfies z.ZodType<Schemas['PlantHistory']>;

type FullExplanation = explanationContract['schemas']['Explanation'];
/** explanation.v1 without the arguments of its tool calls, which the console does not use. */
export type Explanation = Omit<FullExplanation, 'tool_calls'> & {
  tool_calls: Omit<FullExplanation['tool_calls'][number], 'args'>[];
};

/** The copilot's answer inside an `explained` event. Unknown words are refused: a guess here could mislead. */
export const explanationSchema = z.object({
  schema: z.literal('explanation.v1'),
  incident_id: z.string(),
  trace_id: z.string(),
  plant: z.string(),
  summary: z.string(),
  processes: z.array(
    z.enum(['P1 boiler', 'P2 turbine', 'P3 water treatment', 'P4 HIL power simulation', 'unknown']),
  ),
  tags: z.array(z.string()),
  evidence: z.array(z.object({ claim: z.string(), sources: z.array(z.string()) })),
  cause: z.object({
    class: z.enum(['sensor_fault', 'process_upset', 'possible_cyberattack', 'unknown']),
    confidence: z.enum(['low', 'medium', 'high']),
    reasoning: z.string(),
  }),
  priority: z.enum(['high', 'medium', 'low']),
  checks: z.array(z.string()),
  rule_out: z.string(),
  tool_calls: z.array(
    z.object({
      id: z.string(),
      tool: z.enum([
        'get_alert',
        'get_plant_status',
        'get_tag_metadata',
        'get_similar_incidents',
        'get_eval_stats',
      ]),
      ok: z.boolean(),
    }),
  ),
  generator: z.object({
    kind: z.enum(['llm', 'fallback']),
    copilot_version: z.string(),
    prompt_sha256: z.string(),
    models: z.object({
      triage: z.string().exactOptional(),
      investigator: z.string().exactOptional(),
      explainer: z.string().exactOptional(),
    }),
    fallback_reason: z.string().exactOptional(),
  }),
}) satisfies z.ZodType<Explanation>;
