import type { components } from '@/gen/alerts-api';
import { type Explanation, explanationSchema } from './schemas';

export type CopilotAnswer =
  | { kind: 'none' }
  /** Written by a newer copilot than this console knows. */
  | { kind: 'unreadable'; schema: string }
  | {
      kind: 'answer';
      explanation: Explanation;
      at: number;
      /** The alarm came back or got worse after this was written. */
      outdated: boolean;
    };

/** The newest explanation in an incident's log. */
export function latestAnswer(events: readonly components['schemas']['StoredEvent'][]): CopilotAnswer {
  const index = events.findLastIndex(({ event }) => event.kind === 'explained');
  const event = events[index]?.event;
  if (!event) return { kind: 'none' };
  const parsed = explanationSchema.safeParse(event.explanation);
  if (!parsed.success) return { kind: 'unreadable', schema: event.explanation?.schema ?? 'no schema' };
  const outdated = events
    .slice(index + 1)
    .some((later) => later.event.kind === 'reopened' || later.event.kind === 'escalated');
  return { kind: 'answer', explanation: parsed.data, at: event.ts_ms, outdated };
}
