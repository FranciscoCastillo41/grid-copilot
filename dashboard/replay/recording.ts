import { z } from 'zod';
import { explanationSchema, incidentSchema, plantListSchema, tagListSchema } from '@/api/schemas';
import file from './recording.json?raw';

const span = { start_ts_ms: z.number(), end_ts_ms: z.number() };

const recordingSchema = z.object({
  plant: plantListSchema.shape.plants.element.pick({ id: true, model: true, line: true, time_zone: true }),
  tags: tagListSchema.shape.tags,
  /** Seconds between the readings in `sampled`. */
  sample_s: z.number(),
  /** When the labels say each attack of the last test file ran. */
  attacks: z.array(z.object({ id: z.string(), ...span })),
  /** Every alarm the service raised on the five test files, oldest first, with its events. */
  incidents: z.array(incidentSchema),
  /**
   * The score and an alarm's top tags, second by second from `start_ts_ms`, for each alarm that plays; an attack
   * the detector missed has the score only. `sampled` holds every tag, one reading in `sample_s` seconds. */
  readings: z.array(
    z.object({
      start_ts_ms: z.number(),
      score: z.array(z.number().nullable()),
      tags: z.record(z.string(), z.array(z.number().nullable())),
      sampled: z.record(z.string(), z.array(z.number().nullable())),
    }),
  ),
  explanations: z.array(explanationSchema),
});

export type Recording = z.infer<typeof recordingSchema>;

/** What `just record-replay` wrote. */
export const readRecording = (): Recording => recordingSchema.parse(JSON.parse(file));
