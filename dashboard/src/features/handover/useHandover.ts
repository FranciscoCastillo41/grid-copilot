import { type UseQueryResult, useQueries, useQuery } from '@tanstack/react-query';
import { latestAnswer } from '@/api/explanation';
import { incidentQuery, resolvedQuery } from '@/api/incidents';
import type { components } from '@/gen/alerts-api';
import type { Silence } from '@/lib/freshness';
import {
  endedIn,
  type HandoverFacts,
  handover,
  type Read,
  type Section,
  type ShiftKey,
} from '@/lib/handover';
import type { Answer } from '@/lib/messages';

type Schemas = components['schemas'];
type Incident = Schemas['Incident'];
/** Most explanations read for one handover: a burst must not turn into a flood of requests. */
const EXPLANATIONS_READ = 40;

function answerOf({ data, isError }: UseQueryResult<Incident>): Read<Answer> | { state: 'unreadable' } {
  if (!data) return { state: isError ? 'failed' : 'loading' };
  const answer = latestAnswer(data.events ?? []);
  // Written by a newer copilot than this console knows: asking again will not help.
  return answer.kind === 'answer' ? { state: 'read', value: answer } : { state: 'unreadable' };
}

export type HandoverSource = Pick<HandoverFacts, 'moreCleared' | 'tags' | 'times' | 'deafSince'> & {
  plants: UseQueryResult<Schemas['Plant'][]>;
  /** Alarms not resolved yet; undefined until they have been read. */
  incidents: readonly Incident[] | undefined;
  silenceOf: (plant: string) => Silence | null;
};

/** The handover's sections, null until the plants and their alarms have been read, and a way to read again. */
export function useHandover(shift: ShiftKey, source: HandoverSource) {
  const { plants, incidents: active, silenceOf, ...rest } = source;
  const resolved = useQuery(resolvedQuery(null));
  const ended = endedIn(shift, {
    active: active ?? [],
    resolved: resolved.data?.incidents ?? [],
    plants: plants.data ?? [],
  });
  // Those still open come first: they matter most to the next shift.
  const explained = [...(active ?? []), ...ended].filter(({ explanations }) => explanations > 0);
  const asked = explained.slice(0, EXPLANATIONS_READ);
  const answers = useQueries({ queries: asked.map(({ id }) => incidentQuery(id)) });

  const behind = resolved.isError ? 'failed' : resolved.isFetching ? 'loading' : null;
  const sections = (): Section[] | null => {
    if (!plants.data || !active) return null;
    return handover({
      ...rest,
      shift,
      active,
      plants: plants.data,
      resolved: resolved.data
        ? { state: 'read', value: { ...resolved.data, behind } }
        : { state: resolved.isError ? 'failed' : 'loading' },
      answers: new Map(
        answers.flatMap((answer, i) => (asked[i] ? [[asked[i].id, answerOf(answer)] as const] : [])),
      ),
      unasked: explained.length - asked.length,
      silences: new Map(
        plants.data.flatMap(({ id }) => {
          const silence = silenceOf(id);
          return silence ? [[id, silence] as const] : [];
        }),
      ),
    });
  };
  const readAgain = () => {
    for (const query of [resolved, ...answers]) if (query.isError) void query.refetch();
  };
  return { sections: sections(), readAgain };
}
